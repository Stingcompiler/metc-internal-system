"""Every state of a permit, asked every command that reads it.

The review (phase 5, F-053) asks for one test a cell of the table of every status by
every command, so that a state check taken out of a command fails a test even when the
command has no refusal test of its own. The enrollment's table is in
``payments/tests/test_state_matrix.py``; this is the same table for the permit.

A cell is the code the command refuses with, or ``ACCEPTED``. The rows are the four
statuses the table stores and the one that is read from the day: an issued permit past
its last day is expired (``Permit.state_on``).
"""

from collections.abc import Callable
from datetime import timedelta
from decimal import Decimal
from typing import Any

import pytest
from django.db import transaction
from django.utils import timezone

from apps.college.models import Term
from apps.identity.models import User
from apps.kernel.errors import DomainError
from apps.payments import services as payments
from apps.permits import services
from apps.permits.models import Permit
from apps.permits.tests.conftest import OTHER_KEY, issue, next_week
from apps.students.models import Enrollment
from apps.treasury.models import CashSession
from apps.treasury.tests.conftest import open_today

ACCEPTED = "accepted"
NOT_OPEN = "PERMIT_NOT_OPEN"
# The student holds one permit at a time: this one while it stands, or its replacement.
HELD = "PERMIT_OPEN"
WHY = "سبب اصطناعي"
# A part of the 350 the term asks, so that what a permit leaves behind is still owed.
PART = Decimal("100.00")

Status = Permit.Status

COMMANDS = [
    "replace_permit",
    "cancel_permit",
    # What collection calls with the permit locked. It reads the stored status alone.
    "mark_collected",
    # The command of the payments module that collects a permit: the day is read here.
    "collect",
    # Another permit for the same student, while this one is in the state.
    "issue_permit",
]
# Where a command is, when it is not in this module.
ELSEWHERE = {"collect": payments}

# One row a state, one column a command, in the order of COMMANDS.
TABLE: dict[str, list[str]] = {
    Status.ISSUED: [ACCEPTED, ACCEPTED, ACCEPTED, ACCEPTED, HELD],
    Permit.EXPIRED: [ACCEPTED, ACCEPTED, ACCEPTED, "PERMIT_EXPIRED", HELD],
    Status.COLLECTED: [NOT_OPEN, NOT_OPEN, NOT_OPEN, "PERMIT_COLLECTED", ACCEPTED],
    Status.CANCELLED: [NOT_OPEN, NOT_OPEN, NOT_OPEN, "PERMIT_CANCELLED", ACCEPTED],
    Status.REPLACED: [NOT_OPEN, NOT_OPEN, NOT_OPEN, "PERMIT_REPLACED", HELD],
}

CELLS = [
    (state, command, answer)
    for state, answers in TABLE.items()
    for command, answer in zip(COMMANDS, answers, strict=True)
]


def replace(actor: User, permit: Permit, key: str) -> Permit:
    return services.replace_permit(
        actor=actor,
        permit_id=permit.pk,
        reason=WHY,
        expires_on=next_week() + timedelta(days=7),
        attempt_key=key,
    )


def permit_in(
    state: str,
    registrar: User,
    enrollment: Enrollment,
    term: Term,
    collect_whole: Callable[[Permit], Permit],
    monkeypatch: pytest.MonkeyPatch,
) -> Permit:
    """A permit brought to a state by the commands that lead there, or by the days passing."""
    today = timezone.localdate()
    last_day = today if state == Permit.EXPIRED else next_week()
    permit = issue(registrar, enrollment, term, amount=PART, expires_on=last_day)
    if state == Permit.EXPIRED:
        later = today + timedelta(days=3)
        monkeypatch.setattr(timezone, "localdate", lambda: later)
    elif state == Status.COLLECTED:
        collect_whole(permit)
    elif state == Status.CANCELLED:
        services.cancel_permit(actor=registrar, permit_id=permit.pk, reason=WHY)
    elif state == Status.REPLACED:
        replace(registrar, permit, "permit-matrix-key-replaced")
    permit.refresh_from_db()
    assert permit.state_on(timezone.localdate()) == state
    return permit


def ask(
    command: str,
    registrar: User,
    accountant: User,
    keeper: User,
    permit: Permit,
    term: Term,
) -> Any:
    def collect() -> Any:
        if not CashSession.objects.filter(status=CashSession.Status.OPEN).exists():
            open_today(keeper)
        return payments.collect(
            actor=accountant,
            permit_id=permit.pk,
            parts=[payments.Part("cash", permit.currency_id, permit.total)],
            attempt_key="permit-matrix-key-collect",
        )

    def mark() -> None:
        # Alone it leaves a collected permit that no receipt names, which the database
        # refuses when the transaction ends. The answer is taken and the write undone.
        with transaction.atomic():
            services.mark_collected(Permit.objects.get(pk=permit.pk), actor=accountant)
            transaction.set_rollback(True)

    calls: dict[str, Callable[[], Any]] = {
        "replace_permit": lambda: replace(registrar, permit, "permit-matrix-key-replace"),
        "cancel_permit": lambda: services.cancel_permit(
            actor=registrar, permit_id=permit.pk, reason=WHY
        ),
        "mark_collected": mark,
        "collect": collect,
        "issue_permit": lambda: issue(
            registrar, permit.enrollment, term, amount=PART, attempt_key=OTHER_KEY
        ),
    }
    return calls[command]()


def test_the_table_has_a_row_for_every_state_a_permit_can_be_in() -> None:
    assert set(TABLE) == {*Status.values, Permit.EXPIRED}


def test_every_command_in_the_table_is_a_command_of_its_module() -> None:
    assert all(
        callable(getattr(ELSEWHERE.get(command, services), command, None)) for command in COMMANDS
    )


@pytest.mark.django_db
@pytest.mark.parametrize(("state", "command", "answer"), CELLS)
def test_a_command_answers_each_state_as_the_table_says(
    registrar: User,
    accountant: User,
    keeper: User,
    registered: Enrollment,
    first_term: Term,
    collect_whole: Callable[[Permit], Permit],
    monkeypatch: pytest.MonkeyPatch,
    state: str,
    command: str,
    answer: str,
) -> None:
    permit = permit_in(state, registrar, registered, first_term, collect_whole, monkeypatch)
    status = permit.status

    try:
        ask(command, registrar, accountant, keeper, permit, first_term)
        got = ACCEPTED
    except DomainError as refusal:
        got = refusal.code

    assert got == answer
    if got != ACCEPTED:
        permit.refresh_from_db()
        assert permit.status == status
