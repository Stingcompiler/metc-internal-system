"""Uploading the start-up template: every row read, checked, and kept with what was found."""

from io import BytesIO
from typing import Any

import pytest
from openpyxl import load_workbook

from apps.audit.models import AuditEvent
from apps.college.models import Program
from apps.identity.models import User
from apps.imports import services, template
from apps.imports.models import ImportBatch, ImportRow
from apps.imports.tests.conftest import Book, charge, good, workbook
from apps.kernel.errors import InvalidInput, NotAllowed
from apps.students.models import PriorCertificateType, Student
from conftest import enroll_directly


def upload(actor: User, book: Book | bytes, **changes: Any) -> ImportBatch:
    content = book if isinstance(book, bytes) else workbook(book)
    values: dict[str, Any] = {"file_name": "سجلات.xlsx", "reference": "سجلات ٣٠ نوفمبر ٢٠٢٦"}
    values.update(changes)
    return services.upload(actor=actor, content=content, **values)


def found(batch: ImportBatch, sheet: str = "students") -> dict[int, list[str]]:
    """The codes of the problems on each line of a sheet."""
    return {
        row.row_no: [problem["code"] for problem in row.problems]
        for row in batch.rows.filter(sheet=sheet)
        if row.problems
    }


def warned(batch: ImportBatch) -> dict[int, list[str]]:
    return {
        row.row_no: [warning["code"] for warning in row.warnings]
        for row in batch.rows.all()
        if row.warnings
    }


# The template.


def test_the_template_has_a_guide_and_each_sheet_with_its_headers() -> None:
    book = load_workbook(BytesIO(template.build()))
    assert book.sheetnames == [template.GUIDE, "الطلاب", "المستحقات", "البنوك", "الخزينة"]
    for title, columns in template.SHEETS.values():
        sheet = book[title]
        assert [cell.value for cell in sheet[1]] == [column.header for column in columns]
        assert sheet.sheet_view.rightToLeft


def test_the_blank_template_reads_as_no_rows_and_no_problems(chief: User) -> None:
    batch = upload(chief, template.build())
    assert batch.status == ImportBatch.Status.READY
    assert not batch.rows.exists()


# A good file.


def test_a_good_file_is_kept_ready_with_each_value_cleaned(chief: User, system: Program) -> None:
    batch = upload(chief, good())

    assert batch.status == ImportBatch.Status.READY
    assert batch.reference == "سجلات ٣٠ نوفمبر ٢٠٢٦"
    assert len(batch.file_sha256) == 64
    first = batch.rows.get(sheet="students", row_no=2)
    assert first.key == "OLD-001"
    assert {name: first.values[name] for name in ("birth_date", "admission_year", "last_year")} == {
        "birth_date": "2005-09-01",
        "admission_year": "2025",
        "last_year": "2025",
    }
    assert first.values["id_document_kind"] == "national_id"
    assert first.values["admission_path"] == "regular"
    assert first.values["entry_level_no"] == "1"
    assert first.values["tuition_annual_base"] == "500000.00"
    assert first.values["credit"] == "0.00"
    tuition = batch.rows.get(sheet="charges", row_no=2)
    assert tuition.values["fee_type"] == "tuition"
    assert tuition.values["owed"] == "250000.00"
    assert tuition.values["paid"] == "100000.00"
    registration = batch.rows.get(sheet="charges", row_no=3)
    assert registration.values["paid"] == "0.00"
    assert batch.rows.get(sheet="cash").values["balance"] == "120000.50"

    summary = services.summary(batch)
    assert summary.rows == {"students": 2, "charges": 2, "banks": 1, "cash": 1}
    assert summary.students_by_department == {"IT": 2}
    assert (summary.with_problems, summary.with_warnings) == (0, 0)
    event = AuditEvent.objects.get(action=services.UPLOAD)
    assert event.data["rows"] == {"students": 2, "charges": 2, "banks": 1, "cash": 1}


def test_uploading_writes_no_student_file(chief: User, system: Program) -> None:
    upload(chief, good())
    assert not Student.objects.exists()


def test_arabic_digits_and_separators_read_as_numbers(chief: User, system: Program) -> None:
    book = good()
    book["المستحقات"][0]["المستحق"] = "٢٥٠٬٠٠٠٫٥٠"
    batch = upload(chief, book)
    assert batch.rows.get(sheet="charges", row_no=2).values["owed"] == "250000.50"


# What is wrong with a row on its own.


