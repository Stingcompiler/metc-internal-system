"""A student moved on directly, then suspended academically by the review that came after.

The outcome is what "review first" would have left: no registration studied in
the new year and nothing owed for it. The registration stays as a row, since
the promotion that opened it is never removed, and is marked cancelled. What
was paid for the year leaves its charges by a paid-move document that points at
the receipt's allocations and becomes the student's credit; what was not paid
is relieved, the registration share too (decision of 2026-12-04). The receipt
and its allocations stay as they are.
"""

from collections.abc import Callable
from decimal import Decimal
from typing import Any

import pytest
from django.db import IntegrityError, transaction
from django.utils import timezone

from apps.audit.models import AuditEvent
from apps.college import services as college
from apps.college.models import AcademicYear, FeeType, Program, Term
from apps.college.tests.closing import close_directly
from apps.fees import services as fees
from apps.fees.models import Charge, ChargeRelief
from apps.identity.models import User
from apps.kernel.errors import DomainError
from apps.payments import services
from apps.payments.models import Allocation, PaidMove, Receipt
from apps.payments.tests.conftest import collect
from apps.permits import services as permits
from apps.permits.models import Permit
from apps.permits.tests.conftest import issue, next_week
from apps.students import services as students
from apps.students.models import (
    Enrollment,
    PromotionDecision,
    RegistrationCorrection,
    StatusDecision,
    TermRegistration,
)
from apps.treasury.models import CashSession
from conftest import ClientFor

LIST = "كشف نتائج المستوى الأول ٢٠٢٦"
KEY = "suspension-attempt-key-0001"
NEW_FEE = {"SDG": Decimal("200000.00"), "USD": Decimal("200.00")}
CANCELLED = TermRegistration.Academic.CANCELLED
ZERO = Decimal("0.00")


def refusal(action: Callable[[], Any]) -> str:
    with pytest.raises(DomainError) as caught:
        action()
    return caught.value.code


def suspend(actor: User, registration: TermRegistration, **changes: Any) -> TermRegistration:
    values: dict[str, Any] = {
        "registration_id": registration.pk,
        "reason": "قرار لجنة النتائج: تعليق أكاديمي",
        "reference": LIST,
        "attempt_key": KEY,
    }
    return services.suspend_after_promotion(actor=actor, **{**values, **changes})


def url(registration: TermRegistration) -> str:
    return f"/api/v1/payments/registrations/{registration.pk}/suspend/"


@pytest.fixture
def this_year(chief: User, year: AcademicYear) -> AcademicYear:
    return college.open_year(actor=chief, start_year=year.start_year + 1, registration_fee=NEW_FEE)


@pytest.fixture
def moved(
    chief: User, registered: Enrollment, year: AcademicYear, this_year: AcademicYear
) -> TermRegistration:
    """Semesters 1 and 2 last year, moved on directly to semester 3, awaiting the review."""
    fees.promote_within_year(actor=chief, year_id=year.pk)
    fees.promote_between_years(actor=chief, year_id=this_year.pk, mode="direct")
    return TermRegistration.objects.get(enrollment=registered, term__year=this_year)


def year_charges(enrollment: Enrollment, year: AcademicYear) -> list[Charge]:
    return list(
        Charge.objects.filter(enrollment=enrollment, term__year=year).order_by(
            "term__half", "fee_type"
        )
    )


def allocations() -> list[tuple[int, int, Decimal]]:
    return list(Allocation.objects.order_by("pk").values_list("pk", "charge_id", "amount"))


# The plan's case: suspended after the term was paid.


