"""The current semester of many old students, corrected from one file (2026-12-14)."""

from decimal import Decimal
from typing import Any

import pytest
from django.core.files.uploadedfile import SimpleUploadedFile

from apps.audit.models import AuditEvent
from apps.college.models import AcademicYear, Department, Program
from apps.college.tests.closing import closed_year
from apps.identity.models import User
from apps.kernel.errors import Conflict, DomainError, InvalidInput, NotAllowed
from apps.rosters import corrections, reading
from apps.rosters.tests.conftest import book
from apps.students import services as student_files
from apps.students.models import Enrollment, RegistrationCorrection, TermRegistration
from apps.students.tests.conftest import certificate
from conftest import Assign, ClientFor, MakeUser

D = Decimal
HEADERS = ("الرقم الجامعي", "الفصل الحالي")
WHY = {"reason": "توقفوا عن الدراسة عامين", "reference": "كشف شؤون الطلاب 12"}
NUMBERS = ("U-2022-0001", "U-2022-0002", "U-2022-0003")


@pytest.fixture
def cohort(registrar: User, chief: User, program: Program, year: AcademicYear) -> list[Enrollment]:
    """Three old students of a list, each with all eight semesters of the program written."""
    past = {start: closed_year(chief, start) for start in (2022, 2023, 2024, 2025)}
    for index, number in enumerate(NUMBERS, start=1):
        student_files.open_listed_old_file(
            actor=registrar,
            program_id=program.pk,
            admission_year_id=past[2022].pk,
            study_start_year_id=past[2022].pk,
            name_ar=f"طالب تجريبي رقم {index}",
            university_no=number,
            prior_certificate_type_id=certificate("sudanese").pk,
            tuition_annual=D("450000.00"),
        )
    return list(Enrollment.objects.order_by("student__university_no"))


def send(actor: User, lines: list[tuple[Any, ...]], **changes: Any) -> corrections.Outcome:
    given: dict[str, Any] = {
        "file_name": "الفصول الحالية.xlsx",
        "content": book(lines, headers=HEADERS),
        **WHY,
        **changes,
    }
    return corrections.correct_semesters(actor=actor, **given)


def refused(actor: User, lines: list[tuple[Any, ...]], **changes: Any) -> DomainError:
    with pytest.raises(DomainError) as caught:
        send(actor, lines, **changes)
    return caught.value


def studied(enrollment: Enrollment) -> int:
    return TermRegistration.objects.studied().filter(enrollment=enrollment).count()


FILE = [("U-2022-0001", 6), ("U-2022-0002", 4), ("U-2022-0003", "")]


@pytest.mark.django_db
def test_the_first_reading_says_what_it_would_do_and_writes_nothing(
    registrar: User, cohort: list[Enrollment]
) -> None:
    outcome = send(registrar, FILE)

    assert not outcome.done
    assert [
        (line.university_no, line.state, line.standing, line.cancels) for line in outcome.lines
    ] == [
        ("U-2022-0001", "correct", 8, 3),
        ("U-2022-0002", "correct", 8, 5),
        ("U-2022-0003", "blank", 8, 0),
    ]
    assert outcome.lines[0].name_ar == "طالب تجريبي رقم 1"
    assert outcome.as_json()["terms_cancelled"] == 8
    assert [studied(enrollment) for enrollment in cohort] == [8, 8, 8]
    assert not RegistrationCorrection.objects.exists()
    assert not AuditEvent.objects.filter(
        action__in=[corrections.CORRECT, student_files.CORRECT_HISTORY]
    ).exists()


@pytest.mark.django_db
def test_confirmed_it_corrects_every_student_with_a_semester_written(
    registrar: User, cohort: list[Enrollment]
) -> None:
    outcome = send(registrar, FILE, confirm=True)

    assert outcome.done
    assert [studied(enrollment) for enrollment in cohort] == [5, 3, 8]
    assert RegistrationCorrection.objects.count() == 8
    assert {row.reason for row in RegistrationCorrection.objects.all()} == {WHY["reason"]}
    assert AuditEvent.objects.filter(action=student_files.CORRECT_HISTORY).count() == 2
    event = AuditEvent.objects.get(action=corrections.CORRECT)
    assert (event.actor, event.data["corrected"], event.data["blank"]) == (registrar, 2, 1)
    assert [entry["semester"] for entry in event.data["students"]] == [6, 4]
    assert len(event.data["file_sha256"]) == 64


@pytest.mark.django_db
def test_sent_twice_it_corrects_once(registrar: User, cohort: list[Enrollment]) -> None:
    send(registrar, FILE, confirm=True)

    again = send(registrar, FILE)
    assert [line.state for line in again.lines] == ["same", "same", "blank"]
    error = refused(registrar, FILE, confirm=True)

    assert (type(error), error.code) == (Conflict, "NOTHING_TO_CORRECT")
    assert RegistrationCorrection.objects.count() == 8
    assert AuditEvent.objects.filter(action=corrections.CORRECT).count() == 1


@pytest.mark.django_db
def test_one_refused_line_and_nobody_is_corrected(
    registrar: User, cohort: list[Enrollment]
) -> None:
    lines = [("U-2022-0001", 6), ("U-2022-0002", 9), ("U-1999-0001", 3), ("U-2022-0003", "سادس")]

    outcome = send(registrar, lines, confirm=True)

    assert not outcome.done
    assert [(line.state, line.problem and line.problem["code"]) for line in outcome.lines] == [
        ("correct", None),
        ("problem", "SEMESTER_OUT_OF_RANGE"),
        ("problem", "STUDENT_NOT_FOUND"),
        ("problem", "SEMESTER_INVALID"),
    ]
    assert [studied(enrollment) for enrollment in cohort] == [8, 8, 8]
    assert not RegistrationCorrection.objects.exists()
    assert not AuditEvent.objects.filter(action=corrections.CORRECT).exists()