@pytest.mark.parametrize(
    ("change", "code"),
    [
        ({"تاريخ الميلاد": "31/02/2005"}, "VALUE_INVALID"),
        ({"نوع الهوية": "رخصة"}, "VALUE_INVALID"),
        ({"رسوم الدراسة السنوية": "500000.005"}, "VALUE_INVALID"),
        ({"رسوم الدراسة السنوية": -5}, "VALUE_INVALID"),
        ({"الفصل الدراسي": 2.5}, "VALUE_INVALID"),
        ({"عام القبول": "قديم"}, "VALUE_INVALID"),
        ({"الهاتف": None}, "VALUE_REQUIRED"),
    ],
)
def test_a_value_of_the_wrong_kind_is_a_problem_on_its_line(
    chief: User, system: Program, change: dict[str, Any], code: str
) -> None:
    book = good()
    book["الطلاب"][0].update(change)
    batch = upload(chief, book)
    assert batch.status == ImportBatch.Status.PROBLEMS
    assert found(batch) == {2: [code]}


def test_a_missing_sheet_or_column_is_said_once_for_the_sheet(chief: User, system: Program) -> None:
    content = workbook(good(), drop=("الهاتف",))
    batch = upload(chief, content)
    whole = batch.rows.get(sheet="students", row_no=0)
    assert [problem["code"] for problem in whole.problems] == ["COLUMN_MISSING"]
    assert found(batch) == {0: ["COLUMN_MISSING"]}
    assert batch.status == ImportBatch.Status.PROBLEMS


def test_a_file_that_is_not_a_workbook_is_refused(chief: User) -> None:
    with pytest.raises(InvalidInput) as refused:
        upload(chief, b"name,phone\n")
    assert refused.value.code == "FILE_UNREADABLE"
    assert not ImportBatch.objects.exists()


def test_a_file_too_large_is_refused(chief: User) -> None:
    with pytest.raises(InvalidInput) as refused:
        upload(chief, b"0" * (services.MAX_BYTES + 1))
    assert refused.value.code == "FILE_TOO_LARGE"


def test_the_source_document_is_required(chief: User) -> None:
    with pytest.raises(InvalidInput) as refused:
        upload(chief, template.build(), reference="  ")
    assert refused.value.code == "REFERENCE_REQUIRED"


# What a row means against the others and the system.


def test_a_key_or_an_identity_twice_is_a_problem_on_both_lines(
    chief: User, system: Program
) -> None:
    book = good()
    book["الطلاب"][1]["المفتاح"] = "OLD-001"
    book["الطلاب"][1]["رقم الهوية"] = book["الطلاب"][0]["رقم الهوية"]
    batch = upload(chief, book)
    assert found(batch) == {2: ["KEY_REPEATED", "ID_REPEATED"], 3: ["KEY_REPEATED", "ID_REPEATED"]}


def test_a_line_with_no_identity_number_is_not_taken_for_a_file_opened_from_a_list(
    chief: User, system: Program, last_year: Any
) -> None:
    # A listed file has no identity number yet. A line that has none either is refused
    # for that, and is not said to be that student.
    Student.objects.create(
        system_no="IT-00070",
        name_ar="منى الطيب إدريس",
        name_search="مني الطيب ادريس",
        university_no="U-2026-0070",
        incomplete=True,
        prior_certificate_type=PriorCertificateType.objects.get(code="sudanese"),
        created_by=chief,
    )
    book = good()
    book["الطلاب"][0]["رقم الهوية"] = ""
    batch = upload(chief, book)
    assert found(batch) == {2: ["VALUE_REQUIRED"]}


def test_a_student_already_on_file_is_a_problem(
    chief: User, system: Program, last_year: Any
) -> None:
    on_file = enroll_directly(system, last_year, chief).student
    Student.objects.filter(pk=on_file.pk).update(id_document_no="220OLD0001")
    book = good()
    book["الطلاب"][0]["رقم الهوية"] = "220 old 0001"
    batch = upload(chief, book)
    assert found(batch) == {2: ["STUDENT_EXISTS"]}


@pytest.mark.parametrize(
    ("change", "code"),
    [
        ({"البرنامج": "الطب"}, "PROGRAM_NOT_FOUND"),
        ({"رمز القسم": "BA"}, "PROGRAM_NOT_FOUND"),
        ({"نوع الشهادة السابقة": "شهادة يمنية"}, "CERTIFICATE_TYPE_NOT_FOUND"),
        ({"عام القبول": 2019}, "YEAR_NOT_FOUND"),
        ({"عام آخر قيد": 2030}, "YEAR_NOT_FOUND"),
    ],
)
def test_what_the_system_does_not_have_is_a_problem(
    chief: User, system: Program, change: dict[str, Any], code: str
) -> None:
    book = good()
    book["الطلاب"][0].update(change)
    batch = upload(chief, book)
    assert found(batch) == {2: [code]}


