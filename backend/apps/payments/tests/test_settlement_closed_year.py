"""Debt of a closed year is settled in an open one (review of 2026-12-29, finding 06).

A closed year's debt showed in the statement and held back a certificate, and no permit
could collect it: the settlement left closed years out. The plan, section 15, recommends
a settlement permit in an open period that points to the original debt. The year stays
closed, the charge keeps the year it was due in, and the receipt carries the day the
money came.
"""

import threading
import time
from decimal import Decimal
from typing import Any

import pytest
from django.db import connection, transaction
from django.utils import timezone

from apps.college import services as college
from apps.college.models import AcademicYear, Term
from apps.college.tests.closing import as_closed, close_directly
from apps.fees import services as fees
from apps.fees.models import Charge
from apps.identity.models import User
from apps.kernel.errors import DomainError
from apps.payments.models import Receipt
from apps.payments.tests.conftest import collect
from apps.payments.tests.test_student_credit import move, moved_to, owing, share  # noqa: F401
from apps.permits import services as permits
from apps.permits.models import Permit
from apps.permits.tests.conftest import next_week
from apps.students.models import Enrollment
from apps.treasury.models import CashSession

D = Decimal
KEY = "closed-year-settlement-0001"
OTHER_KEY = "closed-year-settlement-0002"


def settle(actor: User, enrollment: Enrollment, key: str = KEY) -> Permit:
    return permits.issue_settlement_permit(
        actor=actor, enrollment_id=enrollment.pk, expires_on=next_week(), attempt_key=key
    )


def refusal(action: Any) -> DomainError:
    with pytest.raises(DomainError) as caught:
        action()
    return caught.value


def lines(permit: Permit) -> list[tuple[int, int, str, Decimal]]:
    """Each line as (year, half, fee type, amount), in the order written."""
    return [
        (line.charge.term.year.start_year, line.charge.term.half, line.charge.fee_type, line.amount)
        for line in permit.lines.select_related("charge__term__year").order_by("id")
    ]


@pytest.fixture
def owing_both_terms(registrar: User, registered: Enrollment, second_term: Term) -> Enrollment:
    """The report's student: 700 owed over the two terms of one year."""
    fees.register_for_term(
        actor=registrar, enrollment_id=registered.pk, term_id=second_term.pk, semester_no=2
    )
    assert fees.owed(registered) == D("700.00")
    return registered


@pytest.fixture
def later(chief: User, year: AcademicYear) -> AcademicYear:
    """The year after, open: the period the debt is collected in."""
    return college.open_year(
        actor=chief,
        start_year=year.start_year + 1,
        registration_fee={"SDG": D("200000.00"), "USD": D("200.00")},
    )


@pytest.mark.django_db
def test_debt_of_a_closed_year_is_settled_once_in_an_open_one_and_the_year_stays_closed(
    registrar: User,
    accountant: User,
    owing_both_terms: Enrollment,
    year: AcademicYear,
    later: AcademicYear,
    box: CashSession,
) -> None:
    close_directly(year.pk)

    permit = settle(registrar, owing_both_terms)

    # In the open year, for all of the closed year's debt, each line on its own charge.
    assert (permit.kind, permit.year, permit.total) == (Permit.Kind.SETTLEMENT, later, D("700.00"))
    assert [(start, half) for start, half, _, _ in lines(permit)] == [(year.start_year, 1)] * 2 + [
        (year.start_year, 2)
    ] * 2

    collect(accountant, permit)

    assert fees.owed(owing_both_terms) == D("0.00")
    year.refresh_from_db()
    assert year.status == AcademicYear.Status.CLOSED
    # The charges keep the year they were due in, and the receipt the day the money came.
    assert set(
        Charge.objects.filter(enrollment=owing_both_terms).values_list("term__year_id", flat=True)
    ) == {year.pk}
    receipt = Receipt.objects.get()
    assert (receipt.permit, receipt.business_date) == (permit, timezone.localdate())
    # Paid once: nothing is left to settle.
    assert refusal(lambda: settle(registrar, owing_both_terms, OTHER_KEY)).code == "NOTHING_DUE"


@pytest.mark.django_db
def test_debt_in_two_years_is_one_permit_in_the_open_one_oldest_first(
    registrar: User,
    accountant: User,
    owing_both_terms: Enrollment,
    year: AcademicYear,
    later: AcademicYear,
    box: CashSession,
) -> None:
    first_later = Term.objects.get(year=later, half=Term.Half.FIRST)
    fees.register_for_term(
        actor=registrar, enrollment_id=owing_both_terms.pk, term_id=first_later.pk, semester_no=3
    )
    close_directly(year.pk)
    owed = fees.owed(owing_both_terms)

    permit = settle(registrar, owing_both_terms)

    assert (permit.year, permit.total) == (later, owed)
    assert [(start, half) for start, half, _, _ in lines(permit)][:5] == [
        (year.start_year, 1),
        (year.start_year, 1),
        (year.start_year, 2),
        (year.start_year, 2),
        (later.start_year, 1),
    ]
    collect(accountant, permit)
    assert fees.owed(owing_both_terms) == D("0.00")
    assert Receipt.objects.count() == 1


