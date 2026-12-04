"""Collecting a permit by a transfer into a bank account, alone or beside cash.

A transfer names the account it came into and the bank's reference, which is
taken once in that account. What a transfer brings over the permit becomes the
student's credit, which the receipt names and the next permit spends.
"""

import threading
from datetime import date
from decimal import Decimal
from typing import Any

import pytest
from django.db import connection

from apps.audit.models import AuditEvent
from apps.college.models import AcademicYear, Program, Term
from apps.fees import services as fees
from apps.fees.models import Charge, CreditEntry
from apps.identity.models import User
from apps.kernel.errors import Conflict, DomainError, InvalidInput, InvalidState
from apps.payments import services
from apps.payments.models import Receipt, ReceiptPart
from apps.payments.tests.conftest import OTHER_KEY, collect
from apps.permits.models import Permit
from apps.permits.tests.conftest import issue
from apps.students.models import Enrollment
from apps.students.tests.conftest import admit, certificate
from apps.treasury import services as treasury
from apps.treasury.models import BankAccount, CashSession, MoneyMovement
from apps.treasury.tests.conftest import counts

D = Decimal


def checked() -> None:
    """Run the checks the database keeps for the end of the transaction, now."""
    with connection.cursor() as cursor:
        cursor.execute("SET CONSTRAINTS ALL IMMEDIATE")
        cursor.execute("SET CONSTRAINTS ALL DEFERRED")


def opened(actor: User, currency: str, account_no: str, key: str) -> BankAccount:
    return treasury.open_bank_account(
        actor=actor,
        new=treasury.NewBankAccount(
            bank_name="بنك الخرطوم",
            account_name=f"حساب {currency}",
            account_no=account_no,
            currency=currency,
            opening_balance=D("1000.00"),
            opening_date=date(2026, 11, 30),
            opening_reference="كشف 30 نوفمبر",
        ),
        attempt_key=key,
    )


@pytest.fixture
def dollars(finance_manager: User) -> BankAccount:
    """The college's dollar account, holding 1,000 before anything is collected."""
    return opened(finance_manager, "USD", "7001", "bank-account-key-usd1")


@pytest.fixture
def pounds(finance_manager: User) -> BankAccount:
    return opened(finance_manager, "SDG", "7002", "bank-account-key-sdg1")


def transfer(
    account: BankAccount | int | None, amount: str, reference: str = "FT-2611-0001"
) -> services.Part:
    account_id = account.pk if isinstance(account, BankAccount) else account
    return services.Part("bank", "USD", D(amount), account_id, reference)


def cash(amount: str) -> services.Part:
    return services.Part("cash", "USD", D(amount))


def nothing_written(permit: Permit) -> None:
    permit.refresh_from_db()
    assert permit.status == "issued"
    assert not Receipt.objects.exists()
    assert not MoneyMovement.objects.filter(document_type="payments.receipt").exists()
    assert not CreditEntry.objects.exists()
    assert not Charge.objects.filter(paid__gt=0).exists()


# A transfer that pays the permit.


@pytest.mark.django_db
def test_a_transfer_pays_the_permit_into_its_account_without_the_box(
    accountant: User, permit: Permit, dollars: BankAccount
) -> None:
    receipt = collect(accountant, permit, parts=[transfer(dollars, "350.00", " ft-2611 0001 ")])
    checked()

    assert (receipt.total, receipt.credited, receipt.credit, receipt.session) == (
        D("350.00"),
        D("0.00"),
        None,
        None,
    )
    part = ReceiptPart.objects.get(receipt=receipt)
    assert (part.method, part.currency_id, part.amount) == ("bank", "USD", D("350.00"))
    # The reference is kept as the bank prints it, whatever spaces or case it was typed with.
    assert (part.bank_account, part.bank_reference) == (dollars, "FT-26110001")
    row = MoneyMovement.objects.get(document_type="payments.receipt")
    assert (row.account_kind, row.bank_account, row.session, row.direction) == (
        "bank",
        dollars,
        None,
        "in",
    )
    assert (row.document_id, row.amount, row.currency_id) == (receipt.pk, D("350.00"), "USD")
    assert row.business_date == receipt.business_date
    assert treasury.bank_balance(dollars) == D("1350.00")
    permit.refresh_from_db()
    assert permit.status == "collected"
    assert Charge.objects.get(fee_type="tuition", term__half=1).paid == D("300.00")


