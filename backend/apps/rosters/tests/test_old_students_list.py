"""A list of old students (2026-12-11): their files, their past terms, and no registration.

The list names, beside what a list of new students names, the year its
students began their study. Posting opens each an incomplete file with the
terms of the closed years since as their history, and registers them in none:
the registrar does that later, from each file.
"""

from decimal import Decimal
from typing import Any

import pytest
from django.core.files.uploadedfile import SimpleUploadedFile
from django.db import IntegrityError, transaction

from apps.audit.models import AuditEvent
from apps.college.models import AcademicYear, Program, Term
from apps.college.tests.closing import closed_year
from apps.fees import services as fees
from apps.fees.models import Charge
from apps.identity.models import User
from apps.kernel.errors import DomainError, InvalidInput, InvalidState, NotAllowed
from apps.rosters import services
from apps.rosters.models import Roster, RosterRow
from apps.rosters.tests.conftest import STUDENTS, book, upload
from apps.students import services as student_files
from apps.students.models import Enrollment, Student, TermRegistration
from apps.students.tests.conftest import certificate
from conftest import Assign, ClientFor, MakeUser

D = Decimal
ROSTERS = "/api/v1/rosters/"


@pytest.fixture
def past(chief: User) -> dict[int, AcademicYear]:
    """Two years the college closed before the system: 2024-2025 and 2025-2026."""
    return {start: closed_year(chief, start) for start in (2024, 2025)}


def upload_old(
    actor: User, program: Program, past: dict[int, AcademicYear], **changes: Any
) -> Roster:
    first = past[min(past)]
    return upload(
        actor,
        program,
        first,
        **{"kind": Roster.Kind.OLD, "study_start_year_id": first.pk, **changes},
    )


def refused(actor: User, program: Program, year: AcademicYear, **changes: Any) -> DomainError:
    with pytest.raises(DomainError) as caught:
        upload(actor, program, year, **changes)
    return caught.value


@pytest.mark.django_db
def test_a_list_of_old_students_is_kept_ready_with_its_year_and_opens_no_file(
    registrar: User, program: Program, year: AcademicYear, past: dict[int, AcademicYear]
) -> None:
    roster = upload_old(registrar, program, past)

    assert (roster.kind, roster.status) == (Roster.Kind.OLD, Roster.Status.READY)
    assert (roster.admission_year, roster.study_start_year, roster.term) == (
        past[2024],
        past[2024],
        None,
    )
    assert roster.rows.count() == len(STUDENTS)
    # The one student tried was taken back with the terms written for them.
    assert not Student.objects.exists()
    assert not TermRegistration.objects.exists()
    event = AuditEvent.objects.get(action=services.UPLOAD)
    assert (event.data["kind"], event.data["study_start_year_id"]) == ("old", past[2024].pk)
    assert "طلاب قدامى" in event.summary


@pytest.mark.django_db
def test_posting_opens_each_an_incomplete_file_with_the_past_terms_and_registers_none(
    registrar: User,
    program: Program,
    year: AcademicYear,
    first_term: Term,
    past: dict[int, AcademicYear],
) -> None:
    roster = upload_old(registrar, program, past)

    posted = services.post_roster(actor=registrar, roster_id=roster.pk)

    assert posted.status == Roster.Status.POSTED
    students = list(Student.objects.order_by("system_no"))
    assert [(s.name_ar, s.university_no, s.incomplete) for s in students] == [
        (name, number, True) for name, number in STUDENTS
    ]
    for student in students:
        enrollment = Enrollment.objects.get(student=student)
        assert (enrollment.admission_year, enrollment.study_start_year) == (past[2024], past[2024])
        assert enrollment.tuition_annual_net == D("450000.00")
        history = sorted(
            TermRegistration.objects.filter(enrollment=enrollment).values_list(
                "term__year__start_year", "semester_no", "kind"
            )
        )
        historical = TermRegistration.Kind.HISTORICAL
        assert history == [
            (2024, 1, historical),
            (2024, 2, historical),
            (2025, 3, historical),
            (2025, 4, historical),
        ]
    # Nothing is due and no term of the open year is registered: that comes later.
    assert not Charge.objects.exists()
    assert not TermRegistration.objects.filter(term__year=year).exists()
    assert [row.outcome for row in roster.rows.all()] == [RosterRow.Outcome.OPENED] * 3
    assert services.summary(posted).opened == 3
    assert AuditEvent.objects.filter(action=student_files.LISTED_OLD).count() == 3


