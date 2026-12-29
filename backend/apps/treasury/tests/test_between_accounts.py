"""A transfer between two bank accounts of the college, with the bank's fee as a line of its own."""

import threading
from dataclasses import replace
from datetime import date, timedelta
from decimal import Decimal
from typing import Any

import pytest
from django.db import OperationalError, connections, transaction
from django.utils import timezone

from apps.audit.models import AuditEvent
from apps.identity.models import User
from apps.kernel.errors import Conflict, DomainError, InvalidInput, InvalidState, NotAllowed
from apps.treasury import services
from apps.treasury.models import BankAccount, BankFee, ExchangeRate, MoneyMovement, Transfer
from apps.treasury.tests.conftest import open_today
from conftest import ClientFor

D = Decimal


def account(
    actor: User, number: str, currency: str = "SDG", opening: str = "0.00", name: str = "حساب"
) -> BankAccount:
    return services.open_bank_account(
        actor=actor,
        new=services.NewBankAccount(
            bank_name="بنك الخرطوم",
            account_name=name,
            account_no=number,
            currency=currency,
            opening_balance=D(opening),
            opening_date=date(2026, 11, 30),
            opening_reference="كشف ٣٠ نوفمبر" if D(opening) else "",
        ),
        attempt_key=f"bank-account-key-{number}",
    )


@pytest.fixture
def fees(finance_manager: User) -> BankAccount:
    """The account of the students' fees: a million pounds in it."""
    return account(finance_manager, "0011223344", opening="1000000.00", name="حساب الرسوم")


@pytest.fixture
def running(finance_manager: User) -> BankAccount:
    """The account the college runs on, in pounds, empty."""
    return account(finance_manager, "0055667788", name="حساب التشغيل")


@pytest.fixture
def dollars(finance_manager: User) -> BankAccount:
    """An account in dollars with 1,000 in it."""
    return account(finance_manager, "0099887766", "USD", "1000.00", name="حساب الدولار")


@pytest.fixture
def rate(finance_manager: User) -> ExchangeRate:
    """The approved rate: a dollar is 2,500 pounds."""
    return services.set_rate(actor=finance_manager, currency="USD", rate=D("2500"))


def order(source: BankAccount, target: BankAccount, **changes: Any) -> services.NewAccountTransfer:
    return replace(
        services.NewAccountTransfer(
            from_account_id=source.pk,
            to_account_id=target.pk,
            amount=D("300000.00"),
            reference="تحويل 5521",
        ),
        **changes,
    )


def move(
    actor: User,
    source: BankAccount,
    target: BankAccount,
    key: str = "between-key-0001",
    **changes: Any,
) -> Transfer:
    return services.move_between_accounts(
        actor=actor, new=order(source, target, **changes), attempt_key=key
    )


def refused(
    error: type[DomainError],
    actor: User,
    source: BankAccount,
    target: BankAccount,
    **changes: Any,
) -> DomainError:
    with pytest.raises(error) as caught:
        move(actor, source, target, **changes)
    return caught.value


def rows_of(document: Transfer | BankFee) -> list[tuple[Any, ...]]:
    return sorted(
        (row.bank_account_id, row.direction, row.currency_id, row.amount, row.business_date)
        for row in MoneyMovement.objects.filter(
            document_type=document._meta.label_lower, document_id=document.pk
        )
    )


# In one currency.


@pytest.mark.django_db
def test_a_transfer_leaves_one_account_and_enters_the_other(
    keeper: User, fees: BankAccount, running: BankAccount
) -> None:
    moved = move(keeper, fees, running, reference="  تحويل   5521 ", note=" للرواتب ")

    today = timezone.localdate()
    assert (moved.kind, moved.session, moved.business_date, moved.bank_date) == (
        "between",
        None,
        today,
        today,
    )
    assert (moved.from_account, moved.to_account, moved.currency_id) == (fees, running, "SDG")
    assert (moved.amount, moved.received_amount, moved.rate) == (
        D("300000.00"),
        D("300000.00"),
        None,
    )
    assert (moved.reference, moved.note, moved.pending_reconciliation) == (
        "تحويل 5521",
        "للرواتب",
        False,
    )
    assert rows_of(moved) == sorted(
        [
            (fees.pk, "out", "SDG", D("300000.00"), today),
            (running.pk, "in", "SDG", D("300000.00"), today),
        ]
    )
    assert services.bank_balance(fees) == D("700000.00")
    assert services.bank_balance(running) == D("300000.00")
    assert not BankFee.objects.exists()