@pytest.mark.django_db
def test_a_suspension_after_payment_keeps_the_receipt_and_makes_the_year_credit(
    registrar: User,
    accountant: User,
    moved: TermRegistration,
    year: AcademicYear,
    this_year: AcademicYear,
    box: CashSession,
) -> None:
    enrollment = moved.enrollment
    first = this_year.terms.get(half=Term.Half.FIRST)
    receipt = collect(accountant, issue(registrar, enrollment, first))
    paid = sum((c.paid for c in year_charges(enrollment, this_year)), ZERO)
    assert paid > 0
    kept = allocations()
    origin = moved.promoted_from

    done = suspend(registrar, moved)

    done.refresh_from_db()
    assert (done.pk, done.term_id, done.semester_no) == (moved.pk, first.pk, 3)
    assert done.academic_decision == CANCELLED
    assert done.payment_status == TermRegistration.Payment.UNREGISTERED
    # The one it was moved on from carries the suspension, as "review first" writes it.
    source = TermRegistration.objects.get(pk=origin.source_id)
    assert source.academic_decision == TermRegistration.Academic.SUSPENDED
    assert PromotionDecision.objects.get(pk=origin.pk).target_id == moved.pk
    # Nothing is owed for the year, and what was paid is the student's credit.
    for charge in year_charges(enrollment, this_year):
        assert (charge.net, charge.paid) == (ZERO, ZERO)
        assert charge.relief == charge.original - charge.discount
        assert [relief.reason for relief in charge.relief_records.all()] == [
            ChargeRelief.Reason.ACADEMIC_SUSPENSION
        ]
    assert fees.credit_balance(enrollment) == paid
    moves = PaidMove.objects.filter(charge__enrollment=enrollment)
    assert sum((m.amount for m in moves), ZERO) == paid
    assert {m.reason for m in moves} == {PaidMove.Reason.ACADEMIC_SUSPENSION}
    # The receipt and its allocations are as they were; the moves point at them.
    assert list(Receipt.objects.values_list("pk", flat=True)) == [receipt.pk]
    assert allocations() == kept
    lines = [line for m in moves for line in m.lines.all()]
    assert lines
    assert {line.allocation.receipt_id for line in lines if line.allocation} == {receipt.pk}
    assert all(line.allocation is not None for line in lines)
    # Last year's charges are untouched.
    assert all(c.relief == ZERO for c in year_charges(enrollment, year))
    # The decision, the correction row and the audit say what happened and why.
    decision = StatusDecision.objects.get(enrollment=enrollment, kind="academic_suspension")
    assert (decision.state, decision.term_id, decision.reference) == (
        StatusDecision.State.APPROVED,
        first.pk,
        LIST,
    )
    assert {m.decision_id for m in moves} == {decision.pk}
    enrollment.refresh_from_db()
    assert enrollment.admin_status == Enrollment.Admin.ACTIVE
    row = done.corrections.get()
    assert row.outcome == RegistrationCorrection.Outcome.SUSPENDED
    assert (row.from_academic_decision, row.to_academic_decision) == (
        TermRegistration.Academic.PENDING_REVIEW,
        CANCELLED,
    )
    assert (row.from_semester_no, row.to_semester_no) == (3, 3)
    event = AuditEvent.objects.get(action="payments.academic_suspension")
    assert event.data["decision_id"] == decision.pk
    assert event.data["credit_left"] == str(paid)


@pytest.mark.django_db
def test_a_suspension_before_payment_cancels_the_open_permit_and_relieves_all(
    registrar: User, moved: TermRegistration, this_year: AcademicYear
) -> None:
    enrollment = moved.enrollment
    first = this_year.terms.get(half=Term.Half.FIRST)
    permit = issue(registrar, enrollment, first)

    suspend(registrar, moved)

    permit.refresh_from_db()
    assert permit.status == Permit.Status.CANCELLED
    assert LIST in permit.cancel_reason or "تعليق" in permit.cancel_reason
    assert not PaidMove.objects.exists()
    assert fees.credit_balance(enrollment) == ZERO
    charges = year_charges(enrollment, this_year)
    assert {c.fee_type for c in charges} == {FeeType.REGISTRATION, FeeType.TUITION}
    assert len(charges) == 4
    assert all(c.net == ZERO and c.relief > 0 for c in charges)


@pytest.mark.django_db
def test_sent_again_with_its_key_it_answers_the_same_and_moves_nothing_more(
    registrar: User,
    accountant: User,
    moved: TermRegistration,
    this_year: AcademicYear,
    box: CashSession,
) -> None:
    enrollment = moved.enrollment
    collect(accountant, issue(registrar, enrollment, this_year.terms.get(half=Term.Half.FIRST)))
    first = suspend(registrar, moved)
    counts = (
        PaidMove.objects.count(),
        ChargeRelief.objects.count(),
        fees.credit_balance(enrollment),
    )

    again = suspend(registrar, moved)

    assert again.pk == first.pk
    assert (
        PaidMove.objects.count(),
        ChargeRelief.objects.count(),
        fees.credit_balance(enrollment),
    ) == counts
    assert StatusDecision.objects.filter(kind="academic_suspension").count() == 1
    # A new key is a new request, and the registration is cancelled already.
    other = "suspension-attempt-key-0002"
    assert refusal(lambda: suspend(registrar, moved, attempt_key=other)) == "REGISTRATION_CANCELLED"