@pytest.mark.django_db
def test_a_posted_old_student_is_registered_later_from_the_file_in_the_next_semester(
    registrar: User,
    program: Program,
    year: AcademicYear,
    first_term: Term,
    past: dict[int, AcademicYear],
) -> None:
    services.post_roster(actor=registrar, roster_id=upload_old(registrar, program, past).pk)
    enrollment = Enrollment.objects.get(student__university_no="U-2026-0041")

    fees.register_for_term(
        actor=registrar, enrollment_id=enrollment.pk, term_id=first_term.pk, semester_no=5
    )

    registration = TermRegistration.objects.get(enrollment=enrollment, term=first_term)
    assert (registration.semester_no, registration.kind) == (5, TermRegistration.Kind.REGULAR)
    assert Charge.objects.filter(enrollment=enrollment, term=first_term).count() == 2


@pytest.mark.django_db
def test_an_old_student_who_has_a_file_is_left_as_they_are(
    registrar: User, program: Program, year: AcademicYear, past: dict[int, AcademicYear]
) -> None:
    services.post_roster(actor=registrar, roster_id=upload_old(registrar, program, past).pk)
    again = upload_old(registrar, program, past)
    assert services.summary(again).on_file == len(STUDENTS)

    posted = services.post_roster(actor=registrar, roster_id=again.pk)

    counts = services.summary(posted)
    assert (counts.opened, counts.on_file) == (0, len(STUDENTS))
    assert Student.objects.count() == len(STUDENTS)
    assert TermRegistration.objects.count() == len(STUDENTS) * 4


@pytest.mark.django_db
def test_posting_an_old_list_again_is_refused(
    registrar: User, program: Program, year: AcademicYear, past: dict[int, AcademicYear]
) -> None:
    roster = upload_old(registrar, program, past)
    services.post_roster(actor=registrar, roster_id=roster.pk)

    with pytest.raises(InvalidState) as caught:
        services.post_roster(actor=registrar, roster_id=roster.pk)

    assert caught.value.code == "ROSTER_POSTED"
    assert Student.objects.count() == len(STUDENTS)


@pytest.mark.django_db
def test_a_list_of_old_students_needs_the_year_their_study_began(
    registrar: User, program: Program, year: AcademicYear, past: dict[int, AcademicYear]
) -> None:
    error = refused(registrar, program, past[2024], kind=Roster.Kind.OLD)

    assert (type(error), error.code) == (InvalidInput, "STUDY_START_REQUIRED")
    assert not Roster.objects.exists()


@pytest.mark.django_db
def test_a_list_of_new_students_takes_no_year_of_study(
    registrar: User,
    program: Program,
    year: AcademicYear,
    first_term: Term,
    past: dict[int, AcademicYear],
) -> None:
    error = refused(registrar, program, year, study_start_year_id=past[2024].pk)

    assert (type(error), error.code) == (InvalidInput, "STUDY_START_NOT_FOR_NEW")
    assert not Roster.objects.exists()


@pytest.mark.django_db
def test_a_kind_of_list_the_system_does_not_know_is_refused(
    registrar: User, program: Program, year: AcademicYear, first_term: Term
) -> None:
    error = refused(registrar, program, year, kind="transfer")

    assert (type(error), error.code) == (InvalidInput, "ROSTER_KIND_UNKNOWN")
    assert not Roster.objects.exists()


