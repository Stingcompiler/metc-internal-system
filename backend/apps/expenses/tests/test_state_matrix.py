"""Every status of a request to pay, asked every command that reads it.

The review (phase 5, F-053) asks for one test a cell of the table of every status by
every command, so that a state check taken out of a command fails a test even when the
command has no refusal test of its own. The enrollment's table is in
``payments/tests/test_state_matrix.py``; this is the same table for the request to pay.

A cell is the code the command refuses with, or ``ACCEPTED``.
"""

from collections.abc import Callable
from typing import Any

import pytest

from apps.expenses import services
from apps.expenses.models import ExpenseRequest, ExpenseType
from apps.expenses.tests.test_expense_requests import approve, cancel, change
from apps.expenses.tests.test_expense_vouchers import (  # noqa: F401 - fixtures shared
    approved,
    box,
    kind,
    pay,
    submitted,
)
from apps.identity.models import User
from apps.kernel.errors import DomainError
from apps.treasury.models import CashSession

ACCEPTED = "accepted"
CLOSED = "EXPENSE_REQUEST_CLOSED"
NOT_AWAITING = "EXPENSE_REQUEST_NOT_AWAITING"

Status = ExpenseRequest.Status

COMMANDS = [
    "change_expense_request",
    "record_paper_approval",
    "cancel_expense_request",
    "pay_expense_request",
]

# One row a status, one column a command, in the order of COMMANDS.
TABLE: dict[str, list[str]] = {
    Status.AWAITING_APPROVAL: [ACCEPTED, ACCEPTED, ACCEPTED, "APPROVAL_REQUIRED"],
    Status.APPROVED: [ACCEPTED, NOT_AWAITING, ACCEPTED, ACCEPTED],
    Status.PAID: [CLOSED, NOT_AWAITING, CLOSED, "EXPENSE_REQUEST_PAID"],
    Status.CANCELLED: [CLOSED, NOT_AWAITING, CLOSED, CLOSED],
    # The dean's own account, an add-on, is what returns and rejects. No command of the
    # base release leads here, and none acts on a request that is here.
    Status.RETURNED: [CLOSED, NOT_AWAITING, CLOSED, CLOSED],
    Status.REJECTED: [CLOSED, NOT_AWAITING, CLOSED, CLOSED],
}

CELLS = [
    (status, command, answer)
    for status, answers in TABLE.items()
    for command, answer in zip(COMMANDS, answers, strict=True)
]


def request_in(
    status: str,
    manager: User,
    keeper: User,
    kind: ExpenseType,  # noqa: F811
) -> ExpenseRequest:
    """A request brought to a status by the commands that lead there."""
    request = submitted(keeper, kind)
    if status == Status.APPROVED:
        approved(manager, request)
    elif status == Status.PAID:
        pay(keeper, approved(manager, request))
    elif status == Status.CANCELLED:
        cancel(manager, request)
    elif status in (Status.RETURNED, Status.REJECTED):
        # Nothing built writes these two: the status is written as the add-on would leave it.
        ExpenseRequest.objects.filter(pk=request.pk).update(status=status)
    request.refresh_from_db()
    assert request.status == status
    return request


def ask(
    command: str,
    manager: User,
    keeper: User,
    request: ExpenseRequest,
    kind: ExpenseType,  # noqa: F811
) -> Any:
    calls: dict[str, Callable[[], Any]] = {
        "change_expense_request": lambda: change(keeper, request, kind, payee="مستفيد اصطناعي آخر"),
        "record_paper_approval": lambda: approve(manager, request),
        "cancel_expense_request": lambda: cancel(manager, request),
        "pay_expense_request": lambda: pay(keeper, request),
    }
    return calls[command]()


def test_the_table_has_a_row_for_every_status_a_request_can_be_in() -> None:
    assert set(TABLE) == set(Status.values)


def test_every_command_in_the_table_is_a_command_of_the_module() -> None:
    assert all(callable(getattr(services, command, None)) for command in COMMANDS)


@pytest.mark.django_db
@pytest.mark.parametrize(("status", "command", "answer"), CELLS)
def test_a_command_answers_each_status_as_the_table_says(
    finance_manager: User,
    keeper: User,
    kind: ExpenseType,  # noqa: F811
    box: CashSession,  # noqa: F811
    status: str,
    command: str,
    answer: str,
) -> None:
    request = request_in(status, finance_manager, keeper, kind)
    version = request.version

    try:
        ask(command, finance_manager, keeper, request, kind)
        got = ACCEPTED
    except DomainError as refusal:
        got = refusal.code

    assert got == answer
    if got != ACCEPTED:
        request.refresh_from_db()
        assert (request.status, request.version) == (status, version)
