"""Cancelling a permit: it stays on record with its reason, and is cancelled once."""

import threading
from collections.abc import Callable
from datetime import timedelta

import pytest
from django.db import connection
from django.utils import timezone

from apps.audit.models import AuditEvent
from apps.college.models import Term
from apps.identity.models import User
from apps.kernel.errors import DomainError, InvalidInput, InvalidState, NotAllowed
from apps.permits import services
from apps.permits.models import Permit
from apps.permits.tests.conftest import issue, lines
from apps.students.models import Enrollment

REASON = "طلب الطالب السداد على قسطين"


@pytest.fixture
def permit(registrar: User, registered: Enrollment, first_term: Term) -> Permit:
    return issue(registrar, registered, first_term)


def cancel(actor: User, permit: Permit, reason: str = REASON) -> Permit:
    return services.cancel_permit(actor=actor, permit_id=permit.pk, reason=reason)


def untouched(permit: Permit) -> bool:
    permit.refresh_from_db()
    return (
        permit.status == "issued"
        and permit.cancel_reason == ""
        and not AuditEvent.objects.filter(action="permits.cancel").exists()
    )


@pytest.mark.django_db
def test_a_cancelled_permit_stays_with_who_cancelled_it_and_why(
    registrar: User, chief: User, permit: Permit
) -> None:
    before = lines(permit)

    cancelled = cancel(chief, permit, f"  {REASON}  ")

    assert (cancelled.status, cancelled.cancel_reason, cancelled.cancelled_by) == (
        "cancelled",
        REASON,
        chief,
    )
    assert cancelled.cancelled_at is not None
    assert (cancelled.number, cancelled.created_by, lines(cancelled)) == (1, registrar, before)

    event = AuditEvent.objects.get(action="permits.cancel")
    assert (event.actor, event.object_id) == (chief, str(permit.pk))
    assert event.data == {
        "number": 1,
        "enrollment_id": permit.enrollment_id,
        "reason": REASON,
    }
    assert REASON in event.summary


@pytest.mark.django_db
@pytest.mark.parametrize("reason", ["", "   "])
def test_a_permit_is_not_cancelled_without_a_reason(
    registrar: User, permit: Permit, reason: str
) -> None:
    with pytest.raises(InvalidInput) as refusal:
        cancel(registrar, permit, reason)

    assert refusal.value.code == "REASON_REQUIRED"
    assert untouched(permit)


@pytest.mark.django_db
def test_a_registrar_of_another_department_is_told_the_permit_is_not_there(
    ba_registrar: User, permit: Permit
) -> None:
    with pytest.raises(InvalidState) as refusal:
        cancel(ba_registrar, permit)

    assert refusal.value.code == "PERMIT_NOT_FOUND"
    assert untouched(permit)


@pytest.mark.django_db
def test_finance_does_not_cancel_permits(
    accountant: User, finance_manager: User, permit: Permit
) -> None:
    for actor in (accountant, finance_manager):
        with pytest.raises(NotAllowed) as refusal:
            cancel(actor, permit)
        assert refusal.value.code == "ROLE_REQUIRED"

    assert untouched(permit)


@pytest.mark.django_db
def test_cancelling_again_changes_nothing_and_says_so(registrar: User, permit: Permit) -> None:
    first = cancel(registrar, permit)

    with pytest.raises(InvalidState) as refusal:
        cancel(registrar, permit, "سبب آخر")

    assert refusal.value.code == "PERMIT_NOT_OPEN"
    assert refusal.value.state == {"status": "cancelled"}
    permit.refresh_from_db()
    assert (permit.cancel_reason, permit.cancelled_at) == (REASON, first.cancelled_at)
    assert AuditEvent.objects.filter(action="permits.cancel").count() == 1


@pytest.mark.django_db
def test_a_collected_permit_is_not_cancelled(
    registrar: User, permit: Permit, collect_whole: Callable[[Permit], Permit]
) -> None:
    collect_whole(permit)

    with pytest.raises(InvalidState) as refusal:
        cancel(registrar, permit)

    assert refusal.value.code == "PERMIT_NOT_OPEN"
    assert refusal.value.state == {"status": "collected"}
    assert not AuditEvent.objects.filter(action="permits.cancel").exists()


@pytest.mark.django_db
def test_an_expired_permit_can_be_cancelled(
    registrar: User, registered: Enrollment, first_term: Term, monkeypatch: pytest.MonkeyPatch
) -> None:
    permit = issue(registrar, registered, first_term, expires_on=timezone.localdate())
    later = timezone.localdate() + timedelta(days=3)
    monkeypatch.setattr(timezone, "localdate", lambda: later)
    assert permit.state_on(timezone.localdate()) == "expired"

    assert cancel(registrar, permit).status == "cancelled"


@pytest.mark.django_db
def test_a_permit_of_a_student_no_longer_active_can_still_be_cancelled(
    registrar: User, permit: Permit
) -> None:
    Enrollment.objects.filter(pk=permit.enrollment_id).update(admin_status="frozen")

    assert cancel(registrar, permit).status == "cancelled"


@pytest.mark.django_db
def test_an_unknown_permit_is_refused(registrar: User) -> None:
    with pytest.raises(InvalidState) as refusal:
        services.cancel_permit(actor=registrar, permit_id=987654, reason=REASON)

    assert refusal.value.code == "PERMIT_NOT_FOUND"


@pytest.mark.django_db(transaction=True)
def test_two_cancellations_at_once_cancel_once(
    registrar: User, chief: User, permit: Permit
) -> None:
    start = threading.Barrier(2)
    outcomes: list[str] = []

    def attempt(actor: User) -> None:
        try:
            start.wait(timeout=10)
            cancel(actor, permit)
            outcomes.append("cancelled")
        except DomainError as error:
            outcomes.append(error.code)
        finally:
            connection.close()

    threads = [threading.Thread(target=attempt, args=(actor,)) for actor in (registrar, chief)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=20)

    assert sorted(outcomes) == ["PERMIT_NOT_OPEN", "cancelled"]
    assert AuditEvent.objects.filter(action="permits.cancel").count() == 1
