"""Past terms an old student did not study are taken back (2026-12-14).

A list of old students wrote every term the college studied since their study began.
On the college's server that put a whole cohort at the end of its program, so nobody
could be registered, and it put whoever had stopped on their own ahead of where they
stand. The correction cancels the latest past terms, with a row that says why, and the
student is then registered in the semester they study now.
"""

from decimal import Decimal
from typing import Any

import pytest
from django.db import IntegrityError, transaction

from apps.audit.models import AuditEvent
from apps.college.models import AcademicYear, Department, Program, Term
from apps.college.tests.closing import closed_year
from apps.fees import services as fees
from apps.fees.models import Charge
from apps.fees.tests.conftest import fee, first_term  # noqa: F401 - shared with the fees tests
from apps.identity.models import User
from apps.kernel.errors import Conflict, DomainError, InvalidInput, InvalidState, NotAllowed
from apps.students import services
from apps.students.models import Enrollment, RegistrationCorrection, TermRegistration
from apps.students.tests.conftest import certificate
from conftest import Assign, ClientFor, MakeUser

D = Decimal
WHY = "توقف عن الدراسة عامين"
REFERENCE = "كشف شؤون الطلاب 12"


@pytest.fixture
def eight(registrar: User, chief: User, program: Program, year: AcademicYear) -> Enrollment:
    """An old student of a list whose four closed years gave all eight semesters."""
    past = {start: closed_year(chief, start) for start in (2022, 2023, 2024, 2025)}
    student = services.open_listed_old_file(
        actor=registrar,
        program_id=program.pk,
        admission_year_id=past[2022].pk,
        study_start_year_id=past[2022].pk,
        name_ar="خالد عمر الأمين",
        university_no="U-2022-0007",
        prior_certificate_type_id=certificate("sudanese").pk,
        tuition_annual=D("450000.00"),
    )
    return Enrollment.objects.get(student=student)


def correct(actor: User, enrollment: Enrollment, semester: int, **changes: Any) -> Enrollment:
    given: dict[str, Any] = {"reason": WHY, "reference": REFERENCE, **changes}
    return services.correct_past_terms(
        actor=actor, enrollment_id=enrollment.pk, current_semester=semester, **given
    )


def refused(actor: User, enrollment: Enrollment, semester: int, **changes: Any) -> DomainError:
    with pytest.raises(DomainError) as caught:
        correct(actor, enrollment, semester, **changes)
    return caught.value


def standing(enrollment: Enrollment) -> list[tuple[int, str]]:
    return [
        (row.semester_no, row.academic_decision)
        for row in TermRegistration.objects.filter(enrollment=enrollment).order_by("semester_no")
    ]


@pytest.mark.django_db
def test_the_terms_from_the_current_semester_on_are_cancelled_and_stay_on_record(
    registrar: User, eight: Enrollment
) -> None:
    assert [semester for semester, _ in standing(eight)] == [1, 2, 3, 4, 5, 6, 7, 8]

    correct(registrar, eight, 6)

    assert standing(eight) == [
        *[(n, "approved") for n in (1, 2, 3, 4, 5)],
        *[(n, "cancelled") for n in (6, 7, 8)],
    ]
    rows = list(RegistrationCorrection.objects.order_by("from_semester_no"))
    assert [
        (r.outcome, r.from_semester_no, r.from_academic_decision, r.to_academic_decision)
        for r in rows
    ] == [("history", n, "approved", "cancelled") for n in (6, 7, 8)]
    assert {(r.reason, r.reference, r.corrected_by) for r in rows} == {(WHY, REFERENCE, registrar)}
    event = AuditEvent.objects.get(action=services.CORRECT_HISTORY)
    assert (event.actor, event.data["current_semester"], event.data["kept"]) == (registrar, 6, 5)
    assert [item["semester_no"] for item in event.data["cancelled"]] == [6, 7, 8]
    assert not Charge.objects.exists()


