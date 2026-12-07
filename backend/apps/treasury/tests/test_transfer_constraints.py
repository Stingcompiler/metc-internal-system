"""What the database keeps true of a transfer, whatever wrote it."""

from datetime import date, timedelta
from decimal import Decimal
from typing import Any

import pytest
from django.db import IntegrityError, connection, transaction
from django.utils import timezone

from apps.identity.models import User
from apps.treasury import services
from apps.treasury.models import (
    BankAccount,
    BankFee,
    CashSession,
    ExchangeRate,
    MoneyMovement,
    Transfer,
)
from apps.treasury.tests.conftest import open_today, stand_in

D = Decimal


def checked() -> None:
    """Run the checks the database keeps for the end of the transaction, now."""
    with connection.cursor() as cursor:
        cursor.execute("SET CONSTRAINTS ALL IMMEDIATE")
        cursor.execute("SET CONSTRAINTS ALL DEFERRED")


def refused(write: Any) -> None:
    """The write, or the check at the end of its transaction, is refused."""

    def attempt() -> None:
        with transaction.atomic():
            write()
            checked()

    with pytest.raises(IntegrityError):
        attempt()


@pytest.fixture
def box(keeper: User) -> CashSession:
    return open_today(keeper, sdg="1000.00", why_sdg="رصيد للاختبار")


@pytest.fixture
def pounds(finance_manager: User) -> BankAccount:
    return services.open_bank_account(
        actor=finance_manager,
        new=services.NewBankAccount(
            bank_name="بنك الخرطوم",
            account_name="حساب رسوم الطلاب",
            account_no="0011223344",
            currency="SDG",
            opening_balance=D("0.00"),
            opening_date=date(2026, 11, 30),
        ),
        attempt_key="bank-account-key-0001",
    )


@pytest.fixture
def other_account(finance_manager: User) -> BankAccount:
    return BankAccount.objects.create(
        bank_name="بنك النيل",
        account_name="حساب آخر",
        account_no="5566778899",
        currency_id="SDG",
        opening_date=date(2026, 11, 30),
        opened_by=finance_manager,
    )


def transfer(keeper: User, box: CashSession, pounds: BankAccount, **changes: Any) -> Transfer:
    fields: dict[str, Any] = {
        "kind": "deposit",
        "session": box,
        "business_date": box.business_date,
        "to_account": pounds,
        "currency_id": "SDG",
        "amount": D("400.00"),
        "reference": "إشعار 1",
        "bank_date": box.business_date,
        "created_by": keeper,
    }
    return Transfer.objects.create(**{**fields, **changes})


def row(keeper: User, moved: Transfer, kind: str, **changes: Any) -> MoneyMovement:
    """One of a deposit's rows: cash out of its session, or into its account on the bank's day."""
    fields: dict[str, Any] = {
        "document_type": "treasury.transfer",
        "document_id": moved.pk,
        "account_kind": kind,
        "currency_id": moved.currency_id,
        "direction": "out" if kind == "cash" else "in",
        "amount": moved.amount,
        "business_date": moved.business_date if kind == "cash" else moved.bank_date,
        "session": moved.session if kind == "cash" else None,
        "bank_account": moved.to_account if kind == "bank" else None,
        "created_by": keeper,
    }
    return MoneyMovement.objects.create(**{**fields, **changes})


def whole(keeper: User, box: CashSession, pounds: BankAccount, **changes: Any) -> Transfer:
    moved = transfer(keeper, box, pounds, **changes)
    row(keeper, moved, "cash")
    row(keeper, moved, "bank")
    return moved


# Its two rows.


@pytest.mark.django_db
def test_a_deposit_with_both_its_rows_is_kept(
    keeper: User, box: CashSession, pounds: BankAccount
) -> None:
    whole(keeper, box, pounds)

    checked()

    assert Transfer.objects.count() == 1


@pytest.mark.django_db
def test_a_deposit_the_bank_enters_later_is_kept_with_its_bank_row_on_that_day(
    keeper: User, box: CashSession, pounds: BankAccount
) -> None:
    whole(keeper, box, pounds, bank_date=box.business_date + timedelta(days=3))

    checked()


