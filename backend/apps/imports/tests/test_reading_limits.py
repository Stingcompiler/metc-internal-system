"""A broken or swollen workbook is refused as one, not answered with a server error."""

from io import BytesIO
from zipfile import ZipFile

import pytest

from apps.imports import reading
from apps.imports.tests.conftest import good, workbook
from apps.kernel import workbooks


def _cut(content: bytes, member: str) -> bytes:
    out = BytesIO()
    with ZipFile(BytesIO(content)) as source, ZipFile(out, "w") as target:
        for item in source.infolist():
            data = source.read(item)
            target.writestr(item, data[: len(data) // 2] if item.filename == member else data)
    return out.getvalue()


def test_a_workbook_with_a_broken_sheet_is_unreadable_not_a_crash() -> None:
    with pytest.raises(reading.Unreadable):
        reading.read(_cut(workbook(good()), "xl/worksheets/sheet1.xml"))


def test_a_workbook_larger_unpacked_than_any_template_is_unreadable(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(workbooks, "MAX_UNPACKED", 1_000)
    with pytest.raises(reading.Unreadable):
        reading.read(workbook(good()))


def test_lines_are_counted_as_they_are_read_even_when_blank(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(workbooks, "MAX_SCANNED", 50)
    book = good()
    book["الطلاب"] = book["الطلاب"] + [{"الاسم بالعربية": " "}] * 60

    read = reading.read(workbook(book))

    assert "TOO_MANY_ROWS" in [problem.code for _, problem in read.problems]