@pytest.mark.django_db
def test_a_transfer_is_taken_while_the_box_is_closed_but_cash_beside_it_is_not(
    accountant: User, keeper: User, permit: Permit, dollars: BankAccount, box: CashSession
) -> None:
    treasury.close_session(actor=keeper, session_id=box.pk, counts=counts())

    with pytest.raises(InvalidState) as refusal:
        collect(accountant, permit, parts=[cash("100.00"), transfer(dollars, "250.00")])
    assert refusal.value.code == "NO_OPEN_SESSION"
    nothing_written(permit)

    receipt = collect(
        accountant, permit, parts=[transfer(dollars, "350.00")], attempt_key=OTHER_KEY
    )
    assert receipt.session is None
    assert treasury.bank_balance(dollars) == D("1350.00")


@pytest.mark.django_db
def test_cash_and_a_transfer_pay_one_permit_each_into_its_place(
    accountant: User, permit: Permit, dollars: BankAccount, box: CashSession
) -> None:
    receipt = collect(accountant, permit, parts=[cash("100.00"), transfer(dollars, "250.00")])
    checked()

    assert receipt.session == box
    assert sorted(
        (part.method, part.amount, part.bank_account_id) for part in receipt.parts.all()
    ) == [("bank", D("250.00"), dollars.pk), ("cash", D("100.00"), None)]
    assert sorted(
        (row.account_kind, row.amount)
        for row in MoneyMovement.objects.filter(document_type="payments.receipt")
    ) == [("bank", D("250.00")), ("cash", D("100.00"))]
    assert treasury.cash_on_hand(box, "USD") == D("100.00")
    assert treasury.bank_balance(dollars) == D("1250.00")


@pytest.mark.django_db
def test_collecting_by_transfer_is_audited_with_its_account_and_reference(
    accountant: User, permit: Permit, dollars: BankAccount
) -> None:
    receipt = collect(accountant, permit, parts=[transfer(dollars, "350.00")])

    event = AuditEvent.objects.get(action="payments.collect")
    assert event.object_id == str(receipt.pk)
    assert event.data["parts"] == [
        {
            "method": "bank",
            "currency": "USD",
            "amount": "350.00",
            "bank_account_id": dollars.pk,
            "reference": "FT-2611-0001",
        }
    ]
    assert event.data["credited"] == "0.00"


# What a transfer brings over the permit.


@pytest.mark.django_db
def test_a_transfer_over_the_permit_leaves_the_rest_as_the_students_credit(
    accountant: User, permit: Permit, registered: Enrollment, dollars: BankAccount
) -> None:
    receipt = collect(accountant, permit, parts=[transfer(dollars, "400.00")])
    checked()

    assert (receipt.total, receipt.credited) == (D("350.00"), D("50.00"))
    credit = CreditEntry.objects.get()
    assert receipt.credit == credit
    assert (credit.enrollment, credit.source, credit.amount, credit.currency_id) == (
        registered,
        "overpaid",
        D("50.00"),
        "USD",
    )
    assert fees.credit_balance(registered) == D("50.00")
    # The whole transfer is in the bank; the permit's charges took only what they owed.
    assert treasury.bank_balance(dollars) == D("1400.00")
    assert sum(a.amount for a in receipt.allocations.all()) == D("350.00")
    assert AuditEvent.objects.get(action="payments.collect").data["credited"] == "50.00"


@pytest.mark.django_db
def test_the_credit_a_transfer_left_is_spent_once_by_the_next_permit(
    registrar: User,
    accountant: User,
    registered: Enrollment,
    first_term: Term,
    dollars: BankAccount,
) -> None:
    first = issue(registrar, registered, first_term, amount=D("50.00"))
    collect(accountant, first, parts=[transfer(dollars, "100.00")])

    rest = issue(registrar, registered, first_term, attempt_key="permit-attempt-key-0009")
    checked()

    # 50 of the transfer's credit pays part of the tuition; the permit is for the other 250.
    assert rest.total == D("250.00")
    assert fees.credit_balance(registered) == D("0.00")
    collect(
        accountant, rest, parts=[transfer(dollars, "250.00", "FT-2611-0002")], attempt_key=OTHER_KEY
    )
    checked()
    tuition = Charge.objects.get(fee_type="tuition", term__half=1)
    assert (tuition.paid, tuition.remaining) == (D("300.00"), D("0.00"))


@pytest.mark.django_db
def test_beside_a_transfer_cash_is_taken_to_the_permit_and_only_the_transfer_brings_more(
    accountant: User, permit: Permit, dollars: BankAccount
) -> None:
    # Cash alone over the permit is handed back as change; beside a transfer it is not.
    with pytest.raises(InvalidInput) as refusal:
        collect(accountant, permit, parts=[cash("360.00"), transfer(dollars, "5.00")])

    assert refusal.value.code == "TOTAL_MISMATCH"
    assert "بالتحويل وحده" in refusal.value.message
    nothing_written(permit)