@pytest.mark.django_db
def test_a_deposit_without_its_rows_is_refused(
    keeper: User, box: CashSession, pounds: BankAccount
) -> None:
    refused(lambda: transfer(keeper, box, pounds))


@pytest.mark.django_db
@pytest.mark.parametrize("kept", ["cash", "bank"])
def test_a_deposit_with_one_row_is_refused(
    keeper: User, box: CashSession, pounds: BankAccount, kept: str
) -> None:
    refused(lambda: row(keeper, transfer(keeper, box, pounds), kept))


@pytest.mark.django_db
@pytest.mark.parametrize(
    ("kind", "changes"),
    [
        ("cash", {"amount": D("399.99")}),
        ("cash", {"direction": "in"}),
        ("cash", {"currency_id": "USD"}),
        ("bank", {"amount": D("400.01")}),
        ("bank", {"direction": "out"}),
        ("bank", {"business_date": "2026-11-30"}),
    ],
    ids=[
        "cash-short",
        "cash-in",
        "cash-in-dollars",
        "bank-more",
        "bank-out",
        "bank-another-day",
    ],
)
def test_a_row_unlike_its_deposit_is_refused(
    keeper: User, box: CashSession, pounds: BankAccount, kind: str, changes: dict[str, Any]
) -> None:
    def write() -> None:
        moved = transfer(keeper, box, pounds)
        row(keeper, moved, kind, **changes)
        row(keeper, moved, "bank" if kind == "cash" else "cash")

    refused(write)


@pytest.mark.django_db
def test_the_bank_row_goes_into_the_deposits_own_account(
    keeper: User, box: CashSession, pounds: BankAccount, other_account: BankAccount
) -> None:
    def write() -> None:
        moved = transfer(keeper, box, pounds)
        row(keeper, moved, "cash")
        row(keeper, moved, "bank", bank_account=other_account)

    refused(write)


@pytest.mark.django_db
def test_the_box_side_is_a_cash_row_not_a_second_bank_row(
    keeper: User, box: CashSession, pounds: BankAccount
) -> None:
    def write() -> None:
        moved = transfer(keeper, box, pounds)
        row(keeper, moved, "cash", session=None, account_kind="bank", bank_account=pounds)
        row(keeper, moved, "bank")

    refused(write)


@pytest.mark.django_db
def test_no_row_is_added_to_a_deposit_later(
    keeper: User, box: CashSession, pounds: BankAccount
) -> None:
    moved = whole(keeper, box, pounds)
    checked()

    refused(lambda: row(keeper, moved, "cash"))


@pytest.mark.django_db
@pytest.mark.parametrize(
    ("kind", "direction"), [("cash", "in"), ("bank", "out")], ids=["cash-back", "bank-out"]
)
def test_no_row_of_another_kind_is_added_to_a_deposit_later(
    keeper: User, box: CashSession, pounds: BankAccount, kind: str, direction: str
) -> None:
    moved = whole(keeper, box, pounds)
    checked()

    refused(lambda: row(keeper, moved, kind, direction=direction))


@pytest.mark.django_db
def test_a_row_names_a_transfer_that_exists(keeper: User, box: CashSession) -> None:
    def write() -> None:
        MoneyMovement.objects.create(
            document_type="treasury.transfer",
            document_id=999999,
            account_kind="cash",
            currency_id="SDG",
            direction="out",
            amount=D("1.00"),
            business_date=box.business_date,
            session=box,
            created_by=keeper,
        )

    refused(write)


@pytest.mark.django_db
def test_rows_of_other_documents_are_left_alone(keeper: User, box: CashSession) -> None:
    stand_in(box)
    services.take_cash(
        actor=keeper, session=box, document=box, currency="SDG", amount=D("5.00"), direction="out"
    )

    checked()


# The transfer row itself.


@pytest.mark.django_db
def test_a_transfer_is_never_changed_or_removed(
    keeper: User, box: CashSession, pounds: BankAccount
) -> None:
    moved = whole(keeper, box, pounds)
    checked()

    refused(lambda: Transfer.objects.filter(pk=moved.pk).update(note="تعديل"))
    refused(lambda: Transfer.objects.filter(pk=moved.pk).delete())


