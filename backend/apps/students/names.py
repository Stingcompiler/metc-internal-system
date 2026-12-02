"""Names as they are searched: one spelling for the many ways a name is typed.

Built from code points so the rules read as what they are, and so no letter in
this file can be mistaken for interface text.
"""

import re
import unicodedata

_ALEF = chr(0x0627)
_YEH = chr(0x064A)
_HEH = chr(0x0647)
_WAW = chr(0x0648)

# Hamza forms and the wasla fold to a bare alef; alef maqsura to yeh; teh marbuta to heh.
_FOLD = {
    0x0622: _ALEF,
    0x0623: _ALEF,
    0x0625: _ALEF,
    0x0671: _ALEF,
    0x0649: _YEH,
    0x0626: _YEH,
    0x0629: _HEH,
    0x0624: _WAW,
    0x0640: None,  # tatweel
}
# Arabic-Indic and Persian digits become the digits the numbers are stored in.
_FOLD.update({0x0660 + place: str(place) for place in range(10)})
_FOLD.update({0x06F0 + place: str(place) for place in range(10)})

_SPACES = re.compile(r"\s+")


def searchable(text: str) -> str:
    """The text folded for comparison: no marks, one form per letter, lower case, single spaces."""
    decomposed = unicodedata.normalize("NFKD", text)
    unmarked = "".join(char for char in decomposed if not unicodedata.combining(char))
    return _SPACES.sub(" ", unmarked.translate(_FOLD).casefold()).strip()


def tidy(text: str) -> str:
    """What the employee typed, with the stray spaces removed and nothing else changed."""
    return _SPACES.sub(" ", text).strip()
