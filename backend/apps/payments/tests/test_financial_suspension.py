"""Financial suspension at a year's close, and the registrar lifting it.

The plan (§3, «تعذّر السداد للفصلين»): "according to the latest registration
document, a student is suspended financially at the close when both terms fell
due and nothing was paid. The status is called «موقوف مالياً», to tell it from
the academic suspension of the promotion. The registrar decides what becomes of
them, and the review includes the payments made ahead." Built on the recorded
assumption (system design §15): the close suspends, in its own transaction and
on its own reference, every active student registered in both terms of the year
who paid nothing of it; the preview shows them beside the payments ahead; the
registrar lifts a suspension on a reference, or records a withdrawal.
"""

from collections.abc import Callable
from decimal import Decimal
from typing import Any

import pytest
from django.db import IntegrityError, transaction
from django.utils import timezone

from apps.audit.models import AuditEvent
from apps.college import services as college
from apps.college.models import AcademicYear, Term
from apps.fees import services as fees
from apps.fees.models import Charge
from apps.identity.models import User
from apps.kernel.errors import DomainError
from apps.payments.tests.conftest import collect
from apps.permits import services as permits
from apps.permits.tests.conftest import issue
from apps.students import services as students
from apps.students.models import Enrollment, StatusDecision
from apps.treasury.models import CashSession
from conftest import ClientFor

REFERENCE = "محضر مجلس الكلية ٧/٢٠٢٦"


def refusal(action: Callable[[], Any]) -> str:
    with pytest.raises(DomainError) as caught:
        action()
    return caught.value.code


def close(actor: User, year_id: int) -> permits.YearClose:
    return permits.close_year(actor=actor, year_id=year_id, reference=REFERENCE)


def unsuspend(actor: User, enrollment: Enrollment, **changes: Any) -> StatusDecision:
    values: dict[str, Any] = {
        "enrollment_id": enrollment.pk,
        "reason": "تعهد بالسداد",
        "reference": "قرار المسجل ١٢",
    }
    return students.unsuspend(actor=actor, **{**values, **changes})


def owed(enrollment: Enrollment) -> list[tuple[int, str, Decimal]]:
    return sorted(
        (charge.term.half, charge.fee_type, charge.net - charge.paid)
        for charge in Charge.objects.filter(enrollment=enrollment)
    )


@pytest.fixture
def owing_year(chief: User, registered: Enrollment, first_term: Term) -> Enrollment:
    """Registered in both terms of the year, and nothing paid of either."""
    fees.promote_within_year(actor=chief, year_id=first_term.year_id)
    return registered


@pytest.mark.django_db
def test_the_close_suspends_who_owed_both_terms_and_paid_nothing(
    chief: User, owing_year: Enrollment, first_term: Term, second_term: Term
) -> None:
    debt = owed(owing_year)

    seen = permits.year_close_preview(chief, first_term.year_id)

    # What the year asks of each is read in the endpoint's test.
    assert [e.pk for e in seen.to_suspend] == [owing_year.pk]
    owing_year.refresh_from_db()
    assert owing_year.admin_status == "active"
    assert not StatusDecision.objects.exists()

    done = close(chief, first_term.year_id)

    owing_year.refresh_from_db()
    assert owing_year.admin_status == "financially_suspended"
    assert [e.pk for e in done.to_suspend] == [owing_year.pk]
    decision = StatusDecision.objects.get()
    assert (decision.kind, decision.state, decision.term_id, decision.reference) == (
        "suspension",
        "approved",
        second_term.pk,
        REFERENCE,
    )
    assert decision.requested_by == chief
    assert "2026-2027" in decision.reason
    event = AuditEvent.objects.get(action="students.suspend")
    assert (event.actor, event.object_id) == (chief, str(decision.pk))
    assert event.data == {
        "enrollment_id": owing_year.pk,
        "term_id": second_term.pk,
        "reference": REFERENCE,
    }
    assert AuditEvent.objects.get(action="college.year.close").data["suspended"] == [owing_year.pk]
    # The suspension lifts nothing: what was owed is still owed.
    assert owed(owing_year) == debt


@pytest.mark.django_db
def test_any_payment_of_the_year_keeps_a_student_from_suspension(
    chief: User,
    registrar: User,
    accountant: User,
    owing_year: Enrollment,
    first_term: Term,
    box: CashSession,
) -> None:
    collect(accountant, issue(registrar, owing_year, first_term, amount=Decimal("10")))

    assert permits.year_close_preview(chief, first_term.year_id).to_suspend == []
    assert close(chief, first_term.year_id).to_suspend == []
    owing_year.refresh_from_db()
    assert owing_year.admin_status == "active"
    assert not StatusDecision.objects.exists()


