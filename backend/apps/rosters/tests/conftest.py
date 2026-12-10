from decimal import Decimal
from io import BytesIO
from typing import Any

from openpyxl import Workbook

from apps.college.models import AcademicYear, Program
from apps.fees.tests.conftest import fee, first_term  # noqa: F401 - shared with the fees tests
from apps.identity.models import User
from apps.rosters import services
from apps.rosters.models import Roster
from apps.students.tests.conftest import (  # noqa: F401 - shared with the students tests
    accountant,
    ba_program,
    certificate,
    chief,
    program,
    registrar,
    year,
)

D = Decimal
STUDENTS = [
    ("منى الطيب إدريس", "U-2026-0041"),
    ("خالد بشير حمد", "U-2026-0042"),
    ("سلمى عثمان النور", "U-2026-0043"),
]


def book(
    lines: list[tuple[Any, ...]] | None = None,
    *,
    headers: tuple[Any, ...] = ("اسم الطالب", "الرقم الجامعي"),
    above: list[tuple[Any, ...]] | None = None,
) -> bytes:
    """A list as the college would send it: lines above the headers, then a student a line."""
    made = Workbook()
    sheet = made.active
    for line in above or []:
        sheet.append(list(line))  # type: ignore[union-attr]
    sheet.append(list(headers))  # type: ignore[union-attr]
    for line in STUDENTS if lines is None else lines:
        sheet.append(list(line))  # type: ignore[union-attr]
    out = BytesIO()
    made.save(out)
    return out.getvalue()


def upload(
    actor: User,
    program: Program,  # noqa: F811 - the argument, not the fixture
    year: AcademicYear,  # noqa: F811
    content: bytes | None = None,
    **changes: Any,
) -> Roster:
    values: dict[str, Any] = {
        "file_name": "قائمة علوم الحاسوب.xlsx",
        "content": book() if content is None else content,
        "program_id": program.pk,
        "admission_year_id": year.pk,
        "prior_certificate_type_id": certificate("sudanese").pk,
        "tuition_annual": D("450000.00"),
    }
    return services.upload(actor=actor, **{**values, **changes})


def problems(roster: Roster) -> dict[int, list[str]]:
    """The codes of the problems on each line."""
    return {
        row.row_no: [problem["code"] for problem in row.problems]
        for row in roster.rows.all()
        if row.problems
    }