# A cancelled registration is not a term studied.


@pytest.mark.django_db
def test_the_return_comes_back_to_the_semester_that_was_cancelled(
    registrar: User, chief: User, moved: TermRegistration, this_year: AcademicYear
) -> None:
    suspend(registrar, moved)
    later = college.open_year(
        actor=chief, start_year=this_year.start_year + 1, registration_fee=NEW_FEE
    )
    back = later.terms.get(half=Term.Half.FIRST)

    fees.register_for_term(
        actor=registrar, enrollment_id=moved.enrollment_id, term_id=back.pk, semester_no=3
    )

    assert TermRegistration.objects.get(enrollment=moved.enrollment, term=back).semester_no == 3


@pytest.mark.django_db
def test_a_cancelled_registration_is_not_moved_on_nor_issued_nor_corrected(
    registrar: User, chief: User, moved: TermRegistration, this_year: AcademicYear
) -> None:
    suspend(registrar, moved)
    enrollment = moved.enrollment
    first = this_year.terms.get(half=Term.Half.FIRST)

    within = fees.promote_within_year(actor=chief, year_id=this_year.pk)

    # Not listed at all: a cancelled registration was never studied.
    listed = [*within.moving, *within.excluded]
    assert enrollment.pk not in {row.source.enrollment_id for row in listed}
    assert not TermRegistration.objects.filter(
        enrollment=enrollment, term__year=this_year, term__half=Term.Half.SECOND
    ).exists()
    assert refusal(lambda: issue(registrar, enrollment, first)) == "NOT_REGISTERED_IN_TERM"
    assert (
        refusal(
            lambda: students.correct_registration(
                actor=registrar,
                registration_id=moved.pk,
                outcome="repeat",
                reason="قرار",
                reference=LIST,
            )
        )
        == "REGISTRATION_CANCELLED"
    )
    later = college.open_year(
        actor=chief, start_year=this_year.start_year + 1, registration_fee=NEW_FEE
    )
    between = fees.promote_between_years(actor=chief, year_id=later.pk, mode="direct")
    arrivals = [*between.moving, *between.repeating, *between.suspended, *between.excluded]
    assert enrollment.pk not in {row.source.enrollment_id for row in arrivals}


@pytest.mark.django_db
def test_a_cancelled_term_takes_no_request_no_transfer_no_credit_and_no_batch(
    registrar: User, chief: User, moved: TermRegistration, this_year: AcademicYear
) -> None:
    suspend(registrar, moved)
    enrollment = moved.enrollment
    first = this_year.terms.get(half=Term.Half.FIRST)
    asked: dict[str, Any] = {"enrollment_id": enrollment.pk, "term_id": first.pk, "reason": "سبب"}

    assert (
        refusal(
            lambda: permits.request_freeze(
                actor=registrar,
                expires_on=next_week(),
                attempt_key="freeze-attempt-key-0001",
                **asked,
            )
        )
        == "NOT_REGISTERED_IN_TERM"
    )
    assert (
        refusal(
            lambda: permits.request_withdrawal(
                actor=registrar,
                cause="voluntary",
                expires_on=next_week(),
                attempt_key="withdraw-attempt-key-0001",
                **asked,
            )
        )
        == "NOT_REGISTERED_IN_TERM"
    )
    assert (
        refusal(
            lambda: services.transfer_program(
                actor=registrar,
                program_id=enrollment.program_id,
                reference=LIST,
                attempt_key="transfer-attempt-key-0001",
                **asked,
            )
        )
        == "NOT_REGISTERED_IN_TERM"
    )
    assert (
        refusal(
            lambda: permits.spend_credit(
                actor=registrar,
                enrollment_id=enrollment.pk,
                term_id=first.pk,
                attempt_key="credit-attempt-key-0001",
            )
        )
        == "NOT_REGISTERED_IN_TERM"
    )
    preview = permits.batch_preview(chief, this_year.pk, 3)
    seen = {row.registration.pk for row in [*preview.to_issue, *preview.excluded]}
    assert moved.pk not in seen


