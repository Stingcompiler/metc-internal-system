"""An old student's file opened from a line of a list (2026-12-11).

The college's lists hold a name and a university number. What makes a listed
student an old one is the year their study began, chosen for the whole list:
the terms of the closed years since are written as their history, with nothing
due, and the student is registered later from the file, in the semester after.
"""

from decimal import Decimal
from typing import Any

import pytest

from apps.audit.models import AuditEvent
from apps.college.models import AcademicYear, Department, Program, Term
from apps.college.tests.closing import closed_year
from apps.fees import services as fees
from apps.fees.models import Charge
from apps.fees.tests.conftest import fee, first_term  # noqa: F401 - shared with the fees tests
from apps.identity.models import User
from apps.kernel.errors import Conflict, DomainError, InvalidInput, InvalidState, NotAllowed
from apps.students import services
from apps.students.models import Enrollment, Student, TermRegistration
from apps.students.tests.conftest import certificate, priced
from apps.students.tests.test_incomplete_file import rest

D = Decimal


@pytest.fixture
def past(chief: User) -> dict[int, AcademicYear]:
    """Two years the college closed before the system: 2024-2025 and 2025-2026."""
    return {start: closed_year(chief, start) for start in (2024, 2025)}


def listed(program: Program, past: dict[int, AcademicYear], **changes: Any) -> dict[str, Any]:
    first = past[min(past)]
    base: dict[str, Any] = {
        "program_id": program.pk,
        "admission_year_id": first.pk,
        "study_start_year_id": first.pk,
        "name_ar": "خالد عمر الأمين",
        "university_no": "U-2024-0007",
        "prior_certificate_type_id": certificate("sudanese").pk,
        "tuition_annual": D("450000.00"),
    }
    return {**base, **changes}


def refused(actor: User, **given: Any) -> DomainError:
    with pytest.raises(DomainError) as caught:
        services.open_listed_old_file(actor=actor, **given)
    return caught.value


@pytest.mark.django_db
def test_the_file_opens_incomplete_with_every_term_since_the_study_began_and_nothing_due(
    registrar: User, program: Program, year: AcademicYear, past: dict[int, AcademicYear]
) -> None:
    student = services.open_listed_old_file(actor=registrar, **listed(program, past))

    assert (student.system_no, student.name_ar, student.university_no) == (
        "IT-00001",
        "خالد عمر الأمين",
        "U-2024-0007",
    )
    assert (student.incomplete, student.birth_date, student.id_document_no) == (True, None, "")
    enrollment = Enrollment.objects.get(student=student)
    assert (enrollment.admission_year, enrollment.study_start_year) == (past[2024], past[2024])
    assert (enrollment.currency_id, enrollment.tuition_annual_net) == ("SDG", D("450000.00"))
    assert enrollment.admin_status == Enrollment.Admin.ACTIVE
    history = [
        (row.term.year.start_year, row.term.half, row.semester_no, row.level_no, row.kind)
        for row in TermRegistration.objects.filter(enrollment=enrollment)
        .select_related("term__year")
        .order_by("semester_no")
    ]
    historical = TermRegistration.Kind.HISTORICAL
    assert history == [
        (2024, 1, 1, 1, historical),
        (2024, 2, 2, 1, historical),
        (2025, 1, 3, 2, historical),
        (2025, 2, 4, 2, historical),
    ]
    # The years before the system cost nothing, and no term of the open year is registered.
    assert not Charge.objects.exists()
    assert not TermRegistration.objects.filter(term__year=year).exists()
    event = AuditEvent.objects.get(action=services.LISTED_OLD)
    assert (event.actor, event.data["incomplete"]) == (registrar, True)
    assert event.data["study_start_year"] == "2024-2025"
    assert len(event.data["terms"]) == 4


