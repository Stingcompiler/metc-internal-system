"""Names in the order of their letters, the same from Python and from any server's database."""

import pytest

from apps.college.models import Department
from apps.kernel.letters import by_name, folded, name_key

# Given in an order no rule would keep: hamza forms, teh marbuta, alef maqsura, marks, tatweel.
NAMES = [
    "يوسف",
    "مُنى",
    "إسراء",
    "عائشة",
    "ابراهيم",
    "آمنة",
    "أحمد",
    "بشير",
    "زينب",
    "ثريا",
    "منى",
    "مصطفى",
    "مـصعب",
    "Zed",
]
EXPECTED = [
    "Zed",  # Latin letters come before Arabic ones
    "ابراهيم",
    "أحمد",
    "إسراء",
    "آمنة",
    "بشير",
    "ثريا",
    "زينب",
    "عائشة",
    "مصطفى",
    "مـصعب",  # the tatweel counts for nothing: مصعب, after مصطفى as ط comes before ع
    "منى",  # the same letters as مُنى, which is written with a mark and comes after it
    "مُنى",
    "يوسف",
]


def test_the_letters_a_name_is_ordered_by() -> None:
    assert folded("إسراء") == folded("اسراء")
    assert folded("عائشة") == folded("عايشه")
    assert folded("مُنى") == folded("مني")
    assert folded("مـصعب") == "مصعب"
    assert sorted(NAMES, key=name_key) == EXPECTED


@pytest.mark.django_db
def test_the_database_orders_names_as_python_does_whatever_its_collation() -> None:
    for index, name in enumerate(NAMES):
        Department.objects.create(code=f"N{index:02}", name=name)

    ordered = Department.objects.filter(code__startswith="N").order_by(*by_name("name"), "id")

    assert [one.name for one in ordered] == EXPECTED