@pytest.mark.django_db
def test_the_finance_manager_moves_money_too(
    finance_manager: User, fees: BankAccount, running: BankAccount
) -> None:
    assert move(finance_manager, fees, running).created_by == finance_manager


@pytest.mark.django_db
def test_what_the_bank_enters_later_arrives_on_that_day_pending_reconciliation(
    keeper: User, fees: BankAccount, running: BankAccount
) -> None:
    today = timezone.localdate()
    later = today + timedelta(days=3)

    moved = move(keeper, fees, running, bank_date=later)

    assert moved.pending_reconciliation
    assert rows_of(moved) == sorted(
        [
            (fees.pk, "out", "SDG", D("300000.00"), today),
            (running.pk, "in", "SDG", D("300000.00"), later),
        ]
    )
    assert services.bank_balance(running, on=today) == D("0.00")
    assert services.bank_balance(running, on=later) == D("300000.00")
    listed = {
        shown.pk: (shown.balance, shown.available)  # type: ignore[attr-defined]
        for shown in services.bank_accounts_for(keeper)
    }
    assert listed == {
        fees.pk: (D("700000.00"), D("700000.00")),
        running.pk: (D("300000.00"), D("0.00")),
    }


@pytest.mark.django_db
def test_in_one_currency_what_arrives_is_what_left(
    keeper: User, fees: BankAccount, running: BankAccount
) -> None:
    error = refused(InvalidInput, keeper, fees, running, received_amount=D("299000.00"))
    assert error.code == "RECEIVED_AMOUNT_MISMATCH"

    moved = move(keeper, fees, running, received_amount=D("300000.00"))
    assert moved.received_amount == D("300000.00")


# Across two currencies.


@pytest.mark.django_db
def test_across_currencies_it_keeps_what_arrived_and_the_rate_in_force(
    keeper: User, dollars: BankAccount, running: BankAccount, rate: ExchangeRate
) -> None:
    # The bank gave 2,480 for each dollar, not the approved 2,500: what arrived is what it wrote.
    moved = move(keeper, dollars, running, amount=D("100.00"), received_amount=D("248000.00"))

    today = timezone.localdate()
    assert (moved.currency_id, moved.amount, moved.received_amount, moved.rate) == (
        "USD",
        D("100.00"),
        D("248000.00"),
        rate,
    )
    assert rows_of(moved) == sorted(
        [
            (dollars.pk, "out", "USD", D("100.00"), today),
            (running.pk, "in", "SDG", D("248000.00"), today),
        ]
    )
    assert services.bank_balance(dollars) == D("900.00")
    assert services.bank_balance(running) == D("248000.00")


@pytest.mark.django_db
def test_into_dollars_it_keeps_the_same_rate(
    keeper: User, fees: BankAccount, dollars: BankAccount, rate: ExchangeRate
) -> None:
    moved = move(keeper, fees, dollars, amount=D("250000.00"), received_amount=D("100.00"))

    assert (moved.received_amount, moved.rate) == (D("100.00"), rate)
    assert services.bank_balance(dollars) == D("1100.00")


@pytest.mark.django_db
def test_across_currencies_what_arrived_is_written(
    keeper: User, dollars: BankAccount, running: BankAccount, rate: ExchangeRate
) -> None:
    error = refused(InvalidInput, keeper, dollars, running, amount=D("100.00"))

    assert error.code == "RECEIVED_AMOUNT_REQUIRED"
    assert not Transfer.objects.exists()


