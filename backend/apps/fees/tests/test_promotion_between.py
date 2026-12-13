"""Between two years, students move from the even semester to the next odd one.

The plan: the registrar sees two ways. Direct promotion opens the registration
awaiting the academic review. Review first names the repeaters and the
academically suspended from an external list, then promotes the qualified.
The system reads the last even registration and proposes the next odd one,
checks the program's length, and stops the incomplete, the conflicting and
those at the last semester for review. A repeater stays at the level decided,
with a new registration in the year at the usual tuition and the new year's
registration fee. Paying ahead is not a registration.
"""

import threading
import time
from collections.abc import Callable
from datetime import timedelta
from decimal import Decimal
from typing import Any

import pytest
from django.db import IntegrityError, connection, transaction
from django.utils import timezone

from apps.access.models import Role
from apps.audit.models import AuditEvent
from apps.college import services as college
from apps.college.models import AcademicYear, Department, Program, Term
from apps.college.tests.closing import close_directly
from apps.fees import services
from apps.fees.models import Charge
from apps.fees.tests.conftest import set_fee
from apps.identity.models import User
from apps.kernel.errors import DomainError
from apps.payments.tests.paying import pay
from apps.permits import services as permits
from apps.students import services as students
from apps.students.models import Enrollment, PromotionDecision, TermRegistration
from apps.students.tests.conftest import admit, certificate, priced
from conftest import Assign, ClientFor, MakeUser

LIST = "كشف نتائج المستوى الأول ٢٠٢٦"
NEW_FEE = {"SDG": Decimal("200000.00"), "USD": Decimal("200.00")}


def register(registrar: User, enrollment: Enrollment, term: Term, semester_no: int) -> None:
    services.register_for_term(
        actor=registrar, enrollment_id=enrollment.pk, term_id=term.pk, semester_no=semester_no
    )


def student(
    registrar: User, program: Program, year: AcademicYear, n: int, **changes: Any
) -> Enrollment:
    return admit(
        registrar,
        program,
        year,
        id_document_no=f"P66000{n:02d}",
        name_ar=f"طالب تجريبي {n}",
        name_en=f"Test Student {n}",
        **changes,
    ).enrollments.get()


def refusal(action: Callable[[], Any]) -> str:
    with pytest.raises(DomainError) as caught:
        action()
    return caught.value.code


def run(
    chief: User, year: AcademicYear, mode: str = "direct", **lists: Any
) -> services.BetweenYears:
    return services.promote_between_years(actor=chief, year_id=year.pk, mode=mode, **lists)


def placed(enrollment: Enrollment, year: AcademicYear) -> TermRegistration:
    return TermRegistration.objects.get(enrollment=enrollment, term__year=year)


@pytest.fixture
def this_year(chief: User, year: AcademicYear) -> AcademicYear:
    """The year after the students' first, opened with a dearer registration fee."""
    return college.open_year(actor=chief, start_year=year.start_year + 1, registration_fee=NEW_FEE)


@pytest.fixture
def four(
    registrar: User, chief: User, program: Program, year: AcademicYear, fee: Any
) -> list[Enrollment]:
    """Four students who studied both terms of last year, semesters 1 and 2."""
    enrollments = [student(registrar, program, year, n) for n in (1, 2, 3, 4)]
    first = year.terms.get(half=Term.Half.FIRST)
    for enrollment in enrollments:
        register(registrar, enrollment, first, 1)
    services.promote_within_year(actor=chief, year_id=year.pk)
    return enrollments


def last_even(enrollment: Enrollment, year: AcademicYear) -> TermRegistration:
    return TermRegistration.objects.get(enrollment=enrollment, term__year=year, term__half=2)


# The preview.


@pytest.mark.django_db
def test_the_preview_proposes_the_next_odd_semester_and_the_repeat_and_changes_nothing(
    chief: User, four: list[Enrollment], year: AcademicYear, this_year: AcademicYear
) -> None:
    preview = services.between_years_preview(chief, this_year.pk)

    assert preview.source_year == year
    assert [row.source.enrollment_id for row in preview.moving] == [e.pk for e in four]
    assert {
        (row.source.semester_no, row.to_semester, row.repeat_semester) for row in preview.moving
    } == {(2, 3, 1)}
    assert (preview.excluded, preview.already) == ([], 0)
    assert not TermRegistration.objects.filter(term__year=this_year).exists()
    assert not AuditEvent.objects.filter(action="fees.promotion.between_years").exists()


