"""A permit reads collected only with the receipt that collected it, and its status is one
of the four a permit has. PostgreSQL keeps both on its own (review finding F-009).

No command writes otherwise; the tests write past the commands, as a maintenance script
or a faulty change could.
"""

from collections.abc import Callable

import pytest
from django.db import IntegrityError, connection, transaction

from apps.identity.models import User
from apps.payments.models import Receipt
from apps.payments.tests.conftest import collect
from apps.permits.models import Permit

pytestmark = pytest.mark.usefixtures("box")

NO_RECEIPT = "is collected and no receipt names it"


def at_the_end() -> None:
    """Run the checks the database keeps for the end of the transaction, now."""
    with connection.cursor() as cursor:
        cursor.execute("SET CONSTRAINTS ALL IMMEDIATE")
        cursor.execute("SET CONSTRAINTS ALL DEFERRED")


def by_the_model(permit: Permit) -> None:
    Permit.objects.filter(pk=permit.pk).update(status="collected")


def by_sql(permit: Permit) -> None:
    with connection.cursor() as cursor:
        cursor.execute("UPDATE permits_permit SET status = 'collected' WHERE id = %s", [permit.pk])


@pytest.mark.django_db
@pytest.mark.parametrize("write", [by_the_model, by_sql])
def test_the_database_refuses_a_permit_made_collected_with_no_receipt(
    permit: Permit, write: Callable[[Permit], None]
) -> None:
    with transaction.atomic():
        write(permit)
        with pytest.raises(IntegrityError, match=NO_RECEIPT):
            at_the_end()
        transaction.set_rollback(True)

    permit.refresh_from_db()
    assert permit.status == "issued"
    assert not Receipt.objects.exists()


@pytest.mark.django_db
@pytest.mark.parametrize("word", ["paid", "collected~", "", "ISSUED"])
def test_the_database_refuses_a_status_a_permit_does_not_have(permit: Permit, word: str) -> None:
    with pytest.raises(IntegrityError, match="permits_permit_status_known"), transaction.atomic():
        Permit.objects.filter(pk=permit.pk).update(status=word)

    permit.refresh_from_db()
    assert permit.status == "issued"


@pytest.mark.django_db
def test_the_database_takes_a_permit_collected_by_its_receipt(
    accountant: User, permit: Permit
) -> None:
    receipt = collect(accountant, permit)
    at_the_end()

    permit.refresh_from_db()
    assert (permit.status, receipt.permit_id) == ("collected", permit.pk)
