"""What the database refuses on its own, whatever the code above it does."""

from collections.abc import Callable
from decimal import Decimal
from typing import Any

import pytest
from django.db import IntegrityError, connection, transaction
from django.utils import timezone

from apps.college.models import Term
from apps.fees.models import Charge
from apps.identity.models import User
from apps.permits import services
from apps.permits.models import Permit, PermitLine
from apps.permits.tests.conftest import issue, next_week
from apps.students.models import Enrollment


def check_now() -> None:
    """Run the checks the database keeps for the end of the transaction, as a commit would.

    Then go back to keeping them, so the next write is judged on its own and
    not by a check still waiting from an earlier one.
    """
    with connection.cursor() as cursor:
        cursor.execute("SET CONSTRAINTS ALL IMMEDIATE")
        cursor.execute("SET CONSTRAINTS ALL DEFERRED")


def write(enrollment: Enrollment, term: Term, actor: User, **changes: Any) -> Permit:
    """A permit written straight to the tables, with one line for the whole of it."""
    line_amount = changes.pop("line_amount", None)
    values: dict[str, Any] = {
        "number": 900,
        "enrollment": enrollment,
        "year": term.year,
        "currency_id": enrollment.currency_id,
        "total": Decimal("50.00"),
        "kind": "individual",
        "expires_on": next_week(),
        "created_by": actor,
    }
    permit = Permit.objects.create(**{**values, **changes})
    if line_amount != "none":
        PermitLine.objects.create(
            permit=permit,
            charge=Charge.objects.get(enrollment=enrollment, term=term, fee_type="registration"),
            amount=line_amount or permit.total,
        )
    return permit


def refused(action: Callable[[], Any]) -> bool:
    try:
        with transaction.atomic():
            action()
            check_now()
    except IntegrityError:
        return True
    return False


@pytest.mark.django_db
def test_a_sound_permit_written_directly_is_accepted(
    registrar: User, registered: Enrollment, first_term: Term
) -> None:
    assert not refused(lambda: write(registered, first_term, registrar))


@pytest.mark.django_db
def test_an_enrollment_cannot_hold_two_issued_permits(
    registrar: User, registered: Enrollment, first_term: Term
) -> None:
    write(registered, first_term, registrar)

    assert refused(lambda: write(registered, first_term, registrar, number=901))


@pytest.mark.django_db
@pytest.mark.parametrize("total", ["0.00", "-5.00"])
def test_a_permit_is_for_more_than_nothing(
    registrar: User, registered: Enrollment, first_term: Term, total: str
) -> None:
    assert refused(
        lambda: write(registered, first_term, registrar, total=Decimal(total), line_amount="none")
    )


@pytest.mark.django_db
def test_a_permit_is_in_a_currency_students_are_charged_in(
    registrar: User, registered: Enrollment, first_term: Term
) -> None:
    from apps.treasury.models import Currency

    Currency.objects.get_or_create(code="EUR", defaults={"name": "يورو"})

    assert refused(lambda: write(registered, first_term, registrar, currency_id="EUR"))


@pytest.mark.django_db
@pytest.mark.parametrize("line_amount", ["none", Decimal("49.99"), Decimal("50.01")])
def test_the_lines_of_a_permit_add_up_to_its_total(
    registrar: User, registered: Enrollment, first_term: Term, line_amount: Any
) -> None:
    assert refused(lambda: write(registered, first_term, registrar, line_amount=line_amount))


@pytest.mark.django_db
def test_a_line_carries_an_amount(
    registrar: User, registered: Enrollment, first_term: Term
) -> None:
    """A line of nothing leaves the total right, so only its own rule can refuse it."""
    permit = write(registered, first_term, registrar)
    tuition = Charge.objects.get(enrollment=registered, term=first_term, fee_type="tuition")
    check_now()

    assert refused(
        lambda: PermitLine.objects.create(permit=permit, charge=tuition, amount=Decimal("0.00"))
    )


@pytest.mark.django_db
def test_a_charge_appears_once_in_a_permit(
    registrar: User, registered: Enrollment, first_term: Term
) -> None:
    """Two halves on one charge add up to the total, so only this rule can refuse the second."""
    permit = write(registered, first_term, registrar, line_amount=Decimal("25.00"))
    charge = permit.lines.get().charge

    assert refused(
        lambda: PermitLine.objects.create(permit=permit, charge=charge, amount=Decimal("25.00"))
    )
    # The other half goes on another charge, and then the permit is whole.
    tuition = Charge.objects.get(enrollment=registered, term=first_term, fee_type="tuition")
    assert not refused(
        lambda: PermitLine.objects.create(permit=permit, charge=tuition, amount=Decimal("25.00"))
    )