@pytest.mark.django_db
def test_a_cancelled_last_semester_does_not_graduate_the_student(
    registrar: User, moved: TermRegistration
) -> None:
    Program.objects.filter(pk=moved.enrollment.program_id).update(last_semester_no=3)
    suspend(registrar, moved)

    assert (
        refusal(
            lambda: students.graduate(
                actor=registrar, enrollment_id=moved.enrollment_id, reason="تخرج", reference=LIST
            )
        )
        == "NOT_LAST_SEMESTER"
    )


# What is refused.


@pytest.mark.django_db
def test_the_reason_and_reference_are_required(registrar: User, moved: TermRegistration) -> None:
    assert refusal(lambda: suspend(registrar, moved, reason=" ")) == "REASON_REQUIRED"
    assert refusal(lambda: suspend(registrar, moved, reference="")) == "REFERENCE_REQUIRED"
    moved.refresh_from_db()
    assert moved.academic_decision == TermRegistration.Academic.PENDING_REVIEW


@pytest.mark.django_db
def test_only_a_registration_opened_by_a_move_between_years_is_suspended(
    registrar: User, chief: User, registered: Enrollment, year: AcademicYear
) -> None:
    only = registered.registrations.get()
    assert refusal(lambda: suspend(registrar, only)) == "NOT_A_MOVE_BETWEEN_YEARS"
    fees.promote_within_year(actor=chief, year_id=year.pk)
    second = TermRegistration.objects.get(enrollment=registered, term__half=Term.Half.SECOND)
    assert refusal(lambda: suspend(registrar, second)) == "NOT_A_MOVE_BETWEEN_YEARS"


@pytest.mark.django_db
def test_only_the_latest_registration_is_suspended(
    registrar: User, chief: User, moved: TermRegistration, this_year: AcademicYear
) -> None:
    fees.promote_within_year(actor=chief, year_id=this_year.pk)

    with pytest.raises(DomainError) as caught:
        suspend(registrar, moved)

    assert caught.value.code == "REGISTRATION_NOT_LATEST"
    assert not StatusDecision.objects.filter(kind="academic_suspension").exists()


@pytest.mark.django_db
def test_a_student_no_longer_active_is_not_suspended_here(
    registrar: User, moved: TermRegistration
) -> None:
    Enrollment.objects.filter(pk=moved.enrollment_id).update(
        admin_status=Enrollment.Admin.WITHDRAWN
    )

    assert refusal(lambda: suspend(registrar, moved)) == "ENROLLMENT_NOT_ACTIVE"


@pytest.mark.django_db
def test_a_registration_corrected_to_a_repeat_is_still_taken_back(
    registrar: User, moved: TermRegistration
) -> None:
    students.correct_registration(
        actor=registrar,
        registration_id=moved.pk,
        outcome="repeat",
        reason="قرار لجنة النتائج",
        reference=LIST,
    )

    done = suspend(registrar, moved)

    done.refresh_from_db()
    assert (done.kind, done.academic_decision) == (TermRegistration.Kind.REGULAR, CANCELLED)
    last = done.corrections.order_by("pk").last()
    assert last is not None
    assert (last.from_kind, last.to_kind) == (
        TermRegistration.Kind.REPEAT,
        TermRegistration.Kind.REGULAR,
    )


@pytest.mark.django_db
def test_a_request_waiting_for_payment_comes_first(
    registrar: User, moved: TermRegistration, this_year: AcademicYear
) -> None:
    StatusDecision.objects.create(
        enrollment=moved.enrollment,
        kind=StatusDecision.Kind.WITHDRAWAL,
        cause=StatusDecision.Cause.VOLUNTARY,
        state=StatusDecision.State.AWAITING_PAYMENT,
        term=this_year.terms.get(half=Term.Half.FIRST),
        timing=StatusDecision.Timing.BEFORE,
        reason="ظروف عائلية",
        requested_by=registrar,
    )

    assert refusal(lambda: suspend(registrar, moved)) == "DECISION_PENDING"
    assert not StatusDecision.objects.filter(kind="academic_suspension").exists()


