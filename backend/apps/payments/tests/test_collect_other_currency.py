"""Collecting a permit in the other currency, at the approved rate, with change on the receipt.

Each part in a currency other than the permit's is worth its amount at the
rate in force, rounded to the cent half up. The clerk reads what pays the
permit in that currency (`quote`), and sends back the rate it named. Cash over
the permit is handed back from the box as change, in the base currency unless
another is asked for; what a transfer brings over becomes the student's credit.
"""

import threading
from datetime import date
from decimal import Decimal
from typing import Any

import pytest
from django.db import OperationalError, connection, connections, transaction

from apps.audit.models import AuditEvent
from apps.college.models import Term
from apps.fees import services as fees
from apps.fees.models import Charge, CreditEntry
from apps.identity.models import User
from apps.kernel.errors import Conflict, InvalidInput, InvalidState
from apps.payments import services
from apps.payments.models import Receipt, ReceiptChange, ReceiptPart
from apps.payments.tests.conftest import OTHER_KEY, collect
from apps.permits.models import Permit
from apps.permits.tests.conftest import issue
from apps.students.models import Enrollment
from apps.treasury import services as treasury
from apps.treasury.models import CashSession, ExchangeRate, MoneyMovement
from apps.treasury.tests.conftest import open_today

D = Decimal


def checked() -> None:
    """Run the checks the database keeps for the end of the transaction, now."""
    with connection.cursor() as cursor:
        cursor.execute("SET CONSTRAINTS ALL IMMEDIATE")
        cursor.execute("SET CONSTRAINTS ALL DEFERRED")


def cash(amount: str, currency: str) -> services.Part:
    return services.Part("cash", currency, D(amount))


@pytest.fixture
def rate(finance_manager: User) -> ExchangeRate:
    """The approved rate: a dollar is 2,500 pounds."""
    return treasury.set_rate(actor=finance_manager, currency="USD", rate=D("2500"))


@pytest.fixture
def stocked(keeper: User) -> CashSession:
    """Today's box, opened with 200,000 pounds to hand back change from."""
    return open_today(keeper, sdg="200000.00", why_sdg="عهدة الباقي")


@pytest.fixture
def pounds_permit(registrar: User, enrollment: Enrollment, first_term: Term) -> Permit:
    """A Sudanese-certificate student's first term: 50,000 registration and 300,000 tuition."""
    fees.register_for_term(
        actor=registrar, enrollment_id=enrollment.pk, term_id=first_term.pk, semester_no=1
    )
    return issue(registrar, enrollment, first_term)


def receipt_movements(receipt: Receipt) -> list[tuple[str, str, str, Decimal]]:
    return [
        (row.account_kind, row.direction, row.currency_id, row.amount)
        for row in MoneyMovement.objects.filter(
            document_type="payments.receipt", document_id=receipt.pk
        ).order_by("pk")
    ]


def nothing_written(permit: Permit) -> None:
    permit.refresh_from_db()
    assert permit.status == "issued"
    assert not Receipt.objects.exists()
    assert not ReceiptChange.objects.exists()
    assert not MoneyMovement.objects.filter(document_type="payments.receipt").exists()
    assert not CreditEntry.objects.exists()
    assert not Charge.objects.filter(paid__gt=0).exists()


# The plan's examples.


@pytest.mark.django_db
def test_pounds_paid_in_dollars_hand_back_the_rest_in_pounds_on_the_receipt(
    accountant: User, pounds_permit: Permit, rate: ExchangeRate, stocked: CashSession
) -> None:
    # 141 dollars at 2,500 are 352,500 pounds: 2,500 over the permit's 350,000.
    receipt = collect(accountant, pounds_permit, parts=[cash("141.00", "USD")], rate_id=rate.pk)
    checked()

    assert (receipt.currency_id, receipt.total, receipt.credited) == (
        "SDG",
        D("350000.00"),
        D("0.00"),
    )
    part = ReceiptPart.objects.get(receipt=receipt)
    assert (part.currency_id, part.amount, part.rate, part.rate_value, part.equivalent) == (
        "USD",
        D("141.00"),
        rate,
        D("2500"),
        D("352500.00"),
    )
    change = ReceiptChange.objects.get(receipt=receipt)
    assert (change.currency_id, change.amount, change.equivalent, change.rate) == (
        "SDG",
        D("2500.00"),
        D("2500.00"),
        None,
    )
    # The dollars go into the box and the pounds come out of it; the college spends nothing.
    assert receipt_movements(receipt) == [
        ("cash", "in", "USD", D("141.00")),
        ("cash", "out", "SDG", D("2500.00")),
    ]
    assert treasury.cash_on_hand(stocked, "SDG") == D("197500.00")
    assert treasury.cash_on_hand(stocked, "USD") == D("141.00")
    assert Charge.objects.get(fee_type="tuition", term__half=1).paid == D("300000.00")


