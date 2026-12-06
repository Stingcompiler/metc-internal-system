"""A receipt's money is in the ledger once, as its parts and its change say.

The ledger is where the box's expected cash and an account's balance are read from. A row
added beside a receipt's own, or one that names a receipt that was never posted, moves both
with nothing behind it (review finding F-010). PostgreSQL refuses each on its own.
"""

from collections.abc import Callable
from typing import Any

import pytest
from django.db import IntegrityError, connection, transaction

from apps.identity.models import User
from apps.payments.models import Receipt
from apps.payments.tests.conftest import cash, collect
from apps.payments.tests.test_collect_by_transfer import (  # noqa: F401 - a fixture
    dollars,
    transfer,
)
from apps.payments.tests.test_collect_other_currency import pounds_permit  # noqa: F401
from apps.permits.models import Permit
from apps.treasury.models import BankAccount, MoneyMovement

pytestmark = pytest.mark.usefixtures("box")

NOT_ONCE = "is not in the ledger once as it was taken"


def again(row: MoneyMovement, **changes: Any) -> MoneyMovement:
    """The same row a second time, under a new id, with any of it changed."""
    values = {
        field.attname: getattr(row, field.attname)
        for field in MoneyMovement._meta.concrete_fields
        if not field.primary_key
    }
    return MoneyMovement.objects.create(**{**values, **changes})


def refused(match: str, action: Callable[[], Any]) -> None:
    """The database takes the write and refuses it at the end of the transaction."""
    with transaction.atomic():
        action()
        with pytest.raises(IntegrityError, match=match), connection.cursor() as cursor:
            cursor.execute("SET CONSTRAINTS ALL IMMEDIATE")
        transaction.set_rollback(True)


def row_of(receipt: Receipt, **which: Any) -> MoneyMovement:
    """The receipt's row in the ledger, once the transaction that posted it has ended.

    The receipt's own checks have run by then, as they have when a row is written for it
    later: what refuses the row after this is what holds on any day after the receipt.
    """
    with connection.cursor() as cursor:
        cursor.execute("SET CONSTRAINTS ALL IMMEDIATE")
        cursor.execute("SET CONSTRAINTS ALL DEFERRED")
    return MoneyMovement.objects.get(
        document_type="payments.receipt", document_id=receipt.pk, **which
    )


@pytest.mark.django_db
def test_the_cash_of_a_receipt_is_not_written_into_the_box_a_second_time(
    accountant: User, permit: Permit
) -> None:
    taken = row_of(collect(accountant, permit))

    refused(NOT_ONCE, lambda: again(taken))
    refused(NOT_ONCE, lambda: again(taken, amount="1.00"))
    refused(NOT_ONCE, lambda: again(taken, direction="out"))

    assert MoneyMovement.objects.count() == 1


@pytest.mark.django_db
def test_the_transfer_of_a_receipt_is_not_written_into_its_account_a_second_time(
    accountant: User,
    permit: Permit,
    dollars: BankAccount,  # noqa: F811
) -> None:
    before = MoneyMovement.objects.count()
    taken = row_of(collect(accountant, permit, parts=[transfer(dollars, "350.00")]))

    refused(NOT_ONCE, lambda: again(taken))

    assert MoneyMovement.objects.count() == before + 1


@pytest.mark.django_db
def test_the_change_of_a_receipt_does_not_leave_the_box_a_second_time(
    accountant: User,
    pounds_permit: Permit,  # noqa: F811
) -> None:
    # 350,000 asked and 400,000 given: 50,000 pounds go back out of the box.
    receipt = collect(accountant, pounds_permit, parts=cash("400000.00", "SDG"))
    handed_back = row_of(receipt, direction="out")
    assert handed_back.amount == 50000

    refused(NOT_ONCE, lambda: again(handed_back))

    assert MoneyMovement.objects.count() == 2


@pytest.mark.django_db
def test_a_ledger_row_does_not_name_a_receipt_that_was_never_posted(
    accountant: User, permit: Permit
) -> None:
    taken = row_of(collect(accountant, permit))

    refused("names receipt 999999, which does not exist", lambda: again(taken, document_id=999999))

    assert MoneyMovement.objects.count() == 1