@pytest.mark.django_db
def test_across_currencies_a_rate_must_be_approved(
    keeper: User, dollars: BankAccount, running: BankAccount
) -> None:
    error = refused(
        InvalidState,
        keeper,
        dollars,
        running,
        amount=D("100.00"),
        received_amount=D("250000.00"),
    )

    assert (error.code, error.state) == ("RATE_NOT_SET", {"currency": "USD"})


# The bank's fee.


@pytest.mark.django_db
def test_a_fee_the_sending_account_bore_leaves_it_beside_the_transfer(
    keeper: User, fees: BankAccount, running: BankAccount
) -> None:
    moved = move(keeper, fees, running, fee_amount=D("1500.00"), fee_side="from")

    today = timezone.localdate()
    fee = moved.fees.get()
    assert (fee.bank_account, fee.currency_id, fee.amount, fee.business_date) == (
        fees,
        "SDG",
        D("1500.00"),
        today,
    )
    assert rows_of(fee) == [(fees.pk, "out", "SDG", D("1500.00"), today)]
    # The transfer itself is as the banks wrote it; the fee is a line of its own.
    assert (moved.amount, moved.received_amount) == (D("300000.00"), D("300000.00"))
    assert services.bank_balance(fees) == D("698500.00")
    assert services.bank_balance(running) == D("300000.00")


@pytest.mark.django_db
def test_a_fee_the_receiving_account_bore_leaves_it_on_the_banks_day(
    keeper: User, dollars: BankAccount, running: BankAccount, rate: ExchangeRate
) -> None:
    later = timezone.localdate() + timedelta(days=2)

    moved = move(
        keeper,
        dollars,
        running,
        amount=D("100.00"),
        received_amount=D("250000.00"),
        bank_date=later,
        fee_amount=D("2000.00"),
        fee_side="to",
    )

    fee = moved.fees.get()
    assert (fee.bank_account, fee.currency_id, fee.business_date) == (running, "SDG", later)
    assert rows_of(fee) == [(running.pk, "out", "SDG", D("2000.00"), later)]
    assert services.bank_balance(running) == D("248000.00")
    assert services.bank_balance(dollars) == D("900.00")


@pytest.mark.django_db
def test_a_zero_fee_is_no_fee(keeper: User, fees: BankAccount, running: BankAccount) -> None:
    moved = move(keeper, fees, running, fee_amount=D("0.00"), fee_side="from")

    assert not moved.fees.exists()


@pytest.mark.django_db
@pytest.mark.parametrize(
    "changes",
    [
        {"fee_amount": D("10.00")},
        {"fee_amount": D("10.00"), "fee_side": "bank"},
        {"fee_amount": D("-10.00"), "fee_side": "from"},
        {"fee_amount": D("10.005"), "fee_side": "from"},
    ],
    ids=["no-side", "unknown-side", "negative", "past-the-cent"],
)
def test_a_fee_is_an_amount_with_the_side_that_bore_it(
    keeper: User, fees: BankAccount, running: BankAccount, changes: dict[str, Any]
) -> None:
    assert refused(InvalidInput, keeper, fees, running, **changes).code == "FEE_INVALID"


# What the sending account holds.


@pytest.mark.django_db
def test_no_more_than_the_account_holds_today_leaves_it(
    keeper: User, fees: BankAccount, running: BankAccount
) -> None:
    error = refused(InvalidState, keeper, fees, running, amount=D("1000000.01"))

    assert (error.code, error.state) == (
        "BANK_BALANCE_SHORT",
        {"currency": "SDG", "available": "1000000.00"},
    )
    assert move(keeper, fees, running, amount=D("1000000.00")).amount == D("1000000.00")


@pytest.mark.django_db
def test_a_fee_the_sending_account_bears_comes_out_of_what_it_holds(
    keeper: User, fees: BankAccount, running: BankAccount
) -> None:
    error = refused(
        InvalidState,
        keeper,
        fees,
        running,
        amount=D("999000.00"),
        fee_amount=D("1000.01"),
        fee_side="from",
    )
    assert error.code == "BANK_BALANCE_SHORT"

    # Borne by the receiving account, it does not.
    move(keeper, fees, running, amount=D("1000000.00"), fee_amount=D("5.00"), fee_side="to")