@pytest.mark.django_db
def test_a_line_is_never_changed_or_removed(
    registrar: User, registered: Enrollment, first_term: Term
) -> None:
    permit = issue(registrar, registered, first_term)
    line = permit.lines.order_by("id").first()
    assert line is not None
    # The total was checked and stands; what refuses now is the rule on the line itself.
    check_now()

    assert refused(lambda: PermitLine.objects.filter(pk=line.pk).update(amount=line.amount))
    assert refused(lambda: PermitLine.objects.filter(pk=line.pk).update(amount=Decimal("1.00")))
    with connection.cursor() as cursor, pytest.raises(IntegrityError), transaction.atomic():
        cursor.execute("DELETE FROM permits_permitline WHERE id = %s", [line.pk])
    assert PermitLine.objects.filter(pk=line.pk).exists()


@pytest.mark.django_db
@pytest.mark.parametrize(
    "change",
    [
        {"total": Decimal("1.00")},
        {"number": 77},
        {"expires_on": "2030-01-01"},
        {"currency_id": "SDG"},
        {"kind": "other"},
    ],
)
def test_what_a_permit_says_is_never_changed(
    registrar: User, registered: Enrollment, first_term: Term, change: dict[str, Any]
) -> None:
    permit = issue(registrar, registered, first_term)

    assert refused(lambda: Permit.objects.filter(pk=permit.pk).update(**change))


@pytest.mark.django_db
def test_a_permit_is_never_removed(
    registrar: User, registered: Enrollment, first_term: Term
) -> None:
    permit = issue(registrar, registered, first_term)
    services.cancel_permit(actor=registrar, permit_id=permit.pk, reason="خطأ في المبلغ")

    # Neither while it is live nor after it is cancelled; its lines hold it as well.
    assert refused(lambda: Permit.objects.filter(pk=permit.pk).delete())
    # Refused by the permit's own rule, at once, before its lines are even asked.
    removal = pytest.raises(IntegrityError, match="a permit is never removed")
    with connection.cursor() as cursor, removal, transaction.atomic():
        cursor.execute("DELETE FROM permits_permit WHERE id = %s", [permit.pk])


@pytest.mark.django_db
def test_a_permit_is_cancelled_with_a_reason_or_not_at_all(
    registrar: User, registered: Enrollment, first_term: Term
) -> None:
    permit = issue(registrar, registered, first_term)
    rows = Permit.objects.filter(pk=permit.pk)

    whole = {
        "status": "cancelled",
        "cancel_reason": "خطأ في المبلغ",
        "cancelled_by": registrar,
        "cancelled_at": timezone.now(),
    }

    def change(values: dict[str, Any]) -> Callable[[], Any]:
        return lambda: rows.update(**values)

    for missing in ("cancel_reason", "cancelled_by", "cancelled_at"):
        partial = {**whole, missing: "" if missing == "cancel_reason" else None}
        assert refused(change(partial)), missing
    # And none of it on a permit that is not cancelled.
    for extra in ("cancel_reason", "cancelled_by", "cancelled_at"):
        assert refused(change({extra: whole[extra]})), extra
    assert not refused(
        lambda: rows.update(
            status="cancelled",
            cancel_reason="خطأ في المبلغ",
            cancelled_by=registrar,
            cancelled_at=timezone.now(),
        )
    )


@pytest.mark.django_db
@pytest.mark.parametrize("ended", ["collected", "cancelled"])
def test_a_permit_that_left_issued_is_not_changed_again(
    registrar: User,
    registered: Enrollment,
    first_term: Term,
    collect_whole: Callable[[Permit], Permit],
    ended: str,
) -> None:
    permit = issue(registrar, registered, first_term)
    rows = Permit.objects.filter(pk=permit.pk)
    cancelling = {
        "status": "cancelled",
        "cancel_reason": "خطأ في المبلغ",
        "cancelled_by": registrar,
        "cancelled_at": timezone.now(),
    }
    if ended == "cancelled":
        rows.update(**cancelling)
    else:
        collect_whole(permit)

    assert refused(
        lambda: rows.update(status="issued", cancel_reason="", cancelled_by=None, cancelled_at=None)
    )
    assert refused(lambda: rows.update(**{**cancelling, "cancel_reason": "سبب آخر"}))