# Direct promotion.


@pytest.mark.django_db
def test_a_student_whose_request_waits_for_payment_stays_behind_until_it_is_settled(
    chief: User,
    registrar: User,
    four: list[Enrollment],
    year: AcademicYear,
    this_year: AcademicYear,
) -> None:
    """A freeze asked for the last term of the old year, its permit not yet collected."""
    waiting = four[1]
    Term.objects.filter(year=year, half=Term.Half.SECOND).update(
        actual_start=timezone.localdate() + timedelta(days=10)
    )
    decision = permits.request_freeze(
        actor=registrar,
        enrollment_id=waiting.pk,
        term_id=year.terms.get(half=Term.Half.SECOND).pk,
        expires_on=timezone.localdate() + timedelta(days=7),
        reason="ظرف صحي",
        attempt_key="between-years-freeze-0001",
    )
    assert decision.state == "awaiting_payment"

    preview = services.between_years_preview(chief, this_year.pk)
    done = run(chief, this_year)

    for plan in (preview, done):
        assert [(row.source.enrollment_id, row.excluded) for row in plan.excluded] == [
            (waiting.pk, "DECISION_PENDING")
        ]
        assert waiting.pk not in [row.source.enrollment_id for row in plan.moving]
    assert not TermRegistration.objects.filter(enrollment=waiting, term__year=this_year).exists()

    permits.cancel_request(actor=registrar, decision_id=decision.pk, reason="عدل الطالب عن طلبه")
    after = run(chief, this_year)

    assert [row.source.enrollment_id for row in after.moving] == [waiting.pk]


@pytest.mark.django_db
def test_direct_promotion_opens_the_next_semester_awaiting_the_academic_review(
    chief: User, four: list[Enrollment], year: AcademicYear, this_year: AcademicYear
) -> None:
    done = run(chief, this_year)

    assert [row.source.enrollment_id for row in done.moving] == [e.pk for e in four]
    for enrollment in four:
        target = placed(enrollment, this_year)
        assert target.term.half == Term.Half.FIRST
        assert (target.semester_no, target.level_no) == (3, 2)
        assert target.kind == TermRegistration.Kind.REGULAR
        assert target.academic_decision == TermRegistration.Academic.PENDING_REVIEW
        assert target.payment_status == TermRegistration.Payment.UNREGISTERED
        decision = target.promoted_from
        assert decision.source == last_even(enrollment, year)
        assert decision.method == PromotionDecision.Method.BETWEEN_YEARS
        assert decision.decided_by == chief
    event = AuditEvent.objects.get(action="fees.promotion.between_years")
    assert event.data == {
        "mode": "direct",
        "reference": "",
        "source_year": year.name,
        "moved": [e.pk for e in four],
        "repeated": [],
        "suspended": [],
        "excluded": [],
        "already": 0,
    }


@pytest.mark.django_db
def test_the_new_year_charges_its_own_fee_and_last_years_debt_stays_in_its_term(
    chief: User, four: list[Enrollment], year: AcademicYear, this_year: AcademicYear
) -> None:
    owed_before = sorted(Charge.objects.filter(term__year=year).values_list("pk", "net", "paid"))

    run(chief, this_year)

    raised = Charge.objects.filter(enrollment=four[0], term__year=this_year)
    assert sorted((c.term.half, c.fee_type, c.net) for c in raised) == [
        (1, "registration", Decimal("100000.00")),
        (1, "tuition", Decimal("300000.00")),
        (2, "registration", Decimal("100000.00")),
        (2, "tuition", Decimal("300000.00")),
    ]
    assert (
        sorted(Charge.objects.filter(term__year=year).values_list("pk", "net", "paid"))
        == owed_before
    )


# Review first.


