"""A registration corrected on the academic review that came after it.

The plan's acceptance case: promoted after semester 4, then a repeat decision
comes after payment. The destination proposes semester 5; on correction the
original registration and the receipt are kept, and the settlement shows once.
A term's charges do not depend on its semester, so the correction moves no
money: the receipt, its allocations and the term's payment state stay as they
were, and the registration's former values stay in a correction row.
"""

from collections.abc import Callable
from decimal import Decimal
from typing import Any

import pytest
from django.db import IntegrityError, transaction
from django.utils import timezone

from apps.audit.models import AuditEvent
from apps.college import services as college
from apps.college.models import AcademicYear, Program, Term
from apps.college.tests.closing import close_directly
from apps.fees import services as fees
from apps.fees.models import Charge
from apps.identity.models import User
from apps.kernel.errors import DomainError
from apps.payments.models import Allocation, Receipt
from apps.payments.tests.conftest import collect
from apps.permits.tests.conftest import issue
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
NEW_FEE = {"SDG": Decimal("200000.00"), "USD": Decimal("200.00")}
REPEAT = RegistrationCorrection.Outcome.REPEAT
APPROVED = RegistrationCorrection.Outcome.APPROVED


def refusal(action: Callable[[], Any]) -> str:
    with pytest.raises(DomainError) as caught:
        action()
    return caught.value.code


def correct(actor: User, registration: TermRegistration, outcome: str, **changes: Any) -> Any:
    values: dict[str, Any] = {
        "registration_id": registration.pk,
        "outcome": outcome,
        "reason": "قرار لجنة النتائج",
        "reference": LIST,
    }
    return students.correct_registration(actor=actor, **{**values, **changes})


def url(registration: TermRegistration) -> str:
    return f"/api/v1/students/registrations/{registration.pk}/correct/"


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


def money(enrollment: Enrollment) -> list[tuple[int, Decimal, Decimal]]:
    return list(
        Charge.objects.filter(enrollment=enrollment).order_by("pk").values_list("pk", "net", "paid")
    )


# The plan's case.


@pytest.mark.django_db
def test_a_repeat_decision_after_payment_keeps_the_receipt_and_moves_no_money(
    registrar: User,
    accountant: User,
    moved: TermRegistration,
    this_year: AcademicYear,
    box: CashSession,
) -> None:
    enrollment = moved.enrollment
    first = this_year.terms.get(half=Term.Half.FIRST)
    receipt = collect(accountant, issue(registrar, enrollment, first))
    moved.refresh_from_db()
    assert moved.payment_status == TermRegistration.Payment.FULLY_REGISTERED
    before = money(enrollment)
    allocations = list(Allocation.objects.order_by("pk").values_list("pk", "charge_id", "amount"))
    origin = moved.promoted_from

    corrected = correct(registrar, moved, REPEAT)

    corrected.refresh_from_db()
    assert (corrected.pk, corrected.term_id) == (moved.pk, first.pk)
    assert (corrected.semester_no, corrected.level_no) == (1, 1)
    assert corrected.kind == TermRegistration.Kind.REPEAT
    assert corrected.academic_decision == TermRegistration.Academic.REPEAT
    assert corrected.payment_status == TermRegistration.Payment.FULLY_REGISTERED
    # No money moves: the charges, the receipt and its allocations are as they were.
    assert money(enrollment) == before
    assert list(Receipt.objects.values_list("pk", flat=True)) == [receipt.pk]
    assert (
        list(Allocation.objects.order_by("pk").values_list("pk", "charge_id", "amount"))
        == allocations
    )
    # The origin of the registration stays, and what it was is in the correction.
    assert PromotionDecision.objects.get(pk=origin.pk).method == origin.method
    row = corrected.corrections.get()
    assert (row.outcome, row.reason, row.reference, row.corrected_by) == (
        REPEAT,
        "قرار لجنة النتائج",
        LIST,
        registrar,
    )
    assert (row.from_semester_no, row.from_level_no, row.from_kind, row.from_academic_decision) == (
        3,
        2,
        TermRegistration.Kind.REGULAR,
        TermRegistration.Academic.PENDING_REVIEW,
    )
    assert (row.to_semester_no, row.to_level_no, row.to_kind, row.to_academic_decision) == (
        1,
        1,
        TermRegistration.Kind.REPEAT,
        TermRegistration.Academic.REPEAT,
    )
    event = AuditEvent.objects.get(action="students.registration.correct")
    assert event.object_id == str(moved.pk)
    assert event.data["correction_id"] == row.pk
    assert event.data["from"]["semester_no"] == 3
    assert event.data["to"]["semester_no"] == 1
    assert "من الفصل الدراسي 3 إلى 1" in event.summary
    # The settlement shows once: the same decision again corrects nothing.
    assert refusal(lambda: correct(registrar, moved, REPEAT)) == "NOTHING_TO_CORRECT"
    assert RegistrationCorrection.objects.count() == 1
    assert AuditEvent.objects.filter(action="students.registration.correct").count() == 1


