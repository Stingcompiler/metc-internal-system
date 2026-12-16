"""Uploading a list of new students: read, checked, kept, and nothing opened (2026-12-10)."""

from decimal import Decimal
from typing import Any

import pytest

from apps.audit.models import AuditEvent
from apps.college.models import AcademicYear, Program, Term
from apps.college.tests.closing import as_closed
from apps.fees.models import Charge
from apps.identity.models import User
from apps.kernel.errors import DomainError, InvalidInput, InvalidState, NotAllowed
from apps.rosters import reading, services
from apps.rosters.models import Roster, RosterRow
from apps.rosters.tests.conftest import STUDENTS, book, problems, upload
from apps.students.models import Enrollment, Student, TermRegistration
from apps.students.tests.conftest import admit, certificate

D = Decimal


def nothing_opened() -> bool:
    return not (
        Student.objects.exists()
        or Enrollment.objects.exists()
        or TermRegistration.objects.exists()
        or Charge.objects.exists()
        or AuditEvent.objects.filter(action__startswith="students.").exists()
        or AuditEvent.objects.filter(action__startswith="fees.").exists()
    )


def refused(actor: User, program: Program, year: AcademicYear, **given: Any) -> DomainError:
    with pytest.raises(DomainError) as caught:
        upload(actor, program, year, **given)
    assert not Roster.objects.exists()
    assert nothing_opened()
    return caught.value


@pytest.mark.django_db
def test_a_clean_list_is_kept_ready_and_opens_no_file(
    registrar: User, program: Program, year: AcademicYear, first_term: Term
) -> None:
    roster = upload(registrar, program, year)

    assert roster.status == Roster.Status.READY
    assert (roster.program, roster.admission_year, roster.term) == (program, year, first_term)
    assert (roster.currency_id, roster.tuition_annual) == ("SDG", D("450000.00"))
    assert roster.file_name == "قائمة علوم الحاسوب.xlsx"
    assert [(row.row_no, row.name_ar, row.university_no) for row in roster.rows.all()] == [
        (2, "منى الطيب إدريس", "U-2026-0041"),
        (3, "خالد بشير حمد", "U-2026-0042"),
        (4, "سلمى عثمان النور", "U-2026-0043"),
    ]
    assert services.summary(roster).as_json() == {
        "rows": 3,
        "with_problems": 0,
        "with_notes": 0,
        "on_file": 0,
        "opened": 0,
        "refused": 0,
        "left": 3,
    }
    # The one student written to try the list was taken back, numbering and all.
    assert nothing_opened()
    event = AuditEvent.objects.get(action=services.UPLOAD)
    assert event.data["rows"] == 3
    assert event.data["tuition_annual"] == "450000.00"


@pytest.mark.django_db
def test_the_columns_are_found_by_their_headers_wherever_they_stand(
    registrar: User, program: Program, year: AcademicYear, first_term: Term
) -> None:
    content = book(
        [(1, "U-2026-0041", "منى الطيب إدريس", "علوم"), (2, 20260042.0, " خالد  بشير حمد ", "")],
        headers=("م", "الرقم الجامعى", "إسم الطالب رباعياً", "ملاحظات"),
        above=[("كلية الشرق الأوسط التكنولوجية",), ("قائمة المقبولين 2026",), ()],
    )

    roster = upload(registrar, program, year, content)

    assert roster.status == Roster.Status.READY
    assert [(row.row_no, row.name_ar, row.university_no) for row in roster.rows.all()] == [
        (5, "منى الطيب إدريس", "U-2026-0041"),
        (6, "خالد بشير حمد", "20260042"),
    ]


@pytest.mark.django_db
def test_a_line_in_error_keeps_the_list_from_posting_and_says_which_line(
    registrar: User, program: Program, year: AcademicYear, first_term: Term
) -> None:
    content = book(
        [
            ("منى الطيب إدريس", "U-2026-0041"),
            ("", "U-2026-0042"),
            ("سلمى عثمان النور", ""),
            ("خالد بشير حمد", "u-2026-0041"),
            ("م" * 151, "U-2026-0045"),
            ("هدى صالح", "9" * 31),
        ]
    )

    roster = upload(registrar, program, year, content)

    assert roster.status == Roster.Status.PROBLEMS
    assert problems(roster) == {
        2: ["NUMBER_REPEATED"],
        3: ["NAME_REQUIRED"],
        4: ["UNIVERSITY_NO_REQUIRED"],
        5: ["NUMBER_REPEATED"],
        6: ["TEXT_TOO_LONG"],
        7: ["TEXT_TOO_LONG"],
    }
    assert nothing_opened()
    with pytest.raises(InvalidState) as caught:
        services.post_roster(actor=registrar, roster_id=roster.pk)
    assert caught.value.code == "ROSTER_HAS_PROBLEMS"
    assert nothing_opened()


@pytest.mark.django_db
def test_a_student_already_on_file_is_counted_and_is_no_problem(
    registrar: User, program: Program, year: AcademicYear, first_term: Term
) -> None:
    admit(registrar, program, year, university_no="U-2026-0042")

    roster = upload(registrar, program, year)

    assert roster.status == Roster.Status.READY
    counts = services.summary(roster)
    assert (counts.on_file, counts.left) == (1, 2)
    assert Student.objects.count() == 1