@pytest.mark.django_db
@pytest.mark.parametrize(
    "changes",
    [
        {"kind": "withdrawal"},
        {"amount": D("0.00")},
        {"reference": ""},
        {"session": None},
        {"bank_date": "2026-11-30"},
        {"bank_date": "far"},
    ],
    ids=["kind", "amount", "reference", "session", "bank-before", "bank-long-after"],
)
def test_a_transfer_row_keeps_its_own_rules(
    keeper: User, box: CashSession, pounds: BankAccount, changes: dict[str, Any]
) -> None:
    if changes.get("bank_date") == "far":
        changes = {"bank_date": timezone.localdate() + timedelta(days=15)}

    # The row alone, refused as it is written, before any check of its ledger rows.
    with pytest.raises(IntegrityError), transaction.atomic():
        transfer(keeper, box, pounds, **changes)


@pytest.mark.django_db
def test_a_slip_is_entered_once_in_an_account(
    keeper: User, box: CashSession, pounds: BankAccount, other_account: BankAccount
) -> None:
    whole(keeper, box, pounds, amount=D("100.00"))
    whole(keeper, box, other_account, amount=D("100.00"))
    checked()

    # Another amount under the same slip is still the same slip.
    with pytest.raises(IntegrityError), transaction.atomic():
        transfer(keeper, box, pounds, amount=D("250.00"))


# Between two bank accounts.


@pytest.fixture
def dollars(finance_manager: User) -> BankAccount:
    return BankAccount.objects.create(
        bank_name="بنك النيل",
        account_name="حساب الدولار",
        account_no="1122334455",
        currency_id="USD",
        opening_date=date(2026, 11, 30),
        opened_by=finance_manager,
    )


@pytest.fixture
def rate(finance_manager: User) -> ExchangeRate:
    return services.set_rate(actor=finance_manager, currency="USD", rate=D("2500"))


def between(keeper: User, source: BankAccount, target: BankAccount, **changes: Any) -> Transfer:
    today = timezone.localdate()
    fields: dict[str, Any] = {
        "kind": "between",
        "business_date": today,
        "from_account": source,
        "to_account": target,
        "currency_id": source.currency_id,
        "amount": D("400.00"),
        "received_amount": D("400.00"),
        "reference": "تحويل 1",
        "bank_date": today,
        "created_by": keeper,
    }
    return Transfer.objects.create(**{**fields, **changes})


def bank_row(keeper: User, document: Any, account: BankAccount, **changes: Any) -> MoneyMovement:
    fields: dict[str, Any] = {
        "document_type": document._meta.label_lower,
        "document_id": document.pk,
        "account_kind": "bank",
        "bank_account": account,
        "currency_id": account.currency_id,
        "direction": "out",
        "amount": D("400.00"),
        "business_date": timezone.localdate(),
        "created_by": keeper,
    }
    return MoneyMovement.objects.create(**{**fields, **changes})


def sender(moved: Transfer) -> BankAccount:
    """The account a transfer between two accounts leaves."""
    assert moved.from_account is not None
    return moved.from_account


def both_sides(keeper: User, moved: Transfer, **into: Any) -> None:
    bank_row(keeper, moved, sender(moved), amount=moved.amount)
    bank_row(
        keeper,
        moved,
        moved.to_account,
        direction="in",
        amount=moved.received_amount,
        business_date=moved.bank_date,
        **into,
    )


@pytest.mark.django_db
def test_a_transfer_between_accounts_with_both_its_rows_is_kept(
    keeper: User, pounds: BankAccount, other_account: BankAccount
) -> None:
    later = timezone.localdate() + timedelta(days=2)
    both_sides(keeper, between(keeper, pounds, other_account, bank_date=later))

    checked()


@pytest.mark.django_db
def test_across_currencies_it_is_kept_with_what_arrived_and_the_rate(
    keeper: User, dollars: BankAccount, pounds: BankAccount, rate: ExchangeRate
) -> None:
    moved = between(
        keeper, dollars, pounds, amount=D("100.00"), received_amount=D("248000.00"), rate=rate
    )
    both_sides(keeper, moved)

    checked()