@pytest.mark.django_db
def test_review_first_repeats_suspends_and_moves_the_qualified_on_approved(
    chief: User, four: list[Enrollment], year: AcademicYear, this_year: AcademicYear
) -> None:
    repeater, stopped, *qualified = four

    done = run(
        chief,
        this_year,
        "review_first",
        repeat=[repeater.pk],
        suspended=[stopped.pk],
        reference=LIST,
    )

    again = placed(repeater, this_year)
    assert (again.semester_no, again.level_no) == (1, 1)
    assert again.kind == TermRegistration.Kind.REPEAT
    assert again.academic_decision == TermRegistration.Academic.REPEAT
    assert (again.promoted_from.method, again.promoted_from.reference) == ("repeat", LIST)
    assert (
        Charge.objects.filter(enrollment=repeater, term__year=this_year, fee_type="tuition").count()
        == 2
    )
    assert not TermRegistration.objects.filter(enrollment=stopped, term__year=this_year).exists()
    assert last_even(stopped, year).academic_decision == TermRegistration.Academic.SUSPENDED
    earlier = TermRegistration.objects.get(enrollment=stopped, term__year=year, term__half=1)
    assert earlier.academic_decision == TermRegistration.Academic.APPROVED
    assert not Charge.objects.filter(enrollment=stopped, term__year=this_year).exists()
    for enrollment in qualified:
        target = placed(enrollment, this_year)
        assert target.semester_no == 3
        assert target.academic_decision == TermRegistration.Academic.APPROVED
        assert target.promoted_from.reference == LIST
    assert [r.source.enrollment_id for r in done.repeating] == [repeater.pk]
    assert [r.source.enrollment_id for r in done.suspended] == [stopped.pk]
    assert [r.source.enrollment_id for r in done.moving] == [e.pk for e in qualified]
    event = AuditEvent.objects.get(action="fees.promotion.between_years")
    assert (event.data["mode"], event.data["reference"]) == ("review_first", LIST)
    assert (event.data["repeated"], event.data["suspended"]) == ([repeater.pk], [stopped.pk])


@pytest.mark.django_db
def test_a_repeater_moves_on_within_the_repeated_year_and_returns_to_the_level_after(
    chief: User,
    registrar: User,
    four: list[Enrollment],
    year: AcademicYear,
    this_year: AcademicYear,
) -> None:
    repeater = four[0]
    run(chief, this_year, "review_first", repeat=[repeater.pk], reference=LIST)

    services.promote_within_year(actor=chief, year_id=this_year.pk)

    second = TermRegistration.objects.get(enrollment=repeater, term__year=this_year, term__half=2)
    assert (second.semester_no, second.kind) == (2, TermRegistration.Kind.REGULAR)
    later = college.open_year(
        actor=chief, start_year=this_year.start_year + 1, registration_fee=NEW_FEE
    )
    run(chief, later)
    assert placed(repeater, later).semester_no == 3


# Who stays, and why.


@pytest.mark.django_db
def test_students_who_cannot_move_stay_with_the_reason(
    chief: User,
    registrar: User,
    program: Program,
    four: list[Enrollment],
    year: AcademicYear,
    this_year: AcademicYear,
) -> None:
    Enrollment.objects.filter(pk=four[0].pk).update(admin_status=Enrollment.Admin.FROZEN)
    lone = student(registrar, program, year, 9)
    register(registrar, lone, year.terms.get(half=1), 1)
    after = college.open_year(
        actor=chief, start_year=this_year.start_year + 1, registration_fee=NEW_FEE
    )
    register(registrar, four[1], after.terms.get(half=1), 3)

    preview = services.between_years_preview(chief, this_year.pk)
    done = run(chief, this_year)

    assert [row.source.enrollment_id for row in preview.moving] == [four[2].pk, four[3].pk]
    assert {row.source.enrollment_id: row.excluded for row in preview.excluded} == {
        four[0].pk: "ENROLLMENT_NOT_ACTIVE",
        four[1].pk: "REGISTRATION_CONFLICT",
        lone.pk: "NO_SECOND_TERM",
    }
    frozen = next(row for row in done.excluded if row.excluded == "ENROLLMENT_NOT_ACTIVE")
    assert frozen.reason == "الحالة «مجمَّد»."

    assert sorted((row.source.enrollment_id, row.excluded) for row in done.excluded) == sorted(
        [
            (four[0].pk, "ENROLLMENT_NOT_ACTIVE"),
            (four[1].pk, "REGISTRATION_CONFLICT"),
            (lone.pk, "NO_SECOND_TERM"),
        ]
    )
    assert [row.source.enrollment_id for row in done.moving] == [four[2].pk, four[3].pk]
    assert not TermRegistration.objects.filter(
        enrollment__in=[four[0], four[1], lone], term__year=this_year
    ).exists()