@pytest.mark.django_db
def test_the_registrar_registers_the_student_later_in_the_semester_after_the_last(
    registrar: User,
    program: Program,
    year: AcademicYear,
    first_term: Term,  # noqa: F811 - the fixture
    past: dict[int, AcademicYear],
) -> None:
    student = services.open_listed_old_file(actor=registrar, **listed(program, past))
    enrollment = Enrollment.objects.get(student=student)

    # Four terms were studied, so the fifth semester is the only one that follows.
    with pytest.raises(DomainError) as caught:
        fees.register_for_term(
            actor=registrar, enrollment_id=enrollment.pk, term_id=first_term.pk, semester_no=1
        )
    assert caught.value.code == "SEMESTER_NOT_NEXT"

    fees.register_for_term(
        actor=registrar, enrollment_id=enrollment.pk, term_id=first_term.pk, semester_no=5
    )

    registration = TermRegistration.objects.get(enrollment=enrollment, term=first_term)
    assert (registration.semester_no, registration.level_no) == (5, 3)
    owed = {
        charge.fee_type: (charge.net, charge.paid)
        for charge in Charge.objects.filter(enrollment=enrollment, term=first_term)
    }
    # The tuition typed for the list, and nothing paid.
    assert owed == {
        "tuition": (D("225000.00"), D("0.00")),
        "registration": (D("50000.00"), D("0.00")),
    }


@pytest.mark.django_db
def test_a_study_that_began_after_the_admission_has_the_terms_since_it_began(
    registrar: User, program: Program, year: AcademicYear, past: dict[int, AcademicYear]
) -> None:
    student = services.open_listed_old_file(
        actor=registrar, **listed(program, past, study_start_year_id=past[2025].pk)
    )

    enrollment = Enrollment.objects.get(student=student)
    assert (enrollment.admission_year, enrollment.study_start_year) == (past[2024], past[2025])
    assert sorted(
        TermRegistration.objects.filter(enrollment=enrollment).values_list(
            "term__year__start_year", "semester_no"
        )
    ) == [(2025, 1), (2025, 2)]


@pytest.mark.django_db
def test_a_study_that_begins_in_an_open_year_is_a_new_students(
    registrar: User, program: Program, year: AcademicYear, past: dict[int, AcademicYear]
) -> None:
    error = refused(
        registrar, **listed(program, past, admission_year_id=year.pk, study_start_year_id=year.pk)
    )

    assert isinstance(error, InvalidState)
    assert error.code == "STUDY_START_YEAR_NOT_CLOSED"
    assert not Student.objects.exists()


@pytest.mark.django_db
def test_a_past_year_still_open_refuses_the_file_though_later_years_are_closed(
    registrar: User,
    chief: User,
    program: Program,
    year: AcademicYear,
    past: dict[int, AcademicYear],
) -> None:
    # Opened by the chief registrar and not closed yet: its terms are no history to write,
    # and a history that began a year late would put every student a level behind.
    unclosed = AcademicYear.objects.create(start_year=2023, opened_by=chief)
    for half in Term.Half:
        Term.objects.create(year=unclosed, half=half)

    error = refused(
        registrar,
        **listed(program, past, admission_year_id=unclosed.pk, study_start_year_id=unclosed.pk),
    )

    assert isinstance(error, InvalidState)
    assert error.code == "STUDY_START_YEAR_NOT_CLOSED"
    assert not Student.objects.exists()
    assert not TermRegistration.objects.exists()


@pytest.mark.django_db
def test_a_year_the_system_does_not_hold_between_the_closed_ones_refuses_the_file(
    registrar: User, chief: User, program: Program, year: AcademicYear
) -> None:
    held = {start: closed_year(chief, start) for start in (2022, 2023, 2025)}

    error = refused(registrar, **listed(program, held))

    assert isinstance(error, InvalidState)
    assert (error.code, error.state["start_years"]) == ("PAST_YEARS_MISSING", [2024])
    assert "2024-2025" in error.message
    assert not Student.objects.exists()