@pytest.mark.django_db
def test_a_transfer_between_accounts_without_its_rows_is_refused(
    keeper: User, pounds: BankAccount, other_account: BankAccount
) -> None:
    refused(lambda: between(keeper, pounds, other_account))


@pytest.mark.django_db
@pytest.mark.parametrize(
    "changes",
    [
        {"amount": D("399.99")},
        {"direction": "in"},
        {"business_date": "tomorrow"},
        {"account": "other"},
    ],
    ids=["less", "in", "another-day", "another-account"],
)
def test_what_leaves_is_the_transfer_out_of_its_account_on_its_day(
    keeper: User, pounds: BankAccount, other_account: BankAccount, changes: dict[str, Any]
) -> None:
    def write() -> None:
        moved = between(keeper, pounds, other_account)
        out = {"amount": moved.amount, **changes}
        source = pounds
        if out.pop("account", None) == "other":
            source = other_account
        if out.get("business_date") == "tomorrow":
            out["business_date"] = timezone.localdate() + timedelta(days=1)
        bank_row(keeper, moved, source, **out)
        bank_row(keeper, moved, other_account, direction="in", amount=moved.received_amount)

    refused(write)


@pytest.mark.django_db
@pytest.mark.parametrize(
    "changes",
    [{"amount": D("400.01")}, {"direction": "out"}, {"business_date": "tomorrow"}],
    ids=["more", "out", "another-day"],
)
def test_what_arrives_is_what_the_transfer_says_on_the_banks_day(
    keeper: User, pounds: BankAccount, other_account: BankAccount, changes: dict[str, Any]
) -> None:
    def write() -> None:
        moved = between(keeper, pounds, other_account)
        into = dict(changes)
        if into.get("business_date") == "tomorrow":
            into["business_date"] = timezone.localdate() + timedelta(days=1)
        bank_row(keeper, moved, pounds, amount=moved.amount)
        bank_row(
            keeper,
            moved,
            other_account,
            **{"direction": "in", "amount": moved.received_amount, **into},
        )

    refused(write)


@pytest.mark.django_db
def test_no_row_is_added_to_a_transfer_between_accounts_later(
    keeper: User, pounds: BankAccount, other_account: BankAccount
) -> None:
    moved = between(keeper, pounds, other_account)
    both_sides(keeper, moved)
    checked()

    refused(lambda: bank_row(keeper, moved, pounds, amount=moved.amount))


@pytest.mark.django_db
@pytest.mark.parametrize(
    ("side", "direction"), [("from", "in"), ("to", "out")], ids=["back-in", "out-again"]
)
def test_no_row_of_another_kind_is_added_to_a_transfer_between_accounts_later(
    keeper: User,
    pounds: BankAccount,
    other_account: BankAccount,
    side: str,
    direction: str,
) -> None:
    moved = between(keeper, pounds, other_account)
    both_sides(keeper, moved)
    checked()

    target = pounds if side == "from" else other_account
    refused(lambda: bank_row(keeper, moved, target, direction=direction))


@pytest.mark.django_db
def test_in_one_currency_what_arrives_is_what_left_with_no_rate(
    keeper: User, pounds: BankAccount, other_account: BankAccount, rate: ExchangeRate
) -> None:
    def short() -> None:
        both_sides(keeper, between(keeper, pounds, other_account, received_amount=D("399.00")))

    def priced() -> None:
        both_sides(keeper, between(keeper, pounds, other_account, rate=rate))

    refused(short)
    refused(priced)


@pytest.mark.django_db
def test_across_currencies_the_rate_between_them_is_kept(
    keeper: User, dollars: BankAccount, pounds: BankAccount, finance_manager: User
) -> None:
    def unpriced() -> None:
        moved = between(keeper, dollars, pounds, received_amount=D("1000000.00"))
        both_sides(keeper, moved)

    refused(unpriced)


@pytest.mark.django_db
def test_a_transfer_is_in_the_currency_of_the_account_it_leaves(
    keeper: User, dollars: BankAccount, pounds: BankAccount, rate: ExchangeRate
) -> None:
    def write() -> None:
        # Each row is in the currency of its own account; only the transfer says pounds.
        moved = between(keeper, dollars, pounds, currency_id="SDG", rate=rate)
        both_sides(keeper, moved)

    refused(write)