@pytest.mark.django_db
def test_dollars_paid_partly_in_pounds_are_one_receipt_in_dollars(
    accountant: User, permit: Permit, rate: ExchangeRate, box: CashSession
) -> None:
    # The plan's example for the dollar student, on this permit of 350: 100 and 625,000 pounds.
    receipt = collect(
        accountant,
        permit,
        parts=[cash("100.00", "USD"), cash("625000.00", "SDG")],
        rate_id=rate.pk,
    )
    checked()

    assert (receipt.currency_id, receipt.total) == ("USD", D("350.00"))
    parts = {
        part.currency_id: (part.amount, part.rate_value, part.equivalent)
        for part in ReceiptPart.objects.filter(receipt=receipt)
    }
    assert parts == {
        "USD": (D("100.00"), None, None),
        "SDG": (D("625000.00"), D("2500"), D("250.00")),
    }
    assert not ReceiptChange.objects.exists()
    # The student's account stays in dollars.
    assert Charge.objects.get(fee_type="tuition", term__half=1).paid == D("300.00")
    assert receipt_movements(receipt) == [
        ("cash", "in", "USD", D("100.00")),
        ("cash", "in", "SDG", D("625000.00")),
    ]


# What the clerk is told to take.


@pytest.mark.django_db
def test_the_quote_is_the_least_that_pays_the_permit_and_names_its_rate(
    accountant: User, finance_manager: User, pounds_permit: Permit, stocked: CashSession
) -> None:
    # 350,000 at 2,438 is 143.5603… dollars: rounded half up, 143.56 falls short; 143.57 pays.
    odd = treasury.set_rate(actor=finance_manager, currency="USD", rate=D("2438"))

    found = services.quote(actor=accountant, permit_id=pounds_permit.pk, currency=" usd ")

    assert (found.currency, found.amount, found.rate) == ("USD", D("143.57"), odd)
    with pytest.raises(InvalidInput) as refusal:
        collect(accountant, pounds_permit, parts=[cash("143.56", "USD")], rate_id=odd.pk)
    assert refusal.value.code == "TOTAL_MISMATCH"
    assert refusal.value.state == {"expected": "350000.00", "given": "349999.28"}
    nothing_written(pounds_permit)

    receipt = collect(
        accountant,
        pounds_permit,
        parts=[cash("143.57", "USD")],
        rate_id=odd.pk,
        attempt_key=OTHER_KEY,
    )
    checked()
    # What the rounding up leaves over is handed back, to the piastre.
    assert ReceiptPart.objects.get(receipt=receipt).equivalent == D("350023.66")
    assert ReceiptChange.objects.get(receipt=receipt).amount == D("23.66")


@pytest.mark.django_db
def test_paid_all_in_the_change_currency_the_change_is_what_was_given_too_much(
    accountant: User, finance_manager: User, pounds_permit: Permit, box: CashSession
) -> None:
    # 144 dollars where 143.57 pay: 0.43 back. Valued, the 1,072 pounds over would be 0.44.
    odd = treasury.set_rate(actor=finance_manager, currency="USD", rate=D("2438"))

    receipt = collect(
        accountant,
        pounds_permit,
        parts=[cash("144.00", "USD")],
        rate_id=odd.pk,
        change_currency="USD",
    )
    checked()

    change = ReceiptChange.objects.get(receipt=receipt)
    assert (change.currency_id, change.amount, change.equivalent) == (
        "USD",
        D("0.43"),
        D("1072.00"),
    )


@pytest.mark.django_db
def test_a_part_is_worth_its_amount_rounded_to_the_piastre_half_up(
    accountant: User, finance_manager: User, pounds_permit: Permit, stocked: CashSession
) -> None:
    # 143.59 dollars at 2,437.5 are 350,000.625 pounds: 350,000.63, and 0.63 handed back.
    odd = treasury.set_rate(actor=finance_manager, currency="USD", rate=D("2437.5"))

    receipt = collect(accountant, pounds_permit, parts=[cash("143.59", "USD")], rate_id=odd.pk)
    checked()

    assert ReceiptPart.objects.get(receipt=receipt).equivalent == D("350000.63")
    assert ReceiptChange.objects.get(receipt=receipt).amount == D("0.63")