@pytest.mark.django_db
def test_an_old_list_whose_study_begins_in_an_open_year_is_refused_whole(
    registrar: User, program: Program, year: AcademicYear, past: dict[int, AcademicYear]
) -> None:
    error = refused(registrar, program, year, kind=Roster.Kind.OLD, study_start_year_id=year.pk)

    assert (type(error), error.code) == (InvalidState, "STUDY_START_YEAR_NOT_CLOSED")
    assert not Roster.objects.exists()


@pytest.mark.django_db
def test_a_missing_past_year_refuses_the_list_even_when_every_student_has_a_file(
    registrar: User, chief: User, program: Program, year: AcademicYear
) -> None:
    held = {start: closed_year(chief, start) for start in (2023, 2025)}
    # Each student of the list has a file, so the trial has nobody to try.
    for name, number in STUDENTS:
        student_files.open_listed_old_file(
            actor=registrar,
            program_id=program.pk,
            admission_year_id=held[2025].pk,
            study_start_year_id=held[2025].pk,
            name_ar=name,
            university_no=number,
            prior_certificate_type_id=certificate("sudanese").pk,
            tuition_annual=D("450000.00"),
        )

    error = refused(
        registrar, program, held[2023], kind=Roster.Kind.OLD, study_start_year_id=held[2023].pk
    )

    assert (type(error), error.code) == (InvalidState, "PAST_YEARS_MISSING")
    assert error.state["start_years"] == [2024]
    assert not Roster.objects.exists()


@pytest.mark.django_db
def test_past_years_missing_before_the_open_year_refuse_the_list_whole(
    registrar: User, chief: User, program: Program, year: AcademicYear
) -> None:
    # As on the college's server on 2026-12-11: one closed year, then nothing until the open one.
    held = closed_year(chief, 2023)

    error = refused(registrar, program, held, kind=Roster.Kind.OLD, study_start_year_id=held.pk)

    assert (type(error), error.code) == (InvalidState, "PAST_YEARS_MISSING")
    assert error.state["start_years"] == [2024, 2025]
    assert not Roster.objects.exists()
    assert not Student.objects.exists()


@pytest.mark.django_db
def test_a_study_that_begins_before_the_admission_refuses_the_list(
    registrar: User, program: Program, year: AcademicYear, past: dict[int, AcademicYear]
) -> None:
    error = refused(
        registrar, program, past[2025], kind=Roster.Kind.OLD, study_start_year_id=past[2024].pk
    )

    assert (type(error), error.code) == (InvalidInput, "STUDY_BEFORE_ADMISSION")
    assert not Roster.objects.exists()


@pytest.mark.django_db
def test_a_registrar_of_another_department_neither_uploads_nor_posts_an_old_list(
    registrar: User,
    program: Program,
    ba_program: Program,
    year: AcademicYear,
    past: dict[int, AcademicYear],
    make_user: MakeUser,
    assign: Assign,
) -> None:
    roster = upload_old(registrar, program, past)
    other = make_user("ba.registrar@example.test")
    assign(other, "registrar", ba_program.department)

    with pytest.raises(InvalidState) as caught:
        services.post_roster(actor=other, roster_id=roster.pk)
    assert caught.value.code == "ROSTER_NOT_FOUND"
    with pytest.raises(InvalidState) as caught:
        upload_old(other, program, past)
    assert caught.value.code == "PROGRAM_NOT_FOUND"
    assert not Student.objects.exists()


@pytest.mark.django_db
def test_an_accountant_uploads_no_old_list(
    accountant: User, program: Program, year: AcademicYear, past: dict[int, AcademicYear]
) -> None:
    with pytest.raises(NotAllowed):
        upload_old(accountant, program, past)
    assert not Roster.objects.exists()