@pytest.mark.django_db
def test_the_last_semester_stays_for_review_unless_named_to_repeat(
    chief: User,
    registrar: User,
    it_department: Department,
    year: AcademicYear,
    this_year: AcademicYear,
    fee: Any,
) -> None:
    short = priced(it_department, year, chief, name="دبلوم قصير", last_semester_no=2)
    three = priced(it_department, year, chief, name="دبلوم بثلاثة فصول", last_semester_no=3)
    one, two = (student(registrar, short, year, n) for n in (5, 6))
    to_last = student(registrar, three, year, 7)
    for enrollment in (one, two, to_last):
        register(registrar, enrollment, year.terms.get(half=1), 1)
    services.promote_within_year(actor=chief, year_id=year.pk)

    preview = services.between_years_preview(chief, this_year.pk)
    done = run(chief, this_year, "review_first", repeat=[two.pk], reference=LIST)

    assert {row.excluded for row in preview.excluded} == {"LAST_SEMESTER"}
    assert [row.source.enrollment_id for row in done.excluded] == [one.pk]
    assert done.excluded[0].excluded == "LAST_SEMESTER"
    assert placed(two, this_year).semester_no == 1
    assert placed(to_last, this_year).semester_no == 3


@pytest.mark.django_db
def test_a_student_the_registration_refuses_stays_and_the_rest_move(
    chief: User,
    registrar: User,
    program: Program,
    year: AcademicYear,
    fee: Any,
) -> None:
    pounds = student(registrar, program, year, 7)
    dollars = student(
        registrar, program, year, 8, prior_certificate_type_id=certificate("foreign").pk
    )
    for enrollment in (pounds, dollars):
        register(registrar, enrollment, year.terms.get(half=1), 1)
    services.promote_within_year(actor=chief, year_id=year.pk)
    bare = AcademicYear.objects.create(start_year=year.start_year + 1, opened_by=chief)
    for half in Term.Half:
        Term.objects.create(year=bare, half=half)
    set_fee(bare, chief, {"SDG": Decimal("200000.00")})

    done = run(chief, bare)

    assert [row.source.enrollment_id for row in done.moving] == [pounds.pk]
    assert [(row.source.enrollment_id, row.excluded) for row in done.excluded] == [
        (dollars.pk, "REGISTRATION_FEE_NOT_SET")
    ]
    assert not TermRegistration.objects.filter(enrollment=dollars, term__year=bare).exists()
    assert not PromotionDecision.objects.filter(
        source__enrollment=dollars, target__term__year=bare
    ).exists()


# Run again.


@pytest.mark.django_db
def test_run_again_it_moves_only_who_is_left_and_accepts_the_same_lists(
    chief: User,
    registrar: User,
    program: Program,
    four: list[Enrollment],
    year: AcademicYear,
    this_year: AcademicYear,
) -> None:
    lists = {"repeat": [four[0].pk], "suspended": [four[1].pk], "reference": LIST}
    Enrollment.objects.filter(pk=four[3].pk).update(admin_status=Enrollment.Admin.FROZEN)
    run(chief, this_year, "review_first", **lists)
    Enrollment.objects.filter(pk=four[3].pk).update(admin_status=Enrollment.Admin.ACTIVE)

    again = run(chief, this_year, "review_first", **lists)

    assert [row.source.enrollment_id for row in again.moving] == [four[3].pk]
    assert (again.repeating, again.suspended, again.already) == ([], [], 2)
    assert [(row.source.enrollment_id, row.excluded) for row in again.excluded] == [
        (four[1].pk, "SUSPENDED_ACADEMIC")
    ]
    assert TermRegistration.objects.filter(term__year=this_year).count() == 3
    assert PromotionDecision.objects.filter(target__term__year=this_year).count() == 3


# What is refused before anyone moves.