@pytest.mark.django_db
def test_the_quote_in_the_permits_own_currency_is_the_permit(
    accountant: User, permit: Permit
) -> None:
    found = services.quote(actor=accountant, permit_id=permit.pk, currency="USD")

    assert (found.amount, found.rate) == (D("350.00"), None)


@pytest.mark.django_db
def test_a_dollar_permit_quoted_in_pounds_is_paid_whole_in_pounds(
    accountant: User, permit: Permit, rate: ExchangeRate, box: CashSession
) -> None:
    found = services.quote(actor=accountant, permit_id=permit.pk, currency="SDG")
    assert found.amount == D("875000.00")

    receipt = collect(accountant, permit, parts=[cash("875000.00", "SDG")], rate_id=rate.pk)
    checked()

    assert ReceiptPart.objects.get(receipt=receipt).equivalent == D("350.00")
    assert not ReceiptChange.objects.exists()


@pytest.mark.parametrize(
    ("currency", "error", "code"),
    [
        ("EUR", InvalidInput, "CURRENCY_UNKNOWN"),
        ("SDG", InvalidState, "RATE_NOT_SET"),
    ],
)
@pytest.mark.django_db
def test_the_quote_needs_a_known_currency_with_a_rate(
    accountant: User, permit: Permit, currency: str, error: type[Exception], code: str
) -> None:
    with pytest.raises(error) as refusal:
        services.quote(actor=accountant, permit_id=permit.pk, currency=currency)

    assert refusal.value.code == code  # type: ignore[attr-defined]


@pytest.mark.django_db
def test_no_quote_for_a_permit_outside_the_callers_departments(
    ba_accountant: User, permit: Permit, rate: ExchangeRate
) -> None:
    with pytest.raises(InvalidState) as refusal:
        services.quote(actor=ba_accountant, permit_id=permit.pk, currency="SDG")

    assert refusal.value.code == "PERMIT_NOT_FOUND"


# The rate the clerk saw.


@pytest.mark.django_db
def test_money_in_another_currency_waits_for_the_clerk_to_confirm_the_rate(
    accountant: User, pounds_permit: Permit, rate: ExchangeRate, stocked: CashSession
) -> None:
    with pytest.raises(InvalidInput) as refusal:
        collect(accountant, pounds_permit, parts=[cash("140.00", "USD")])

    assert refusal.value.code == "RATE_REQUIRED"
    assert refusal.value.state == {"rate_id": rate.pk, "currency": "USD", "rate": "2500"}
    nothing_written(pounds_permit)


@pytest.mark.django_db
def test_a_rate_approved_after_the_clerk_read_it_is_refused_and_named(
    accountant: User,
    finance_manager: User,
    pounds_permit: Permit,
    rate: ExchangeRate,
    stocked: CashSession,
) -> None:
    newer = treasury.set_rate(actor=finance_manager, currency="USD", rate=D("2600"))

    with pytest.raises(Conflict) as refusal:
        collect(accountant, pounds_permit, parts=[cash("140.00", "USD")], rate_id=rate.pk)

    assert refusal.value.code == "RATE_CHANGED"
    assert refusal.value.state == {"rate_id": newer.pk, "currency": "USD", "rate": "2600"}
    nothing_written(pounds_permit)


@pytest.mark.django_db
def test_no_other_currency_is_taken_before_its_rate_is_approved(
    accountant: User, permit: Permit, box: CashSession
) -> None:
    with pytest.raises(InvalidState) as refusal:
        collect(accountant, permit, parts=[cash("875000.00", "SDG")])

    assert refusal.value.code == "RATE_NOT_SET"
    nothing_written(permit)


@pytest.mark.django_db
def test_an_unknown_currency_is_refused(accountant: User, permit: Permit, box: CashSession) -> None:
    with pytest.raises(InvalidInput) as refusal:
        collect(accountant, permit, parts=[cash("350.00", "EUR")])

    assert refusal.value.code == "CURRENCY_UNKNOWN"
    nothing_written(permit)


# The change.


@pytest.mark.django_db
def test_change_is_handed_back_in_the_currency_asked_for(
    accountant: User, pounds_permit: Permit, rate: ExchangeRate, box: CashSession
) -> None:
    # Paid all in dollars and handed back in dollars: 141 less the 140 the permit asks.
    receipt = collect(
        accountant,
        pounds_permit,
        parts=[cash("141.00", "USD")],
        rate_id=rate.pk,
        change_currency=" usd ",
    )
    checked()

    change = ReceiptChange.objects.get(receipt=receipt)
    assert (change.currency_id, change.amount, change.equivalent, change.rate_value) == (
        "USD",
        D("1.00"),
        D("2500.00"),
        D("2500"),
    )
    assert receipt_movements(receipt) == [
        ("cash", "in", "USD", D("141.00")),
        ("cash", "out", "USD", D("1.00")),
    ]