@pytest.mark.django_db
def test_years_the_system_does_not_hold_before_the_open_year_refuse_the_file(
    registrar: User, chief: User, program: Program, year: AcademicYear
) -> None:
    # Found on the college's server on 2026-12-11: one closed year long before the open
    # one. The years between were never studied in the system, so a history of that one
    # year would put every student years behind where they stand.
    held = {2023: closed_year(chief, 2023)}

    error = refused(registrar, **listed(program, held))

    assert isinstance(error, InvalidState)
    assert (error.code, error.state["start_years"]) == ("PAST_YEARS_MISSING", [2024, 2025])
    assert "2024-2025" in error.message
    assert "2025-2026" in error.message
    assert not Student.objects.exists()
    assert not TermRegistration.objects.exists()


def not_studied(chief: User, *starts: int) -> None:
    from apps.college import services as college

    for start in starts:
        college.record_year_not_studied(
            actor=chief, start_year=start, reason="توقف الدراسة بسبب الحرب", reference="قرار 1"
        )


@pytest.mark.django_db
def test_years_the_college_did_not_study_in_hold_the_history_and_add_no_term(
    registrar: User,
    chief: User,
    program: Program,
    year: AcademicYear,
    first_term: Term,  # noqa: F811 - the fixture
) -> None:
    # The war stopped the college after 2022-2023; it opened again in 2026-2027.
    held = {start: closed_year(chief, start) for start in (2021, 2022)}
    not_studied(chief, 2023, 2024, 2025)

    student = services.open_listed_old_file(actor=registrar, **listed(program, held))

    enrollment = Enrollment.objects.get(student=student)
    history = [
        (row.term.year.start_year, row.term.half, row.semester_no)
        for row in TermRegistration.objects.filter(enrollment=enrollment)
        .select_related("term__year")
        .order_by("semester_no")
    ]
    assert history == [(2021, 1, 1), (2021, 2, 2), (2022, 1, 3), (2022, 2, 4)]
    # Back after the stop, in the semester after the last one studied.
    fees.register_for_term(
        actor=registrar, enrollment_id=enrollment.pk, term_id=first_term.pk, semester_no=5
    )
    assert TermRegistration.objects.get(enrollment=enrollment, term=first_term).semester_no == 5


@pytest.mark.django_db
def test_a_study_cannot_begin_in_a_year_the_college_did_not_study_in(
    registrar: User, chief: User, program: Program, year: AcademicYear
) -> None:
    held = {2022: closed_year(chief, 2022)}
    not_studied(chief, 2023, 2024, 2025)
    stopped = AcademicYear.objects.get(start_year=2023)

    error = refused(registrar, **listed(program, held, study_start_year_id=stopped.pk))

    assert (type(error), error.code) == (InvalidState, "STUDY_START_YEAR_NOT_STUDIED")
    assert "2023-2024" in error.message
    assert not Student.objects.exists()


@pytest.mark.django_db
def test_no_registration_is_written_in_a_year_without_study_by_any_query(
    registrar: User, chief: User, program: Program, year: AcademicYear
) -> None:
    from django.db import IntegrityError, transaction

    held = {start: closed_year(chief, start) for start in (2024, 2025)}
    student = services.open_listed_old_file(actor=registrar, **listed(program, held))
    not_studied(chief, 2023)
    stopped = Term.objects.get(year__start_year=2023, half=1)
    row = TermRegistration.objects.filter(enrollment__student=student).first()
    assert row is not None

    with pytest.raises(IntegrityError), transaction.atomic():
        TermRegistration.objects.filter(pk=row.pk).update(term=stopped)
    row.pk = None
    row.term = stopped
    with pytest.raises(IntegrityError), transaction.atomic():
        row.save()


@pytest.mark.django_db
def test_a_second_open_year_after_the_first_asks_for_no_more_past_years(
    registrar: User,
    chief: User,
    program: Program,
    year: AcademicYear,
    past: dict[int, AcademicYear],
) -> None:
    # The college opens next year before closing this one: the history still ends
    # at the year before the earliest open one.
    AcademicYear.objects.create(start_year=2027, opened_by=chief)

    student = services.open_listed_old_file(actor=registrar, **listed(program, past))

    assert TermRegistration.objects.filter(enrollment__student=student).count() == 4