@pytest.mark.django_db
def test_the_review_approves_the_move_and_takes_it_out_of_the_pending(
    registrar: User, moved: TermRegistration
) -> None:
    correct(registrar, moved, APPROVED)

    moved.refresh_from_db()
    assert (moved.semester_no, moved.kind, moved.academic_decision) == (
        3,
        TermRegistration.Kind.REGULAR,
        TermRegistration.Academic.APPROVED,
    )
    row = moved.corrections.get()
    assert (row.from_academic_decision, row.to_academic_decision) == (
        TermRegistration.Academic.PENDING_REVIEW,
        TermRegistration.Academic.APPROVED,
    )
    assert refusal(lambda: correct(registrar, moved, APPROVED)) == "NOTHING_TO_CORRECT"


@pytest.mark.django_db
def test_a_correction_corrected_again_keeps_both_rows_in_order(
    registrar: User, chief: User, moved: TermRegistration
) -> None:
    correct(registrar, moved, REPEAT)
    correct(chief, moved, APPROVED, reason="خطأ في الكشف", reference="كشف معدَّل")

    moved.refresh_from_db()
    assert (moved.semester_no, moved.level_no, moved.kind) == (3, 2, TermRegistration.Kind.REGULAR)
    assert list(moved.corrections.values_list("outcome", "from_semester_no", "to_semester_no")) == [
        (REPEAT, 3, 1),
        (APPROVED, 1, 3),
    ]


@pytest.mark.django_db
def test_approved_back_from_a_freeze_is_the_frozen_semester_again(
    registrar: User, registered: Enrollment, first_term: Term, this_year: AcademicYear
) -> None:
    """The developer's decision of 2026-12-02: the frozen semester is studied again."""
    StatusDecision.objects.create(
        enrollment=registered,
        kind=StatusDecision.Kind.FREEZE,
        state=StatusDecision.State.APPROVED,
        term=first_term,
        timing="before",
        reason="ظروف صحية",
        requested_by=registrar,
        approved_at=timezone.now(),
    )
    back = TermRegistration.objects.create(
        enrollment=registered,
        term=this_year.terms.get(half=Term.Half.FIRST),
        level_no=1,
        semester_no=1,
        academic_decision=TermRegistration.Academic.PENDING_REVIEW,
        created_by=registrar,
    )

    correct(registrar, back, APPROVED)

    back.refresh_from_db()
    assert (back.semester_no, back.academic_decision) == (1, TermRegistration.Academic.APPROVED)


# What is refused.


@pytest.mark.django_db
def test_the_outcome_reason_and_reference_are_required(
    registrar: User, moved: TermRegistration
) -> None:
    assert refusal(lambda: correct(registrar, moved, "promote")) == "OUTCOME_UNKNOWN"
    assert refusal(lambda: correct(registrar, moved, REPEAT, reason="  ")) == "REASON_REQUIRED"
    assert refusal(lambda: correct(registrar, moved, REPEAT, reference="")) == "REFERENCE_REQUIRED"
    assert not RegistrationCorrection.objects.exists()


@pytest.mark.django_db
def test_only_the_latest_registration_is_corrected(
    registrar: User, moved: TermRegistration, year: AcademicYear
) -> None:
    earlier = TermRegistration.objects.get(
        enrollment=moved.enrollment, term__year=year, term__half=Term.Half.SECOND
    )

    with pytest.raises(DomainError) as caught:
        correct(registrar, earlier, APPROVED)

    assert caught.value.code == "REGISTRATION_NOT_LATEST"
    assert caught.value.state["latest_registration_id"] == moved.pk


@pytest.mark.django_db
def test_a_first_registration_has_nothing_to_be_measured_on(
    registrar: User, registered: Enrollment
) -> None:
    only = registered.registrations.get()

    assert refusal(lambda: correct(registrar, only, APPROVED)) == "NOTHING_BEFORE"


@pytest.mark.django_db
def test_a_second_term_is_not_a_repeat_of_the_level(
    registrar: User, chief: User, registered: Enrollment, year: AcademicYear
) -> None:
    fees.promote_within_year(actor=chief, year_id=year.pk)
    second = TermRegistration.objects.get(enrollment=registered, term__half=Term.Half.SECOND)

    assert refusal(lambda: correct(registrar, second, REPEAT)) == "SEMESTER_TERM_MISMATCH"
    # Its move within the year is approved already, so approving it changes nothing.
    assert refusal(lambda: correct(registrar, second, APPROVED)) == "NOTHING_TO_CORRECT"