@pytest.mark.django_db
def test_less_than_the_permit_is_refused_whatever_the_method(
    accountant: User, permit: Permit, dollars: BankAccount
) -> None:
    with pytest.raises(InvalidInput) as refusal:
        collect(accountant, permit, parts=[cash("100.00"), transfer(dollars, "249.99")])

    assert refusal.value.code == "TOTAL_MISMATCH"
    assert refusal.value.state == {"expected": "350.00", "given": "349.99"}
    nothing_written(permit)


# What a transfer must name.


@pytest.mark.django_db
@pytest.mark.parametrize(
    ("part", "code"),
    [
        (services.Part("bank", "USD", D("350.00"), None, "FT-1"), "BANK_ACCOUNT_REQUIRED"),
        ("dollars", "BANK_REFERENCE_REQUIRED"),
        (services.Part("cash", "USD", D("350.00"), None, "FT-1"), "PART_INVALID"),
        ("cash-with-account", "PART_INVALID"),
        (services.Part("bank", "USD", D("350.00"), 999999, "FT-1"), "BANK_ACCOUNT_UNKNOWN"),
        ("pounds", "BANK_ACCOUNT_CURRENCY"),
        (services.Part("cheque", "USD", D("350.00")), "METHOD_NOT_AVAILABLE"),
    ],
)
def test_a_transfer_names_an_account_in_its_currency_and_a_reference(
    accountant: User,
    permit: Permit,
    dollars: BankAccount,
    pounds: BankAccount,
    part: Any,
    code: str,
) -> None:
    named = {
        "dollars": services.Part("bank", "USD", D("350.00"), dollars.pk, "  "),
        "cash-with-account": services.Part("cash", "USD", D("350.00"), dollars.pk, ""),
        "pounds": services.Part("bank", "USD", D("350.00"), pounds.pk, "FT-1"),
    }
    with pytest.raises(InvalidInput) as refusal:
        collect(
            accountant, permit, parts=[named.get(part, part) if isinstance(part, str) else part]
        )

    assert refusal.value.code == code
    nothing_written(permit)


@pytest.mark.django_db
def test_an_account_no_longer_in_use_takes_no_transfer(
    accountant: User, permit: Permit, dollars: BankAccount
) -> None:
    BankAccount.objects.filter(pk=dollars.pk).update(is_active=False)

    with pytest.raises(InvalidState) as refusal:
        collect(accountant, permit, parts=[transfer(dollars, "350.00")])

    assert refusal.value.code == "BANK_ACCOUNT_INACTIVE"
    nothing_written(permit)


@pytest.mark.django_db
def test_a_transfer_is_taken_once_in_its_account_and_names_the_receipt_that_took_it(
    registrar: User,
    accountant: User,
    permit: Permit,
    registered: Enrollment,
    second_term: Term,
    dollars: BankAccount,
    finance_manager: User,
) -> None:
    first = collect(accountant, permit, parts=[transfer(dollars, "350.00")])
    fees.register_for_term(
        actor=registrar, enrollment_id=registered.pk, term_id=second_term.pk, semester_no=2
    )
    second = issue(registrar, registered, second_term, attempt_key="permit-attempt-key-0009")

    with pytest.raises(Conflict) as refusal:
        collect(
            accountant,
            second,
            parts=[transfer(dollars, "350.00", " ft-2611-0001 ")],
            attempt_key=OTHER_KEY,
        )

    assert refusal.value.code == "TRANSFER_TAKEN"
    assert refusal.value.state == {"receipt_id": first.pk, "receipt_number": first.number}
    assert str(first.number) in refusal.value.message
    # The same reference in another account is another transfer.
    elsewhere = opened(finance_manager, "USD", "7003", "bank-account-key-usd2")
    taken = collect(
        accountant,
        second,
        parts=[transfer(elsewhere, "350.00", "FT-2611-0001")],
        attempt_key="receipt-attempt-key-0003",
    )
    assert taken.parts.get().bank_account == elsewhere


# Who collects, and the same request again.


@pytest.mark.django_db
def test_an_accountant_does_not_collect_a_transfer_outside_own_departments(
    ba_accountant: User, permit: Permit, dollars: BankAccount
) -> None:
    with pytest.raises(InvalidState) as refusal:
        collect(ba_accountant, permit, parts=[transfer(dollars, "400.00")])

    assert refusal.value.code == "PERMIT_NOT_FOUND"
    nothing_written(permit)