@pytest.mark.django_db
def test_the_lists_are_checked_before_anyone_moves(
    chief: User,
    registrar: User,
    program: Program,
    four: list[Enrollment],
    year: AcademicYear,
    this_year: AcademicYear,
) -> None:
    stranger = student(registrar, program, year, 9)
    one = four[0].pk

    assert refusal(lambda: run(chief, this_year, "direct", repeat=[one])) == "LISTS_NEED_REVIEW"
    assert refusal(lambda: run(chief, this_year, "direct", suspended=[one])) == "LISTS_NEED_REVIEW"
    assert (
        refusal(lambda: run(chief, this_year, "review_first", repeat=[one])) == "REFERENCE_REQUIRED"
    )
    assert (
        refusal(lambda: run(chief, this_year, "review_first", reference="  "))
        == "REFERENCE_REQUIRED"
    )
    assert (
        refusal(
            lambda: run(
                chief, this_year, "review_first", repeat=[one], suspended=[one], reference=LIST
            )
        )
        == "IN_BOTH_LISTS"
    )
    assert (
        refusal(lambda: run(chief, this_year, "review_first", repeat=[stranger.pk], reference=LIST))
        == "NOT_IN_PREVIOUS_YEAR"
    )
    assert refusal(lambda: run(chief, this_year, "sideways")) == "MODE_UNKNOWN"
    assert refusal(lambda: run(chief, this_year, reference="م" * 201)) == "REFERENCE_TOO_LONG"
    assert not TermRegistration.objects.filter(term__year=this_year).exists()
    assert last_even(four[0], year).academic_decision == TermRegistration.Academic.APPROVED

    run(chief, this_year, reference="م" * 200)

    assert placed(four[0], this_year).promoted_from.reference == "م" * 200


@pytest.mark.django_db
def test_a_year_that_is_closed_unknown_or_has_none_before_is_not_moved_into(
    chief: User, four: list[Enrollment], year: AcademicYear, this_year: AcademicYear
) -> None:
    assert refusal(lambda: run(chief, year)) == "PREVIOUS_YEAR_NOT_FOUND"
    assert (
        refusal(lambda: services.between_years_preview(chief, year.pk)) == "PREVIOUS_YEAR_NOT_FOUND"
    )
    assert refusal(lambda: run(chief, AcademicYear(pk=999_999))) == "YEAR_NOT_FOUND"
    close_directly(this_year.pk)
    assert refusal(lambda: run(chief, this_year)) == "YEAR_CLOSED"
    assert refusal(lambda: services.between_years_preview(chief, this_year.pk)) == "YEAR_CLOSED"


@pytest.mark.django_db
def test_students_move_on_from_a_year_already_closed(
    chief: User, four: list[Enrollment], year: AcademicYear, this_year: AcademicYear
) -> None:
    # They paid something of the year, so the close does not suspend them
    # (payments/tests/test_financial_suspension.py: who paid nothing stays behind).
    pay(
        chief,
        Charge.objects.filter(enrollment__in=four, term__year=year, fee_type="registration"),
    )
    permits.close_year(actor=chief, year_id=year.pk, reference="محضر إقفال ٢٠٢٦")

    done = run(chief, this_year)

    assert len(done.moving) == 4
    waiting = permits.year_close_preview(chief, this_year.pk).pending_review
    assert sorted(row.enrollment_id for row in waiting) == sorted(e.pk for e in four)


def stopped(chief: User, *starts: int) -> None:
    for start in starts:
        college.record_year_not_studied(
            actor=chief, start_year=start, reason="توقف الدراسة بسبب الحرب", reference="قرار 1"
        )


@pytest.mark.django_db
def test_students_move_on_past_the_years_the_college_did_not_study_in(
    chief: User, four: list[Enrollment], year: AcademicYear
) -> None:
    pay(
        chief,
        Charge.objects.filter(enrollment__in=four, term__year=year, fee_type="registration"),
    )
    permits.close_year(actor=chief, year_id=year.pk, reference="محضر إقفال ٢٠٢٦")
    stopped(chief, year.start_year + 1, year.start_year + 2)
    back = college.open_year(actor=chief, start_year=year.start_year + 3, registration_fee=NEW_FEE)

    assert services.between_years_preview(chief, back.pk).source_year == year
    done = run(chief, back)

    assert len(done.moving) == 4
    assert {(placed(e, back).semester_no, placed(e, back).term.half) for e in four} == {(3, 1)}


@pytest.mark.django_db
def test_a_year_missing_among_the_ones_not_studied_is_not_moved_past(
    chief: User, four: list[Enrollment], year: AcademicYear
) -> None:
    permits.close_year(actor=chief, year_id=year.pk, reference="محضر إقفال ٢٠٢٦")
    stopped(chief, year.start_year + 2)
    back = college.open_year(actor=chief, start_year=year.start_year + 3, registration_fee=NEW_FEE)

    with pytest.raises(DomainError) as caught:
        run(chief, back)

    assert caught.value.code == "PREVIOUS_YEAR_NOT_FOUND"
    assert caught.value.state["missing_start_year"] == year.start_year + 1
    assert f"{year.start_year + 1}-{year.start_year + 2}" in caught.value.message
    assert not TermRegistration.objects.filter(term__year=back).exists()