@pytest.mark.django_db
def test_the_table_keeps_each_kind_of_list_with_its_own_year(
    registrar: User,
    program: Program,
    year: AcademicYear,
    first_term: Term,
    past: dict[int, AcademicYear],
) -> None:
    old = upload_old(registrar, program, past)
    new = upload(registrar, program, year)

    # An old list is registered in no term, and a new one began in no other year.
    with pytest.raises(IntegrityError), transaction.atomic():
        Roster.objects.filter(pk=old.pk).update(term=first_term)
    with pytest.raises(IntegrityError), transaction.atomic():
        Roster.objects.filter(pk=old.pk).update(study_start_year=None)
    with pytest.raises(IntegrityError), transaction.atomic():
        Roster.objects.filter(pk=new.pk).update(study_start_year=past[2024])
    with pytest.raises(IntegrityError), transaction.atomic():
        Roster.objects.filter(pk=new.pk).update(kind="xx")


@pytest.mark.django_db
def test_the_api_takes_an_old_list_and_says_its_kind_and_its_year(
    registrar: User,
    program: Program,
    year: AcademicYear,
    past: dict[int, AcademicYear],
    client_for: ClientFor,
) -> None:
    client = client_for(registrar)
    response = client.post(
        ROSTERS,
        {
            "file": SimpleUploadedFile("قدامى.xlsx", book()),
            "kind": "old",
            "program_id": program.pk,
            "admission_year_id": past[2024].pk,
            "study_start_year_id": past[2025].pk,
            "prior_certificate_type_id": certificate("sudanese").pk,
            "tuition_annual": "450000.00",
        },
        format="multipart",
    )

    assert response.status_code == 201, response.content
    read = response.json()
    assert (read["kind"], read["kind_label"]) == ("old", "طلاب قدامى")
    assert (read["admission_year_name"], read["study_start_year_name"]) == (
        "2024-2025",
        "2025-2026",
    )
    assert read["term_label"] is None
    assert read["summary"]["left"] == len(STUDENTS)

    posted = client.post(f"{ROSTERS}{read['id']}/post/")

    assert posted.status_code == 200, posted.content
    assert (posted.json()["status"], posted.json()["summary"]["opened"]) == ("posted", 3)
    # Study began in 2025-2026, so two terms are behind each student.
    assert TermRegistration.objects.count() == len(STUDENTS) * 2


@pytest.mark.django_db
def test_the_api_says_a_new_list_is_one_and_asks_an_old_one_for_its_year(
    registrar: User,
    program: Program,
    year: AcademicYear,
    first_term: Term,
    past: dict[int, AcademicYear],
    client_for: ClientFor,
) -> None:
    client = client_for(registrar)
    sent = {
        "program_id": program.pk,
        "admission_year_id": year.pk,
        "prior_certificate_type_id": certificate("sudanese").pk,
        "tuition_annual": "450000.00",
    }

    new = client.post(
        ROSTERS, {**sent, "file": SimpleUploadedFile("جدد.xlsx", book())}, format="multipart"
    )

    assert new.status_code == 201, new.content
    assert (new.json()["kind"], new.json()["kind_label"]) == ("new", "طلاب جدد")
    assert (new.json()["study_start_year_name"], new.json()["term_label"]) == (None, "الفصل الأول")

    old = client.post(
        ROSTERS,
        {**sent, "kind": "old", "file": SimpleUploadedFile("قدامى.xlsx", book())},
        format="multipart",
    )

    assert old.status_code == 400
    assert old.json()["code"] == "STUDY_START_REQUIRED"


# The semester a line says the student studies now (2026-12-13).

WITH_SEMESTER = ("اسم الطالب", "الرقم الجامعي", "الفصل الحالي")


def problem_codes(roster: Roster) -> dict[str, list[str]]:
    return {
        row.university_no: [problem["code"] for problem in row.problems]
        for row in roster.rows.order_by("row_no")
    }


