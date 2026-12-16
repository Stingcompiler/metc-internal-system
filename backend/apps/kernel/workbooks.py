"""Opening an uploaded Excel workbook so that a broken or swollen one is refused as one.

A workbook is a zip of XML parts. Its size on arrival says little of what it unpacks to,
and the reader in read-only mode parses each sheet only as it is walked, so a broken part
shows itself in the middle of the reading, not when the file is opened. The readers of
lists and of the opening-balance template open through here and walk with `scanned`.
"""

import zlib
from collections.abc import Iterator
from io import BytesIO
from typing import Any
from zipfile import BadZipFile, ZipFile

from openpyxl import load_workbook
from openpyxl.utils.exceptions import InvalidFileException
from openpyxl.workbook.workbook import Workbook

MAX_UNPACKED = 100 * 1024 * 1024
"""What a workbook may unpack to: twenty times the largest the college sends."""
MAX_SCANNED = 100_000
"""Lines walked in one sheet, blank or not: far past any list or template the college fills."""

BROKEN: tuple[type[BaseException], ...] = (
    BadZipFile,
    InvalidFileException,
    KeyError,
    OSError,
    ValueError,
    TypeError,
    EOFError,
    SyntaxError,  # xml.etree's ParseError, for a part cut short
    zlib.error,
)
"""What openpyxl raises, opening or walking, for a file that is not a sound workbook."""


class Broken(Exception):
    """The file is not a sound workbook, or unpacks to more than any the college sends."""


class TooManyLines(Exception):
    """A sheet has more lines than `MAX_SCANNED`, blank ones counted."""


def open_workbook(content: bytes) -> Workbook:
    try:
        with ZipFile(BytesIO(content)) as packed:
            if sum(item.file_size for item in packed.infolist()) > MAX_UNPACKED:
                raise Broken
        return load_workbook(BytesIO(content), read_only=True, data_only=True)
    except BROKEN as error:
        raise Broken from error


def scanned(lines: Iterator[tuple[Any, ...]]) -> Iterator[tuple[Any, ...]]:
    """The sheet's lines as they are read, refusing a broken part or one line too many."""
    count = 0
    while True:
        try:
            line = next(lines)
        except StopIteration:
            return
        except BROKEN as error:
            raise Broken from error
        count += 1
        if count > MAX_SCANNED:
            raise TooManyLines
        yield line
