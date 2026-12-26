"""The student list as an Excel file: every row the list shows under its filters, not one page.

The file is read here, above `students`, because each row says what is owed. It carries what
the list carries and no more: no identity document, birth, contact or guardian. Each export
is kept in the audit log, with its filters and how many rows left the system.
"""

from collections.abc import Mapping
from dataclasses import dataclass
from decimal import Decimal
from hashlib import sha256
from io import BytesIO
from typing import Any

from django.db import transaction
from django.db.models import Prefetch
from django.utils import timezone
from openpyxl import Workbook
from openpyxl.cell import Cell
from openpyxl.styles import Font

from apps.audit.services import record
from apps.college.models import AcademicYear, Department, Program
from apps.fees import services
from apps.identity.models import User
from apps.students.models import Enrollment, TermRegistration

EXPORT = "fees.students.export"
PRINT = "fees.students.print"
COLLEGE = "كلية الشرق الأوسط التكنولوجية"
TITLE = "قائمة الطلاب"
SHEET = "الطلاب"
HEADERS = (
    "رقم النظام",
    "الاسم",
    "الرقم الجامعي",
    "القسم",
    "البرنامج",
    "الدفعة",
    "الحالة",
    "المستوى",
    "الفصل الدراسي",
    "آخر فصل قُيِّد فيه",
    "موقف التسجيل",
    "المتبقي",
    "العملة",
)
WIDTHS = (14, 34, 16, 22, 26, 12, 14, 9, 13, 24, 14, 16, 14)
MONEY_FORMAT = "#,##0.00"
NOT_REGISTERED = "لم يُقيَّد"
REGISTRATIONS = {
    "registered": "مسجل أو تم التسجيل",
    "unregistered": "غير مسجل",
    "none": "لم يُقيَّد",
}
OWES = {"yes": "عليه متبقٍ", "no": "لا شيء عليه"}
# A text that opens with one of these is read by Excel as a formula: it is kept as text.
FORMULA_START = ("=", "+", "-", "@")


@dataclass(frozen=True)
class Export:
    content: bytes
    rows: int
    file_name: str


def filters_said(params: Mapping[str, Any]) -> list[str]:
    """What the list was narrowed to, in words, as the file's header says it."""
    said: list[str] = []

    def named(key: str, label: str, model: Any) -> None:
        value = params.get(key) or ""
        if value.isdecimal():
            # Read off the row, not as a column: a year's name is worked out from its number.
            found = model.objects.filter(pk=int(value)).first()
            if found is not None:
                said.append(f"{label}: {found.name}")

    named("department", "القسم", Department)
    named("program", "البرنامج", Program)
    named("year", "الدفعة", AcademicYear)
    named("study_year", "العام الدراسي", AcademicYear)
    semester = params.get("semester") or ""
    if semester.isdecimal():
        said.append(f"الفصل الدراسي: {int(semester)}")
    state = params.get("status")
    if state in Enrollment.Admin.values:
        said.append(f"الحالة: {Enrollment.Admin(state).label}")
    registration = params.get("registration")
    if registration in REGISTRATIONS:
        said.append(f"موقف التسجيل: {REGISTRATIONS[registration]}")
    owes = params.get("owes")
    if owes in OWES:
        said.append(f"المتبقي: {OWES[owes]}")
    sought = (params.get("q") or "").strip()
    if sought:
        said.append(f"البحث: {sought}")
    return said


def _text(cell: Cell, value: str) -> None:
    """A name or a number from a file is written as text, never as a formula."""
    cell.value = value
    if value.startswith(FORMULA_START):
        cell.data_type = "s"


@dataclass(frozen=True)
class Row:
    """One enrollment the list shows, as the file and the printed page both write it."""

    system_no: str
    name_ar: str
    university_no: str
    department: str
    program: str
    admission_year: str
    admin_status: str
    level_no: int | None
    semester_no: int | None
    term_half: int | None
    term_half_label: str
    term_year: str
    payment_status: str | None
    owed: Decimal
    currency: str
    currency_name: str

    def cells(self) -> tuple[Any, ...]:
        """The row as the sheet's columns, in the order of `HEADERS`."""
        return (
            self.system_no,
            self.name_ar,
            self.university_no,
            self.department,
            self.program,
            self.admission_year,
            Enrollment.Admin(self.admin_status).label,
            self.level_no,
            self.semester_no,
            f"{self.term_half_label} {self.term_year}" if self.term_year else "",
            TermRegistration.Payment(self.payment_status).label
            if self.payment_status
            else NOT_REGISTERED,
            self.owed,
            self.currency_name,
        )


def rows_for(user: User, params: Mapping[str, Any]) -> list[Row]:
    """Every enrollment the list shows under `params`, every page, in the list's order."""
    listed, enrollments = services.students_by_owed(user, params)
    studied = Prefetch(
        "registrations",
        queryset=TermRegistration.objects.studied()
        .select_related("term__year")
        .order_by("term__year__start_year", "term__half"),
        to_attr="studied_terms",
    )
    shown = (
        services.with_owed(enrollments)
        .select_related("currency", "program__department", "admission_year")
        .prefetch_related(studied)
    )
    rows: list[Row] = []
    for student in listed.prefetch_related(Prefetch("enrollments", queryset=shown)):
        for enrollment in student.enrollments.all():
            terms = enrollment.studied_terms  # type: ignore[attr-defined]
            last = terms[-1] if terms else None
            rows.append(
                Row(
                    system_no=student.system_no,
                    name_ar=student.name_ar,
                    university_no=student.university_no,
                    department=enrollment.program.department.name,
                    program=enrollment.program.name,
                    admission_year=enrollment.admission_year.name,
                    admin_status=enrollment.admin_status,
                    level_no=last.level_no if last else None,
                    semester_no=last.semester_no if last else None,
                    term_half=last.term.half if last else None,
                    term_half_label=last.term.get_half_display() if last else "",
                    term_year=last.term.year.name if last else "",
                    payment_status=last.payment_status if last else None,
                    owed=Decimal(enrollment.owed),  # type: ignore[attr-defined]
                    currency=enrollment.currency_id,
                    currency_name=enrollment.currency.name,
                )
            )
    return rows