@pytest.mark.django_db
def test_cash_over_a_dollar_permit_goes_back_in_pounds_unless_dollars_are_asked_for(
    accountant: User, permit: Permit, rate: ExchangeRate, stocked: CashSession
) -> None:
    receipt = collect(accountant, permit, parts=[cash("400.00", "USD")], rate_id=rate.pk)
    checked()

    change = ReceiptChange.objects.get(receipt=receipt)
    assert (change.currency_id, change.amount, change.equivalent) == (
        "SDG",
        D("125000.00"),
        D("50.00"),
    )


@pytest.mark.django_db
def test_change_in_the_other_currency_waits_for_the_clerk_to_confirm_its_rate(
    accountant: User,
    finance_manager: User,
    permit: Permit,
    rate: ExchangeRate,
    stocked: CashSession,
) -> None:
    # Paid all in dollars, so only the pounds handed back are valued at a rate.
    with pytest.raises(InvalidInput) as refusal:
        collect(accountant, permit, parts=[cash("400.00", "USD")])
    assert refusal.value.code == "RATE_REQUIRED"

    newer = treasury.set_rate(actor=finance_manager, currency="USD", rate=D("2600"))
    with pytest.raises(Conflict) as stale:
        collect(accountant, permit, parts=[cash("400.00", "USD")], rate_id=rate.pk)
    assert stale.value.code == "RATE_CHANGED"
    assert stale.value.state["rate_id"] == newer.pk
    nothing_written(permit)


@pytest.mark.django_db
def test_change_in_the_permits_own_currency_needs_no_rate(
    accountant: User, permit: Permit, box: CashSession
) -> None:
    receipt = collect(accountant, permit, parts=[cash("400.00", "USD")], change_currency="USD")
    checked()

    change = ReceiptChange.objects.get(receipt=receipt)
    assert (change.currency_id, change.amount, change.equivalent, change.rate) == (
        "USD",
        D("50.00"),
        D("50.00"),
        None,
    )
    assert receipt_movements(receipt) == [
        ("cash", "in", "USD", D("400.00")),
        ("cash", "out", "USD", D("50.00")),
    ]


@pytest.mark.django_db
def test_change_in_pounds_needs_their_rate_like_money_taken_in_them(
    accountant: User, permit: Permit, stocked: CashSession
) -> None:
    with pytest.raises(InvalidState) as refusal:
        collect(accountant, permit, parts=[cash("400.00", "USD")])

    assert refusal.value.code == "RATE_NOT_SET"
    nothing_written(permit)


@pytest.mark.django_db
def test_change_is_not_handed_back_from_what_the_box_does_not_hold(
    accountant: User, pounds_permit: Permit, rate: ExchangeRate, box: CashSession
) -> None:
    with pytest.raises(InvalidState) as refusal:
        collect(accountant, pounds_permit, parts=[cash("141.00", "USD")], rate_id=rate.pk)

    assert refusal.value.code == "CASH_SHORT"
    assert refusal.value.state == {"currency": "SDG", "available": "0.00"}
    nothing_written(pounds_permit)


@pytest.mark.django_db
def test_change_that_is_not_a_cent_in_its_currency_is_refused(
    accountant: User, finance_manager: User, pounds_permit: Permit, box: CashSession
) -> None:
    odd = treasury.set_rate(actor=finance_manager, currency="USD", rate=D("2437.5"))

    with pytest.raises(InvalidInput) as refusal:
        collect(
            accountant,
            pounds_permit,
            parts=[cash("143.59", "USD")],
            rate_id=odd.pk,
            change_currency="USD",
        )

    assert refusal.value.code == "CHANGE_TOO_SMALL"
    nothing_written(pounds_permit)


@pytest.mark.django_db
@pytest.mark.parametrize("pounds", ["0.01", "10.00", "12.49"])
def test_a_part_worth_nothing_in_the_permit_currency_is_refused_by_name(
    accountant: User, permit: Permit, rate: ExchangeRate, box: CashSession, pounds: str
) -> None:
    """Ten pounds beside 350 dollars are worth 0.00 dollars at 2,500.

    The part reached the database's check, and the clerk saw a server error
    (review finding F-019).
    """
    with pytest.raises(InvalidInput) as refusal:
        collect(
            accountant,
            permit,
            parts=[cash("350.00", "USD"), cash(pounds, "SDG")],
            rate_id=rate.pk,
        )

    assert refusal.value.code == "PART_TOO_SMALL"
    assert refusal.value.state == {"currency": "SDG", "amount": pounds, "into": "USD"}
    nothing_written(permit)


