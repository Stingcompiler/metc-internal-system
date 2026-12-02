"""Closing a year on a written reference.

The plan leaves the close procedure to the college (§15 «الإقفال والمطابقة»).
Built on the recorded assumption: the chief registrar closes the year once no
permit of it is left open; who still awaits an academic review and what was
paid ahead are shown and do not stop the close; a closed year is not reopened.
"""

import threading
import time
from collections.abc import Callable
from datetime import timedelta
from typing import Any

import pytest
from django.db import IntegrityError, connection, transaction
from django.utils import timezone

from apps.access.models import Role
from apps.audit.models import AuditEvent
from apps.college.models import AcademicYear, Department, Term
from apps.fees import services as fees
from apps.fees.models import Charge
from apps.identity.models import User
from apps.kernel.errors import Conflict, DomainError, InvalidInput, InvalidState, NotAllowed
from apps.payments.tests.conftest import collect
from apps.permits import services as permits
from apps.permits.models import Permit
from apps.permits.tests.conftest import issue
from apps.students.models import Enrollment, TermRegistration
from apps.treasury.models import CashSession
from conftest import Assign, ClientFor, MakeUser

REFERENCE = "محضر مجلس الكلية ٧/٢٠٢٦"


def close(actor: User, year_id: int, reference: str = REFERENCE) -> permits.YearClose:
    return permits.close_year(actor=actor, year_id=year_id, reference=reference)


def refusal(action: Callable[[], Any]) -> DomainError:
    with pytest.raises(DomainError) as refused:
        action()
    return refused.value


def year_of(term: Term) -> AcademicYear:
    return AcademicYear.objects.get(pk=term.year_id)


@pytest.fixture
def paid_ahead(
    registrar: User,
    accountant: User,
    registered: Enrollment,
    first_term: Term,
    box: CashSession,
) -> Enrollment:
    """Both terms paid in one receipt, and the student never moved on to the second."""
    collect(accountant, issue(registrar, registered, first_term, advance=True))
    return registered


@pytest.mark.django_db
def test_the_chief_registrar_closes_the_year_on_a_reference(
    chief: User, paid_ahead: Enrollment, first_term: Term
) -> None:
    before = timezone.now()

    done = close(chief, first_term.year_id)

    year = year_of(first_term)
    assert year.status == AcademicYear.Status.CLOSED
    assert year.close_reference == REFERENCE
    assert year.closed_by == chief
    assert year.closed_at is not None
    assert year.closed_at >= before
    assert done.year.status == AcademicYear.Status.CLOSED
    event = AuditEvent.objects.get(action="college.year.close")
    assert event.actor == chief
    assert event.object_id == str(year.pk)
    assert event.data["reference"] == REFERENCE
    assert len(event.data["paid_ahead"]) == 2


@pytest.mark.django_db
def test_a_closed_year_takes_no_permit_registration_or_discount(
    chief: User,
    registrar: User,
    registered: Enrollment,
    enrollment: Enrollment,
    first_term: Term,
    second_term: Term,
) -> None:
    close(chief, first_term.year_id)

    assert refusal(lambda: issue(registrar, registered, first_term)).code == "YEAR_CLOSED"
    assert (
        refusal(
            lambda: fees.register_for_term(
                actor=registrar,
                enrollment_id=enrollment.pk,
                term_id=first_term.pk,
                semester_no=1,
            )
        ).code
        == "YEAR_CLOSED"
    )
    assert (
        refusal(lambda: fees.promote_within_year(actor=chief, year_id=first_term.year_id)).code
        == "YEAR_CLOSED"
    )
    assert not Permit.objects.exists()
    assert not TermRegistration.objects.filter(term=second_term).exists()


@pytest.mark.django_db
def test_a_permit_left_open_keeps_the_year_open_until_it_is_cancelled(
    chief: User, registrar: User, registered: Enrollment, first_term: Term
) -> None:
    permit = issue(registrar, registered, first_term)

    refused = refusal(lambda: close(chief, first_term.year_id))

    assert isinstance(refused, InvalidState)
    assert refused.code == "OPEN_PERMITS"
    assert refused.state == {"permits": [permit.number]}
    assert year_of(first_term).is_open
    assert not AuditEvent.objects.filter(action="college.year.close").exists()

    permits.cancel_permit(actor=registrar, permit_id=permit.pk, reason="لن يسدد هذا العام")
    close(chief, first_term.year_id)

    assert not year_of(first_term).is_open