@pytest.mark.django_db
def test_more_terms_since_the_study_began_than_the_program_has_is_refused(
    registrar: User,
    chief: User,
    it_department: Department,
    year: AcademicYear,
    past: dict[int, AcademicYear],
) -> None:
    diploma = priced(it_department, year, chief, name="دبلوم الشبكات", last_semester_no=2)

    error = refused(registrar, **listed(diploma, past))

    assert isinstance(error, InvalidState)
    assert error.code == "STUDY_LONGER_THAN_PROGRAM"
    assert (error.state["past_terms"], error.state["last_semester_no"]) == (4, 2)
    assert not Student.objects.exists()


@pytest.mark.django_db
def test_a_study_cannot_begin_before_the_admission(
    registrar: User, program: Program, year: AcademicYear, past: dict[int, AcademicYear]
) -> None:
    error = refused(
        registrar,
        **listed(program, past, admission_year_id=past[2025].pk, study_start_year_id=past[2024].pk),
    )

    assert isinstance(error, InvalidInput)
    assert error.code == "STUDY_BEFORE_ADMISSION"
    assert not Student.objects.exists()


@pytest.mark.django_db
@pytest.mark.parametrize(
    ("changes", "code"),
    [
        ({"name_ar": "  "}, "NAME_REQUIRED"),
        ({"university_no": ""}, "UNIVERSITY_NO_REQUIRED"),
        ({"tuition_annual": D("0")}, "TUITION_NOT_POSITIVE"),
    ],
)
def test_a_line_without_a_name_a_number_or_a_tuition_opens_nothing(
    registrar: User,
    program: Program,
    year: AcademicYear,
    past: dict[int, AcademicYear],
    changes: dict[str, Any],
    code: str,
) -> None:
    assert refused(registrar, **listed(program, past, **changes)).code == code
    assert not Student.objects.exists()


@pytest.mark.django_db
def test_a_registrar_opens_no_old_file_in_another_department(
    registrar: User, ba_program: Program, year: AcademicYear, past: dict[int, AcademicYear]
) -> None:
    error = refused(registrar, **listed(ba_program, past))

    assert (type(error), error.code) == (InvalidState, "PROGRAM_NOT_FOUND")
    assert not Student.objects.exists()


@pytest.mark.django_db
def test_an_accountant_opens_no_old_file(
    accountant: User, program: Program, year: AcademicYear, past: dict[int, AcademicYear]
) -> None:
    assert isinstance(refused(accountant, **listed(program, past)), NotAllowed)
    assert not Student.objects.exists()


@pytest.mark.django_db
def test_the_same_line_sent_again_finds_the_file_and_opens_no_second(
    registrar: User, program: Program, year: AcademicYear, past: dict[int, AcademicYear]
) -> None:
    first = services.open_listed_old_file(actor=registrar, **listed(program, past))

    error = refused(registrar, **listed(program, past))

    assert isinstance(error, Conflict)
    assert (error.code, error.state["student_id"]) == ("UNIVERSITY_NO_TAKEN", first.pk)
    assert Student.objects.count() == 1
    assert TermRegistration.objects.count() == 4


@pytest.mark.django_db
def test_the_registrar_completes_an_old_listed_file_as_any_other(
    registrar: User, program: Program, year: AcademicYear, past: dict[int, AcademicYear]
) -> None:
    student = services.open_listed_old_file(actor=registrar, **listed(program, past))

    completed = services.complete_file(actor=registrar, student_id=student.pk, **rest())

    assert (completed.incomplete, completed.name_en) == (False, rest()["name_en"])
    # Its history stays as the list wrote it.
    assert TermRegistration.objects.filter(enrollment__student=student).count() == 4