def test_names_are_matched_however_they_are_typed(chief: User, system: Program) -> None:
    book = good()
    book["الطلاب"][0].update({"البرنامج": " علوم  الحاسوب ", "رمز القسم": "it"})
    book["الطلاب"][1]["نوع الشهادة السابقة"] = "sudanese"
    batch = upload(chief, book)
    assert batch.status == ImportBatch.Status.READY


@pytest.mark.parametrize(
    ("change", "code"),
    [
        ({"المفتاح": "OLD-999"}, "KEY_UNKNOWN"),
        ({"المسدد": 300000}, "PAID_ABOVE_OWED"),
        ({"المستحق": 0}, "OWED_REQUIRED"),
        ({"العام": 2019}, "TERM_NOT_FOUND"),
        ({"الفصل الدراسي": 4}, "SEMESTER_DIFFERS"),
    ],
)
def test_a_charge_line_is_checked_against_its_student(
    chief: User, system: Program, change: dict[str, Any], code: str
) -> None:
    book = good()
    book["المستحقات"][0].update(change)
    batch = upload(chief, book)
    assert code in found(batch, "charges")[2]


def test_one_fee_twice_in_a_term_is_a_problem(chief: User, system: Program) -> None:
    book = good()
    book["المستحقات"].append(charge("OLD-001"))
    batch = upload(chief, book)
    assert found(batch, "charges") == {2: ["LINE_REPEATED"], 4: ["LINE_REPEATED"]}


def test_an_unknown_currency_or_a_repeated_account_is_a_problem(
    chief: User, system: Program
) -> None:
    book = good()
    book["البنوك"].append(dict(book["البنوك"][0]))
    book["الخزينة"][0]["العملة"] = "eur"
    batch = upload(chief, book)
    assert found(batch, "banks") == {2: ["LINE_REPEATED"], 3: ["LINE_REPEATED"]}
    assert found(batch, "cash") == {2: ["CURRENCY_UNKNOWN"]}


def test_a_likely_twin_and_a_standing_other_than_active_are_warnings(
    chief: User, system: Program
) -> None:
    book = good()
    book["الطلاب"][1]["الاسم بالعربية"] = "سلمي عثمان الطيّب"
    book["الطلاب"][0]["الحالة"] = "متخرج"
    batch = upload(chief, book)
    assert batch.status == ImportBatch.Status.READY
    assert warned(batch) == {
        2: ["POSSIBLE_DUPLICATE", "STATUS_AFTER_POSTING"],
        3: ["POSSIBLE_DUPLICATE"],
    }
    assert [row.row_no for row in services.flagged(batch)] == [2, 3]


# Who may.


def test_only_the_chief_registrar_uploads(
    registrar: User, finance_manager: User, system: Program
) -> None:
    for someone in (registrar, finance_manager):
        with pytest.raises(NotAllowed):
            upload(someone, good())
    assert not ImportBatch.objects.exists()


def test_the_finance_manager_reads_the_batches_and_a_registrar_does_not(
    chief: User, registrar: User, finance_manager: User, system: Program
) -> None:
    batch = upload(chief, good())
    assert list(services.batches_for(finance_manager)) == [batch]
    with pytest.raises(NotAllowed):
        services.batches_for(registrar)


def test_the_same_file_again_is_another_batch_checked_anew(chief: User, system: Program) -> None:
    # The same bytes: a workbook written twice carries the second it was written in.
    content = workbook(good())
    first = upload(chief, content)
    second = upload(chief, content)
    assert first.file_sha256 == second.file_sha256
    assert ImportBatch.objects.count() == 2
    assert (
        ImportRow.objects.filter(batch=second).count()
        == ImportRow.objects.filter(batch=first).count()
    )


def test_a_term_s_semester_must_agree_with_the_students_sheet(chief: User, system: Program) -> None:
    book = good()
    for line in book["المستحقات"]:
        line["الفصل الدراسي"] = 3
    batch = upload(chief, book)
    assert found(batch, "charges") == {2: ["SEMESTER_DIFFERS"], 3: ["SEMESTER_DIFFERS"]}


def test_the_workbook_is_read_with_its_xml_defused() -> None:
    from openpyxl.xml import DEFUSEDXML

    assert DEFUSEDXML
