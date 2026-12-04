"""What the database keeps true of a transfer, whatever wrote it."""

from datetime import date, timedelta
from decimal import Decimal
from typing import Any

import pytest
from django.db import IntegrityError, connection, transaction
from django.utils import timezone

from apps.identity.models import User
from apps.treasury import services
from apps.treasury.models import BankAccount, CashSession, MoneyMovement, Transfer
from apps.treasury.tests.conftest import open_today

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
