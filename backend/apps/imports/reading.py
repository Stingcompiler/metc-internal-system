"""Read an uploaded template into rows of clean values, each with what is wrong with it.

Nothing here reads the database: a row is checked on its own, as text, number or
date. What a row means against the system (the program, the year, a student
already on file) is checked by the services. A cell is never trusted as a float:
a number Excel stored is read back through its text, and an amount with more
than two decimals is refused, not rounded.
"""

import re
from dataclasses import dataclass, field
from datetime import date, datetime
from decimal import Decimal, InvalidOperation
from typing import Any

from apps.imports.template import DATE, MONEY, SHEETS, WHOLE, YEAR, Column
from apps.kernel import workbooks
from apps.students.names import searchable

MAX_ROWS = 20_000
"""More lines than the college has students many times over: a bigger file is a mistake."""

_SEPARATORS = re.compile(r"[,٬\s]")
_DAY_FIRST = re.compile(r"(\d{1,2})[/\-.](\d{1,2})[/\-.](\d{4})")
_ISO = re.compile(r"(\d{4})-(\d{1,2})-(\d{1,2})")
_YEAR = re.compile(r"(\d{4})")


@dataclass
class Problem:
    column: str
    code: str
    message: str

    def as_json(self) -> dict[str, str]:
        return {"column": self.column, "code": self.code, "message": self.message}


@dataclass
class Row:
    sheet: str
    row_no: int
    values: dict[str, str]
    problems: list[Problem] = field(default_factory=list)
    warnings: list[Problem] = field(default_factory=list)

    @property
    def key(self) -> str:
        return self.values.get("key", "")


@dataclass
class Read:
    rows: list[Row]
    problems: list[tuple[str, Problem]]
    """What concerns a sheet as a whole, by sheet: missing, a column missing, too long."""


class Unreadable(Exception):
    pass


def _text(value: Any) -> str:
    if value is None:
        return ""
    if isinstance(value, float) and value.is_integer():
        value = int(value)
    if isinstance(value, datetime | date):
        return value.isoformat()
    return " ".join(str(value).split())


def _date(value: Any, text: str) -> str:
    if isinstance(value, datetime):
        return value.date().isoformat()
    if isinstance(value, date):
        return value.isoformat()
    plain = searchable(text)
    found = _ISO.fullmatch(plain)
    if found:
        year, month, day = (int(part) for part in found.groups())
    else:
        found = _DAY_FIRST.fullmatch(plain)
        if not found:
            raise ValueError
        day, month, year = (int(part) for part in found.groups())
    return date(year, month, day).isoformat()


def _number(text: str) -> Decimal:
    plain = _SEPARATORS.sub("", searchable(text)).replace("٫", ".")
    try:
        number = Decimal(plain)
    except InvalidOperation:
        raise ValueError from None
    if not number.is_finite():
        raise ValueError
    return number


def _clean(column: Column, value: Any) -> str:
    """The cell as stored, or ValueError with the column's kind unmet."""
    text = _text(value)
    if not text:
        return _clean(column, column.default) if column.default else ""
    if column.choices:
        for shown, stored in column.choices:
            if searchable(text) == searchable(shown) or text == stored:
                return stored
        raise ValueError
    if column.kind == DATE:
        return _date(value, text)
    if column.kind == YEAR:
        found = _YEAR.match(searchable(text))
        if not found:
            raise ValueError
        return found.group(1)
    if column.kind == WHOLE:
        number = _number(text)
        if number != number.to_integral_value() or number < 0:
            raise ValueError
        return str(int(number))
    if column.kind == MONEY:
        number = _number(text)
        if number < 0 or number != number.quantize(Decimal("0.01")):
            raise ValueError
        return str(number.quantize(Decimal("0.01")))
    return text


_KIND_MESSAGES = {
    DATE: "تاريخ يوم/شهر/سنة أو سنة-شهر-يوم",
    YEAR: "سنة بداية العام، مثل 2024",
    WHOLE: "عدد صحيح",
    MONEY: "مبلغ لا يقل عن صفر بخانتين عشريتين على الأكثر",
}


def _expected(column: Column) -> str:
    if column.choices:
        return "إحدى القيم: " + "، ".join(shown for shown, _ in column.choices)
    return _KIND_MESSAGES.get(column.kind, "نص")


def read(content: bytes) -> Read:
    """Every line of every sheet the template names. Unreadable for a file that is not one."""
    try:
        book = workbooks.open_workbook(content)
    except workbooks.Broken as error:
        raise Unreadable from error
    rows: list[Row] = []
    problems: list[tuple[str, Problem]] = []
    try:
        for sheet, (title, columns) in SHEETS.items():
            if title not in book.sheetnames:
                problems.append(
                    (sheet, Problem(title, "SHEET_MISSING", f"لا ورقة باسم «{title}» في الملف."))
                )
                continue
            lines = workbooks.scanned(book[title].iter_rows(values_only=True))
            headers = [_text(cell) for cell in next(lines, ())]
            where: dict[str, int] = {}
            for column in columns:
                if column.header in headers:
                    where[column.field] = headers.index(column.header)
                elif column.required:
                    problems.append(
                        (
                            sheet,
                            Problem(
                                column.header,
                                "COLUMN_MISSING",
                                f"لا عمود «{column.header}» في ورقة «{title}».",
                            ),
                        )
                    )
            for row_no, line in enumerate(lines, start=2):
                if all(_text(cell) == "" for cell in line):
                    continue
                if len(rows) >= MAX_ROWS:
                    problems.append(
                        (sheet, Problem(title, "TOO_MANY_ROWS", f"الملف أكثر من {MAX_ROWS} سطر."))
                    )
                    return Read(rows, problems)  # the rest is not read
                rows.append(_row(sheet, row_no, columns, where, line))
    except workbooks.Broken as error:
        raise Unreadable from error
    except workbooks.TooManyLines:
        problems.append((sheet, Problem(title, "TOO_MANY_ROWS", f"الملف أكثر من {MAX_ROWS} سطر.")))
    finally:
        book.close()
    return Read(rows, problems)


def _row(
    sheet: str,
    row_no: int,
    columns: tuple[Column, ...],
    where: dict[str, int],
    line: tuple[Any, ...],
) -> Row:
    row = Row(sheet, row_no, {})
    for column in columns:
        index = where.get(column.field)
        value = line[index] if index is not None and index < len(line) else None
        try:
            row.values[column.field] = _clean(column, value)
        except (ValueError, OverflowError, TypeError):
            row.values[column.field] = _text(value)
            row.problems.append(
                Problem(column.header, "VALUE_INVALID", f"«{column.header}»: {_expected(column)}.")
            )
            continue
        # A column missing from the sheet is said once, for the sheet, not on every line.
        if column.required and index is not None and not row.values[column.field]:
            row.problems.append(
                Problem(column.header, "VALUE_REQUIRED", f"«{column.header}» فارغ.")
            )
    return row