@pytest.mark.django_db
def test_a_student_in_the_first_term_alone_is_not_suspended(
    chief: User, registered: Enrollment, first_term: Term
) -> None:
    # Both terms were charged with the first registration, but only one was studied.
    assert permits.year_close_preview(chief, first_term.year_id).to_suspend == []

    close(chief, first_term.year_id)

    registered.refresh_from_db()
    assert registered.admin_status == "active"


@pytest.mark.django_db
@pytest.mark.parametrize("status", ["frozen", "withdrawn", "graduated", "financially_suspended"])
def test_only_an_active_student_is_suspended(
    chief: User, owing_year: Enrollment, first_term: Term, status: str
) -> None:
    Enrollment.objects.filter(pk=owing_year.pk).update(admin_status=status)

    assert permits.year_close_preview(chief, first_term.year_id).to_suspend == []
    close(chief, first_term.year_id)

    owing_year.refresh_from_db()
    assert owing_year.admin_status == status
    assert not StatusDecision.objects.filter(kind="suspension").exists()


@pytest.mark.django_db
def test_one_that_changed_after_it_was_seen_is_left_as_it_is(
    chief: User, registrar: User, owing_year: Enrollment, second_term: Term
) -> None:
    # Between the preview and the lock: one stopped being active, one has a request waiting.
    request = StatusDecision.objects.create(
        enrollment=owing_year,
        kind="withdrawal",
        cause="voluntary",
        state="awaiting_payment",
        term=second_term,
        timing="after",
        reason="ظروف",
        requested_by=registrar,
    )
    waiting = students.suspend_for_nonpayment(
        actor=chief, enrollment_ids=[owing_year.pk], term=second_term, reference=REFERENCE
    )
    students.cancel_decision(actor=registrar, decision=request, reason="عدل عنه")
    Enrollment.objects.filter(pk=owing_year.pk).update(admin_status="frozen")
    left = students.suspend_for_nonpayment(
        actor=chief, enrollment_ids=[owing_year.pk], term=second_term, reference=REFERENCE
    )

    assert (waiting, left) == ([], [])
    assert not AuditEvent.objects.filter(action="students.suspend").exists()


@pytest.mark.django_db
def test_the_close_reports_who_it_suspended_not_who_it_saw(
    chief: User, owing_year: Enrollment, first_term: Term, monkeypatch: pytest.MonkeyPatch
) -> None:
    # As if the student changed between the preview's read and the lock.
    monkeypatch.setattr(students, "suspend_for_nonpayment", lambda **_: [])

    done = close(chief, first_term.year_id)

    assert done.to_suspend == []
    assert AuditEvent.objects.get(action="college.year.close").data["suspended"] == []


@pytest.mark.django_db
def test_a_suspended_student_moves_on_to_nothing_until_the_registrar_decides(
    chief: User, registrar: User, owing_year: Enrollment, first_term: Term
) -> None:
    close(chief, first_term.year_id)
    later = college.open_year(
        actor=chief,
        start_year=2027,
        registration_fee={"SDG": Decimal("200000.00"), "USD": Decimal("200.00")},
    )
    first_later = Term.objects.get(year=later, half=Term.Half.FIRST)

    preview = fees.between_years_preview(chief, later.pk)
    assert [(row.source.enrollment_id, row.excluded) for row in preview.excluded] == [
        (owing_year.pk, "ENROLLMENT_NOT_ACTIVE")
    ]
    assert (
        refusal(
            lambda: fees.register_for_term(
                actor=registrar,
                enrollment_id=owing_year.pk,
                term_id=first_later.pk,
                semester_no=3,
            )
        )
        == "ENROLLMENT_NOT_ACTIVE"
    )
    assert refusal(lambda: issue(registrar, owing_year, first_later)) == "ENROLLMENT_NOT_ACTIVE"

    # Lifted, the student is active again and registers as usual.
    unsuspend(registrar, owing_year)
    fees.register_for_term(
        actor=registrar, enrollment_id=owing_year.pk, term_id=first_later.pk, semester_no=3
    )


@pytest.mark.django_db
def test_the_registrar_lifts_a_suspension_on_a_reference_and_the_debt_stays(
    chief: User, registrar: User, ba_registrar: User, owing_year: Enrollment, first_term: Term
) -> None:
    close(chief, first_term.year_id)
    debt = owed(owing_year)

    assert refusal(lambda: unsuspend(ba_registrar, owing_year)) == "ENROLLMENT_NOT_FOUND"
    assert refusal(lambda: unsuspend(registrar, owing_year, reference=" ")) == (
        "REFERENCE_REQUIRED"
    )
    assert refusal(lambda: unsuspend(registrar, owing_year, reason="")) == "REASON_REQUIRED"
    decision = unsuspend(registrar, owing_year)

    owing_year.refresh_from_db()
    assert owing_year.admin_status == "active"
    assert (decision.kind, decision.state, decision.reference, decision.term_id) == (
        "unsuspend",
        "approved",
        "قرار المسجل ١٢",
        None,
    )
    event = AuditEvent.objects.get(action="students.unsuspend")
    assert (event.actor, event.object_id) == (registrar, str(decision.pk))
    assert owed(owing_year) == debt
    # Sent again, it finds the student active, and writes nothing.
    assert refusal(lambda: unsuspend(registrar, owing_year)) == "NOT_SUSPENDED"
    assert StatusDecision.objects.filter(kind="unsuspend").count() == 1


