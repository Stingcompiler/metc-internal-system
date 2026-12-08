"""Every status of a certificate request, asked every command that reads it.

The review (phase 5, F-053) asks for one test a cell of the table of every status by
every command, so that a state check taken out of a command fails a test even when the
command has no refusal test of its own. The enrollment's table is in
``payments/tests/test_state_matrix.py``; this is the same table for the certificate request.

A cell is the code the command refuses with, or ``ACCEPTED``. The database holds a
request's fee, its printing and its delivery in step with its status, so a request is
brought to each status by the commands that lead there, not by writing the column.
"""

from collections.abc import Callable
from dataclasses import replace
from typing import Any

import pytest

from apps.certificates import services
from apps.certificates.models import CertificateRequest
from apps.certificates.tests.test_academic import decide, refer
from apps.certificates.tests.test_delivery import deliver, record_print
from apps.certificates.tests.test_dues import review
from apps.certificates.tests.test_fee import (  # noqa: F401 - fixtures shared
    ask_fee,
    confirm,
    priced,
    term,
)
from apps.certificates.tests.test_requests import WORDING, key, submit
from apps.college.models import AcademicYear, CertificateKind, Term
from apps.fees import services as fees
from apps.fees.models import Charge
from apps.fees.tests.conftest import fee, first_term  # noqa: F401 - fixtures shared
from apps.identity.models import User
from apps.kernel.errors import DomainError
from apps.payments.tests.paying import pay
from apps.students.models import Enrollment

ACCEPTED = "accepted"
STATE = "CERTIFICATE_REQUEST_STATE"
RUNNING = "CERTIFICATE_REQUEST_RUNNING"
# Academic affairs reads only what was referred to it: a request that never was is not found.
UNSEEN = "CERTIFICATE_REQUEST_NOT_FOUND"
WHY = "سبب اصطناعي"

Status = CertificateRequest.Status

COMMANDS = [
    # A second request for the same student and kind, while this one is in the status.
    "submit_request",
    "change_request",
    "refer_to_finance",
    "cancel_request",
    "refer_to_academic",
    "decide_eligibility",
    "review_dues",
    "issue_fee_permit",
    "confirm_fee",
    "record_print",
    "record_delivery",
]