@pytest.mark.django_db
@pytest.mark.parametrize(
    "changes",
    [
        {"from_account": None},
        {"to_account": "same"},
        {"received_amount": None},
        {"received_amount": D("0.00")},
        {"session": "box"},
    ],
    ids=["no-sender", "same-account", "no-arrival", "nothing-arrived", "from-the-box"],
)
def test_a_transfer_between_accounts_keeps_its_own_rules(
    keeper: User,
    box: CashSession,
    pounds: BankAccount,
    other_account: BankAccount,
    changes: dict[str, Any],
) -> None:
    if changes.get("to_account") == "same":
        changes = {"to_account": pounds}
    if changes.get("session") == "box":
        changes = {"session": box}

    with pytest.raises(IntegrityError), transaction.atomic():
        between(keeper, pounds, other_account, **changes)


@pytest.mark.django_db
@pytest.mark.parametrize(
    "changes",
    [{"from_account": "other"}, {"received_amount": D("400.00")}, {"rate": "rate"}],
    ids=["sender", "arrival", "rate"],
)
def test_a_deposit_has_no_sending_account_arrival_or_rate(
    keeper: User,
    box: CashSession,
    pounds: BankAccount,
    other_account: BankAccount,
    rate: ExchangeRate,
    changes: dict[str, Any],
) -> None:
    if changes.get("from_account") == "other":
        changes = {"from_account": other_account}
    if changes.get("rate") == "rate":
        changes = {"rate": rate}

    with pytest.raises(IntegrityError), transaction.atomic():
        transfer(keeper, box, pounds, **changes)


# The bank's fee.


def fee(keeper: User, moved: Transfer, account: BankAccount, **changes: Any) -> BankFee:
    fields: dict[str, Any] = {
        "transfer": moved,
        "bank_account": account,
        "currency_id": account.currency_id,
        "amount": D("15.00"),
        "business_date": (
            moved.business_date if account == moved.from_account else moved.bank_date
        ),
        "created_by": keeper,
    }
    return BankFee.objects.create(**{**fields, **changes})


def charged(keeper: User, taken: BankFee, **changes: Any) -> MoneyMovement:
    return bank_row(
        keeper,
        taken,
        taken.bank_account,
        **{"amount": taken.amount, "business_date": taken.business_date, **changes},
    )


@pytest.fixture
def sent(keeper: User, pounds: BankAccount, other_account: BankAccount) -> Transfer:
    """A transfer between the two accounts, entered three days later, with its rows."""
    moved = between(
        keeper, pounds, other_account, bank_date=timezone.localdate() + timedelta(days=3)
    )
    both_sides(keeper, moved)
    return moved


@pytest.mark.django_db
@pytest.mark.parametrize("side", ["from_account", "to_account"])
def test_a_fee_with_its_row_is_kept_on_either_side(keeper: User, sent: Transfer, side: str) -> None:
    charged(keeper, fee(keeper, sent, sender(sent) if side == "from_account" else sent.to_account))

    checked()


@pytest.mark.django_db
def test_a_fee_without_its_row_is_refused(keeper: User, sent: Transfer) -> None:
    refused(lambda: fee(keeper, sent, sender(sent)))


@pytest.mark.django_db
@pytest.mark.parametrize(
    "changes",
    [
        {"amount": D("14.99")},
        {"direction": "in"},
        {"business_date": "another"},
    ],
    ids=["less", "in", "another-day"],
)
def test_a_fees_row_is_the_fee_out_of_its_account_on_its_day(
    keeper: User, sent: Transfer, changes: dict[str, Any]
) -> None:
    if changes.get("business_date") == "another":
        changes = {"business_date": sent.bank_date}

    refused(lambda: charged(keeper, fee(keeper, sent, sender(sent)), **changes))


@pytest.mark.django_db
def test_a_fees_row_leaves_the_account_that_bore_it(keeper: User, sent: Transfer) -> None:
    def write() -> None:
        taken = fee(keeper, sent, sender(sent))
        bank_row(keeper, taken, sent.to_account, amount=taken.amount)

    refused(write)


