"""One spelling for the many ways a name is typed."""

import pytest

from apps.students.names import searchable, tidy


def text(*points: int) -> str:
    return "".join(chr(point) for point in points)


ALEF, YEH, HEH, WAW = 0x0627, 0x064A, 0x0647, 0x0648


@pytest.mark.parametrize(
    ("typed", "folded"),
    [
        (text(0x0623), text(ALEF)),  # hamza above
        (text(0x0625), text(ALEF)),  # hamza below
        (text(0x0622), text(ALEF)),  # madda
        (text(0x0671), text(ALEF)),  # wasla
        (text(0x0649), text(YEH)),  # alef maqsura
        (text(0x0626), text(YEH)),  # yeh with hamza
        (text(0x0629), text(HEH)),  # teh marbuta
        (text(0x0624), text(WAW)),  # waw with hamza
        (text(ALEF, 0x064E, YEH, 0x0651), text(ALEF, YEH)),  # fatha and shadda
        (text(ALEF, 0x0640, YEH), text(ALEF, YEH)),  # tatweel
        (text(0x0661, 0x0662, 0x0669), "129"),  # Arabic-Indic digits
        (text(0x06F4, 0x06F5), "45"),  # Persian digits
        ("  Ahmed   ALI ", "ahmed ali"),
        ("Zo\u00eb", "zoe"),
    ],
)
def test_each_way_of_typing_folds_to_one_spelling(typed: str, folded: str) -> None:
    assert searchable(typed) == folded


def test_tidying_removes_stray_spaces_and_keeps_the_letters_as_typed() -> None:
    typed = "  " + text(0x0623, 0x062D) + "   Ali "

    assert tidy(typed) == text(0x0623, 0x062D) + " Ali"