@pytest.mark.django_db
def test_a_collected_permit_does_not_keep_the_year_open(
    chief: User,
    registrar: User,
    accountant: User,
    registered: Enrollment,
    first_term: Term,
    box: CashSession,
) -> None:
    collect(accountant, issue(registrar, registered, first_term))

    close(chief, first_term.year_id)

    assert not year_of(first_term).is_open


@pytest.mark.django_db
def test_the_preview_shows_what_the_close_meets_and_changes_nothing(
    chief: User,
    registrar: User,
    paid_ahead: Enrollment,
    enrollment: Enrollment,
    first_term: Term,
    second_term: Term,
) -> None:
    fees.register_for_term(
        actor=registrar, enrollment_id=enrollment.pk, term_id=first_term.pk, semester_no=1
    )
    open_permit = issue(registrar, enrollment, first_term, attempt_key="permit-attempt-key-0003")
    waiting = TermRegistration.objects.get(enrollment=enrollment, term=first_term)
    TermRegistration.objects.filter(pk=waiting.pk).update(
        academic_decision=TermRegistration.Academic.PENDING_REVIEW
    )

    seen = permits.year_close_preview(chief, first_term.year_id)

    assert [permit.pk for permit in seen.open_permits] == [open_permit.pk]
    assert [row.pk for row in seen.pending_review] == [waiting.pk]
    assert sorted((c.enrollment_id, c.term_id, c.fee_type) for c in seen.paid_ahead) == [
        (paid_ahead.pk, second_term.pk, "registration"),
        (paid_ahead.pk, second_term.pk, "tuition"),
    ]
    assert year_of(first_term).is_open
    assert not AuditEvent.objects.filter(action="college.year.close").exists()


@pytest.mark.django_db
def test_a_charge_paid_on_a_registered_term_is_not_paid_ahead(
    chief: User, paid_ahead: Enrollment, first_term: Term, second_term: Term
) -> None:
    fees.promote_within_year(actor=chief, year_id=first_term.year_id)

    seen = permits.year_close_preview(chief, first_term.year_id)

    assert seen.paid_ahead == []
    assert Charge.objects.filter(enrollment=paid_ahead, term=second_term, paid__gt=0).count() == 2


@pytest.mark.django_db
def test_pending_review_and_payments_ahead_do_not_stop_the_close(
    chief: User, paid_ahead: Enrollment, first_term: Term
) -> None:
    TermRegistration.objects.filter(enrollment=paid_ahead).update(
        academic_decision=TermRegistration.Academic.PENDING_REVIEW
    )

    done = close(chief, first_term.year_id)

    assert len(done.pending_review) == 1
    assert len(done.paid_ahead) == 2
    event = AuditEvent.objects.get(action="college.year.close")
    assert event.data["pending_review"] == [done.pending_review[0].pk]
    assert sorted(event.data["paid_ahead"]) == sorted(c.pk for c in done.paid_ahead)


@pytest.mark.django_db
def test_closing_again_is_told_the_year_is_closed_already(chief: User, first_term: Term) -> None:
    close(chief, first_term.year_id)

    again = refusal(lambda: close(chief, first_term.year_id, "مرجع آخر"))
    preview = refusal(lambda: permits.year_close_preview(chief, first_term.year_id))

    assert isinstance(again, Conflict)
    assert again.code == preview.code == "YEAR_ALREADY_CLOSED"
    assert again.state == {"close_reference": REFERENCE}
    assert year_of(first_term).close_reference == REFERENCE
    assert AuditEvent.objects.filter(action="college.year.close").count() == 1


