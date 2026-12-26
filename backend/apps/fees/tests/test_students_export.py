"""The student list as an Excel file: the whole narrowed list, what it owes, and its audit row."""

from decimal import Decimal
from io import BytesIO
from typing import Any

import pytest
from openpyxl import load_workbook

from apps.access.models import Role
from apps.audit.models import AuditEvent
from apps.college.models import AcademicYear, Program, Term
from apps.fees.export import EXPORT, HEADERS, PRINT
from apps.fees.tests.test_students_by_owed import charge
from apps.identity.models import User
from apps.students.models import Enrollment, TermRegistration
from conftest import Assign, ClientFor, MakeUser, enroll_directly

EXPORT_URL = "/api/v1/fees/students/export/"
XLSX = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"


def sheet_of(answer: Any) -> list[list[Any]]:
    assert answer.status_code == 200, answer.content
    assert answer["Content-Type"] == XLSX
    assert answer["Content-Disposition"].startswith('attachment; filename="metc-students-')
    book = load_workbook(BytesIO(answer.content))
    sheet = book.worksheets[0]
    assert sheet.sheet_view.rightToLeft
    return [list(row) for row in sheet.iter_rows(values_only=True)]


def table(rows: list[list[Any]]) -> list[dict[str, Any]]:
    """The student rows under the header, each by its column's name, without the totals."""
    start = next(i for i, row in enumerate(rows) if row[0] == HEADERS[0]) + 1
    found = []
    for row in rows[start:]:
        if row[0] is None or row[0] == "مجموع المتبقي":
            break
        found.append(dict(zip(HEADERS, row, strict=True)))
    return found


def totals(rows: list[list[Any]]) -> dict[str, Any]:
    owed = HEADERS.index("المتبقي")
    return {row[owed + 1]: row[owed] for row in rows if row[0] == "مجموع المتبقي"}


@pytest.fixture
def listed(
    chief: User, program: Program, ba_program: Program, year: AcademicYear
) -> list[Enrollment]:
    """Pounds owed by two, dollars by one, one frozen who owes nothing; one more in BA."""
    small = enroll_directly(program, year, chief)
    large = enroll_directly(program, year, chief, serial=2)
    dollars = enroll_directly(program, year, chief, serial=3, currency_id="USD")
    frozen = enroll_directly(program, year, chief, serial=4, admin_status="frozen")
    outside = enroll_directly(ba_program, year, chief)
    charge(small, "100000.00", "70000.00")
    charge(large, "300000.00")
    charge(dollars, "700.00")
    charge(outside, "900000.00")
    return [small, large, dollars, frozen, outside]


@pytest.mark.django_db
def test_the_whole_narrowed_list_with_what_each_owes_and_a_total_per_currency(
    client_for: ClientFor, chief: User, listed: list[Enrollment]
) -> None:
    rows = sheet_of(client_for(chief).get(EXPORT_URL, {"owes": "yes", "order": "owed"}))

    found = table(rows)
    # Every row of the list, ordered as the list orders it: currency by currency, largest first.
    assert [row["رقم النظام"] for row in found] == ["BA-00001", "IT-00002", "IT-00001", "IT-00003"]
    second = found[1]
    assert second["الحالة"] == "نشط"
    assert second["موقف التسجيل"] == "لم يُقيَّد"
    # Amounts are numbers Excel sums, never text, each beside its currency.
    assert second["المتبقي"] == 300000
    assert isinstance(second["المتبقي"], (int, float, Decimal))
    assert found[3]["المتبقي"] == 700
    # Two currencies are never added together.
    sums = totals(rows)
    assert len(sums) == 2
    assert sorted(sums.values()) == [700, 1230000]
    # The header says what the list was narrowed to, and who took it.
    head = " ".join(str(row[0]) for row in rows[:4])
    assert "المتبقي: عليه متبقٍ" in head
    assert chief.full_name in head
    assert "عدد الصفوف: 4" in head


@pytest.mark.django_db
def test_a_status_chosen_from_the_list_gives_only_its_students(
    client_for: ClientFor, chief: User, listed: list[Enrollment]
) -> None:
    rows = sheet_of(client_for(chief).get(EXPORT_URL, {"status": "frozen"}))

    found = table(rows)
    assert [row["رقم النظام"] for row in found] == ["IT-00004"]
    assert found[0]["الحالة"] == "مجمَّد"
    assert "الحالة: مجمَّد" in str(rows[2][0])
    # Nothing owed is written as zero, and its currency still has its total line.
    assert found[0]["المتبقي"] == 0


