"""The optional «الفصل الحالي» column of a list (2026-12-13), read wherever it stands."""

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