@pytest.mark.django_db
def test_the_student_is_then_registered_in_the_current_semester_and_no_other(
    registrar: User,
    chief: User,
    eight: Enrollment,
    year: AcademicYear,
    first_term: Term,  # noqa: F811 - the fixture
) -> None:
    # Before: eight terms of eight, so nothing follows.
    with pytest.raises(DomainError) as caught:
        fees.register_for_term(
            actor=registrar, enrollment_id=eight.pk, term_id=first_term.pk, semester_no=7
        )
    assert caught.value.code == "SEMESTER_NOT_NEXT"

    correct(registrar, eight, 7)

    with pytest.raises(DomainError) as caught:
        fees.register_for_term(
            actor=registrar, enrollment_id=eight.pk, term_id=first_term.pk, semester_no=5
        )
    assert caught.value.code == "SEMESTER_NOT_NEXT"
    fees.register_for_term(
        actor=registrar, enrollment_id=eight.pk, term_id=first_term.pk, semester_no=7
    )
    registration = TermRegistration.objects.get(enrollment=eight, term=first_term)
    assert (registration.semester_no, registration.kind) == (7, "regular")
    assert Charge.objects.filter(enrollment=eight, term=first_term).count() == 2
    # Registered, the past is no longer corrected from here.
    error = refused(registrar, eight, 5)
    assert (type(error), error.code) == (InvalidState, "REGISTERED_SINCE")


@pytest.mark.django_db
def test_sent_twice_the_second_is_told_there_is_nothing_to_correct(
    registrar: User, eight: Enrollment
) -> None:
    correct(registrar, eight, 6)

    again = refused(registrar, eight, 6)

    assert (type(again), again.code) == (Conflict, "NOTHING_TO_CORRECT")
    assert RegistrationCorrection.objects.count() == 3
    assert AuditEvent.objects.filter(action=services.CORRECT_HISTORY).count() == 1
    # A second correction may go further back, and takes only what is still standing.
    correct(registrar, eight, 4)
    assert RegistrationCorrection.objects.count() == 5
    assert [n for n, decision in standing(eight) if decision == "approved"] == [1, 2, 3]


@pytest.mark.django_db
def test_a_later_semester_gives_back_what_a_correction_took_and_no_more(
    registrar: User,
    eight: Enrollment,
    first_term: Term,  # noqa: F811 - the fixture
) -> None:
    correct(registrar, eight, 6)  # one too many: the student stands at the seventh

    correct(registrar, eight, 7, reason="أتمّ الفصل السادس", reference="كشف 13")

    assert standing(eight) == [
        *[(n, "approved") for n in (1, 2, 3, 4, 5, 6)],
        *[(n, "cancelled") for n in (7, 8)],
    ]
    back = RegistrationCorrection.objects.get(to_academic_decision="approved")
    assert (back.outcome, back.from_semester_no, back.from_academic_decision, back.reason) == (
        "history",
        6,
        "cancelled",
        "أتمّ الفصل السادس",
    )
    assert RegistrationCorrection.objects.count() == 4
    event = AuditEvent.objects.filter(action=services.CORRECT_HISTORY).latest("pk")
    assert [item["semester_no"] for item in event.data["restored"]] == [6]
    assert event.data["cancelled"] == []
    fees.register_for_term(
        actor=registrar, enrollment_id=eight.pk, term_id=first_term.pk, semester_no=7
    )


@pytest.mark.django_db
def test_it_adds_no_term_the_list_never_wrote(
    registrar: User, chief: User, program: Program, year: AcademicYear
) -> None:
    past = {start: closed_year(chief, start) for start in (2024, 2025)}
    student = services.open_listed_old_file(
        actor=registrar,
        program_id=program.pk,
        admission_year_id=past[2024].pk,
        study_start_year_id=past[2024].pk,
        name_ar="سارة عمر الأمين",
        university_no="U-2024-0009",
        prior_certificate_type_id=certificate("sudanese").pk,
        tuition_annual=D("450000.00"),
    )
    four = Enrollment.objects.get(student=student)
    correct(registrar, four, 3)

    # Back to the fifth is what the list wrote; the sixth would need a term it did not.
    error = refused(registrar, four, 6)

    assert (type(error), error.code) == (InvalidState, "SEMESTER_AHEAD_OF_HISTORY")
    assert error.state["latest_semester_no"] == 2
    assert RegistrationCorrection.objects.count() == 2
    correct(registrar, four, 5)
    assert [n for n, decision in standing(four) if decision == "approved"] == [1, 2, 3, 4]


