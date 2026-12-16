"""The optional «الفصل الحالي» column of a list (2026-12-13), read wherever it stands."""

from io import BytesIO
from typing import Any
from zipfile import ZipFile

import pytest

from apps.kernel import workbooks
from apps.rosters import reading
from apps.rosters.tests.conftest import book


def test_the_semester_column_is_read_beside_the_two_others_wherever_it_stands() -> None:
    lines = reading.read(
        book(
            [(5, "منى الطيب إدريس", "U-2026-0041"), (None, "خالد بشير حمد", "U-2026-0042")],
            headers=("الفصل الحالي", "اسم الطالب", "الرقم الجامعي"),
        )
    )

    assert [(line.name, line.number, line.semester) for line in lines] == [
        ("منى الطيب إدريس", "U-2026-0041", "5"),
        ("خالد بشير حمد", "U-2026-0042", ""),
    ]


def test_a_list_without_it_reads_as_before() -> None:
    lines = reading.read(book([("منى الطيب إدريس", "U-2026-0041")]))
    assert [(line.name, line.number, line.semester) for line in lines] == [
        ("منى الطيب إدريس", "U-2026-0041", "")
    ]


def test_the_blank_list_offers_it_and_says_how_it_is_filled() -> None:
    assert reading.read(reading.template()) == []
    assert any(reading.SEMESTER_HEADER in line for line in reading.GUIDE_LINES)


def _cut(content: bytes, member: str) -> bytes:
    """The same workbook with one of its parts cut in half, as a broken copy leaves it."""
    out = BytesIO()
    with ZipFile(BytesIO(content)) as source, ZipFile(out, "w") as target:
        for item in source.infolist():
            data = source.read(item)
            target.writestr(item, data[: len(data) // 2] if item.filename == member else data)
    return out.getvalue()


def test_a_workbook_with_a_broken_sheet_is_unreadable_not_a_crash() -> None:
    with pytest.raises(reading.Unreadable):
        reading.read(_cut(book(), "xl/worksheets/sheet1.xml"))


def test_a_workbook_larger_unpacked_than_any_list_is_unreadable(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(workbooks, "MAX_UNPACKED", 1_000)
    with pytest.raises(reading.Unreadable):
        reading.read(book())


def test_lines_are_counted_as_they_are_read_whether_or_not_they_name_anyone(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(workbooks, "MAX_SCANNED", 50)
    lines: list[tuple[Any, ...]] = [("منى الطيب إدريس", "U-2026-0041")]
    lines += [(None, None, "ملاحظة")] * 60
    with pytest.raises(reading.TooLong):
        reading.read(book(lines))