@pytest.mark.django_db
def test_the_reference_is_written_and_not_too_long(chief: User, first_term: Term) -> None:
    blank = refusal(lambda: close(chief, first_term.year_id, "   "))
    long = refusal(lambda: close(chief, first_term.year_id, "م" * 121))

    assert isinstance(blank, InvalidInput)
    assert blank.code == "REFERENCE_REQUIRED"
    assert isinstance(long, InvalidInput)
    assert long.code == "REFERENCE_TOO_LONG"
    assert year_of(first_term).is_open

    close(chief, first_term.year_id, f"  {'م' * 120}  ")

    assert year_of(first_term).close_reference == "م" * 120


@pytest.mark.django_db
def test_an_unknown_year_is_not_closed(chief: User) -> None:
    assert refusal(lambda: close(chief, 999_999)).code == "YEAR_NOT_FOUND"


@pytest.mark.django_db
def test_only_the_chief_registrar_closes_or_previews_a_year(
    registrar: User,
    accountant: User,
    make_user: MakeUser,
    assign: Assign,
    first_term: Term,
) -> None:
    manager = make_user("المدير المالي")
    assign(manager, Role.FINANCE_MANAGER)

    for actor in (registrar, accountant, manager):
        with pytest.raises(NotAllowed):
            close(actor, first_term.year_id)
        with pytest.raises(NotAllowed):
            permits.year_close_preview(actor, first_term.year_id)

    assert year_of(first_term).is_open


# At the same moment.


def _first_holds(first: Callable[[], Any], second: Callable[[], Any]) -> list[object]:
    """Run `first` in a transaction held open a moment, and `second` while it is held."""
    held = threading.Event()
    outcomes: list[object] = []

    def hold() -> None:
        try:
            with transaction.atomic():
                outcomes.append(type(first()).__name__)
                held.set()
                time.sleep(0.5)
        finally:
            held.set()
            connection.close()

    def wait() -> None:
        try:
            held.wait(timeout=10)
            outcomes.append(type(second()).__name__)
        except DomainError as refused:
            outcomes.append(refused.code)
        finally:
            connection.close()

    threads = [threading.Thread(target=hold), threading.Thread(target=wait)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=30)
    return outcomes


@pytest.mark.django_db(transaction=True)
def test_a_close_waits_for_a_permit_being_issued_and_then_sees_it(
    chief: User, registrar: User, registered: Enrollment, first_term: Term
) -> None:
    outcomes = _first_holds(
        lambda: issue(registrar, registered, first_term),
        lambda: close(chief, first_term.year_id),
    )

    assert outcomes == ["Permit", "OPEN_PERMITS"]
    assert year_of(first_term).is_open


@pytest.mark.django_db(transaction=True)
def test_a_permit_waits_for_a_close_under_way_and_is_refused(
    chief: User, registrar: User, registered: Enrollment, first_term: Term
) -> None:
    outcomes = _first_holds(
        lambda: close(chief, first_term.year_id),
        lambda: issue(registrar, registered, first_term),
    )

    assert outcomes == ["YearClose", "YEAR_CLOSED"]
    assert not Permit.objects.exists()


@pytest.mark.django_db(transaction=True)
def test_a_registration_waits_for_a_close_under_way_and_is_refused(
    chief: User, registrar: User, enrollment: Enrollment, first_term: Term
) -> None:
    outcomes = _first_holds(
        lambda: close(chief, first_term.year_id),
        lambda: fees.register_for_term(
            actor=registrar, enrollment_id=enrollment.pk, term_id=first_term.pk, semester_no=1
        ),
    )

    assert outcomes == ["YearClose", "YEAR_CLOSED"]
    assert not TermRegistration.objects.exists()


# Through the API.


