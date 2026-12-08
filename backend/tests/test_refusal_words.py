"""A refusal whose cause someone can remove says who removes it, or how.

The review (phase 8, F-071) found refusals that named a state and stopped: «جلسة الخزينة
مقفلة.». The employee was left to guess the next step. The codes below are the ones whose
cause has a remedy; each of their messages carries a second sentence with it.
"""

import ast
from pathlib import Path

import pytest

APPS = Path(__file__).resolve().parents[1] / "apps"
REMEDIABLE = {
    "ACTOR_INACTIVE",
    "DEPARTMENT_INACTIVE",
    "GRANT_REQUEST_EXPIRED",
    "EMAIL_TAKEN",
    "CERTIFICATE_KIND_INACTIVE",
    "PROGRAM_INACTIVE",
    "EXPENSE_TYPE_INACTIVE",
    "REGISTRATION_FEE_NOT_SET",
    "CUTOFF_NOT_SET",
    "NO_OPEN_SESSION",
    "RATE_NOT_SET",
    "FEE_NOT_PAID",
    "PAID_UNTRACED",
    "FILE_TOO_LARGE",
}


def _text(node: ast.expr) -> str | None:
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        return node.value
    if isinstance(node, ast.JoinedStr):
        return "".join(
            str(part.value) if isinstance(part, ast.Constant) else "…" for part in node.values
        )
    return None


def _messages() -> list[tuple[str, str, str]]:
    found = []
    for path in sorted(APPS.rglob("*.py")):
        if "tests" in path.parts or "migrations" in path.parts:
            continue
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            if not isinstance(node, ast.Call) or len(node.args) < 2:
                continue
            code, message = _text(node.args[0]), _text(node.args[1])
            if code in REMEDIABLE and message is not None:
                found.append((code, f"{path.relative_to(APPS)}:{node.lineno}", message))
    return found


MESSAGES = _messages()


def test_every_remediable_code_is_still_raised_somewhere() -> None:
    assert {code for code, _, _ in MESSAGES} == REMEDIABLE


@pytest.mark.parametrize(("code", "where", "message"), MESSAGES)
def test_a_refusal_with_a_remedy_says_the_next_step(code: str, where: str, message: str) -> None:
    sentences = [part for part in message.rstrip(".").split(". ") if part.strip()]

    assert len(sentences) >= 2, f"{code} at {where} names the state and stops: {message}"
