"""What a charge says it has paid is what its documents say.

A charge's `paid` is written by the commands: raised by a receipt's allocation and by
credit spent on it, lowered by a move of what it paid. Nothing in the database held the
column to those documents, so `paid = net` by a direct write settled a debt with no
receipt behind it (review finding F-004, part 2). PostgreSQL now adds the documents up
at the end of every transaction that touches the column or writes one of them.
"""

from collections.abc import Callable
from decimal import Decimal
from typing import Any

import pytest
from django.db import IntegrityError, connection, transaction
from django.db.models import F

from apps.fees.models import Charge, CreditEntry
from apps.identity.models import User
from apps.payments.tests.conftest import collect
from apps.payments.tests.test_collect_by_transfer import (  # noqa: F401 - a fixture
    dollars,
    transfer,
)
from apps.permits.models import Permit
from apps.treasury.models import BankAccount

pytestmark = pytest.mark.usefixtures("box")

NOT_ITS_DOCUMENTS = "and its documents say"


def refused(action: Callable[[], Any]) -> None:
    """The database takes the write and refuses it at the end of the transaction."""
    with transaction.atomic():
        action()
        with (
            pytest.raises(IntegrityError, match=NOT_ITS_DOCUMENTS),
            connection.cursor() as cursor,
        ):
            cursor.execute("SET CONSTRAINTS ALL IMMEDIATE")
        transaction.set_rollback(True)


def settled() -> None:
    """End the transaction's checks, as the command's own commit would have."""
    with connection.cursor() as cursor:
        cursor.execute("SET CONSTRAINTS ALL IMMEDIATE")
        cursor.execute("SET CONSTRAINTS ALL DEFERRED")


def charges(permit: Permit) -> Any:
    return Charge.objects.filter(pk__in=permit.lines.values("charge_id"))


@pytest.mark.django_db
def test_a_charge_is_not_said_paid_with_no_document_behind_it(permit: Permit) -> None:
    owed = charges(permit)
    assert owed.count() == 2

    refused(lambda: owed.update(paid=F("net")))
    refused(lambda: owed.filter(fee_type="tuition").update(paid=Decimal("0.01")))


@pytest.mark.django_db
def test_a_charge_a_receipt_paid_keeps_what_the_receipt_gave_it(
    accountant: User, permit: Permit
) -> None:
    collect(accountant, permit)
    settled()
    tuition = charges(permit).filter(fee_type="tuition")

    refused(lambda: tuition.update(paid=F("paid") - Decimal("0.01")))
    refused(lambda: tuition.update(paid=0))

    # Written again as it stands, the row is left alone.
    assert tuition.update(paid=F("paid")) == 1
    settled()


@pytest.mark.django_db
def test_credit_is_not_spent_on_a_charge_that_does_not_say_so(
    accountant: User,
    permit: Permit,
    dollars: BankAccount,  # noqa: F811
) -> None:
    # 400 by transfer for a permit of 350 leaves 50 of credit.
    collect(accountant, permit, parts=[transfer(dollars, "400.00")])
    settled()
    later = Charge.objects.filter(enrollment_id=permit.enrollment_id, paid=0).order_by("pk").first()
    assert later is not None

    def spend(amount: str) -> CreditEntry:
        return CreditEntry.objects.create(
            enrollment_id=permit.enrollment_id,
            currency_id=permit.currency_id,
            amount=Decimal(amount),
            source="applied",
            charge=later,
            created_by=accountant,
        )

    refused(lambda: spend("-10.00"))

    # Spent and said: the two written together are taken.
    spend("-10.00")
    Charge.objects.filter(pk=later.pk).update(paid=Decimal("10.00"))
    settled()