# One row a status, one column a command, in the order of COMMANDS.
TABLE: dict[str, list[str]] = {
    Status.SUBMITTED: [
        RUNNING,
        ACCEPTED,
        ACCEPTED,
        ACCEPTED,
        STATE,
        UNSEEN,
        STATE,
        STATE,
        STATE,
        STATE,
        STATE,
    ],
    Status.FINANCE_REVIEW: [
        RUNNING,
        STATE,
        STATE,
        ACCEPTED,
        STATE,
        UNSEEN,
        ACCEPTED,
        STATE,
        STATE,
        STATE,
        STATE,
    ],
    Status.SETTLEMENT: [
        RUNNING,
        STATE,
        ACCEPTED,
        ACCEPTED,
        STATE,
        UNSEEN,
        STATE,
        STATE,
        STATE,
        STATE,
        STATE,
    ],
    Status.CLEARED: [
        RUNNING,
        STATE,
        STATE,
        ACCEPTED,
        ACCEPTED,
        UNSEEN,
        STATE,
        STATE,
        STATE,
        STATE,
        STATE,
    ],
    Status.ACADEMIC_REVIEW: [
        RUNNING,
        STATE,
        STATE,
        ACCEPTED,
        STATE,
        ACCEPTED,
        STATE,
        STATE,
        STATE,
        STATE,
        STATE,
    ],
    Status.RETURNED_TO_REGISTRAR: [
        RUNNING,
        ACCEPTED,
        STATE,
        ACCEPTED,
        ACCEPTED,
        STATE,
        STATE,
        STATE,
        STATE,
        STATE,
        STATE,
    ],
    Status.ELIGIBLE: [
        RUNNING,
        STATE,
        STATE,
        ACCEPTED,
        STATE,
        STATE,
        STATE,
        ACCEPTED,
        STATE,
        STATE,
        STATE,
    ],
    # The fee is due with its permit issued and nothing paid yet. The status lets the two
    # fee commands through, and each is then stopped by what it finds: the permit still
    # standing, and the fee not paid.
    Status.FEE_DUE: [
        RUNNING,
        STATE,
        STATE,
        STATE,
        STATE,
        STATE,
        STATE,
        "PERMIT_OPEN",
        "FEE_NOT_PAID",
        STATE,
        STATE,
    ],
    Status.READY_TO_PRINT: [
        RUNNING,
        STATE,
        STATE,
        STATE,
        STATE,
        STATE,
        STATE,
        STATE,
        STATE,
        ACCEPTED,
        STATE,
    ],
    Status.PRINTED: [
        RUNNING,
        STATE,
        STATE,
        STATE,
        STATE,
        STATE,
        STATE,
        STATE,
        STATE,
        STATE,
        ACCEPTED,
    ],
    Status.DELIVERED: [
        ACCEPTED,
        STATE,
        STATE,
        STATE,
        STATE,
        STATE,
        STATE,
        STATE,
        STATE,
        STATE,
        STATE,
    ],
    Status.CLOSED_INELIGIBLE: [
        ACCEPTED,
        STATE,
        STATE,
        STATE,
        STATE,
        STATE,
        STATE,
        STATE,
        STATE,
        STATE,
        STATE,
    ],
    # Cancelled at the registrar's desk, before it went anywhere.
    Status.CANCELLED: [
        ACCEPTED,
        STATE,
        STATE,
        STATE,
        STATE,
        UNSEEN,
        STATE,
        STATE,
        STATE,
        STATE,
        STATE,
    ],
}

CELLS = [
    (status, command, answer)
    for status, answers in TABLE.items()
    for command, answer in zip(COMMANDS, answers, strict=True)
]


