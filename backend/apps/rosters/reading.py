"""Read a list of students out of an Excel file: a name and a university number a line.

The college's lists are its own files, not a template of ours, so the reading
looks for the two columns by their headers wherever they stand: the first sheet
that has, within its first lines, a header saying «اسم» and one saying «جامعي».
Nothing here reads the database, and nothing else in the file is kept.
"""

from dataclasses import dataclass
from io import BytesIO
from typing import Any

from openpyxl import Workbook
from openpyxl.styles import Font

from apps.kernel import workbooks
from apps.students.names import searchable

MAX_ROWS = 5_000
"""One list is one program's intake of a year: a longer one is several lists in one file."""
HEADER_LINES = 15
"""A list often opens with the college's name and the list's title before its headers."""

NAME_HEADER = "اسم الطالب"
NUMBER_HEADER = "الرقم الجامعي"
SEMESTER_HEADER = "الفصل الحالي"
"""Optional, for a list of old students: the semester each studies now."""
SHEET = "القائمة"
GUIDE = "الإرشادات"
GUIDE_LINES: tuple[str, ...] = (
    "قائمة طلاب لنظام كلية الشرق الأوسط التكنولوجية.",
    f"عمودان: «{NAME_HEADER}» و«{NUMBER_HEADER}». سطر لكل طالب، ولا يُترك أيٌّ منهما فارغاً.",
    "القائمة الواحدة لبرنامج واحد ودفعة قبول واحدة. القسم والبرنامج والدفعة ونوع الشهادة "
    "والرسوم تُختار عند الرفع، لا في الملف.",
    f"عمود ثالث اختياري لقائمة الطلاب القدامى: «{SEMESTER_HEADER}»، رقم الفصل الدراسي الذي "
    "يدرسه الطالب الآن. يُكتب لمن تأخر عن دفعته أو توقف، ويُترك فارغاً لمن درس بلا انقطاع.",
    "الأعمدة الأخرى في الملف لا تُقرأ. الرقم الجامعي لا يتكرر في القائمة.",
    "من له ملف بالرقم الجامعي نفسه يُترك كما هو ولا يُفتح له ملف ثانٍ.",
)


_DIGITS = str.maketrans("٠١٢٣٤٥٦٧٨٩۰۱۲۳۴۵۶۷۸۹", "01234567890123456789")


def semester_number(text: str) -> int | None:
    """A semester as written in a file, in Western or Arabic-Indic digits; None if not one."""
    digits = text.translate(_DIGITS)
    return int(digits) if digits.isascii() and digits.isdigit() else None


@dataclass
class Line:
    row_no: int
    name: str
    number: str
    semester: str = ""


class Unreadable(Exception):
    """The file is not an Excel workbook."""


class NoColumns(Exception):
    """No sheet has the two headers within its first lines."""


class TooLong(Exception):
    """More lines than one list holds."""


def _text(value: Any) -> str:
    if value is None:
        return ""
    if isinstance(value, float) and value.is_integer():
        value = int(value)
    return " ".join(str(value).split())


def _is_semester(said: str) -> bool:
    return ("فصل" in said and "حالي" in said) or "current semester" in said


def _headers(
    line: tuple[Any, ...], *, semesters: bool = False
) -> tuple[int | None, int, int | None] | None:
    """Where the name, the number and the semester stand, if this line is the header line.

    A list of students has the name and the number, and may have the semester. A file of
    current semesters (`semesters`) has the number and the semester, and may have the name.
    """
    name = number = semester = None
    for index, cell in enumerate(line):
        said = searchable(_text(cell))
        if semester is None and _is_semester(said):
            semester = index
        elif number is None and ("جامعي" in said or "university" in said):
            number = index
        elif name is None and ("اسم" in said or "name" in said):
            name = index
    if number is None or (semester if semesters else name) is None:
        return None
    return name, number, semester


def read(content: bytes, *, semesters: bool = False) -> list[Line]:
    """Every line under the headers that has anything in the name or the number.

    With `semesters` the file is one of current semesters: its headers are the number and
    the semester, and a line counts when it has a number or a semester.
    """
    try:
        book = workbooks.open_workbook(content)
    except workbooks.Broken as error:
        raise Unreadable from error
    try:
        for sheet in book.worksheets:
            found: list[Line] = []
            where: tuple[int | None, int, int | None] | None = None
            lines = workbooks.scanned(sheet.iter_rows(values_only=True))
            for row_no, line in enumerate(lines, start=1):
                if where is None:
                    where = _headers(line, semesters=semesters)
                    if where is None and row_no >= HEADER_LINES:
                        break
                    continue

                def said(at: int | None, line: tuple[Any, ...] = line) -> str:
                    return _text(line[at]) if at is not None and at < len(line) else ""

                name, number, semester = said(where[0]), said(where[1]), said(where[2])
                if not number and not (semester if semesters else name):
                    continue
                if len(found) >= MAX_ROWS:
                    raise TooLong
                found.append(Line(row_no, name, number, semester))
            if where is not None:
                return found
    except workbooks.Broken as error:
        raise Unreadable from error
    except workbooks.TooManyLines as error:
        raise TooLong from error
    finally:
        book.close()
    raise NoColumns


def template() -> bytes:
    """A blank list with the two headers, and a sheet saying how it is filled."""
    book = Workbook()
    sheet = book.create_sheet(SHEET, 0)
    book.remove(book.worksheets[1])  # the blank sheet a new workbook starts with
    sheet.sheet_view.rightToLeft = True
    sheet.append([NAME_HEADER, NUMBER_HEADER, SEMESTER_HEADER])
    for cell in sheet[1]:
        cell.font = Font(bold=True)
    sheet.column_dimensions["A"].width = 40
    sheet.column_dimensions["B"].width = 22
    sheet.column_dimensions["C"].width = 16
    guide = book.create_sheet(GUIDE)
    guide.sheet_view.rightToLeft = True
    for line in GUIDE_LINES:
        guide.append([line])
    guide.column_dimensions["A"].width = 110
    out = BytesIO()
    book.save(out)
    return out.getvalue()
