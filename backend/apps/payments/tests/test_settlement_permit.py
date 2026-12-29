"""The settlement permit: everything a student still owes, in full, so a certificate can be cleared.

The plan (§7): "the registrar issues the settlement permit for all the arrears:
no waiver and no write-off, and the check is made again after payment." Built on
the recorded assumption (system design §15): every charge with something left,
whatever the student's state. Debt of a closed year is settled in an open one, as
the plan recommends (test_settlement_closed_year).
"""

from collections.abc import Callable
from datetime import timedelta
from decimal import Decimal
from typing import Any

import pytest
from django.utils import timezone

from apps.access.models import RoleAssignment
from apps.audit.models import AuditEvent
from apps.college import services as college
from apps.college.models import AcademicYear, Department, FeeType, Term
from apps.college.tests.closing import close_directly
from apps.fees import services as fees
from apps.fees.models import Charge
from apps.identity.models import User
from apps.kernel.errors import DomainError
from apps.payments.tests.conftest import collect
from apps.payments.tests.paying import pay
from apps.payments.tests.test_student_credit import move, moved_to, owing, share  # noqa: F401
from apps.permits import services as permits
from apps.permits.models import Permit
from apps.permits.tests.conftest import next_week
from apps.students.models import Enrollment
from apps.treasury.models import CashSession
from conftest import ClientFor

D = Decimal
KEY = "settlement-key-0001"
OTHER_KEY = "settlement-key-0002"


def refusal(action: Callable[[], Any]) -> str:
    with pytest.raises(DomainError) as caught:
        action()
    return caught.value.code


def settle(actor: User, enrollment: Enrollment, **changes: Any) -> Permit:
    values: dict[str, Any] = {
        "enrollment_id": enrollment.pk,
        "expires_on": next_week(),
        "attempt_key": KEY,
    }
    return permits.issue_settlement_permit(actor=actor, **{**values, **changes})


def lines(permit: Permit) -> list[tuple[int, int, str, Decimal]]:
    """Each line as (year, half, fee type, amount), in the order written."""
    return [
        (line.charge.term.year.start_year, line.charge.term.half, line.charge.fee_type, line.amount)
        for line in permit.lines.select_related("charge__term__year").order_by("id")
    ]


def as_status(enrollment: Enrollment, status: str) -> None:
    Enrollment.objects.filter(pk=enrollment.pk).update(admin_status=status)


# Issuing.


@pytest.mark.django_db
def test_a_settlement_is_for_everything_owed_on_both_terms_in_full(
    registrar: User, registered: Enrollment, year: AcademicYear
) -> None:
    permit = settle(registrar, registered)

    # Registering raised both terms of the year: 50 and 300 each.
    assert (permit.kind, permit.total, permit.currency_id, permit.year) == (
        Permit.Kind.SETTLEMENT,
        D("700.00"),
        "USD",
        year,
    )
    start = year.start_year
    assert lines(permit) == [
        (start, 1, FeeType.REGISTRATION, D("50.00")),
        (start, 1, FeeType.TUITION, D("300.00")),
        (start, 2, FeeType.REGISTRATION, D("50.00")),
        (start, 2, FeeType.TUITION, D("300.00")),
    ]
    event = AuditEvent.objects.get(action=permits.ISSUE_SETTLEMENT)
    assert "بكامل ما عليه 700.00 USD" in event.summary
    assert (event.data["total"], len(event.data["lines"])) == ("700.00", 4)


@pytest.mark.django_db
def test_what_was_paid_is_left_out(
    registrar: User, accountant: User, permit: Permit, registered: Enrollment, box: CashSession
) -> None:
    collect(accountant, permit)

    settlement = settle(registrar, registered)

    assert settlement.total == D("350.00")
    assert [(half, fee) for _, half, fee, _ in lines(settlement)] == [
        (2, FeeType.REGISTRATION),
        (2, FeeType.TUITION),
    ]


@pytest.mark.django_db
def test_credit_pays_first_and_the_permit_is_for_the_rest(
    registrar: User,
    accountant: User,
    permit: Permit,
    registered: Enrollment,
    owing: Enrollment,  # noqa: F811
    first_term: Term,
    box: CashSession,
) -> None:
    collect(accountant, permit)
    move(registrar, share(registered, first_term, FeeType.TUITION), owing)

    settlement = settle(registrar, owing)

    assert fees.credit_balance(owing) == 0
    assert settlement.total == D("400.00")
    assert fees.owed(owing) == D("400.00")
    event = AuditEvent.objects.get(action=permits.ISSUE_SETTLEMENT)
    assert "بعد خصم 300.00 من رصيده" in event.summary
    assert sum(D(part["amount"]) for part in event.data["credit"]) == D("300.00")


@pytest.mark.django_db
def test_it_reaches_into_every_open_year_and_belongs_to_the_latest(
    chief: User, registrar: User, registered: Enrollment, second_term: Term, year: AcademicYear
) -> None:
    later = college.open_year(
        actor=chief,
        start_year=year.start_year + 1,
        registration_fee={"SDG": D("200000.00"), "USD": D("200.00")},
    )
    fees.register_for_term(
        actor=registrar, enrollment_id=registered.pk, term_id=second_term.pk, semester_no=2
    )
    first_later = Term.objects.get(year=later, half=Term.Half.FIRST)
    fees.register_for_term(
        actor=registrar, enrollment_id=registered.pk, term_id=first_later.pk, semester_no=3
    )

    permit = settle(registrar, registered)

    assert permit.year == later
    assert permit.total == fees.owed(registered)
    assert [(start, half) for start, half, _, _ in lines(permit)] == [
        (year.start_year, 1),
        (year.start_year, 1),
        (year.start_year, 2),
        (year.start_year, 2),
        (later.start_year, 1),
        (later.start_year, 1),
        (later.start_year, 2),
        (later.start_year, 2),
    ]