@pytest.mark.django_db
def test_the_endpoint_previews_then_closes(
    chief: User,
    registrar: User,
    registered: Enrollment,
    first_term: Term,
    client_for: ClientFor,
) -> None:
    permit = issue(registrar, registered, first_term)
    client = client_for(chief)
    url = f"/api/v1/college/years/{first_term.year_id}/close/"

    preview = client.get(url)
    refused = client.post(url, {"reference": REFERENCE}, format="json")
    permits.cancel_permit(actor=registrar, permit_id=permit.pk, reason="لن يسدد")
    done = client.post(url, {"reference": REFERENCE}, format="json")
    years = client.get("/api/v1/college/years/")

    assert preview.status_code == 200, preview.content
    body = preview.json()
    assert body["year"]["status"] == "open"
    assert body["year"]["closed_by"] is None
    assert [row["number"] for row in body["open_permits"]] == [permit.number]
    assert body["open_permits"][0]["total"] == "350.00"
    assert body["open_permits"][0]["currency"] == "USD"
    assert body["open_permits"][0]["state"] == "issued"
    assert body["open_permits"][0]["department"] == "IT"
    assert refused.status_code == 409, refused.content
    assert refused.json()["code"] == "OPEN_PERMITS"
    assert done.status_code == 200, done.content
    closed = done.json()["year"]
    assert (closed["status"], closed["close_reference"]) == ("closed", REFERENCE)
    assert closed["closed_by"]["id"] == chief.pk
    listed = next(year for year in years.json() if year["id"] == first_term.year_id)
    assert listed["close_reference"] == REFERENCE
    assert listed["closed_at"] is not None


@pytest.mark.django_db
def test_an_expired_permit_keeps_the_year_open_and_is_shown_expired(
    chief: User,
    registrar: User,
    registered: Enrollment,
    first_term: Term,
    client_for: ClientFor,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    permit = issue(registrar, registered, first_term, expires_on=timezone.localdate())
    later = timezone.localdate() + timedelta(days=3)
    monkeypatch.setattr(timezone, "localdate", lambda: later)
    url = f"/api/v1/college/years/{first_term.year_id}/close/"

    preview = client_for(chief).get(url)
    refused = client_for(chief).post(url, {"reference": REFERENCE}, format="json")

    assert preview.json()["open_permits"][0]["state"] == "expired"
    assert refused.json()["code"] == "OPEN_PERMITS"
    assert refused.json()["current_state"] == {"permits": [permit.number]}
    assert year_of(first_term).is_open


@pytest.mark.django_db
def test_the_endpoint_needs_a_reference_and_refuses_a_registrar(
    assign: Assign,
    make_user: MakeUser,
    it_department: Department,
    chief: User,
    first_term: Term,
    client_for: ClientFor,
) -> None:
    clerk = make_user("مسجل")
    assign(clerk, Role.REGISTRAR, it_department)
    url = f"/api/v1/college/years/{first_term.year_id}/close/"

    missing = client_for(chief).post(url, {}, format="json")
    clerks = client_for(clerk).post(url, {"reference": REFERENCE}, format="json")

    assert missing.status_code == 400
    assert clerks.status_code == 403
    assert clerks.json()["code"] == "ROLE_REQUIRED"
    assert year_of(first_term).is_open


# What the database refuses on its own.


def _refused(action: Callable[[], Any]) -> bool:
    try:
        with transaction.atomic():
            action()
    except IntegrityError:
        return True
    return False


@pytest.mark.django_db
def test_the_database_keeps_a_closed_year_named_and_closed(chief: User, year: AcademicYear) -> None:
    rows = AcademicYear.objects.filter(pk=year.pk)
    now = timezone.now()

    assert _refused(lambda: rows.update(status="closed"))
    assert _refused(lambda: rows.update(status="closed", closed_by=chief, closed_at=now))
    assert _refused(lambda: rows.update(status="closed", close_reference="م", closed_at=now))
    assert _refused(lambda: rows.update(status="closed", close_reference="م", closed_by=chief))
    assert _refused(lambda: rows.update(close_reference="م"))
    assert _refused(lambda: rows.update(closed_by=chief))
    assert _refused(lambda: rows.update(closed_at=now))

    close(chief, year.pk)

    assert _refused(lambda: rows.update(status="open", close_reference="", closed_by=None))
    assert _refused(lambda: rows.update(close_reference="مرجع آخر"))
    assert _refused(lambda: rows.update(closed_at=now))
    assert AcademicYear.objects.get(pk=year.pk).close_reference == REFERENCE