@pytest.mark.django_db
def test_money_the_bank_enters_later_is_not_yet_there_to_send(
    keeper: User, fees: BankAccount, running: BankAccount
) -> None:
    later = timezone.localdate() + timedelta(days=1)
    move(keeper, fees, running, bank_date=later)

    error = refused(InvalidState, keeper, running, fees, key="between-key-0002", amount=D("1.00"))

    assert (error.code, error.state) == (
        "BANK_BALANCE_SHORT",
        {"currency": "SDG", "available": "0.00"},
    )


# The two accounts.


@pytest.mark.django_db
def test_an_account_does_not_send_to_itself(keeper: User, fees: BankAccount) -> None:
    assert refused(InvalidInput, keeper, fees, fees).code == "SAME_ACCOUNT"


@pytest.mark.django_db
def test_two_accounts_at_the_same_bank_are_two_accounts(
    keeper: User, fees: BankAccount, running: BankAccount
) -> None:
    assert fees.bank_name == running.bank_name

    assert move(keeper, fees, running).to_account == running


@pytest.mark.django_db
def test_nothing_enters_a_retired_account_but_one_may_be_emptied(
    keeper: User, fees: BankAccount, running: BankAccount
) -> None:
    BankAccount.objects.filter(pk=running.pk).update(is_active=False)

    error = refused(InvalidState, keeper, fees, running)
    assert (error.code, error.state) == ("BANK_ACCOUNT_INACTIVE", {"bank_account_id": running.pk})

    BankAccount.objects.filter(pk=running.pk).update(is_active=True)
    move(keeper, fees, running, key="between-key-0002")
    BankAccount.objects.filter(pk=running.pk).update(is_active=False)
    assert move(keeper, running, fees, key="between-key-0003", reference="إفراغ").amount == D(
        "300000.00"
    )


@pytest.mark.django_db
@pytest.mark.parametrize("side", ["from_account_id", "to_account_id"])
def test_an_unknown_account_is_refused(
    keeper: User, fees: BankAccount, running: BankAccount, side: str
) -> None:
    error = refused(InvalidInput, keeper, fees, running, **{side: 999999})

    assert (error.code, error.state) == ("BANK_ACCOUNT_UNKNOWN", {"bank_account_id": 999999})


# What is written.


@pytest.mark.django_db
@pytest.mark.parametrize(
    ("changes", "code"),
    [
        ({"amount": D("0.00")}, "AMOUNT_INVALID"),
        ({"amount": D("10.001")}, "AMOUNT_INVALID"),
        ({"received_amount": D("0.00")}, "RECEIVED_AMOUNT_INVALID"),
        ({"received_amount": D("1.001")}, "RECEIVED_AMOUNT_INVALID"),
        ({"reference": "  "}, "REFERENCE_REQUIRED"),
        ({"bank_date": "yesterday"}, "BANK_DATE_INVALID"),
        ({"bank_date": "too-late"}, "BANK_DATE_INVALID"),
    ],
    ids=[
        "zero",
        "past-the-cent",
        "received-zero",
        "received-past-the-cent",
        "no-slip",
        "before",
        "long-after",
    ],
)
def test_what_is_written_is_checked(
    keeper: User, fees: BankAccount, running: BankAccount, changes: dict[str, Any], code: str
) -> None:
    today = timezone.localdate()
    days = {"yesterday": today - timedelta(days=1), "too-late": today + timedelta(days=15)}
    if "bank_date" in changes:
        changes = {"bank_date": days[changes["bank_date"]]}

    assert refused(InvalidInput, keeper, fees, running, **changes).code == code
    assert not Transfer.objects.exists()


@pytest.mark.django_db
def test_the_bank_enters_it_two_weeks_after_at_the_latest(
    keeper: User, fees: BankAccount, running: BankAccount
) -> None:
    latest = timezone.localdate() + timedelta(days=14)

    assert move(keeper, fees, running, bank_date=latest).bank_date == latest