@pytest.mark.django_db
def test_only_the_chief_registrar_moves_students_between_years(
    registrar: User, accountant: User, four: list[Enrollment], this_year: AcademicYear
) -> None:
    for actor in (registrar, accountant):
        with pytest.raises(DomainError) as moving:
            run(actor, this_year)
        with pytest.raises(DomainError) as previewing:
            services.between_years_preview(actor, this_year.pk)
        assert moving.value.code == previewing.value.code == "ROLE_REQUIRED"
    assert not TermRegistration.objects.filter(term__year=this_year).exists()


# A repeat registration on its own.


@pytest.mark.django_db
def test_a_repeat_goes_back_to_the_first_semester_of_the_latest_level_in_a_later_term(
    chief: User,
    registrar: User,
    program: Program,
    four: list[Enrollment],
    year: AcademicYear,
    this_year: AcademicYear,
) -> None:
    fresh = student(registrar, program, year, 9)
    first = this_year.terms.get(half=1)

    def repeat(enrollment: Enrollment, semester_no: int, term: Term = first) -> TermRegistration:
        return students.open_registration(
            actor=chief,
            enrollment_id=enrollment.pk,
            term_id=term.pk,
            semester_no=semester_no,
            kind=TermRegistration.Kind.REPEAT,
            academic=TermRegistration.Academic.REPEAT,
        )

    assert refusal(lambda: repeat(fresh, 1)) == "NOTHING_TO_REPEAT"
    assert refusal(lambda: repeat(four[0], 3)) == "REPEAT_NOT_SAME_LEVEL"
    assert refusal(lambda: repeat(four[0], 1, year.terms.get(half=1))) == "REGISTRATION_EXISTS"
    assert repeat(four[0], 1).level_no == 1


# At the same moment.


@pytest.mark.django_db(transaction=True)
def test_two_runs_at_once_move_each_student_once(
    chief: User, four: list[Enrollment], this_year: AcademicYear
) -> None:
    """The second run waits for the first to commit, then finds everyone moved."""
    held = threading.Event()
    outcomes: list[services.BetweenYears] = []

    def first() -> None:
        try:
            with transaction.atomic():
                outcomes.append(run(chief, this_year))
                held.set()
                time.sleep(0.5)
        finally:
            held.set()
            connection.close()

    def second() -> None:
        try:
            held.wait(timeout=10)
            outcomes.append(run(chief, this_year))
        finally:
            connection.close()

    threads = [threading.Thread(target=first), threading.Thread(target=second)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=30)

    assert [(len(o.moving), len(o.excluded), o.already) for o in outcomes] == [(4, 0, 0), (0, 0, 4)]
    assert TermRegistration.objects.filter(term__year=this_year).count() == 4


@pytest.mark.django_db(transaction=True)
def test_a_close_of_the_year_moved_into_waits_for_the_run_under_way(
    chief: User, four: list[Enrollment], this_year: AcademicYear
) -> None:
    held = threading.Event()
    outcomes: list[str] = []

    def move() -> None:
        try:
            with transaction.atomic():
                run(chief, this_year)
                outcomes.append("moved")
                held.set()
                time.sleep(0.5)
        finally:
            held.set()
            connection.close()

    def close() -> None:
        try:
            held.wait(timeout=10)
            permits.close_year(actor=chief, year_id=this_year.pk, reference="محضر")
            outcomes.append("closed")
        finally:
            connection.close()

    threads = [threading.Thread(target=move), threading.Thread(target=close)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=30)

    assert outcomes == ["moved", "closed"]
    assert TermRegistration.objects.filter(term__year=this_year).count() == 4


# Through the API.