@pytest.mark.django_db
def test_a_number_written_twice_is_a_problem_on_both_lines(
    registrar: User, cohort: list[Enrollment]
) -> None:
    outcome = send(registrar, [("U-2022-0001", 6), ("U-2022-0001", 4)])
    assert [line.problem and line.problem["code"] for line in outcome.lines] == [
        "NUMBER_REPEATED",
        "NUMBER_REPEATED",
    ]


@pytest.mark.django_db
def test_a_registrar_of_another_department_finds_no_student_and_a_reader_is_refused(
    cohort: list[Enrollment],
    make_user: MakeUser,
    assign: Assign,
    business_department: Department,
) -> None:
    from apps.access.models import Role

    other = make_user("مسجل قسم آخر")
    assign(other, Role.REGISTRAR, department=business_department)

    outcome = send(other, FILE, confirm=True)

    assert not outcome.done
    assert [line.problem and line.problem["code"] for line in outcome.lines] == [
        "STUDENT_NOT_FOUND"
    ] * 3
    assert outcome.lines[0].name_ar == ""
    assert isinstance(refused(make_user("بلا دور"), FILE), NotAllowed)
    assert [studied(enrollment) for enrollment in cohort] == [8, 8, 8]


@pytest.mark.django_db
@pytest.mark.parametrize(
    ("changes", "code"),
    [
        ({"reason": " "}, "REASON_REQUIRED"),
        ({"reference": ""}, "REFERENCE_REQUIRED"),
        ({"content": b"not a workbook"}, "FILE_UNREADABLE"),
        ({"content": book([("أحمد", "U-1")])}, "COLUMNS_NOT_FOUND"),
        ({"content": book([], headers=HEADERS)}, "LIST_EMPTY"),
    ],
)
def test_what_is_refused_before_any_line_is_read(
    registrar: User, cohort: list[Enrollment], changes: dict[str, Any], code: str
) -> None:
    error = refused(registrar, FILE, **changes)
    assert (type(error), error.code) == (InvalidInput, code)


def test_the_reader_takes_a_file_of_numbers_and_semesters_with_or_without_names() -> None:
    without = reading.read(book([("U-1", 5), ("U-2", "")], headers=HEADERS), semesters=True)
    assert [(line.number, line.semester, line.name) for line in without] == [
        ("U-1", "5", ""),
        ("U-2", "", ""),
    ]
    listed = book(
        [("منى الطيب", "U-1", 5)], headers=("اسم الطالب", "الرقم الجامعي", "الفصل الحالي")
    )
    assert [(line.name, line.semester) for line in reading.read(listed, semesters=True)] == [
        ("منى الطيب", "5")
    ]
    # A list of students still needs its names.
    with pytest.raises(reading.NoColumns):
        reading.read(book([("U-1", 5)], headers=HEADERS))


@pytest.mark.django_db
def test_over_http(client_for: ClientFor, registrar: User, cohort: list[Enrollment]) -> None:
    url = "/api/v1/rosters/semester-corrections/"

    def post(**more: Any) -> Any:
        sent = {"file": SimpleUploadedFile("f.xlsx", book(FILE, headers=HEADERS)), **WHY, **more}
        return client_for(registrar).post(url, sent, format="multipart")

    seen = post()
    assert seen.status_code == 200
    body = seen.json()
    assert (body["done"], body["to_correct"], body["blank"], body["terms_cancelled"]) == (
        False,
        2,
        1,
        8,
    )
    assert body["lines"][0]["state"] == "correct"
    assert studied(cohort[0]) == 8

    done = post(confirm="true")
    assert (done.status_code, done.json()["done"]) == (200, True)
    assert studied(cohort[0]) == 5
    again = post(confirm="true")
    assert (again.status_code, again.json()["code"]) == (409, "NOTHING_TO_CORRECT")
    assert post(reason="").status_code == 400


@pytest.mark.django_db
def test_a_file_gives_back_the_terms_an_earlier_file_took_too_many_of(
    registrar: User, cohort: list[Enrollment]
) -> None:
    send(registrar, [("U-2022-0001", 6), ("U-2022-0002", 6)], confirm=True)

    seen = send(registrar, [("U-2022-0001", 7), ("U-2022-0002", 7)])
    assert [(line.state, line.cancels, line.restores) for line in seen.lines] == [
        ("correct", 0, 1),
        ("correct", 0, 1),
    ]
    assert seen.as_json()["terms_restored"] == 2
    assert [studied(enrollment) for enrollment in cohort] == [5, 5, 8]

    done = send(registrar, [("U-2022-0001", 7), ("U-2022-0002", 7)], confirm=True)

    assert done.done
    assert [studied(enrollment) for enrollment in cohort] == [6, 6, 8]


@pytest.mark.django_db
def test_a_semester_written_in_arabic_indic_digits_reads_as_in_a_list(
    registrar: User, cohort: list[Enrollment]
) -> None:
    """«٦» is 6 here as in the list of old students, where the same column is read."""
    written = [
        (number, "٦" if semester == 6 else "٤" if semester == 4 else semester)
        for number, semester in FILE
    ]

    outcome = send(registrar, written, confirm=True)

    assert outcome.done
    assert [studied(enrollment) for enrollment in cohort] == [5, 3, 8]
