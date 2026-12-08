"""Review phase 8: every refusal the server can answer with, and the words the employee reads.

Reads the source, runs nothing. Prints one line a refusal: its code, where it is raised and
its message, then what is worth a second look:

- a message that is not a plain string, so it cannot be read here;
- one code with several different messages;
- a message written with Arabic-Indic digits, where the interface writes 1,250.50;
- the same for the interface's own text file.

    uv run python ../docs/review/tools/errors.py        (from backend/)
"""

import ast
import json
import re
import sys
from collections import defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
APPS = ROOT / "backend" / "apps"
TEXT = ROOT / "frontend" / "src" / "i18n" / "ar.json"
ERRORS = {
    "DomainError",
    "NotAllowed",
    "InvalidState",
    "Conflict",
    "InvalidInput",
    "Unauthenticated",
    "RateLimited",
}
INDIC = re.compile("[٠-٩۰-۹]")


def say(line: str) -> None:
    sys.stdout.write(f"{line}\n")


def literal(node: ast.expr) -> str | None:
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        return node.value
    if isinstance(node, ast.JoinedStr):
        parts = []
        for value in node.values:
            if isinstance(value, ast.Constant):
                parts.append(str(value.value))
            else:
                parts.append("{…}")
        return "".join(parts)
    return None


def refusals() -> list[tuple[str, str, str | None]]:
    found = []
    for path in sorted(APPS.rglob("*.py")):
        if "tests" in path.parts or "migrations" in path.parts:
            continue
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if not isinstance(node, ast.Call):
                continue
            name = node.func.id if isinstance(node.func, ast.Name) else None
            if name not in ERRORS or not node.args:
                continue
            code = literal(node.args[0]) or "?"
            message = literal(node.args[1]) if len(node.args) > 1 else None
            found.append((code, f"{path.relative_to(ROOT)}:{node.lineno}", message))
    return found


def main() -> int:
    found = refusals()
    by_code: dict[str, set[str]] = defaultdict(set)
    unread, indic = [], []
    for code, where, message in found:
        say(f"{code}\t{where}\t{message}")
        if message is None:
            unread.append((code, where))
            continue
        by_code[code].add(message)
        if INDIC.search(message):
            indic.append((code, where, message))

    say(f"\nrefusals: {len(found)}, codes: {len({code for code, _, _ in found})}")
    say(f"\nmessage not readable here: {len(unread)}")
    for code, where in unread:
        say(f"  {code}\t{where}")
    several = {code: texts for code, texts in by_code.items() if len(texts) > 1}
    say(f"\ncodes with several messages: {len(several)}")
    for code, texts in sorted(several.items()):
        say(f"  {code}: {len(texts)}")
    say(f"\nserver messages with Arabic-Indic digits: {len(indic)}")
    for code, where, message in indic:
        say(f"  {code}\t{where}\t{message}")

    text = json.loads(TEXT.read_text(encoding="utf-8"))
    keys = [key for key, value in text.items() if INDIC.search(value)]
    say(f"\ninterface texts with Arabic-Indic digits: {len(keys)}")
    for key in keys:
        say(f"  {key}\t{text[key]}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