@pytest.mark.django_db
def test_a_slip_is_entered_once_in_the_receiving_account(
    keeper: User, finance_manager: User, fees: BankAccount, running: BankAccount
) -> None:
    first = move(keeper, fees, running)
    third = account(finance_manager, "0033221100", name="حساب ثالث")

    error = refused(Conflict, keeper, fees, running, key="between-key-0002", amount=D("5.00"))
    assert (error.code, error.state) == ("TRANSFER_REFERENCE_TAKEN", {"transfer_id": first.pk})

    # The same number from another bank's slip, into another account, is another slip.
    assert move(keeper, fees, third, key="between-key-0003").to_account == third


@pytest.mark.django_db
def test_only_who_keeps_the_treasury_and_banks_moves_money(
    accountant: User, registrar: User, fees: BankAccount, running: BankAccount
) -> None:
    for actor in (accountant, registrar):
        error = refused(NotAllowed, actor, fees, running)
        assert error.code == "ROLE_REQUIRED"
        assert error.state == {"required_roles": ["finance_manager", "treasury_operator"]}
    assert not Transfer.objects.exists()


# Sent again.


@pytest.mark.django_db
def test_sent_again_with_the_same_key_it_answers_with_the_same_transfer(
    keeper: User, fees: BankAccount, running: BankAccount
) -> None:
    first = move(keeper, fees, running, fee_amount=D("100.00"), fee_side="from")

    again = move(keeper, fees, running, fee_amount=D("100.00"), fee_side="from")

    assert again.pk == first.pk
    assert Transfer.objects.count() == 1
    assert BankFee.objects.count() == 1
    assert services.bank_balance(fees) == D("699900.00")


@pytest.mark.django_db
@pytest.mark.parametrize(
    "changes",
    [
        {"amount": D("1.00")},
        {"to_account_id": "third"},
        {"received_amount": D("300000.00")},
        {"bank_date": "tomorrow"},
        {"reference": "تحويل آخر"},
        {"fee_amount": D("100.00"), "fee_side": "from"},
        {"fee_amount": D("100.00"), "fee_side": "to"},
        {"fee_amount": D("50.00"), "fee_side": "from"},
        # Review 2026-12-29, finding 09: the note is part of what was asked.
        {"note": "ملاحظة مصححة"},
    ],
    ids=[
        "amount",
        "account",
        "received",
        "bank-date",
        "slip",
        "fee",
        "fee-amount",
        "fee-side",
        "note",
    ],
)
def test_the_same_key_for_another_transfer_is_refused(
    keeper: User,
    finance_manager: User,
    fees: BankAccount,
    running: BankAccount,
    changes: dict[str, Any],
) -> None:
    move(keeper, fees, running, fee_amount=D("50.00"), fee_side="to")
    if changes.get("to_account_id") == "third":
        changes = {"to_account_id": account(finance_manager, "0033221100").pk}
    if changes.get("bank_date") == "tomorrow":
        changes = {"bank_date": timezone.localdate() + timedelta(days=1)}
    if "fee_amount" not in changes:
        changes = {**changes, "fee_amount": D("50.00"), "fee_side": "to"}

    assert refused(Conflict, keeper, fees, running, **changes).code == "ATTEMPT_KEY_REUSED"


@pytest.mark.django_db
def test_a_side_with_no_fee_is_no_fee_when_sent_again(
    keeper: User, fees: BankAccount, running: BankAccount
) -> None:
    first = move(keeper, fees, running)

    again = move(keeper, fees, running, fee_side="from")
    zero = move(keeper, fees, running, fee_amount=D("0.00"), fee_side="to")

    assert again.pk == first.pk == zero.pk
    assert not BankFee.objects.exists()


@pytest.mark.django_db
def test_after_a_refusal_the_same_key_carries_the_corrected_transfer(
    keeper: User, fees: BankAccount, running: BankAccount
) -> None:
    refused(InvalidState, keeper, fees, running, amount=D("2000000.00"))

    assert move(keeper, fees, running).amount == D("300000.00")


# What it leaves behind.


