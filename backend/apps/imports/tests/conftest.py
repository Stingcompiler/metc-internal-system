"""A filled start-up template, built in memory the way the college would fill it."""

from io import BytesIO
from typing import Any

import pytest
from openpyxl import Workbook

from apps.access.models import Role
from apps.college.models import AcademicYear, Program, Term
from apps.college.tests.closing import as_closed
from apps.identity.models import User
from apps.imports.template import SHEETS
from apps.students.tests.conftest import (  # noqa: F401 - fixtures shared with the students tests
    ba_program,
    chief,
    program,
    registrar,
    year,
)
from conftest import Assign, MakeUser

Book = dict[str, list[dict[str, Any]]]
"""Sheet title → its lines, each a header → value."""


def student(key: str = "OLD-001", **changes: Any) -> dict[str, Any]:
    """A synthetic student who studied two terms last year and is in semester 2."""
    line: dict[str, Any] = {
        "المفتاح": key,
        "رمز القسم": "IT",
        "البرنامج": "علوم الحاسوب",
        "الاسم بالعربية": "سلمى عثمان الطيب",
        "الاسم بالإنجليزية": "Salma Osman Altayeb",
        "تاريخ الميلاد": "01/09/2005",
        "الجنسية": "سودانية",
        "نوع الهوية": "الرقم الوطني",
        "رقم الهوية": f"220-{key[-3:]}-0001",
        "الهاتف": "0911000111",
        "ولي الأمر": "عثمان الطيب",
        "هاتف ولي الأمر": "0912000222",
        "نوع الشهادة السابقة": "شهادة سودانية",
        "تاريخ الشهادة السابقة": "2024-06-30",
        "عام القبول": 2025,
        "رسوم الدراسة السنوية": 500000,
        "عام آخر قيد": "2025-2026",
        "نصف العام": 2,
        "الفصل الدراسي": 2,
    }
    line.update(changes)
    return line


def charge(key: str = "OLD-001", **changes: Any) -> dict[str, Any]:
    line: dict[str, Any] = {
        "المفتاح": key,
        "العام": 2025,
        "نصف العام": 2,
        "الفصل الدراسي": 2,
        "نوع الرسوم": "رسوم الدراسة",
        "المستحق": "250,000",
        "المسدد": 100000,
    }
    line.update(changes)
    return line


def good() -> Book:
    return {
        "الطلاب": [student("OLD-001"), student("OLD-002", **{"الاسم بالعربية": "مريم آدم"})],
        "المستحقات": [
            charge("OLD-001"),
            charge("OLD-001", **{"نوع الرسوم": "رسوم التسجيل", "المستحق": 50000, "المسدد": None}),
        ],
        "البنوك": [
            {"البنك": "بنك الخرطوم", "رقم الحساب": "1234", "العملة": "SDG", "الرصيد": 900000}
        ],
        "الخزينة": [{"العملة": "SDG", "الرصيد": 120000.5}],
    }


def workbook(book: Book, *, drop: tuple[str, ...] = ()) -> bytes:
    """The book as an xlsx file: every sheet the template names, with its headers.

    `drop` names headers to leave out, to try a file that lacks a column.
    """
    out = Workbook()
    for title, columns in SHEETS.values():
        sheet = out.create_sheet(title)
        headers = [column.header for column in columns if column.header not in drop]
        sheet.append(headers)
        for line in book.get(title, []):
            sheet.append([line.get(header) for header in headers])
    out.remove(out.worksheets[0])
    buffer = BytesIO()
    out.save(buffer)
    return buffer.getvalue()


@pytest.fixture
def last_year(chief: User) -> AcademicYear:  # noqa: F811
    closed = AcademicYear.objects.create(start_year=2025, opened_by=chief, **as_closed(chief))
    for half in Term.Half:
        Term.objects.create(year=closed, half=half)
    return closed


@pytest.fixture
def finance_manager(make_user: MakeUser, assign: Assign) -> User:
    user = make_user("المدير المالي")
    assign(user, Role.FINANCE_MANAGER)
    return user


@pytest.fixture
def system(
    program: Program,  # noqa: F811
    last_year: AcademicYear,
    year: AcademicYear,  # noqa: F811
) -> Program:
    """What the good book refers to is in the system: the program, both years and their terms."""
    return program