@pytest.mark.django_db
def test_the_same_key_again_answers_with_the_same_receipt_and_credits_nothing_more(
    accountant: User, permit: Permit, registered: Enrollment, dollars: BankAccount
) -> None:
    first = collect(accountant, permit, parts=[transfer(dollars, "400.00")])
    again = collect(accountant, permit, parts=[transfer(dollars, "400.00", "ft-2611-0001")])

    assert again.pk == first.pk
    assert MoneyMovement.objects.filter(document_type="payments.receipt").count() == 1
    assert fees.credit_balance(registered) == D("50.00")
    assert treasury.bank_balance(dollars) == D("1400.00")


@pytest.mark.django_db
def test_the_same_key_with_another_reference_is_refused(
    accountant: User, permit: Permit, dollars: BankAccount
) -> None:
    collect(accountant, permit, parts=[transfer(dollars, "350.00")])

    with pytest.raises(Conflict) as refusal:
        collect(accountant, permit, parts=[transfer(dollars, "350.00", "FT-2611-0009")])

    assert refusal.value.code == "ATTEMPT_KEY_REUSED"


# At once.


@pytest.mark.django_db(transaction=True)
def test_one_transfer_brought_to_two_permits_at_once_is_taken_by_one(
    registrar: User,
    accountant: User,
    finance_manager: User,
    permit: Permit,
    program: Program,
    year: AcademicYear,
    first_term: Term,
    dollars: BankAccount,
) -> None:
    sister = admit(
        registrar,
        program,
        year,
        id_document_no="P7700002",
        name_ar="سارة خالد عبد الله",
        name_en="Sara Khalid Abdalla",
        prior_certificate_type_id=certificate("foreign").pk,
    ).enrollments.get()
    fees.register_for_term(
        actor=registrar, enrollment_id=sister.pk, term_id=first_term.pk, semester_no=1
    )
    second = issue(registrar, sister, first_term, attempt_key="permit-attempt-key-0009")
    start = threading.Barrier(2)
    outcomes: list[Any] = []

    def run(actor: User, which: Permit, key: str) -> None:
        try:
            start.wait(timeout=10)
            outcomes.append(
                collect(actor, which, parts=[transfer(dollars, "350.00")], attempt_key=key).number
            )
        except DomainError as error:
            outcomes.append(error.code)
        finally:
            connection.close()

    threads = [
        threading.Thread(target=run, args=(accountant, permit, "receipt-attempt-key-0001")),
        threading.Thread(target=run, args=(finance_manager, second, OTHER_KEY)),
    ]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=20)

    assert sorted(outcomes, key=str) == [1, "TRANSFER_TAKEN"]
    assert Receipt.objects.count() == 1
    assert treasury.bank_balance(dollars) == D("1350.00")


# On the statement of the account.


@pytest.mark.django_db
def test_the_statement_of_the_account_names_the_receipt_and_the_banks_reference(
    accountant: User, permit: Permit, dollars: BankAccount
) -> None:
    receipt = collect(accountant, permit, parts=[transfer(dollars, "350.00", "FT-2611-0001")])

    found = treasury.bank_statement(accountant, account_id=dollars.pk, start=receipt.business_date)
    assert found is not None
    row = found.lines[-1]
    assert (row.movement.document_type, row.movement.document_id) == (
        "payments.receipt",
        receipt.pk,
    )
    assert (row.described.number, row.described.reference) == (receipt.number, "FT-2611-0001")
    assert (row.described.counterpart_id, row.described.counterpart, row.described.pending) == (
        None,
        "",
        False,
    )
    assert row.balance == D("1350.00")


@pytest.mark.django_db
def test_a_receipt_paid_into_two_accounts_shows_each_its_own_reference(
    accountant: User,
    finance_manager: User,
    permit: Permit,
    dollars: BankAccount,
    pounds: BankAccount,
) -> None:
    rate = treasury.set_rate(actor=finance_manager, currency="USD", rate=D("2500"))
    receipt = collect(
        accountant,
        permit,
        parts=[
            transfer(dollars, "100.00", "FT-USD-0001"),
            services.Part("bank", "SDG", D("625000.00"), pounds.pk, "FT-SDG-0001"),
        ],
        rate_id=rate.pk,
    )

    for account, reference in ((dollars, "FT-USD-0001"), (pounds, "FT-SDG-0001")):
        found = treasury.bank_statement(
            accountant, account_id=account.pk, start=receipt.business_date
        )
        assert found is not None
        assert [(line.described.number, line.described.reference) for line in found.lines] == [
            (receipt.number, reference)
        ]