@pytest.mark.django_db
def test_the_transfer_is_audited(
    keeper: User, dollars: BankAccount, running: BankAccount, rate: ExchangeRate
) -> None:
    later = timezone.localdate() + timedelta(days=2)
    moved = move(
        keeper,
        dollars,
        running,
        amount=D("100.00"),
        received_amount=D("248000.00"),
        bank_date=later,
        fee_amount=D("3.00"),
        fee_side="from",
    )

    event = AuditEvent.objects.get(action="treasury.transfer.between")
    assert (event.actor, event.object_id) == (keeper, str(moved.pk))
    assert event.data == {
        "from_account_id": dollars.pk,
        "to_account_id": running.pk,
        "amount": "100.00",
        "currency": "USD",
        "received_amount": "248000.00",
        "received_currency": "SDG",
        "rate_id": rate.pk,
        "reference": "تحويل 5521",
        "business_date": timezone.localdate().isoformat(),
        "bank_date": later.isoformat(),
        "fee_amount": "3.00",
        "fee_account_id": dollars.pk,
    }


@pytest.mark.django_db
def test_the_box_is_not_touched(keeper: User, fees: BankAccount, running: BankAccount) -> None:
    box = open_today(keeper, sdg="5000.00", why_sdg="رصيد للاختبار")

    move(keeper, fees, running)

    assert services.cash_on_hand(box, "SDG") == D("5000.00")
    assert not MoneyMovement.objects.filter(
        document_type="treasury.transfer", account_kind="cash"
    ).exists()


@pytest.mark.django_db(transaction=True)
def test_both_accounts_are_held_while_money_moves_between_them(
    keeper: User, fees: BankAccount, running: BankAccount
) -> None:
    # The accounts are committed, so only the transfer can be holding them.
    outcome: list[str] = []

    def hold(account_id: int) -> None:
        other = connections.create_connection("default")
        try:
            with other.cursor() as cursor:
                cursor.execute("SET lock_timeout = '300ms'")
                cursor.execute(
                    "SELECT 1 FROM treasury_bankaccount WHERE id = %s FOR UPDATE", [account_id]
                )
            outcome.append("held")
        except OperationalError as error:
            outcome.append(type(error.__cause__).__name__)
        finally:
            other.close()

    with transaction.atomic():
        move(keeper, fees, running)
        for account_id in (fees.pk, running.pk):
            thread = threading.Thread(target=hold, args=(account_id,))
            thread.start()
            thread.join(timeout=10)

    assert outcome == ["LockNotAvailable", "LockNotAvailable"]
    hold(fees.pk)
    assert outcome[-1] == "held"


# Over HTTP.

TRANSFERS = "/api/v1/treasury/transfers/"


def posted(source: BankAccount, target: BankAccount, **changes: Any) -> dict[str, Any]:
    return {
        "from_account_id": source.pk,
        "to_account_id": target.pk,
        "amount": "100.00",
        "reference": "تحويل 5521",
        "attempt_key": "between-key-http-0001",
        **changes,
    }


@pytest.mark.django_db
def test_over_http_a_transfer_is_returned_with_both_sides_and_its_fee(
    client_for: ClientFor,
    keeper: User,
    dollars: BankAccount,
    running: BankAccount,
    rate: ExchangeRate,
) -> None:
    later = timezone.localdate() + timedelta(days=1)

    response = client_for(keeper).post(
        TRANSFERS,
        posted(
            dollars,
            running,
            received_amount="248000.00",
            bank_date=later.isoformat(),
            fee_amount="3.00",
            fee_side="from",
        ),
        format="json",
    )

    assert response.status_code == 201, response.content
    body = response.json()
    fee = BankFee.objects.get()
    assert body == {
        "id": body["id"],
        "kind": "between",
        "kind_label": "تحويل بين حسابين",
        "session_id": None,
        "business_date": timezone.localdate().isoformat(),
        "from_account_id": dollars.pk,
        "from_account": "بنك الخرطوم · حساب الدولار (USD)",
        "bank_account_id": running.pk,
        "bank_account": "بنك الخرطوم · حساب التشغيل (SDG)",
        "currency": "USD",
        "amount": "100.00",
        "received_currency": "SDG",
        "received_amount": "248000.00",
        "rate": "2500.000000",
        "fees": [
            {
                "id": fee.pk,
                "bank_account_id": dollars.pk,
                "bank_account": "بنك الخرطوم · حساب الدولار (USD)",
                "currency": "USD",
                "amount": "3.00",
                "business_date": timezone.localdate().isoformat(),
            }
        ],
        "reference": "تحويل 5521",
        "bank_date": later.isoformat(),
        "pending_reconciliation": True,
        "note": "",
        "created_by": keeper.full_name,
        "created_at": body["created_at"],
    }