@pytest.mark.django_db
def test_a_term_cancelled_any_other_way_is_not_given_back(
    registrar: User, eight: Enrollment
) -> None:
    correct(registrar, eight, 6)
    # As an academic suspension would leave it: cancelled, by a correction of another kind.
    sixth = TermRegistration.objects.get(enrollment=eight, semester_no=6)
    RegistrationCorrection.objects.create(
        registration=sixth,
        outcome=RegistrationCorrection.Outcome.SUSPENDED,
        from_level_no=3,
        from_semester_no=6,
        from_kind=sixth.kind,
        from_academic_decision="approved",
        to_level_no=3,
        to_semester_no=6,
        to_kind=sixth.kind,
        to_academic_decision="cancelled",
        reason="قرار",
        reference="كشف",
        corrected_by=registrar,
    )

    error = refused(registrar, eight, 7)

    assert (type(error), error.code) == (InvalidState, "SEMESTER_AHEAD_OF_HISTORY")
    assert [n for n, decision in standing(eight) if decision == "approved"] == [1, 2, 3, 4, 5]


@pytest.mark.django_db
def test_back_to_the_first_semester_cancels_every_past_term(
    registrar: User,
    eight: Enrollment,
    first_term: Term,  # noqa: F811 - the fixture
) -> None:
    correct(registrar, eight, 1)

    assert {decision for _, decision in standing(eight)} == {"cancelled"}
    fees.register_for_term(
        actor=registrar, enrollment_id=eight.pk, term_id=first_term.pk, semester_no=1
    )


@pytest.mark.django_db
@pytest.mark.parametrize(
    ("semester", "changes", "kind", "code"),
    [
        (0, {}, InvalidInput, "SEMESTER_OUT_OF_RANGE"),
        (9, {}, InvalidInput, "SEMESTER_OUT_OF_RANGE"),
        (6, {"reason": "  "}, InvalidInput, "REASON_REQUIRED"),
        (6, {"reference": ""}, InvalidInput, "REFERENCE_REQUIRED"),
        (6, {"reason": "س" * 301}, InvalidInput, "REASON_TOO_LONG"),
        (6, {"reference": "م" * 201}, InvalidInput, "REFERENCE_TOO_LONG"),
    ],
)
def test_it_needs_a_semester_of_the_program_a_reason_and_a_reference(
    registrar: User,
    eight: Enrollment,
    semester: int,
    changes: dict[str, Any],
    kind: type,
    code: str,
) -> None:
    error = refused(registrar, eight, semester, **changes)
    assert (type(error), error.code) == (kind, code)
    assert not RegistrationCorrection.objects.exists()


@pytest.mark.django_db
def test_a_registrar_of_another_department_and_a_reader_correct_nothing(
    eight: Enrollment,
    make_user: MakeUser,
    assign: Assign,
    business_department: Department,
) -> None:
    from apps.access.models import Role

    other = make_user("مسجل قسم آخر")
    assign(other, Role.REGISTRAR, department=business_department)
    error = refused(other, eight, 6)
    assert (type(error), error.code) == (InvalidState, "ENROLLMENT_NOT_FOUND")
    assert isinstance(refused(make_user("بلا دور"), eight, 6), NotAllowed)
    assert not RegistrationCorrection.objects.exists()


@pytest.mark.django_db
def test_a_correction_row_is_never_changed_or_removed(registrar: User, eight: Enrollment) -> None:
    correct(registrar, eight, 6)
    with pytest.raises(IntegrityError), transaction.atomic():
        RegistrationCorrection.objects.filter(outcome="history").update(reason="آخر")
    with pytest.raises(IntegrityError), transaction.atomic():
        RegistrationCorrection.objects.filter(outcome="history").delete()


@pytest.mark.django_db
def test_over_http(client_for: ClientFor, registrar: User, eight: Enrollment) -> None:
    url = f"/api/v1/students/enrollments/{eight.pk}/past-terms/correct/"
    given = {"current_semester": 6, "reason": WHY, "reference": REFERENCE}

    answer = client_for(registrar).post(url, given, format="json")

    assert answer.status_code == 200
    assert answer.json()["id"] == eight.student_id
    again = client_for(registrar).post(url, given, format="json")
    assert (again.status_code, again.json()["code"]) == (409, "NOTHING_TO_CORRECT")
    blank = client_for(registrar).post(url, {**given, "reason": ""}, format="json")
    assert blank.status_code == 400