@pytest.mark.django_db
def test_a_year_closed_after_the_permit_was_issued_is_still_collected(
    registrar: User,
    accountant: User,
    owing_both_terms: Enrollment,
    year: AcademicYear,
    later: AcademicYear,
    box: CashSession,
) -> None:
    first_later = Term.objects.get(year=later, half=Term.Half.FIRST)
    fees.register_for_term(
        actor=registrar, enrollment_id=owing_both_terms.pk, term_id=first_later.pk, semester_no=3
    )
    permit = settle(registrar, owing_both_terms)
    assert permit.year == later

    close_directly(year.pk)
    collect(accountant, permit)

    assert fees.owed(owing_both_terms) == D("0.00")


@pytest.mark.django_db
def test_credit_pays_a_closed_years_debt_first_and_the_permit_is_for_the_rest(
    registrar: User,
    accountant: User,
    permit: Permit,
    registered: Enrollment,
    owing: Enrollment,  # noqa: F811
    first_term: Term,
    year: AcademicYear,
    later: AcademicYear,
    box: CashSession,
) -> None:
    # The 300 of tuition the other enrollment paid becomes this one's credit.
    collect(accountant, permit)
    move(registrar, share(registered, first_term, "tuition"), owing)
    close_directly(year.pk)

    settlement = settle(registrar, owing)

    assert (settlement.year, settlement.total) == (later, D("400.00"))
    assert fees.credit_balance(owing) == D("0.00")
    assert fees.owed(owing) == D("400.00")


@pytest.mark.django_db
def test_a_settlement_over_a_closed_year_is_replaced_for_the_same_charges_in_its_open_year(
    registrar: User, owing_both_terms: Enrollment, year: AcademicYear, later: AcademicYear
) -> None:
    close_directly(year.pk)
    original = settle(registrar, owing_both_terms)

    replacement = permits.replace_permit(
        actor=registrar,
        permit_id=original.pk,
        reason="انتهت مدته",
        expires_on=next_week(),
        attempt_key=OTHER_KEY,
    )

    assert (replacement.year, replacement.total, replacement.replaces) == (
        later,
        D("700.00"),
        original,
    )
    assert sorted(replacement.lines.values_list("charge_id", flat=True)) == sorted(
        original.lines.values_list("charge_id", flat=True)
    )


@pytest.mark.django_db
def test_sent_again_or_from_another_department_it_is_one_permit_or_none(
    registrar: User,
    ba_registrar: User,
    owing_both_terms: Enrollment,
    year: AcademicYear,
    later: AcademicYear,
) -> None:
    close_directly(year.pk)

    assert refusal(lambda: settle(ba_registrar, owing_both_terms)).code == "ENROLLMENT_NOT_FOUND"
    first = settle(registrar, owing_both_terms)
    again = settle(registrar, owing_both_terms)

    assert again.pk == first.pk
    assert Permit.objects.count() == 1


@pytest.mark.django_db(transaction=True)
def test_a_settlement_asked_for_while_the_year_closes_waits_and_settles_it_as_closed(
    chief: User,
    registrar: User,
    owing_both_terms: Enrollment,
    year: AcademicYear,
    later: AcademicYear,
) -> None:
    """The closing holds the year's row; the settlement waits for it, then reads the year
    closed and writes its permit in the open one. Neither is lost and nothing is half done."""
    issued: list[Permit] = []
    failed: list[BaseException] = []

    def ask() -> None:
        try:
            issued.append(settle(registrar, owing_both_terms))
        except BaseException as error:  # reported below, on the main thread
            failed.append(error)
        finally:
            connection.close()

    asking = threading.Thread(target=ask)
    with transaction.atomic():
        AcademicYear.objects.select_for_update().get(pk=year.pk)
        asking.start()
        # Long enough for the settlement to reach the year's lock and wait on it.
        time.sleep(0.5)
        assert asking.is_alive()
        AcademicYear.objects.filter(pk=year.pk).update(**as_closed(chief))
    asking.join(timeout=20)

    assert failed == []
    year.refresh_from_db()
    assert year.status == AcademicYear.Status.CLOSED
    assert [(permit.year, permit.total) for permit in issued] == [(later, D("700.00"))]
    assert {start for start, _, _, _ in lines(issued[0])} == {year.start_year}