@pytest.mark.django_db
def test_over_http_the_receiving_account_bears_a_fee(
    client_for: ClientFor, keeper: User, fees: BankAccount, running: BankAccount
) -> None:
    response = client_for(keeper).post(
        TRANSFERS, posted(fees, running, fee_amount="7.50", fee_side="to"), format="json"
    )

    assert response.status_code == 201, response.content
    [fee] = response.json()["fees"]
    assert (fee["bank_account_id"], fee["amount"]) == (running.pk, "7.50")


@pytest.mark.django_db
def test_over_http_a_resend_gets_the_first_transfer_and_a_reader_is_refused(
    client_for: ClientFor,
    keeper: User,
    accountant: User,
    fees: BankAccount,
    running: BankAccount,
) -> None:
    refused_reader = client_for(accountant).post(TRANSFERS, posted(fees, running), format="json")
    assert (refused_reader.status_code, refused_reader.json()["code"]) == (403, "ROLE_REQUIRED")

    client = client_for(keeper)
    first = client.post(TRANSFERS, posted(fees, running), format="json")
    again = client.post(TRANSFERS, posted(fees, running), format="json")

    assert (first.status_code, again.status_code) == (201, 201)
    assert again.json()["id"] == first.json()["id"]
    assert Transfer.objects.count() == 1


@pytest.mark.django_db
def test_over_http_too_much_is_a_conflict_with_what_the_account_holds(
    client_for: ClientFor, keeper: User, fees: BankAccount, running: BankAccount
) -> None:
    response = client_for(keeper).post(
        TRANSFERS, posted(fees, running, amount="1000000.01"), format="json"
    )

    assert response.status_code == 409, response.content
    body = response.json()
    assert (body["code"], body["current_state"]) == (
        "BANK_BALANCE_SHORT",
        {"currency": "SDG", "available": "1000000.00"},
    )


@pytest.mark.django_db
@pytest.mark.parametrize("field", ["amount", "received_amount", "fee_amount"])
def test_over_http_amounts_are_plain_text(
    client_for: ClientFor, keeper: User, fees: BankAccount, running: BankAccount, field: str
) -> None:
    response = client_for(keeper).post(
        TRANSFERS, posted(fees, running, **{field: 100, "fee_side": "from"}), format="json"
    )

    assert response.status_code == 400, response.content
    assert field in response.json()["field_errors"]


@pytest.mark.django_db
def test_over_http_an_account_lists_what_left_it_and_what_entered_it(
    client_for: ClientFor,
    keeper: User,
    accountant: User,
    finance_manager: User,
    fees: BankAccount,
    running: BankAccount,
) -> None:
    third = account(finance_manager, "0033221100", opening="10.00", name="حساب ثالث")
    out = move(keeper, fees, running)
    into = move(keeper, third, fees, key="between-key-0002", amount=D("0.01"), reference="صفر")
    elsewhere = move(keeper, running, third, key="between-key-0003", amount=D("5.00"))
    reader = client_for(accountant)

    listed = reader.get(TRANSFERS, {"bank_account": fees.pk})

    assert [row["id"] for row in listed.json()["results"]] == [into.pk, out.pk]
    everything = reader.get(TRANSFERS).json()["results"]
    assert [row["id"] for row in everything] == [elsewhere.pk, into.pk, out.pk]