@pytest.mark.django_db
@pytest.mark.parametrize(
    ("content", "code"),
    [
        (b"not a workbook", "FILE_UNREADABLE"),
        (book(headers=("الطالب", "الرقم")), "COLUMNS_NOT_FOUND"),
        (book([]), "LIST_EMPTY"),
    ],
)
def test_a_file_that_is_no_list_is_refused_whole(
    registrar: User,
    program: Program,
    year: AcademicYear,
    first_term: Term,
    content: bytes,
    code: str,
) -> None:
    error = refused(registrar, program, year, content=content)

    assert (type(error), error.code) == (InvalidInput, code)


@pytest.mark.django_db
def test_a_list_longer_than_one_list_holds_is_refused(
    registrar: User,
    program: Program,
    year: AcademicYear,
    first_term: Term,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(reading, "MAX_ROWS", 2)

    error = refused(registrar, program, year)

    assert (error.code, error.state["limit"]) == ("TOO_MANY_ROWS", 2)


@pytest.mark.django_db
def test_a_file_too_large_is_refused_before_it_is_read(
    registrar: User,
    program: Program,
    year: AcademicYear,
    first_term: Term,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(services, "MAX_BYTES", 10)

    error = refused(registrar, program, year)

    assert error.code == "FILE_TOO_LARGE"


@pytest.mark.django_db
def test_what_would_refuse_every_student_refuses_the_list_with_its_reason(
    registrar: User, program: Program, year: AcademicYear
) -> None:
    # No registration fee is set for the year: the first student's registration is
    # refused, and so would every other's be.
    error = refused(registrar, program, year)

    assert error.code == "REGISTRATION_FEE_NOT_SET"


@pytest.mark.django_db
def test_a_list_for_a_closed_year_is_refused(
    chief: User, registrar: User, program: Program, year: AcademicYear, first_term: Term
) -> None:
    closed = AcademicYear.objects.create(start_year=2025, opened_by=chief, **as_closed(chief))
    for half in Term.Half:
        Term.objects.create(year=closed, half=half)

    error = refused(registrar, program, closed)

    assert error.code == "YEAR_CLOSED"


@pytest.mark.django_db
@pytest.mark.parametrize(
    ("changes", "code"),
    [
        ({"program_id": 999_999}, "PROGRAM_NOT_FOUND"),
        ({"admission_year_id": 999_999}, "YEAR_NOT_FOUND"),
        ({"prior_certificate_type_id": 999_999}, "CERTIFICATE_TYPE_NOT_FOUND"),
        ({"tuition_annual": D("0.00")}, "TUITION_NOT_POSITIVE"),
    ],
)
def test_a_list_names_a_program_a_year_a_certificate_and_a_tuition(
    registrar: User,
    program: Program,
    year: AcademicYear,
    first_term: Term,
    changes: dict[str, Any],
    code: str,
) -> None:
    error = refused(registrar, program, year, **changes)

    assert error.code == code


@pytest.mark.django_db
def test_a_dollar_certificate_makes_a_dollar_list(
    registrar: User, program: Program, year: AcademicYear, first_term: Term
) -> None:
    foreign = next(
        kind
        for kind in type(certificate("sudanese")).objects.filter(is_active=True)
        if kind.currency_id == "USD"
    )

    roster = upload(
        registrar,
        program,
        year,
        prior_certificate_type_id=foreign.pk,
        tuition_annual=D("700.00"),
    )

    assert (roster.currency_id, roster.tuition_annual) == ("USD", D("700.00"))


@pytest.mark.django_db
def test_a_registrar_uploads_no_list_for_a_program_of_another_department(
    registrar: User, ba_program: Program, year: AcademicYear, first_term: Term
) -> None:
    error = refused(registrar, ba_program, year)

    assert (type(error), error.code) == (InvalidState, "PROGRAM_NOT_FOUND")


@pytest.mark.django_db
def test_whoever_opens_no_file_uploads_no_list(
    accountant: User, program: Program, year: AcademicYear, first_term: Term
) -> None:
    error = refused(accountant, program, year)

    assert isinstance(error, NotAllowed)


@pytest.mark.django_db
def test_the_same_file_uploaded_again_is_another_list_and_still_opens_nothing(
    registrar: User, program: Program, year: AcademicYear, first_term: Term
) -> None:
    # One file, sent twice. Building it twice writes the time into each, so two builds
    # that straddle a second are two different files.
    same = book()
    first = upload(registrar, program, year, same)
    second = upload(registrar, program, year, same)

    assert first.pk != second.pk
    assert first.file_sha256 == second.file_sha256
    assert RosterRow.objects.count() == 2 * len(STUDENTS)
    assert nothing_opened()


def test_the_blank_list_reads_back_as_an_empty_list() -> None:
    assert reading.read(reading.template()) == []


@pytest.mark.django_db
def test_the_sample_list_is_read_as_the_college_would_send_one(
    registrar: User,
    program: Program,
    year: AcademicYear,
    first_term: Term,
    tmp_path: Any,
) -> None:
    from django.core.management import call_command

    out = tmp_path / "list.xlsx"
    call_command("roster_sample", out=str(out), prefix="T1", students=3, broken=True)

    roster = upload(registrar, program, year, out.read_bytes())

    assert [(row.row_no, row.university_no) for row in roster.rows.all()] == [
        (4, "T1-001"),
        (5, "T1-002"),
        (6, "T1-003"),
    ]
    assert problems(roster) == {5: ["NAME_REQUIRED"]}