class Desk:
    """Who acts on a request, and what they act with."""

    def __init__(
        self,
        *,
        registrar: User,
        accountant: User,
        academic: User,
        enrollment: Enrollment,
        kind: CertificateKind,
        owed_term: Term,
        fee_term: Term,
    ) -> None:
        self.registrar = registrar
        self.accountant = accountant
        self.academic = academic
        self.enrollment = enrollment
        self.kind = kind
        self.owed_term = owed_term
        self.fee_term = fee_term

    def request_in(self, status: str) -> CertificateRequest:
        """A request brought to a status the way the plan brings it there."""
        request = submit(self.registrar, self.enrollment, self.kind)
        for step in self._way_to(status):
            step(request)
        request.refresh_from_db()
        assert request.status == status
        return request

    def _way_to(self, status: str) -> list[Callable[[CertificateRequest], Any]]:
        to_finance: list[Callable[[CertificateRequest], Any]] = [self._refer_to_finance]
        cleared = [*to_finance, lambda r: review(self.accountant, r)]
        with_academic = [*cleared, lambda r: refer(self.registrar, r)]
        eligible = [*with_academic, lambda r: decide(self.academic, r)]
        fee_due = [*eligible, lambda r: ask_fee(self.registrar, r, term_id=self.fee_term.pk)]
        ready = [*fee_due, self._pay_fee, lambda r: confirm(self.accountant, r)]
        printed = [*ready, lambda r: record_print(self.registrar, r)]
        ways: dict[str, list[Callable[[CertificateRequest], Any]]] = {
            Status.SUBMITTED: [],
            Status.FINANCE_REVIEW: to_finance,
            Status.SETTLEMENT: [self._owe, *cleared],
            Status.CLEARED: cleared,
            Status.ACADEMIC_REVIEW: with_academic,
            Status.RETURNED_TO_REGISTRAR: [
                *with_academic,
                lambda r: decide(self.academic, r, "incomplete", reason=WHY),
            ],
            Status.ELIGIBLE: eligible,
            Status.FEE_DUE: fee_due,
            Status.READY_TO_PRINT: ready,
            Status.PRINTED: printed,
            Status.DELIVERED: [*printed, lambda r: deliver(self.registrar, r)],
            Status.CLOSED_INELIGIBLE: [
                *with_academic,
                lambda r: decide(self.academic, r, "ineligible", reason=WHY),
            ],
            Status.CANCELLED: [self._cancel],
        }
        return ways[status]

    def _refer_to_finance(self, request: CertificateRequest) -> CertificateRequest:
        return services.refer_to_finance(
            actor=self.registrar, request_id=request.pk, version=request.version, attempt_key=key()
        )

    def _cancel(self, request: CertificateRequest) -> CertificateRequest:
        return services.cancel_request(
            actor=self.registrar, request_id=request.pk, reason=WHY, attempt_key=key()
        )

    def _owe(self, request: CertificateRequest) -> None:
        """The student registers in a term and pays nothing, so finance finds dues."""
        fees.register_for_term(
            actor=self.registrar,
            enrollment_id=self.enrollment.pk,
            term_id=self.owed_term.pk,
            semester_no=1,
        )

    def _pay_fee(self, request: CertificateRequest) -> None:
        pay(self.accountant, Charge.objects.filter(certificate_request=request))

    def ask(self, command: str, request: CertificateRequest) -> Any:
        calls: dict[str, Callable[[], Any]] = {
            "submit_request": lambda: submit(self.registrar, self.enrollment, self.kind),
            "change_request": lambda: services.change_request(
                actor=self.registrar,
                request_id=request.pk,
                version=request.version,
                wording=replace(WORDING, name_en="Ahmed Ibrahim Mostafa"),
                attempt_key=key(),
            ),
            "refer_to_finance": lambda: self._refer_to_finance(request),
            "cancel_request": lambda: self._cancel(request),
            "refer_to_academic": lambda: refer(self.registrar, request, version=request.version),
            "decide_eligibility": lambda: decide(self.academic, request),
            "review_dues": lambda: review(self.accountant, request),
            "issue_fee_permit": lambda: ask_fee(self.registrar, request, term_id=self.fee_term.pk),
            "confirm_fee": lambda: confirm(self.accountant, request),
            "record_print": lambda: record_print(self.registrar, request),
            "record_delivery": lambda: deliver(self.registrar, request),
        }
        return calls[command]()


@pytest.fixture
def desk(
    chief: User,
    registrar: User,
    accountant: User,
    academic: User,
    enrollment: Enrollment,
    year: AcademicYear,
    transcript: CertificateKind,
    first_term: Term,  # noqa: F811
    term: Term,  # noqa: F811
) -> Desk:
    priced(chief, year, transcript)
    return Desk(
        registrar=registrar,
        accountant=accountant,
        academic=academic,
        enrollment=enrollment,
        kind=transcript,
        owed_term=first_term,
        fee_term=term,
    )


def test_the_table_has_a_row_for_every_status_a_request_can_be_in() -> None:
    assert set(TABLE) == set(Status.values)


def test_every_command_in_the_table_is_a_command_of_the_module() -> None:
    assert all(callable(getattr(services, command, None)) for command in COMMANDS)


@pytest.mark.django_db
@pytest.mark.parametrize(("status", "command", "answer"), CELLS)
def test_a_command_answers_each_status_as_the_table_says(
    desk: Desk, status: str, command: str, answer: str
) -> None:
    request = desk.request_in(status)
    version = request.version

    try:
        desk.ask(command, request)
        got = ACCEPTED
    except DomainError as refusal:
        got = refusal.code

    assert got == answer
    if got != ACCEPTED:
        request.refresh_from_db()
        assert (request.status, request.version) == (status, version)