@pytest.mark.django_db
def test_a_line_that_says_its_semester_writes_only_the_terms_before_it(
    registrar: User,
    program: Program,
    year: AcademicYear,
    first_term: Term,
    past: dict[int, AcademicYear],
) -> None:
    lines = [
        ("منى الطيب إدريس", "U-2026-0041", 3),
        ("خالد بشير حمد", "U-2026-0042", "٢"),
        ("سلمى عثمان النور", "U-2026-0043", None),
    ]
    roster = upload_old(registrar, program, past, content=book(lines, headers=WITH_SEMESTER))

    assert roster.status == Roster.Status.READY
    assert [row.current_semester for row in roster.rows.order_by("row_no")] == [3, 2, None]
    services.post_roster(actor=registrar, roster_id=roster.pk)

    def history(number: str) -> list[tuple[int, int, int]]:
        return sorted(
            TermRegistration.objects.filter(enrollment__student__university_no=number).values_list(
                "term__year__start_year", "term__half", "semester_no"
            )
        )

    # The terms before the semester, from the year the study began.
    assert history("U-2026-0041") == [(2024, 1, 1), (2024, 2, 2)]
    assert history("U-2026-0042") == [(2024, 1, 1)]
    # A blank semester: every term since, as before.
    assert len(history("U-2026-0043")) == 4
    third = Enrollment.objects.get(student__university_no="U-2026-0041")
    with pytest.raises(DomainError) as caught:
        fees.register_for_term(
            actor=registrar, enrollment_id=third.pk, term_id=first_term.pk, semester_no=5
        )
    assert caught.value.code == "SEMESTER_NOT_NEXT"
    fees.register_for_term(
        actor=registrar, enrollment_id=third.pk, term_id=first_term.pk, semester_no=3
    )


@pytest.mark.django_db
def test_a_semester_that_cannot_stand_is_a_problem_of_its_line(
    registrar: User, program: Program, year: AcademicYear, past: dict[int, AcademicYear]
) -> None:
    lines = [
        ("منى الطيب إدريس", "U-2026-0041", "خامس"),
        ("خالد بشير حمد", "U-2026-0042", 9),
        ("سلمى عثمان النور", "U-2026-0043", 7),
        ("هبة عثمان الحسن", "U-2026-0044", 5),
    ]

    roster = upload_old(registrar, program, past, content=book(lines, headers=WITH_SEMESTER))

    assert roster.status == Roster.Status.PROBLEMS
    assert problem_codes(roster) == {
        "U-2026-0041": ["SEMESTER_INVALID"],
        # Past the program's eight.
        "U-2026-0042": ["SEMESTER_INVALID"],
        # Four terms were studied since 2024: the seventh needs six before it.
        "U-2026-0043": ["SEMESTER_AHEAD_OF_YEARS"],
        "U-2026-0044": [],
    }
    assert "يحتاج 6 قبله" in roster.rows.get(university_no="U-2026-0043").problems[0]["message"]


@pytest.mark.django_db
def test_more_terms_than_the_program_ask_each_line_for_its_semester(
    registrar: User, chief: User, program: Program, year: AcademicYear
) -> None:
    held = {start: closed_year(chief, start) for start in range(2020, 2026)}
    lines = [("منى الطيب إدريس", "U-2026-0041", 6), ("خالد بشير حمد", "U-2026-0042", None)]

    roster = upload_old(registrar, program, held, content=book(lines, headers=WITH_SEMESTER))

    # Twelve terms since 2020 and eight in the program: the blank line cannot follow them.
    assert problem_codes(roster) == {
        "U-2026-0041": [],
        "U-2026-0042": ["CURRENT_SEMESTER_REQUIRED"],
    }
    assert (
        "اكتب في «الفصل الحالي»"
        in roster.rows.get(university_no="U-2026-0042").problems[0]["message"]
    )


@pytest.mark.django_db
def test_a_list_of_new_students_takes_no_semester(
    registrar: User, program: Program, year: AcademicYear, first_term: Term
) -> None:
    lines = [("منى الطيب إدريس", "U-2026-0041", 3), ("خالد بشير حمد", "U-2026-0042", "")]

    roster = upload(registrar, program, year, content=book(lines, headers=WITH_SEMESTER))

    assert problem_codes(roster) == {
        "U-2026-0041": ["SEMESTER_FOR_OLD_ONLY"],
        "U-2026-0042": [],
    }
    assert roster.rows.get(university_no="U-2026-0041").current_semester is None