# A transfer in the other currency.


@pytest.mark.django_db
def test_a_dollar_transfer_over_a_pounds_permit_becomes_credit_in_pounds(
    accountant: User, finance_manager: User, pounds_permit: Permit, rate: ExchangeRate
) -> None:
    dollars = treasury.open_bank_account(
        actor=finance_manager,
        new=treasury.NewBankAccount(
            bank_name="بنك الخرطوم",
            account_name="حساب الدولار",
            account_no="7001",
            currency="USD",
            opening_balance=D("0.00"),
            opening_date=date(2026, 11, 30),
        ),
        attempt_key="bank-account-key-usd1",
    )

    receipt = collect(
        accountant,
        pounds_permit,
        parts=[services.Part("bank", "USD", D("141.00"), dollars.pk, "FT-2612-0001")],
        rate_id=rate.pk,
    )
    checked()

    assert (receipt.credited, receipt.credit.currency_id, receipt.credit.amount) == (  # type: ignore[union-attr]
        D("2500.00"),
        "SDG",
        D("2500.00"),
    )
    assert not ReceiptChange.objects.exists()
    assert treasury.bank_balance(dollars) == D("141.00")


# Sent again, and by whom.


@pytest.mark.django_db
def test_the_same_key_again_answers_with_the_same_receipt_and_hands_back_nothing_more(
    accountant: User, pounds_permit: Permit, rate: ExchangeRate, stocked: CashSession
) -> None:
    sent: dict[str, Any] = {"parts": [cash("141.00", "USD")], "rate_id": rate.pk}
    first = collect(accountant, pounds_permit, **sent)
    again = collect(accountant, pounds_permit, **sent)

    assert again.pk == first.pk
    assert ReceiptChange.objects.count() == 1
    assert treasury.cash_on_hand(stocked, "SDG") == D("197500.00")

    with pytest.raises(Conflict) as refusal:
        collect(accountant, pounds_permit, **sent, change_currency="USD")
    assert refusal.value.code == "ATTEMPT_KEY_REUSED"


@pytest.mark.django_db
def test_a_permit_outside_the_callers_departments_is_not_collected_in_any_currency(
    ba_accountant: User, pounds_permit: Permit, rate: ExchangeRate, stocked: CashSession
) -> None:
    with pytest.raises(InvalidState) as refusal:
        collect(ba_accountant, pounds_permit, parts=[cash("141.00", "USD")], rate_id=rate.pk)

    assert refusal.value.code == "PERMIT_NOT_FOUND"
    nothing_written(pounds_permit)


@pytest.mark.django_db
def test_the_audit_names_each_rate_and_the_change(
    accountant: User, pounds_permit: Permit, rate: ExchangeRate, stocked: CashSession
) -> None:
    receipt = collect(accountant, pounds_permit, parts=[cash("141.00", "USD")], rate_id=rate.pk)

    event = AuditEvent.objects.get(action="payments.collect")
    assert event.object_id == str(receipt.pk)
    assert event.data["parts"] == [
        {
            "method": "cash",
            "currency": "USD",
            "amount": "141.00",
            "rate": str(rate.rate),
            "equivalent": "352500.00",
        }
    ]
    assert event.data["change"] == {"currency": "SDG", "amount": "2500.00", "equivalent": "2500.00"}


# At once.


@pytest.mark.django_db(transaction=True)
def test_no_rate_is_approved_while_a_receipt_is_valued_at_the_one_in_force(
    accountant: User, pounds_permit: Permit, rate: ExchangeRate, stocked: CashSession
) -> None:
    # The rate and the permit are committed, so only the collection can be holding anything.
    outcome: list[str] = []

    def approve() -> None:
        # What `set_rate` does first: hold the currency. It must wait for the receipt.
        other = connections.create_connection("default")
        try:
            with other.cursor() as cursor:
                cursor.execute("SET lock_timeout = '300ms'")
                cursor.execute("SELECT 1 FROM treasury_currency WHERE code = 'USD' FOR UPDATE")
            outcome.append("approved")
        except OperationalError as error:
            outcome.append(type(error.__cause__).__name__)
        finally:
            other.close()

    with transaction.atomic():
        collect(accountant, pounds_permit, parts=[cash("141.00", "USD")], rate_id=rate.pk)
        thread = threading.Thread(target=approve)
        thread.start()
        thread.join(timeout=10)

    assert outcome == ["LockNotAvailable"]
    # Once the receipt is posted, the rate can be approved again.
    approve()
    assert outcome == ["LockNotAvailable", "approved"]