@pytest.mark.django_db
def test_a_closed_year_is_not_touched(
    registrar: User, moved: TermRegistration, this_year: AcademicYear
) -> None:
    close_directly(this_year.pk)

    assert refusal(lambda: suspend(registrar, moved)) == "YEAR_CLOSED"


@pytest.mark.django_db
def test_a_registrar_of_another_department_does_not_find_it(
    ba_registrar: User, moved: TermRegistration
) -> None:
    assert refusal(lambda: suspend(ba_registrar, moved)) == "REGISTRATION_NOT_FOUND"
    moved.refresh_from_db()
    assert moved.academic_decision == TermRegistration.Academic.PENDING_REVIEW


# Through the API.


@pytest.mark.django_db
def test_the_endpoint_suspends_and_answers_the_same_to_its_key(
    registrar: User, moved: TermRegistration, client_for: ClientFor
) -> None:
    client = client_for(registrar)
    body = {"reason": "قرار لجنة النتائج", "reference": LIST, "attempt_key": KEY}

    done = client.post(url(moved), body, format="json")
    again = client.post(url(moved), body, format="json")

    assert done.status_code == 200, done.json()
    assert done.json()["id"] == moved.enrollment.student_id
    assert again.status_code == 200
    assert StatusDecision.objects.filter(kind="academic_suspension").count() == 1


@pytest.mark.django_db
def test_the_endpoint_wants_an_attempt_key(
    registrar: User, moved: TermRegistration, client_for: ClientFor
) -> None:
    answer = client_for(registrar).post(
        url(moved), {"reason": "س", "reference": LIST}, format="json"
    )

    assert answer.status_code == 400
    assert "attempt_key" in answer.json()["field_errors"]


# What the database keeps.


def _refused(action: Callable[[], Any]) -> bool:
    try:
        with transaction.atomic():
            action()
    except IntegrityError:
        return True
    return False


@pytest.mark.django_db
def test_the_database_keeps_a_cancelled_registration_unpaid(
    registrar: User, moved: TermRegistration
) -> None:
    rows = TermRegistration.objects.filter(pk=moved.pk)

    assert _refused(
        lambda: rows.update(
            academic_decision=CANCELLED,
            payment_status=TermRegistration.Payment.FULLY_REGISTERED,
        )
    )
    assert not _refused(lambda: rows.update(academic_decision=CANCELLED))


@pytest.mark.django_db
def test_the_database_wants_an_academic_suspension_on_a_reference_and_a_term(
    registrar: User, moved: TermRegistration
) -> None:
    now = timezone.now()
    same = {
        "enrollment": moved.enrollment,
        "kind": "academic_suspension",
        "state": "approved",
        "term": moved.term,
        "reason": "سبب",
        "reference": LIST,
        "requested_by": registrar,
        "requested_at": now,
        "approved_at": now,
    }

    assert _refused(lambda: StatusDecision.objects.create(**{**same, "reference": ""}))
    assert _refused(lambda: StatusDecision.objects.create(**{**same, "term": None}))
    assert not _refused(lambda: StatusDecision.objects.create(**same))


@pytest.mark.django_db
def test_the_database_relieves_a_registration_share_on_a_suspension(
    registrar: User, moved: TermRegistration, this_year: AcademicYear
) -> None:
    now = timezone.now()
    decision = StatusDecision.objects.create(
        enrollment=moved.enrollment,
        kind="academic_suspension",
        state="approved",
        term=moved.term,
        reason="سبب",
        reference=LIST,
        requested_by=registrar,
        requested_at=now,
        approved_at=now,
    )
    share = Charge.objects.get(
        enrollment=moved.enrollment, term=moved.term, fee_type=FeeType.REGISTRATION
    )

    def relieved(reason: str) -> Callable[[], Any]:
        def action() -> None:
            ChargeRelief.objects.create(
                charge=share,
                amount=share.original,
                reason=reason,
                decision=decision,
                decided_by=registrar,
            )
            Charge.objects.filter(pk=share.pk).update(relief=share.original, net=ZERO)

        return action

    assert _refused(relieved("freeze"))
    assert not _refused(relieved("academic_suspension"))