@pytest.mark.django_db
def test_debt_of_a_closed_year_needs_an_open_year_to_be_settled_in(
    registrar: User, registered: Enrollment, year: AcademicYear
) -> None:
    """The debt is settled in an open period (test_settlement_closed_year). With no year
    open there is none: the settlement is refused, and it says what is missing."""
    close_directly(year.pk)

    assert refusal(lambda: settle(registrar, registered)) == "NO_OPEN_YEAR"
    assert not Permit.objects.exists()


@pytest.mark.django_db
def test_nothing_owed_is_refused(registrar: User, registered: Enrollment) -> None:
    pay(registrar, Charge.objects.filter(enrollment=registered))

    assert refusal(lambda: settle(registrar, registered)) == "NOTHING_DUE"


@pytest.mark.django_db
@pytest.mark.parametrize(
    "status",
    [
        Enrollment.Admin.GRADUATED,
        Enrollment.Admin.WITHDRAWN,
        Enrollment.Admin.FINANCIALLY_SUSPENDED,
    ],
)
def test_a_student_owes_what_they_owed_whatever_their_state(
    status: str, registrar: User, registered: Enrollment
) -> None:
    as_status(registered, status)

    assert settle(registrar, registered).total == D("700.00")


@pytest.mark.django_db
def test_a_permit_held_is_dealt_with_first(
    registrar: User, permit: Permit, registered: Enrollment
) -> None:
    assert refusal(lambda: settle(registrar, registered)) == "PERMIT_OPEN"
    assert Permit.objects.count() == 1


@pytest.mark.django_db
def test_a_last_day_already_gone_is_refused(registrar: User, registered: Enrollment) -> None:
    yesterday = timezone.localdate() - timedelta(days=1)

    assert refusal(lambda: settle(registrar, registered, expires_on=yesterday)) == "EXPIRY_IN_PAST"


@pytest.mark.django_db
def test_sent_again_with_its_key_one_permit_is_issued(
    registrar: User, registered: Enrollment
) -> None:
    first = settle(registrar, registered)
    again = settle(registrar, registered)

    assert again == first
    assert Permit.objects.count() == 1
    assert AuditEvent.objects.filter(action=permits.ISSUE_SETTLEMENT).count() == 1


@pytest.mark.django_db
def test_only_a_registrar_of_the_students_department_settles(
    registrar: User, ba_registrar: User, accountant: User, registered: Enrollment
) -> None:
    outside = refusal(lambda: settle(ba_registrar, registered))
    reader = refusal(lambda: settle(accountant, registered, attempt_key=OTHER_KEY))

    assert outside == "ENROLLMENT_NOT_FOUND"
    assert reader == "ROLE_REQUIRED"
    assert not Permit.objects.exists()


@pytest.mark.django_db
def test_sent_again_by_someone_moved_to_another_department_it_is_not_answered(
    registrar: User, registered: Enrollment, business_department: Department
) -> None:
    settle(registrar, registered)
    RoleAssignment.objects.filter(user=registrar).update(department=business_department)

    assert refusal(lambda: settle(registrar, registered)) == "ENROLLMENT_NOT_FOUND"


# Collecting and replacing.


@pytest.mark.django_db
def test_collected_it_pays_every_charge_it_names(
    registrar: User, accountant: User, registered: Enrollment, box: CashSession
) -> None:
    permit = settle(registrar, registered)

    collect(accountant, permit)

    assert fees.owed(registered) == 0
    assert Permit.objects.get().status == Permit.Status.COLLECTED


@pytest.mark.django_db
def test_replaced_it_names_the_same_charges_in_full_whatever_the_students_state(
    chief: User, registrar: User, registered: Enrollment, year: AcademicYear, first_term: Term
) -> None:
    # A charge of another kind than a term's shares: the replacement names it too.
    college.set_exam_fee(
        actor=chief, year_id=year.pk, amounts={"SDG": D("30000.00"), "USD": D("30.00")}
    )
    fees.raise_exam_charge(actor=registrar, enrollment=registered, term=first_term)
    original = settle(registrar, registered)
    as_status(registered, Enrollment.Admin.WITHDRAWN)

    def replace(**changes: Any) -> Permit:
        values: dict[str, Any] = {
            "permit_id": original.pk,
            "reason": "انتهت مدته",
            "expires_on": next_week() + timedelta(days=7),
            "attempt_key": OTHER_KEY,
        }
        return permits.replace_permit(actor=registrar, **{**values, **changes})

    smaller = refusal(lambda: replace(amount=D("100.00")))
    replacement = replace()

    assert smaller == "SETTLEMENT_IN_FULL"
    assert (replacement.kind, replacement.total, replacement.replaces) == (
        Permit.Kind.SETTLEMENT,
        D("730.00"),
        original,
    )
    assert sorted(replacement.lines.values_list("charge_id", flat=True)) == sorted(
        original.lines.values_list("charge_id", flat=True)
    )


# Over HTTP.


@pytest.mark.django_db
def test_over_http_the_settlement_is_issued_and_shown(
    client_for: ClientFor, registrar: User, registered: Enrollment
) -> None:
    response = client_for(registrar).post(
        "/api/v1/permits/settlement/",
        {"enrollment_id": registered.pk, "expires_on": str(next_week()), "attempt_key": KEY},
        format="json",
    )

    assert response.status_code == 201, response.content
    shown = response.json()
    assert (shown["kind"], shown["total"], shown["currency"]) == ("settlement", "700.00", "USD")