@pytest.mark.django_db
def test_the_endpoint_previews_then_moves(
    chief: User, four: list[Enrollment], this_year: AcademicYear, client_for: ClientFor
) -> None:
    client = client_for(chief)
    url = f"/api/v1/college/years/{this_year.pk}/promotion-between/"

    preview = client.get(url)
    bad = client.post(url, {"mode": "sideways"}, format="json")
    done = client.post(
        url,
        {
            "mode": "review_first",
            "repeat": [four[0].pk],
            "suspended": [four[1].pk],
            "reference": LIST,
        },
        format="json",
    )

    assert preview.status_code == 200, preview.content
    body = preview.json()
    assert body["source_year_name"] == "2026-2027"
    assert body["mode"] == ""
    assert [
        (r["from_semester"], r["to_semester"], r["repeat_semester"]) for r in body["moves"]
    ] == [(2, 3, 1)] * 4
    assert body["moves"][0]["registration"] is None
    assert bad.status_code == 400
    assert done.status_code == 200, done.content
    result = done.json()
    assert result["mode"] == "review_first"
    assert [r["registration"]["semester_no"] for r in result["moves"]] == [3, 3]
    assert result["repeats"][0]["registration"]["semester_no"] == 1
    assert result["suspended"][0]["enrollment_id"] == four[1].pk
    assert client.get(url).json()["already"] == 3


@pytest.mark.django_db
def test_the_endpoint_refuses_a_registrar(
    assign: Assign,
    make_user: MakeUser,
    it_department: Department,
    four: list[Enrollment],
    this_year: AcademicYear,
    client_for: ClientFor,
) -> None:
    clerk = make_user("مسجل")
    assign(clerk, Role.REGISTRAR, it_department)

    response = client_for(clerk).post(
        f"/api/v1/college/years/{this_year.pk}/promotion-between/",
        {"mode": "direct"},
        format="json",
    )

    assert response.status_code == 403
    assert response.json()["code"] == "ROLE_REQUIRED"


# What the database refuses on its own.


def _refused(action: Callable[[], Any]) -> bool:
    try:
        with transaction.atomic():
            action()
    except IntegrityError:
        return True
    return False


@pytest.mark.django_db
def test_the_database_keeps_a_repeat_registration_a_repeaters(
    chief: User, four: list[Enrollment], year: AcademicYear
) -> None:
    rows = TermRegistration.objects.filter(pk=last_even(four[0], year).pk)

    assert _refused(lambda: rows.update(kind="repeat"))
    assert _refused(lambda: rows.update(academic_decision="repeat"))
    rows.update(kind="repeat", academic_decision="repeat")
    assert _refused(lambda: rows.update(academic_decision="approved"))


@pytest.mark.django_db
def test_the_database_keeps_each_method_to_what_it_means(
    chief: User,
    registrar: User,
    four: list[Enrollment],
    year: AcademicYear,
    this_year: AcademicYear,
) -> None:
    first_this = this_year.terms.get(half=1)
    second_this = this_year.terms.get(half=2)
    source = last_even(four[0], year)
    odd_last = TermRegistration.objects.get(enrollment=four[0], term__year=year, term__half=1)

    def target(
        semester_no: int, kind: str = "regular", term: Term = first_this
    ) -> TermRegistration:
        return TermRegistration.objects.create(
            enrollment=four[0],
            term=term,
            level_no=(semester_no + 1) // 2,
            semester_no=semester_no,
            kind=kind,
            academic_decision="repeat" if kind == "repeat" else "approved",
            created_by=chief,
        )

    def decide(source_row: TermRegistration, target_row: TermRegistration, method: str) -> None:
        PromotionDecision.objects.create(
            source=source_row, target=target_row, method=method, decided_by=chief
        )

    def attempt(
        semester_no: int,
        method: str,
        *,
        kind: str = "regular",
        term: Term = first_this,
        source_row: TermRegistration = source,
    ) -> bool:
        def write() -> None:
            decide(source_row, target(semester_no, kind, term), method)

        return _refused(write)

    # Between years: the second term to the next year's first, a semester on, regular.
    assert attempt(4, "between_years")
    assert attempt(3, "between_years", kind="repeat")
    assert attempt(3, "between_years", term=second_this)
    assert attempt(2, "between_years", source_row=odd_last)
    # Repeat: the next year's first term, the same level, a repeat registration.
    assert attempt(3, "repeat", kind="repeat")
    assert attempt(1, "repeat")
    assert attempt(1, "repeat", kind="repeat", source_row=odd_last)
    # Within the year: never across years.
    assert attempt(3, "within_year")
    assert attempt(2, "within_year", term=second_this, source_row=odd_last)
    # What each means is accepted.
    assert not attempt(3, "between_years")
