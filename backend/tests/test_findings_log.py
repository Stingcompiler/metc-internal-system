"""The review's findings log keeps its summary table and its entries in step.

Twice the two drifted apart: entries closed with the table still saying open, and seven
findings with no row at all. A reader of the table alone was told the wrong thing.
"""

import re
from pathlib import Path

LOG = Path(__file__).resolve().parents[2] / "docs" / "review" / "findings.md"
CLOSED = ("مغلقة", "أُغلقت")


def _entries(text: str) -> dict[str, str]:
    """Each finding's own state line: the bold line under its heading."""
    return dict(re.findall(r"^### (F-\d+)\n\n\*\*(.+?)\*\*$", text, re.M))


def _rows(text: str) -> dict[str, str]:
    """Each row of the summary table: its last cell, the state."""
    return {
        found: cells[-1].strip()
        for found, cells in (
            (match.group(1), match.group(0).strip("|").split("|"))
            for match in re.finditer(r"^\| \[(F-\d+)\]\(#f-\d+\) \|.*\|$", LOG.read_text(), re.M)
        )
    }


def test_every_finding_has_a_row_and_every_row_a_finding() -> None:
    text = LOG.read_text(encoding="utf-8")
    entries, rows = _entries(text), _rows(text)

    assert len(entries) > 70  # the reading itself works: a pattern that finds nothing passes all
    assert sorted(set(entries) - set(rows)) == []
    assert sorted(set(rows) - set(entries)) == []


def test_a_finding_closed_in_full_says_so_in_both_places() -> None:
    text = LOG.read_text(encoding="utf-8")
    entries, rows = _entries(text), _rows(text)

    def closed_in_full(state: str) -> bool:
        return any(word in state for word in CLOSED) and "جزئياً" not in state

    differ = [
        f"{found}: «{entries[found]}» / «{rows[found]}»"
        for found in sorted(entries.keys() & rows.keys())
        if closed_in_full(entries[found]) and rows[found].startswith("مفتوحة")
    ]
    assert differ == []