@pytest.mark.django_db
def test_out_of_scope_rows_are_left_out_and_a_reader_of_no_files_is_refused(
    client_for: ClientFor,
    make_user: MakeUser,
    assign: Assign,
    registrar: User,
    listed: list[Enrollment],
) -> None:
    found = table(sheet_of(client_for(registrar).get(EXPORT_URL)))
    assert "BA-00001" not in [row["رقم النظام"] for row in found]
    assert len(found) == 4

    admin = make_user("مدير النظام")
    assign(admin, Role.SYSTEM_ADMIN)
    before = AuditEvent.objects.filter(action=EXPORT).count()
    assert client_for(admin).get(EXPORT_URL).status_code == 403
    # A refused export leaves no trace of a file that never left.
    assert AuditEvent.objects.filter(action=EXPORT).count() == before


@pytest.mark.django_db
def test_no_identity_contact_or_guardian_leaves_in_the_file(
    client_for: ClientFor, chief: User, listed: list[Enrollment]
) -> None:
    student = listed[0].student
    # A guardian named apart from the student, so the name is looked for alone.
    student.guardian_name = "ولي أمر بعيد الاسم"
    student.save(update_fields=["guardian_name"])
    answer = client_for(chief).get(EXPORT_URL)
    cells = " ".join(str(value) for row in sheet_of(answer) for value in row if value is not None)

    for withheld in (student.phone, student.guardian_phone, student.id_document_no):
        assert withheld not in cells
    assert student.guardian_name not in cells


@pytest.mark.django_db
def test_a_name_that_reads_as_a_formula_is_kept_as_text(
    client_for: ClientFor, chief: User, program: Program, year: AcademicYear
) -> None:
    enroll_directly(program, year, chief, name_ar='=HYPERLINK("http://x","y")')

    answer = client_for(chief).get(EXPORT_URL)
    book = load_workbook(BytesIO(answer.content))
    sheet = book.worksheets[0]
    name = next(
        cell for row in sheet.iter_rows() for cell in row if str(cell.value).startswith("=HYPER")
    )
    assert name.data_type == "s"


@pytest.mark.django_db
def test_each_export_is_kept_in_the_audit_log_with_its_filters_and_rows(
    client_for: ClientFor, chief: User, listed: list[Enrollment]
) -> None:
    client = client_for(chief)
    client.get(EXPORT_URL, {"status": "frozen", "nonsense": "x"})
    client.get(EXPORT_URL, {"status": "frozen", "nonsense": "x"})

    events = list(AuditEvent.objects.filter(action=EXPORT).order_by("id"))
    # Asked twice, the file left twice: each time is its own row.
    assert len(events) == 2
    event = events[0]
    assert event.actor == chief
    assert event.data["rows"] == 1
    assert event.data["filters"] == {"status": "frozen"}
    assert len(event.data["file_sha256"]) == 64


# The same list for a page to print, or save as PDF from the browser.

PRINT_URL = "/api/v1/fees/students/print/"


@pytest.mark.django_db
def test_the_printed_list_is_the_files_rows_with_its_header_and_totals(
    client_for: ClientFor, chief: User, listed: list[Enrollment]
) -> None:
    answer = client_for(chief).get(PRINT_URL, {"owes": "yes", "order": "owed"})

    assert answer.status_code == 200, answer.content
    body = answer.json()
    assert [row["system_no"] for row in body["rows"]] == [
        "BA-00001",
        "IT-00002",
        "IT-00001",
        "IT-00003",
    ]
    assert body["count"] == 4
    second = body["rows"][1]
    # Codes the page names from its own guide of states, and money as text with its currency.
    assert second["admin_status"] == "active"
    assert second["payment_status"] is None
    assert second["owed"] == "300000.00"
    assert second["currency"] == "SDG"
    assert body["filters"] == ["المتبقي: عليه متبقٍ"]
    assert body["taken_by"] == chief.full_name
    assert {(row["currency"], row["owed"]) for row in body["totals"]} == {
        ("SDG", "1230000.00"),
        ("USD", "700.00"),
    }


@pytest.mark.django_db
def test_the_printed_list_follows_a_chosen_status(
    client_for: ClientFor, chief: User, listed: list[Enrollment]
) -> None:
    body = client_for(chief).get(PRINT_URL, {"status": "frozen"}).json()

    assert [row["system_no"] for row in body["rows"]] == ["IT-00004"]
    assert body["filters"] == ["الحالة: مجمَّد"]


@pytest.mark.django_db
def test_the_printed_list_keeps_to_the_readers_departments_and_refuses_others(
    client_for: ClientFor,
    make_user: MakeUser,
    assign: Assign,
    registrar: User,
    listed: list[Enrollment],
) -> None:
    body = client_for(registrar).get(PRINT_URL).json()
    assert "BA-00001" not in [row["system_no"] for row in body["rows"]]
    assert body["count"] == 4

    admin = make_user("مدير النظام")
    assign(admin, Role.SYSTEM_ADMIN)
    before = AuditEvent.objects.filter(action=PRINT).count()
    assert client_for(admin).get(PRINT_URL).status_code == 403
    assert AuditEvent.objects.filter(action=PRINT).count() == before


