"""Every action the code writes to the audit trail belongs to a log (F-076).

The office logs go by what was done as well as by who did it. An action in no
list would vanish from every office's log, so a new command is placed when it is
written: this test reads the actions out of the code and asks each one's log.
"""

import re
from pathlib import Path

from apps.access import policy

APPS = Path(__file__).resolve().parents[2]
# An action named where it is recorded, or a module constant that names one.
WRITTEN = re.compile(r'action="([a-z_]+(?:\.[a-z_]+)+)"')
NAMED = re.compile(r'^[A-Z_]+ = "([a-z_]+(?:\.[a-z_]+)+)"$', re.MULTILINE)
# Constants that name an attempt's command or a setting, not an audit action.
NOT_ACTIONS = {"permits.batch", "permits.freeze", "permits.withdrawal"}


def actions_in_code() -> set[str]:
    found: set[str] = set()
    for path in APPS.rglob("*.py"):
        if "tests" in path.parts or "migrations" in path.parts or "management" in path.parts:
            continue
        text = path.read_text(encoding="utf-8")
        found |= set(WRITTEN.findall(text)) | set(NAMED.findall(text))
    return found - NOT_ACTIONS


def test_the_code_records_the_actions_this_test_reads() -> None:
    actions = actions_in_code()
    # The reading itself works: a sample of each office's actions is found.
    assert {"students.student.admit", "payments.collect", "access.account_created"} <= actions
    assert len(actions) > 80


def test_every_action_belongs_to_a_log() -> None:
    unplaced = sorted(action for action in actions_in_code() if not policy.office_of(action))
    assert unplaced == [], "Name each in REGISTRY_ACTIONS, FINANCE_ACTIONS or ACADEMIC_ACTIONS"


def test_money_stays_out_of_the_registry_log_and_files_out_of_the_finance_log() -> None:
    for action in actions_in_code():
        logs = policy.office_of(action)
        if action.startswith(("treasury.", "expenses.", "payments.collect", "payments.emergency.")):
            assert "registry" not in logs, action
        if action.startswith(("students.", "permits.", "college.")):
            assert "finance" not in logs, action
        if action.startswith(("auth.", "access.password", "access.mfa")):
            assert logs == ["access"], action