def students_in(rows: list[Row]) -> int:
    """How many students the rows are: one with two enrollments listed is counted once."""
    return len({row.system_no for row in rows})


def totals_of(rows: list[Row]) -> list[tuple[str, str, Decimal]]:
    """What the rows owe, currency by currency by its code: two are never added together."""
    totals: dict[tuple[str, str], Decimal] = {}
    for row in rows:
        key = (row.currency, row.currency_name)
        totals[key] = totals.get(key, Decimal("0")) + row.owed
    return [(code, name, owed) for (code, name), owed in sorted(totals.items())]


def _book(user: User, said: list[str], rows: list[Row]) -> bytes:
    book = Workbook()
    sheet = book.create_sheet(SHEET, 0)
    book.remove(book.worksheets[1])  # the blank sheet a new workbook starts with
    sheet.sheet_view.rightToLeft = True
    taken = timezone.localtime().strftime("%Y/%m/%d %H:%M")
    sheet.append([COLLEGE])
    sheet.append([TITLE])
    sheet.append([" · ".join(said) if said else "بلا تصفية: كل طلاب أقسامك"])
    sheet.append(
        [
            f"استُخرج في {taken} بواسطة {user.full_name} · عدد الطلاب: {students_in(rows)}"
            f" · عدد الصفوف: {len(rows)}"
        ]
    )
    sheet.append([])
    for cell in (sheet["A1"], sheet["A2"]):
        cell.font = Font(bold=True, size=13)
    sheet.append(list(HEADERS))
    header_row = sheet.max_row
    for cell in sheet[header_row]:
        cell.font = Font(bold=True)
    money_column = HEADERS.index("المتبقي") + 1
    for row in rows:
        sheet.append([None] * len(HEADERS))
        line = sheet[sheet.max_row]
        for cell, value in zip(line, row.cells(), strict=True):
            if isinstance(value, str):
                _text(cell, value)
            else:
                cell.value = value
        line[money_column - 1].number_format = MONEY_FORMAT
    # What the list owes, currency by currency: two currencies are never added together.
    totals = totals_of(rows)
    if totals:
        sheet.append([])
    for _code, currency, owed in totals:
        sheet.append([None] * len(HEADERS))
        line = sheet[sheet.max_row]
        line[0].value = "مجموع المتبقي"
        line[0].font = Font(bold=True)
        line[money_column - 1].value = owed
        line[money_column - 1].number_format = MONEY_FORMAT
        line[money_column - 1].font = Font(bold=True)
        line[money_column].value = currency
    for index, width in enumerate(WIDTHS, start=1):
        letter = sheet.cell(row=header_row, column=index).column_letter
        sheet.column_dimensions[letter].width = width
    sheet.freeze_panes = sheet.cell(row=header_row + 1, column=1)
    out = BytesIO()
    book.save(out)
    return out.getvalue()


KNOWN_FILTERS = (
    "q",
    "department",
    "program",
    "year",
    "study_year",
    "semester",
    "status",
    "registration",
    "owes",
    "order",
)


def _known(params: Mapping[str, Any]) -> dict[str, Any]:
    """The filters the list knows, as the audit row keeps them; anything else is left out."""
    return {key: params.get(key) for key in KNOWN_FILTERS if params.get(key)}


def export_students(user: User, params: Mapping[str, Any]) -> Export:
    """The list under `params` as a workbook, and the audit row saying it left the system."""
    said = filters_said(params)
    rows = rows_for(user, params)
    content = _book(user, said, rows)
    with transaction.atomic():
        record(
            actor=user,
            action=EXPORT,
            summary=f"صدّر قائمة الطلاب إلى Excel: {len(rows)} صفاً",
            data={
                "rows": len(rows),
                "filters": _known(params),
                "file_sha256": sha256(content).hexdigest(),
            },
        )
    stamp = timezone.localtime().strftime("%Y%m%d-%H%M")
    return Export(content=content, rows=len(rows), file_name=f"metc-students-{stamp}.xlsx")


@dataclass(frozen=True)
class Printed:
    said: list[str]
    taken_at: Any
    taken_by: str
    rows: list[Row]
    totals: list[tuple[str, str, Decimal]]


def print_students(user: User, params: Mapping[str, Any]) -> Printed:
    """The list under `params` for a page to print, and the audit row saying it was shown.

    The page prints what this returns, and saves it as PDF from the browser: what leaves
    the system is the same as the file's, and is kept in the log the same way.
    """
    said = filters_said(params)
    rows = rows_for(user, params)
    with transaction.atomic():
        record(
            actor=user,
            action=PRINT,
            summary=f"فتح قائمة الطلاب للطباعة: {len(rows)} صفاً",
            data={"rows": len(rows), "filters": _known(params)},
        )
    return Printed(
        said=said,
        taken_at=timezone.now(),
        taken_by=user.full_name,
        rows=rows,
        totals=totals_of(rows),
    )