@pytest.mark.django_db
@pytest.mark.parametrize("status", ["active", "frozen", "withdrawn", "graduated"])
def test_only_a_suspended_student_is_lifted(
    registrar: User, registered: Enrollment, status: str
) -> None:
    Enrollment.objects.filter(pk=registered.pk).update(admin_status=status)

    assert refusal(lambda: unsuspend(registrar, registered)) == "NOT_SUSPENDED"
    assert not StatusDecision.objects.exists()


@pytest.mark.django_db
def test_the_registrar_may_record_a_suspended_student_withdrawn_instead(
    chief: User, registrar: User, owing_year: Enrollment, first_term: Term
) -> None:
    close(chief, first_term.year_id)

    permits.request_withdrawal(
        actor=registrar,
        enrollment_id=owing_year.pk,
        cause="dropout",
        reason="انقطع",
        reference="خطاب القسم ٣",
        attempt_key="suspended-withdrawal-key-2",
    )

    owing_year.refresh_from_db()
    assert owing_year.admin_status == "withdrawn"
    assert list(
        StatusDecision.objects.filter(enrollment=owing_year).values_list("kind", flat=True)
    ) == ["suspension", "withdrawal"]


# The table refuses these even when a command is bypassed.


@pytest.mark.django_db
@pytest.mark.parametrize(
    "changes",
    [
        {},
        {"reference": ""},
        {"term": None},
        {"state": "awaiting_payment", "approved_at": None},
        {"state": "cancelled", "approved_at": None, "cancel_reason": "ألغي"},
        {"cause": "dropout"},
        {"timing": "after"},
    ],
)
def test_a_suspension_row_has_the_close_reference_and_a_term_and_is_approved(
    chief: User, registered: Enrollment, second_term: Term, changes: dict[str, Any]
) -> None:
    if changes.get("state") == "cancelled":
        # Cancelled in full, so only the suspension's own rule is left to refuse it.
        changes = {**changes, "cancelled_by": chief, "cancelled_at": timezone.now()}
    values: dict[str, Any] = {
        "enrollment": registered,
        "kind": "suspension",
        "state": "approved",
        "approved_at": timezone.now(),
        "term": second_term,
        "reason": "لم يسدد",
        "reference": REFERENCE,
        "requested_by": chief,
    }
    if not changes:
        # The row as the close writes it is accepted: what is refused is the change.
        StatusDecision.objects.create(**values)
        return
    with pytest.raises(IntegrityError), transaction.atomic():
        StatusDecision.objects.create(**{**values, **changes})


@pytest.mark.django_db
def test_the_endpoints_show_who_the_close_suspends_and_lift_it_in_scope_only(
    client_for: ClientFor,
    chief: User,
    registrar: User,
    ba_registrar: User,
    owing_year: Enrollment,
    first_term: Term,
) -> None:
    url = f"/api/v1/college/years/{first_term.year_id}/close/"
    preview = client_for(chief).get(url)
    done = client_for(chief).post(url, {"reference": REFERENCE}, format="json")
    path = f"/api/v1/students/enrollments/{owing_year.pk}/unsuspend/"
    body = {"reason": "تعهد بالسداد", "reference": "قرار المسجل ١٢"}
    outside = client_for(ba_registrar).post(path, body, format="json")
    lifted = client_for(registrar).post(path, body, format="json")
    again = client_for(registrar).post(path, body, format="json")

    assert preview.status_code == 200, preview.content
    [row] = preview.json()["to_suspend"]
    assert row["enrollment_id"] == owing_year.pk
    assert (row["department"], row["currency"], row["year_net"]) == ("IT", "USD", "700.00")
    assert row["student"]["system_no"] == owing_year.student.system_no
    assert done.status_code == 200, done.content
    assert [r["enrollment_id"] for r in done.json()["to_suspend"]] == [owing_year.pk]
    assert outside.status_code == 409, outside.content
    assert outside.json()["code"] == "ENROLLMENT_NOT_FOUND"
    assert lifted.status_code == 201, lifted.content
    assert (lifted.json()["kind"], lifted.json()["kind_label"]) == (
        "unsuspend",
        "رفع الإيقاف المالي",
    )
    assert again.status_code == 409, again.content
    assert again.json()["code"] == "NOT_SUSPENDED"


@pytest.mark.django_db
def test_a_closed_year_with_no_one_owing_suspends_no_one(chief: User, year: AcademicYear) -> None:
    done = close(chief, year.pk)

    assert done.to_suspend == []
    assert AuditEvent.objects.get(action="college.year.close").data["suspended"] == []
