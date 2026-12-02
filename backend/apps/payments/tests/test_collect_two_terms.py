"""Collecting a permit for both terms, and a permit that was replaced.

The plan's case: paying both terms in advance, then the promotion. One
receipt with its allocation split by term, no second amount issued for the
covered term, and the student does not move on by paying alone.
"""

import threading
import time
from collections.abc import Callable
from decimal import Decimal
from typing import Any

import pytest
from django.db import connection, transaction

from apps.college.models import Term
from apps.fees import services as fees
from apps.identity.models import User
from apps.kernel.errors import DomainError, InvalidState
from apps.payments.models import Receipt
from apps.payments.tests.conftest import OTHER_KEY, collect
from apps.permits import services as permits
from apps.permits.models import Permit
from apps.permits.tests.conftest import issue, next_week
from apps.students.models import Enrollment, TermRegistration
from apps.treasury.models import CashSession


def status(enrollment: Enrollment, term: Term) -> str:
    return TermRegistration.objects.get(enrollment=enrollment, term=term).payment_status


@pytest.mark.django_db
def test_both_terms_paid_at_once_arrive_paid_when_the_student_moves_on(
    registrar: User,
    accountant: User,
    chief: User,
    registered: Enrollment,
    first_term: Term,
    second_term: Term,
    box: CashSession,
) -> None:
    permit = issue(registrar, registered, first_term, advance=True)

    receipt = collect(accountant, permit)

    assert Receipt.objects.count() == 1
    assert receipt.total == Decimal("700.00")
    assert sorted(
        (a.charge.term.half, a.charge.fee_type, a.amount) for a in receipt.allocations.all()
    ) == [
        (1, "registration", Decimal("50.00")),
        (1, "tuition", Decimal("300.00")),
        (2, "registration", Decimal("50.00")),
        (2, "tuition", Decimal("300.00")),
    ]
    assert status(registered, first_term) == "fully_registered"
    # Paying does not move the student on.
    assert not TermRegistration.objects.filter(enrollment=registered, term=second_term).exists()
    with pytest.raises(InvalidState) as nothing:
        issue(registrar, registered, first_term, attempt_key="permit-attempt-key-0009")
    assert nothing.value.code == "NOTHING_DUE"

    fees.promote_within_year(actor=chief, year_id=first_term.year_id)

    assert status(registered, second_term) == "fully_registered"
    with pytest.raises(InvalidState) as covered:
        issue(registrar, registered, second_term, attempt_key="permit-attempt-key-0010")
    assert covered.value.code == "NOTHING_DUE"


@pytest.mark.django_db
def test_a_replaced_permit_is_not_collected_and_finance_is_told_its_replacement(
    registrar: User, accountant: User, registered: Enrollment, first_term: Term, box: CashSession
) -> None:
    permit = issue(registrar, registered, first_term)
    replacement = permits.replace_permit(
        actor=registrar,
        permit_id=permit.pk,
        reason="طلب الطالب السداد على قسطين",
        expires_on=next_week(),
        amount=Decimal("200.00"),
        attempt_key="replace-attempt-key-0001",
    )

    with pytest.raises(InvalidState) as refusal:
        collect(accountant, permit)

    assert refusal.value.code == "PERMIT_REPLACED"
    assert refusal.value.state == {
        "replacement_id": replacement.pk,
        "replacement_number": replacement.number,
    }
    assert f"بالإذن {replacement.number}" in refusal.value.message
    assert not Receipt.objects.exists()

    receipt = collect(accountant, replacement, attempt_key=OTHER_KEY)

    assert receipt.total == Decimal("200.00")
    assert Permit.objects.get(pk=replacement.pk).status == "collected"
    assert status(registered, first_term) == "registered"


def _first_holds(first: Callable[[], Any], second: Callable[[], Any]) -> list[object]:
    """Run `first` in a transaction held open a moment, and `second` while it is held."""
    held = threading.Event()
    outcomes: list[object] = []

    def hold() -> None:
        try:
            with transaction.atomic():
                outcomes.append(first().number)
                held.set()
                time.sleep(0.5)
        finally:
            held.set()
            connection.close()

    def wait() -> None:
        try:
            held.wait(timeout=10)
            outcomes.append(second().number)
        except DomainError as refused:
            outcomes.append(refused.code)
        finally:
            connection.close()

    threads = [threading.Thread(target=hold), threading.Thread(target=wait)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=30)
    return outcomes


def _replace(registrar: User, permit: Permit) -> Permit:
    return permits.replace_permit(
        actor=registrar,
        permit_id=permit.pk,
        reason="طلب الطالب السداد على قسطين",
        expires_on=next_week(),
        amount=Decimal("200.00"),
        attempt_key="replace-attempt-key-0001",
    )


@pytest.mark.django_db(transaction=True)
def test_a_collection_waits_for_a_replacement_under_way_and_is_told_of_it(
    registrar: User, accountant: User, registered: Enrollment, first_term: Term, box: CashSession
) -> None:
    permit = issue(registrar, registered, first_term)

    outcomes = _first_holds(
        lambda: _replace(registrar, permit), lambda: collect(accountant, permit)
    )

    assert outcomes == [2, "PERMIT_REPLACED"]
    assert not Receipt.objects.exists()


@pytest.mark.django_db(transaction=True)
def test_a_replacement_waits_for_a_collection_under_way_and_finds_it_collected(
    registrar: User, accountant: User, registered: Enrollment, first_term: Term, box: CashSession
) -> None:
    permit = issue(registrar, registered, first_term)

    outcomes = _first_holds(
        lambda: collect(accountant, permit), lambda: _replace(registrar, permit)
    )

    assert outcomes == [1, "PERMIT_NOT_OPEN"]
    assert Permit.objects.count() == 1