@pytest.mark.django_db
def test_approving_past_the_programs_last_semester_is_refused(
    registrar: User, moved: TermRegistration
) -> None:
    Program.objects.filter(pk=moved.enrollment.program_id).update(last_semester_no=2)

    assert refusal(lambda: correct(registrar, moved, APPROVED)) == "LAST_SEMESTER"


@pytest.mark.django_db
def test_a_closed_year_is_not_corrected(
    registrar: User, moved: TermRegistration, this_year: AcademicYear
) -> None:
    close_directly(this_year.pk)

    assert refusal(lambda: correct(registrar, moved, REPEAT)) == "YEAR_CLOSED"


@pytest.mark.django_db
def test_a_registrar_of_another_department_does_not_find_it(
    ba_registrar: User, moved: TermRegistration
) -> None:
    assert refusal(lambda: correct(ba_registrar, moved, REPEAT)) == "REGISTRATION_NOT_FOUND"
    moved.refresh_from_db()
    assert moved.semester_no == 3


# Through the API.


@pytest.mark.django_db
def test_the_endpoint_corrects_answers_with_the_file_and_refuses_it_sent_again(
    registrar: User, moved: TermRegistration, client_for: ClientFor
) -> None:
    client = client_for(registrar)
    body = {"outcome": "repeat", "reason": "قرار لجنة النتائج", "reference": LIST}

    done = client.post(url(moved), body, format="json")
    again = client.post(url(moved), body, format="json")

    assert done.status_code == 200, done.json()
    assert done.json()["id"] == moved.enrollment.student_id
    assert again.status_code == 409
    assert again.json()["code"] == "NOTHING_TO_CORRECT"
    assert RegistrationCorrection.objects.count() == 1


@pytest.mark.django_db
def test_the_endpoint_checks_the_outcome(
    registrar: User, moved: TermRegistration, client_for: ClientFor
) -> None:
    answer = client_for(registrar).post(
        url(moved), {"outcome": "promote", "reason": "س", "reference": "م"}, format="json"
    )

    assert answer.status_code == 400
    assert "outcome" in answer.json()["field_errors"]


@pytest.mark.django_db
def test_a_suspension_is_not_a_correction_and_is_never_taken_for_an_approval(
    registrar: User, moved: TermRegistration, client_for: ClientFor
) -> None:
    """An academic suspension has its own command, which cancels the registration.

    Sent here it was once read as "not a repeat", so the move was approved and
    a correction that said «تعليق أكاديمي» was kept for good.
    """
    students.correct_registration(
        actor=registrar,
        registration_id=moved.pk,
        outcome=REPEAT,
        reason="قرار لجنة النتائج",
        reference=LIST,
    )
    moved.refresh_from_db()
    was = (moved.semester_no, moved.kind, moved.academic_decision)

    assert refusal(lambda: correct(registrar, moved, "suspended")) == "OUTCOME_UNKNOWN"
    answer = client_for(registrar).post(
        url(moved), {"outcome": "suspended", "reason": "س", "reference": "م"}, format="json"
    )

    assert answer.status_code == 400
    assert "outcome" in answer.json()["field_errors"]
    moved.refresh_from_db()
    assert (moved.semester_no, moved.kind, moved.academic_decision) == was
    assert RegistrationCorrection.objects.count() == 1


# What the database keeps.


def _refused(action: Callable[[], Any]) -> bool:
    try:
        with transaction.atomic():
            action()
    except IntegrityError:
        return True
    return False


@pytest.mark.django_db
def test_the_database_never_changes_or_removes_a_correction(
    registrar: User, moved: TermRegistration
) -> None:
    correct(registrar, moved, REPEAT)
    rows = RegistrationCorrection.objects.filter(registration=moved)

    assert _refused(lambda: rows.update(reason="غير ذلك"))
    assert _refused(lambda: rows.delete())


@pytest.mark.django_db
def test_the_database_wants_a_reference_and_a_change(
    registrar: User, moved: TermRegistration
) -> None:
    same = {
        "registration": moved,
        "outcome": APPROVED,
        "from_level_no": 2,
        "from_semester_no": 3,
        "from_kind": "regular",
        "from_academic_decision": "pending_review",
        "to_level_no": 2,
        "to_semester_no": 3,
        "to_kind": "regular",
        "to_academic_decision": "approved",
        "reason": "سبب",
        "reference": LIST,
        "corrected_by": registrar,
    }

    assert not _refused(lambda: RegistrationCorrection.objects.create(**same))
    assert _refused(lambda: RegistrationCorrection.objects.create(**{**same, "reference": ""}))
    assert _refused(lambda: RegistrationCorrection.objects.create(**{**same, "reason": ""}))
    unchanged = {**same, "to_academic_decision": "pending_review"}
    assert _refused(lambda: RegistrationCorrection.objects.create(**unchanged))