@pytest.mark.django_db
def test_the_table_keeps_a_semester_in_range(
    registrar: User, program: Program, year: AcademicYear, past: dict[int, AcademicYear]
) -> None:
    roster = upload_old(registrar, program, past)
    with pytest.raises(IntegrityError), transaction.atomic():
        roster.rows.filter(row_no=2).update(current_semester=11)


@pytest.mark.django_db
def test_the_listed_file_refuses_a_semester_its_years_cannot_hold(
    registrar: User, program: Program, year: AcademicYear, past: dict[int, AcademicYear]
) -> None:
    given: dict[str, Any] = {
        "program_id": program.pk,
        "admission_year_id": past[2024].pk,
        "study_start_year_id": past[2024].pk,
        "name_ar": "منى الطيب إدريس",
        "university_no": "U-2026-0041",
        "prior_certificate_type_id": certificate("sudanese").pk,
        "tuition_annual": D("450000.00"),
    }
    for semester, code in ((6, "SEMESTER_AHEAD_OF_YEARS"), (0, "SEMESTER_OUT_OF_RANGE")):
        with pytest.raises(DomainError) as caught:
            student_files.open_listed_old_file(actor=registrar, current_semester=semester, **given)
        assert caught.value.code == code
    assert not Student.objects.exists()


@pytest.mark.django_db
def test_a_history_that_fills_the_program_is_taken_and_said_on_its_line(
    registrar: User,
    chief: User,
    program: Program,
    year: AcademicYear,
    first_term: Term,
    client_for: ClientFor,
) -> None:
    """Decision of 2026-12-16 (L3-004): such a line may be a graduate, so it is not refused.

    But it opens a file whose every semester is behind it, which no term can follow: the
    registrar is told so before posting, and may write the semester if the student studies.
    """
    held = {start: closed_year(chief, start) for start in range(2022, 2026)}
    lines = [("منى الطيب إدريس", "U-2026-0041", None), ("خالد بشير حمد", "U-2026-0042", 6)]

    roster = upload_old(registrar, program, held, content=book(lines, headers=WITH_SEMESTER))

    # Eight terms since 2022, and eight in the program.
    assert roster.status == Roster.Status.READY
    assert problem_codes(roster) == {"U-2026-0041": [], "U-2026-0042": []}
    notes = {row.university_no: row.notes for row in roster.rows.order_by("row_no")}
    assert [note["code"] for note in notes["U-2026-0041"]] == ["HISTORY_FILLS_PROGRAM"]
    assert "اكتب في «الفصل الحالي»" in notes["U-2026-0041"][0]["message"]
    assert notes["U-2026-0042"] == []

    read = client_for(registrar).get(f"{ROSTERS}{roster.pk}/").json()
    assert read["summary"]["with_notes"] == 1
    assert read["summary"]["left"] == 2
    assert [
        (row["university_no"], [n["code"] for n in row["notes"]]) for row in read["flagged"]
    ] == [("U-2026-0041", ["HISTORY_FILLS_PROGRAM"])]

    services.post_roster(actor=registrar, roster_id=roster.pk)

    # What the note warned of: the file holds every semester, and none follows.
    filled = Enrollment.objects.get(student__university_no="U-2026-0041")
    assert TermRegistration.objects.filter(enrollment=filled).count() == 8
    with pytest.raises(DomainError):
        fees.register_for_term(
            actor=registrar, enrollment_id=filled.pk, term_id=first_term.pk, semester_no=9
        )


@pytest.mark.django_db
def test_a_history_short_of_the_program_says_nothing(
    registrar: User, program: Program, year: AcademicYear, past: dict[int, AcademicYear]
) -> None:
    roster = upload_old(registrar, program, past)

    assert all(row.notes == [] for row in roster.rows.all())
    assert services.summary(roster).with_notes == 0