@pytest.mark.django_db
def test_no_second_row_is_added_to_a_fee_later(keeper: User, sent: Transfer) -> None:
    taken = fee(keeper, sent, sender(sent))
    charged(keeper, taken)
    checked()

    refused(lambda: charged(keeper, taken))


@pytest.mark.django_db
@pytest.mark.parametrize(
    "changes",
    [
        {"business_date": "bank-day-for-sender"},
        {"business_date": "transfer-day-for-receiver"},
        {"bank_account": "third"},
    ],
    ids=["sender-on-the-banks-day", "receiver-on-the-transfers-day", "an-account-outside-it"],
)
def test_a_fee_is_borne_by_one_side_of_its_transfer_on_that_sides_day(
    keeper: User, finance_manager: User, sent: Transfer, changes: dict[str, Any]
) -> None:
    if changes.get("business_date") == "bank-day-for-sender":
        changes = {"business_date": sent.bank_date}
    if changes.get("business_date") == "transfer-day-for-receiver":
        changes = {"bank_account": sent.to_account, "business_date": sent.business_date}
    if changes.get("bank_account") == "third":
        changes = {
            "bank_account": BankAccount.objects.create(
                bank_name="بنك ثالث",
                account_name="حساب ثالث",
                account_no="9988776655",
                currency_id="SDG",
                opening_date=date(2026, 11, 30),
                opened_by=finance_manager,
            )
        }

    def write() -> None:
        taken = fee(keeper, sent, sender(sent), **changes)
        MoneyMovement.objects.create(
            document_type="treasury.bankfee",
            document_id=taken.pk,
            account_kind="bank",
            bank_account=taken.bank_account,
            currency_id=taken.bank_account.currency_id,
            direction="out",
            amount=taken.amount,
            business_date=taken.business_date,
            created_by=keeper,
        )

    refused(write)


@pytest.mark.django_db
def test_no_row_of_another_kind_is_added_to_a_fee_later(keeper: User, sent: Transfer) -> None:
    taken = fee(keeper, sent, sender(sent))
    charged(keeper, taken)
    checked()

    refused(lambda: charged(keeper, taken, direction="in"))


@pytest.mark.django_db
def test_a_deposit_carries_no_fee(keeper: User, box: CashSession, pounds: BankAccount) -> None:
    moved = whole(keeper, box, pounds)
    checked()

    def write() -> None:
        taken = BankFee.objects.create(
            transfer=moved,
            bank_account=pounds,
            currency_id="SDG",
            amount=D("15.00"),
            business_date=moved.bank_date,
            created_by=keeper,
        )
        charged(keeper, taken)

    refused(write)


@pytest.mark.django_db
def test_a_row_names_a_fee_that_exists(keeper: User, pounds: BankAccount) -> None:
    def write() -> None:
        MoneyMovement.objects.create(
            document_type="treasury.bankfee",
            document_id=999999,
            account_kind="bank",
            bank_account=pounds,
            currency_id="SDG",
            direction="out",
            amount=D("1.00"),
            business_date=timezone.localdate(),
            created_by=keeper,
        )

    refused(write)


@pytest.mark.django_db
def test_a_fee_is_never_changed_or_removed(keeper: User, sent: Transfer) -> None:
    taken = fee(keeper, sent, sender(sent))
    charged(keeper, taken)
    checked()

    refused(lambda: BankFee.objects.filter(pk=taken.pk).update(amount=D("1.00")))
    refused(lambda: BankFee.objects.filter(pk=taken.pk).delete())


@pytest.mark.django_db
def test_a_fee_row_keeps_its_own_rules(keeper: User, sent: Transfer) -> None:
    charged(keeper, fee(keeper, sent, sender(sent)))
    checked()

    # One fee a side, whatever its amount.
    with pytest.raises(IntegrityError), transaction.atomic():
        fee(keeper, sent, sender(sent), amount=D("20.00"))
    with pytest.raises(IntegrityError), transaction.atomic():
        fee(keeper, sent, sent.to_account, amount=D("0.00"))