@pytest.mark.django_db
def test_no_identity_contact_or_guardian_is_printed(
    client_for: ClientFor, chief: User, listed: list[Enrollment]
) -> None:
    student = listed[0].student
    student.guardian_name = "ولي أمر بعيد الاسم"
    student.save(update_fields=["guardian_name"])

    text = client_for(chief).get(PRINT_URL).content.decode()

    for withheld in (
        student.phone,
        student.guardian_phone,
        student.id_document_no,
        student.guardian_name,
    ):
        assert withheld not in text
    assert set(client_for(chief).get(PRINT_URL).json()["rows"][0]) == {
        "system_no",
        "name_ar",
        "university_no",
        "department",
        "program",
        "admission_year",
        "admin_status",
        "level_no",
        "semester_no",
        "term_half_label",
        "term_year",
        "payment_status",
        "owed",
        "currency",
    }


@pytest.mark.django_db
def test_each_printed_list_is_kept_in_the_audit_log(
    client_for: ClientFor, chief: User, listed: list[Enrollment]
) -> None:
    client_for(chief).get(PRINT_URL, {"status": "frozen", "nonsense": "x"})

    event = AuditEvent.objects.get(action=PRINT)
    assert event.actor == chief
    assert event.data == {"rows": 1, "filters": {"status": "frozen"}}
    # Printing is not a file: no export row is written for it.
    assert not AuditEvent.objects.filter(action=EXPORT).exists()


@pytest.mark.django_db
def test_the_printed_list_counts_students_apart_from_their_rows(
    client_for: ClientFor,
    chief: User,
    program: Program,
    ba_program: Program,
    year: AcademicYear,
) -> None:
    """A student with an enrollment in each of two departments is one student, two rows."""
    first = enroll_directly(ba_program, year, chief)
    Enrollment.objects.create(
        student=first.student,
        program=program,
        admission_year=year,
        study_start_year=year,
        admission_path="regular",
        currency_id="SDG",
        tuition_annual_base="600000.00",
        tuition_annual_net="600000.00",
        created_by=chief,
    )

    body = client_for(chief).get(PRINT_URL).json()

    assert body["count"] == 2
    assert body["students"] == 1
    assert {row["system_no"] for row in body["rows"]} == {first.student.system_no}


@pytest.mark.django_db
def test_the_file_and_the_print_follow_the_year_and_semester_studied(
    client_for: ClientFor, chief: User, listed: list[Enrollment], year: AcademicYear
) -> None:
    for enrollment, half in ((listed[0], 1), (listed[1], 2)):
        TermRegistration.objects.create(
            enrollment=enrollment,
            term=Term.objects.get(year=year, half=half),
            level_no=1,
            semester_no=half,
            created_by=chief,
        )
    asked = {"study_year": year.pk, "semester": 2}
    client = client_for(chief)

    rows = sheet_of(client.get(EXPORT_URL, asked))
    body = client.get(PRINT_URL, asked).json()

    said = [f"العام الدراسي: {year.name}", "الفصل الدراسي: 2"]
    found = table(rows)
    assert [row["رقم النظام"] for row in found] == ["IT-00002"]
    assert found[0]["الفصل الدراسي"] == 2
    assert rows[2][0] == " · ".join(said)
    # The total is of the rows in the file, not of the whole college.
    assert list(totals(rows).values()) == [300000]
    assert [row["system_no"] for row in body["rows"]] == ["IT-00002"]
    assert body["filters"] == said
    # The log says what each was narrowed to.
    kept = {"study_year": str(year.pk), "semester": "2"}
    for action in (EXPORT, PRINT):
        assert AuditEvent.objects.get(action=action).data["filters"] == kept
    # What the list says it owes follows the same filters.
    owed = client.get("/api/v1/fees/students/owed-total/", asked).json()
    assert [row["owed"] for row in owed] == ["300000.00"]


@pytest.mark.django_db
@pytest.mark.parametrize("name", ["department", "program", "year"])
def test_a_filter_chosen_by_its_row_is_named_in_the_file_and_the_print(
    client_for: ClientFor,
    chief: User,
    listed: list[Enrollment],
    program: Program,
    year: AcademicYear,
    name: str,
) -> None:
    """The cohort's name is no column: asked for as one, both answered with an error."""
    chosen, said = {
        "department": (program.department.pk, f"القسم: {program.department.name}"),
        "program": (program.pk, f"البرنامج: {program.name}"),
        "year": (year.pk, f"الدفعة: {year.name}"),
    }[name]
    client = client_for(chief)

    assert sheet_of(client.get(EXPORT_URL, {name: chosen}))[2][0] == said
    assert client.get(PRINT_URL, {name: chosen}).json()["filters"] == [said]
