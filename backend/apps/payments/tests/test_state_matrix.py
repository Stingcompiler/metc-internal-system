"""Every administrative status of an enrollment, asked every command that reads it.

The review (phase 5, F-053) filled this table with a tool on a loaded database, and found
two cells nothing guarded: a death recorded on a graduate, and on a transferred file. The
table is kept here, one test a cell, so that a state check taken out of a command fails a
test even when the command has no refusal test of its own.

A cell is the code the command refuses with, or ``ACCEPTED``.
"""

from collections.abc import Callable
from datetime import timedelta
from decimal import Decimal
from typing import Any

import pytest
from django.utils import timezone

from apps.college import services as college
from apps.college.models import AcademicYear, Program, Term
from apps.fees import services as fees
from apps.identity.models import User
from apps.kernel.errors import DomainError
from apps.payments import services as payments
from apps.payments.tests.test_transfer import program_at
from apps.permits import services as permits
from apps.permits.tests.conftest import next_week
from apps.students import services as students
from apps.students.models import Enrollment

ACCEPTED = "accepted"
CLOSED = "ENROLLMENT_NOT_ACTIVE"
KEY = "00000000-0000-4000-8000-000000000053"
WHY = "سبب اصطناعي"
REF = "مرجع اصطناعي ٥٣"

Status = Enrollment.Admin

COMMANDS = [
    "request_freeze",
    "request_withdrawal",
    "record_death",
    "unfreeze",
    "return_from_withdrawal",
    "unsuspend",
    "graduate",
    "mark_external_examinee",
    "register_for_term",
    "transfer_program",
    "issue_permit",
    "spend_credit",
]

# One row a status, one column a command, in the order of COMMANDS.
TABLE: dict[str, list[str]] = {
    Status.ACTIVE: [
        ACCEPTED,
        ACCEPTED,
        ACCEPTED,
        "NOT_FROZEN",
        "NOT_WITHDRAWN",
        "NOT_SUSPENDED",
        "NOT_LAST_SEMESTER",
        "REGISTERED_IN_YEAR",
        ACCEPTED,
        ACCEPTED,
        ACCEPTED,
        "CREDIT_SHORT",
    ],
    Status.FROZEN: [
        CLOSED,
        CLOSED,
        ACCEPTED,
        ACCEPTED,
        "NOT_WITHDRAWN",
        "NOT_SUSPENDED",
        CLOSED,
        CLOSED,
        CLOSED,
        CLOSED,
        CLOSED,
        CLOSED,
    ],
    Status.WITHDRAWN: [
        CLOSED,
        CLOSED,
        "ALREADY_WITHDRAWN",
        "NOT_FROZEN",
        ACCEPTED,
        "NOT_SUSPENDED",
        CLOSED,
        CLOSED,
        CLOSED,
        CLOSED,
        CLOSED,
        CLOSED,
    ],
    Status.GRADUATED: [
        CLOSED,
        CLOSED,
        CLOSED,
        "NOT_FROZEN",
        "NOT_WITHDRAWN",
        "NOT_SUSPENDED",
        CLOSED,
        CLOSED,
        CLOSED,
        CLOSED,
        # A graduate still pays what the file owes.
        ACCEPTED,
        "CREDIT_SHORT",
    ],
    Status.FINANCIALLY_SUSPENDED: [
        CLOSED,
        CLOSED,
        ACCEPTED,
        "NOT_FROZEN",
        "NOT_WITHDRAWN",
        ACCEPTED,
        CLOSED,
        CLOSED,
        CLOSED,
        CLOSED,
        CLOSED,
        CLOSED,
    ],
    Status.TRANSFERRED: [
        CLOSED,
        CLOSED,
        CLOSED,
        "NOT_FROZEN",
        "NOT_WITHDRAWN",
        "NOT_SUSPENDED",
        CLOSED,
        CLOSED,
        CLOSED,
        CLOSED,
        CLOSED,
        CLOSED,
    ],
}

CELLS = [
    (status, command, answer)
    for status, answers in TABLE.items()
    for command, answer in zip(COMMANDS, answers, strict=True)
]


@pytest.fixture
def systems(registered: Enrollment, chief: User) -> Program:
    return program_at(registered.program.department, registered, chief, "400.00")


@pytest.fixture
def priced(chief: User, year: AcademicYear, first_term: Term) -> Term:
    """A withdrawal fee is set, and the first term starts in ten days."""
    today = timezone.localdate()
    college.set_withdrawal_fee(
        actor=chief,
        year_id=year.pk,
        before={"SDG": Decimal("20000.00"), "USD": Decimal("20.00")},
        after={"SDG": Decimal("80000.00"), "USD": Decimal("80.00")},
        effective_from=today - timedelta(days=30),
    )
    Term.objects.filter(pk=first_term.pk).update(actual_start=today + timedelta(days=10))
    return Term.objects.get(pk=first_term.pk)


def ask(
    command: str, actor: User, enrollment: Enrollment, term: Term, later: Term, other: Program
) -> Any:
    whose: dict[str, Any] = {"actor": actor, "enrollment_id": enrollment.pk}
    back: dict[str, Any] = {**whose, "reason": WHY, "reference": REF}
    calls: dict[str, Callable[[], Any]] = {
        "request_freeze": lambda: permits.request_freeze(
            **whose, term_id=term.pk, expires_on=next_week(), reason=WHY, attempt_key=KEY
        ),
        "request_withdrawal": lambda: permits.request_withdrawal(
            **whose,
            cause="voluntary",
            reason=WHY,
            term_id=term.pk,
            expires_on=next_week(),
            attempt_key=KEY,
        ),
        "record_death": lambda: permits.request_withdrawal(
            **whose, cause="death", reason=WHY, reference=REF, attempt_key=KEY
        ),
        "unfreeze": lambda: students.unfreeze(**back),
        "return_from_withdrawal": lambda: students.return_from_withdrawal(**back),
        "unsuspend": lambda: students.unsuspend(**back),
        "graduate": lambda: students.graduate(**back),
        "mark_external_examinee": lambda: students.mark_external_examinee(
            **back, year_id=term.year_id
        ),
        "register_for_term": lambda: fees.register_for_term(
            **whose, term_id=later.pk, semester_no=2
        ),
        "transfer_program": lambda: payments.transfer_program(
            **back, program_id=other.pk, term_id=term.pk, attempt_key=KEY
        ),
        "issue_permit": lambda: permits.issue_permit(
            **whose, term_id=term.pk, expires_on=next_week(), attempt_key=KEY
        ),
        "spend_credit": lambda: permits.spend_credit(**whose, term_id=term.pk, attempt_key=KEY),
    }
    return calls[command]()


def test_the_table_has_a_row_for_every_status_an_enrollment_can_be_in() -> None:
    assert set(TABLE) == set(Status.values)


@pytest.mark.django_db
@pytest.mark.parametrize(("status", "command", "answer"), CELLS)
def test_a_command_answers_each_status_as_the_table_says(
    chief: User,
    registered: Enrollment,
    priced: Term,
    second_term: Term,
    systems: Program,
    status: str,
    command: str,
    answer: str,
) -> None:
    Enrollment.objects.filter(pk=registered.pk).update(admin_status=status)

    try:
        ask(command, chief, registered, priced, second_term, systems)
        got = ACCEPTED
    except DomainError as refusal:
        got = refusal.code

    assert got == answer
    if got != ACCEPTED:
        registered.refresh_from_db()
        assert registered.admin_status == status
