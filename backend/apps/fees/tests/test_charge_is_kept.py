"""A charge is a debt on the record: PostgreSQL keeps the row, whose it is and what it was for.

No command removes a charge or rewrites these; the tests write past the commands, as a
maintenance script or a later data migration could (review finding F-004).
"""

from datetime import timedelta
from decimal import Decimal
from typing import Any

import pytest
from django.db import IntegrityError, connection, transaction
from django.db.models import F

from apps.college.models import Term
from apps.fees import services
from apps.fees.models import Charge
from apps.identity.models import User
from apps.payments.tests.paying import pay
from apps.students.models import Enrollment

REMOVED = "a charge is never removed"
CHANGED = "whose it is, what it is for and its original amount are never changed"


@pytest.fixture
def share(registrar: User, enrollment: Enrollment, first_term: Term) -> Charge:
    """The first term's tuition share of a student just registered: nothing paid, no permit."""
    services.register_for_term(
        actor=registrar, enrollment_id=enrollment.pk, term_id=first_term.pk, semester_no=1
    )
    return Charge.objects.get(enrollment=enrollment, term=first_term, fee_type="tuition")


def as_stored(charge: Charge) -> dict[str, Any]:
    row = Charge.objects.get(pk=charge.pk)
    return {field.attname: getattr(row, field.attname) for field in Charge._meta.concrete_fields}


@pytest.mark.django_db
def test_the_database_never_removes_a_charge(share: Charge) -> None:
    with pytest.raises(IntegrityError, match=REMOVED), transaction.atomic():
        Charge.objects.filter(pk=share.pk).delete()
    with pytest.raises(IntegrityError, match=REMOVED), transaction.atomic():
        share.delete()
    with (
        pytest.raises(IntegrityError, match=REMOVED),
        transaction.atomic(),
        connection.cursor() as cursor,
    ):
        cursor.execute("DELETE FROM fees_charge WHERE id = %s", [share.pk])

    assert Charge.objects.filter(pk=share.pk).exists()


@pytest.mark.django_db
def test_the_database_never_lowers_the_original_of_a_charge(share: Charge) -> None:
    """Lowered with the net, so that `net = original - discount - relief` still holds."""
    before = as_stored(share)

    with pytest.raises(IntegrityError, match=CHANGED), transaction.atomic():
        Charge.objects.filter(pk=share.pk).update(
            original=F("original") - Decimal("10000.00"), net=F("net") - Decimal("10000.00")
        )
    with pytest.raises(IntegrityError, match=CHANGED), transaction.atomic():
        Charge.objects.filter(pk=share.pk).update(original=F("original") + Decimal("0.01"))

    assert as_stored(share) == before


@pytest.mark.django_db
def test_the_database_never_moves_a_charge_to_another_enrollment_or_term(
    share: Charge, dollar_enrollment: Enrollment, second_term: Term
) -> None:
    before = as_stored(share)

    with pytest.raises(IntegrityError, match=CHANGED), transaction.atomic():
        Charge.objects.filter(pk=share.pk).update(enrollment=dollar_enrollment)
    with pytest.raises(IntegrityError, match=CHANGED), transaction.atomic():
        Charge.objects.filter(pk=share.pk).update(term=second_term)

    assert as_stored(share) == before


@pytest.mark.django_db
@pytest.mark.parametrize(
    ("column", "value"),
    [("fee_type", "exam"), ("currency_id", "USD"), ("origin", "transfer")],
)
def test_the_database_never_changes_what_a_charge_is_for(
    share: Charge, column: str, value: str
) -> None:
    before = as_stored(share)

    with pytest.raises(IntegrityError, match=CHANGED), transaction.atomic():
        Charge.objects.filter(pk=share.pk).update(**{column: value})

    assert as_stored(share) == before


@pytest.mark.django_db
def test_the_database_never_changes_who_raised_a_charge_or_when(share: Charge, chief: User) -> None:
    before = as_stored(share)

    with pytest.raises(IntegrityError, match=CHANGED), transaction.atomic():
        Charge.objects.filter(pk=share.pk).update(created_by=chief)
    with pytest.raises(IntegrityError, match=CHANGED), transaction.atomic():
        Charge.objects.filter(pk=share.pk).update(created_at=F("created_at") - timedelta(days=1))
    with pytest.raises(IntegrityError, match=CHANGED), transaction.atomic():
        Charge.objects.filter(pk=share.pk).update(id=share.pk + 100_000)

    assert as_stored(share) == before


@pytest.mark.django_db
def test_the_database_still_takes_what_the_commands_write_on_a_charge(share: Charge) -> None:
    """The paid amount moves with every settlement, and a row saved whole changes nothing fixed."""
    pay(share.created_by, [share], "100.00")
    share.refresh_from_db()
    share.save()

    assert as_stored(share)["paid"] == Decimal("100.00")
