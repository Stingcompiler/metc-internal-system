"""Names in the order of their letters: the same order from every server, in SQL and in Python.

A database's collation differs from one server to another (en_US on one, C or ar on the next),
so a list ordered by it moves when the college changes host. Here a name is ordered by its
letters folded to one form each, as a reader of an Arabic list expects: the hamza forms of alef
sit with alef, alef maqsura and yeh with hamza with yeh, teh marbuta with heh, and the marks
and the tatweel count for nothing. Then by the name as written, so two spellings of one name
always come in one order, then by the row's id. The folded letters are compared by code point,
which for the Arabic letters is the order of the alphabet.

Built from code points so the rules read as what they are, and so no letter in this file can
be mistaken for interface text.
"""

from django.db.models import F, Func, TextField, Value
from django.db.models.expressions import OrderBy
from django.db.models.functions import Collate

_ALEF = chr(0x0627)
_YEH = chr(0x064A)
_HEH = chr(0x0647)
_WAW = chr(0x0648)

# Each of these letters is ordered as the letter it maps to.
_AS = {
    0x0622: _ALEF,  # alef with madda
    0x0623: _ALEF,  # alef with hamza above
    0x0625: _ALEF,  # alef with hamza below
    0x0671: _ALEF,  # alef wasla
    0x0649: _YEH,  # alef maqsura
    0x0626: _YEH,  # yeh with hamza
    0x0629: _HEH,  # teh marbuta
    0x0624: _WAW,  # waw with hamza
}
# These count for nothing: the tatweel, and the marks from fathatan to sukun and the dagger alef.
_IGNORED = [0x0640, *range(0x064B, 0x0653), 0x0670]

_FROM = "".join(chr(point) for point in [*_AS, *_IGNORED])
_TO = "".join(_AS.values())
_TABLE = str.maketrans(
    {chr(point): letter for point, letter in _AS.items()} | dict.fromkeys(_IGNORED)
)


def folded(name: str) -> str:
    """The letters a name is ordered by."""
    return name.translate(_TABLE)


def name_key(name: str) -> tuple[str, str]:
    """Python's half of the order: sort by this, then by the row's id."""
    return (folded(name), name)


def by_name(field: str) -> list[OrderBy]:
    """The database's half of the order, for order_by(*by_name(...), "id")."""
    # translate() drops a letter that has no counterpart, as the table above does.
    letters = Func(
        F(field), Value(_FROM), Value(_TO), function="translate", output_field=TextField()
    )
    return [Collate(letters, "C").asc(), Collate(F(field), "C").asc()]
