"""Instalments and advance payments (plan §7, finance): each live permit for a term's shares
is a date the accounts act on, by how soon its last day comes, and an instalment when it
leaves something of its charges to pay after it; and what was paid on a term's shares before
the student registered in it, by term, each currency apart. Every number opens what it is
made of."""

from datetime import timedelta
from decimal import Decimal
from typing import Any
from unittest import mock

import pytest
from django.utils import timezone

from apps.access.models import RoleAssignment
from apps.college import services as college
from apps.college.models import AcademicYear, Program, Term
from apps.fees import services as fees
from apps.identity.models import User
from apps.kernel.errors import NotAllowed
from apps.payments.tests.conftest import collect
from apps.permits import services as permits
from apps.permits.models import Permit
from apps.permits.tests.conftest import issue, next_week
from apps.reports import services
from apps.students.models import Enrollment
from apps.students.tests.conftest import admit, certificate
from apps.treasury.tests.conftest import keeper, open_today  # noqa: F401 - opens the box
from conftest import ClientFor

D = Decimal
REPORT = "/api/v1/reports/instalments/"
PERMITS = "/api/v1/reports/instalments/permits/"
AHEAD = "/api/v1/reports/instalments/advance/"


def student(
    registrar: User, program: Program, year: AcademicYear, n: int, **changes: Any
) -> Enrollment:
    return admit(
        registrar,
        program,
        year,
        id_document_no=f"P58000{n:02d}",
        name_ar=f"طالب الأقساط {n}",
        name_en=f"Instalments Student {n}",
        **changes,
    ).enrollments.get()


@pytest.fixture
def planned(
    registrar: User,
    chief: User,
    accountant: User,
    keeper: User,  # noqa: F811
    program: Program,
    ba_enrollment: Enrollment,
    year: AcademicYear,
    first_term: Term,
    second_term: Term,
) -> dict[str, Any]:
    """Students registered in the first term, 50 of registration and 300 of tuition a term,
    in thousands of pounds or in dollars:

    - 1 paid a first instalment of 100,000 and holds a permit for 100,000 more, by a week
      from today, which leaves 150,000;
    - 2 holds a permit for 200,000 of the term's 350,000, by today;
    - 3 holds a permit for the whole term, by eight days from today;
    - 4, in dollars, was given 100 of the term's 350 ten days ago, by three days ago;
    - 5 paid both terms ahead in one permit, and is not registered in the second;
    - 6 asked to withdraw and holds the withdrawal fee's permit, not a term's share;
    - a business student holds a permit for the whole term, by thirty days from today.
    """
    today = timezone.localdate()
    open_today(keeper)
    college.set_withdrawal_fee(
        actor=chief,
        year_id=year.pk,
        before={"SDG": D("20000.00"), "USD": D("20.00")},
        after={"SDG": D("80000.00"), "USD": D("80.00")},
        effective_from=today - timedelta(days=30),
    )
    Term.objects.filter(pk=first_term.pk).update(actual_start=today + timedelta(days=10))
    foreign = certificate("foreign").pk
    part, due_today, whole = (student(registrar, program, year, n) for n in (1, 2, 3))
    late = student(registrar, program, year, 4, prior_certificate_type_id=foreign)
    ahead, leaving = (student(registrar, program, year, n) for n in (5, 6))
    for enrollment in (part, due_today, whole, late, ahead, leaving, ba_enrollment):
        fees.register_for_term(
            actor=chief, enrollment_id=enrollment.pk, term_id=first_term.pk, semester_no=1
        )

    ten_days_ago = timezone.now() - timedelta(days=10)
    RoleAssignment.objects.filter(user=registrar).update(starts_at=ten_days_ago)
    with mock.patch("django.utils.timezone.now", return_value=ten_days_ago):
        late_permit = issue(
            registrar,
            late,
            first_term,
            amount=D("100.00"),
            expires_on=today - timedelta(days=3),
            attempt_key="report-instalments-key-4",
        )
    first = issue(
        registrar,
        part,
        first_term,
        amount=D("100000.00"),
        expires_on=next_week(),
        attempt_key="report-instalments-key-0",
    )
    collect(accountant, first, attempt_key="report-instalments-pay-0")
    part_permit = issue(
        registrar,
        part,
        first_term,
        amount=D("100000.00"),
        expires_on=next_week(),
        attempt_key="report-instalments-key-1",
    )
    today_permit = issue(
        registrar,
        due_today,
        first_term,
        amount=D("200000.00"),
        expires_on=today,
        attempt_key="report-instalments-key-2",
    )
    whole_permit = issue(
        registrar,
        whole,
        first_term,
        expires_on=today + timedelta(days=8),
        attempt_key="report-instalments-key-3",
    )
    both = issue(registrar, ahead, first_term, advance=True, attempt_key="report-instalments-key-5")
    collect(accountant, both, attempt_key="report-instalments-pay-5")
    permits.request_withdrawal(
        actor=registrar,
        enrollment_id=leaving.pk,
        cause="voluntary",
        reason="ظروف عائلية",
        term_id=first_term.pk,
        expires_on=next_week(),
        attempt_key="report-instalments-key-6",
    )
    ba_permit = issue(
        chief,
        ba_enrollment,
        first_term,
        expires_on=today + timedelta(days=30),
        attempt_key="report-instalments-key-7",
    )
    return {
        "part": part_permit,
        "today": today_permit,
        "whole": whole_permit,
        "late": late_permit,
        "ba": ba_permit,
        "ahead": ahead,
        "leaving": leaving,
    }


def due(found: services.Instalments) -> list[tuple[Any, ...]]:
    return [
        (row.window, row.currency, row.permits, row.amount, row.instalments, row.left_after)
        for row in found.due
    ]


@pytest.mark.django_db
def test_live_permits_by_how_soon_their_last_day_comes_and_which_are_instalments(
    finance_manager: User, planned: dict[str, Any]
) -> None:
    found = services.instalments(finance_manager)

    assert due(found) == [
        # Today's last day has not passed; a week from today is within the week.
        ("week", "SDG", 2, D("300000.00"), 2, D("300000.00")),
        ("later", "SDG", 2, D("700000.00"), 0, D("0.00")),
        ("overdue", "USD", 1, D("100.00"), 1, D("250.00")),
    ]
    assert [row.window_label for row in found.due] == [
        "يحل خلال سبعة أيام",
        "يحل بعد ذلك",
        "فات آخر يوم له",
    ]


@pytest.mark.django_db
def test_what_was_paid_on_a_term_before_registering_in_it(
    finance_manager: User, chief: User, second_term: Term, planned: dict[str, Any]
) -> None:
    found = services.instalments(finance_manager)

    assert [(row.term.pk, row.currency, row.students, row.amount) for row in found.advance] == [
        (second_term.pk, "SDG", 1, D("350000.00"))
    ]
    assert [(row.currency, row.students, row.amount) for row in found.advance_totals] == [
        ("SDG", 1, D("350000.00"))
    ]
    # Once registered in it, what was paid is simply paid.
    fees.register_for_term(
        actor=chief,
        enrollment_id=planned["ahead"].pk,
        term_id=second_term.pk,
        semester_no=2,
    )
    after = services.instalments(finance_manager)
    assert (after.advance, after.advance_totals) == ([], [])


@pytest.mark.django_db
def test_the_department_and_the_accountants_departments_narrow_it(
    finance_manager: User, accountant: User, registrar: User, planned: dict[str, Any]
) -> None:
    business = planned["ba"].enrollment.program.department_id
    assert due(services.instalments(finance_manager, department_id=business)) == [
        ("later", "SDG", 1, D("350000.00"), 0, D("0.00"))
    ]
    assert services.instalments(finance_manager, department_id=business).advance == []
    # The accountant collects for IT alone.
    assert due(services.instalments(accountant))[1] == (
        "later",
        "SDG",
        1,
        D("350000.00"),
        0,
        D("0.00"),
    )
    with pytest.raises(NotAllowed):
        services.instalments(registrar)
    with pytest.raises(NotAllowed):
        services.instalment_permits(registrar)
    with pytest.raises(NotAllowed):
        services.paid_ahead(registrar)


@pytest.mark.django_db
def test_the_permits_behind_a_number_the_nearest_last_day_first(
    finance_manager: User, planned: dict[str, Any]
) -> None:
    def numbers(**filters: Any) -> list[int]:
        return [permit.pk for permit in services.instalment_permits(finance_manager, **filters)]

    assert numbers(window="week") == [planned["today"].pk, planned["part"].pk]
    assert numbers(window="week", partial=True) == [planned["today"].pk, planned["part"].pk]
    assert numbers(window="later", partial=True) == []
    assert numbers(currency="USD") == [planned["late"].pk]
    assert numbers(window="later") == [planned["whole"].pk, planned["ba"].pk]
    business = planned["ba"].enrollment.program.department_id
    assert numbers(department_id=business) == [planned["ba"].pk]
    part = services.instalment_permits(finance_manager).get(pk=planned["part"].pk)
    # What remains after the first instalment was collected.
    assert (part.remaining, part.window) == (D("250000.00"), "week")  # type: ignore[attr-defined]
    # The withdrawal fee's permit is not a term's share.
    assert not Permit.objects.filter(pk__in=numbers(), enrollment=planned["leaving"]).exists()


@pytest.mark.django_db
def test_the_students_behind_an_advance_payment(
    finance_manager: User, first_term: Term, second_term: Term, planned: dict[str, Any]
) -> None:
    [one] = services.paid_ahead(finance_manager)
    assert (
        one.enrollment.pk,
        one.term.pk,
        one.currency,
        one.registration,
        one.tuition,
        one.paid,
    ) == (planned["ahead"].pk, second_term.pk, "SDG", D("50000.00"), D("300000.00"), D("350000.00"))
    assert services.paid_ahead(finance_manager, term_id=first_term.pk) == []
    assert services.paid_ahead(finance_manager, currency="USD") == []
    assert len(services.paid_ahead(finance_manager, term_id=second_term.pk, currency="SDG")) == 1


@pytest.mark.django_db
def test_the_report_and_what_is_behind_it_over_the_api(
    client_for: ClientFor,
    finance_manager: User,
    registrar: User,
    second_term: Term,
    planned: dict[str, Any],
) -> None:
    client = client_for(finance_manager)
    body = client.get(REPORT).json()
    assert body["department"] is None
    assert body["today"] == timezone.localdate().isoformat()
    assert body["due"][0] == {
        "window": "week",
        "window_label": "يحل خلال سبعة أيام",
        "currency": "SDG",
        "permits": 2,
        "amount": "300000.00",
        "instalments": 2,
        "left_after": "300000.00",
    }
    assert body["advance"] == [
        {
            "term": {
                "id": second_term.pk,
                "year_name": second_term.year.name,
                "half_label": second_term.get_half_display(),
            },
            "currency": "SDG",
            "students": 1,
            "amount": "350000.00",
        }
    ]
    assert body["advance_totals"] == [{"currency": "SDG", "students": 1, "amount": "350000.00"}]
    business = planned["ba"].enrollment.program.department_id
    narrowed = client.get(REPORT, {"department": str(business)}).json()
    assert (narrowed["department"], len(narrowed["due"])) == (business, 1)

    late: Permit = planned["late"]
    listed = client.get(PERMITS, {"window": "overdue", "currency": "USD"}).json()
    assert listed["count"] == 1
    assert listed["results"][0] == {
        "id": late.pk,
        "number": late.number,
        "kind_label": "فردي",
        "enrollment": late.enrollment_id,
        "student": late.enrollment.student_id,
        "system_no": late.enrollment.student.system_no,
        "name_ar": "طالب الأقساط 4",
        "department_name": late.enrollment.program.department.name,
        "currency": "USD",
        "total": "100.00",
        "remaining": "350.00",
        "expires_on": late.expires_on.isoformat(),
        "window": "overdue",
        "window_label": "فات آخر يوم له",
    }
    assert client.get(PERMITS, {"partial": "1"}).json()["count"] == 3
    assert client.get(PERMITS, {"department": str(business)}).json()["count"] == 1
    # An unknown window narrows nothing.
    assert client.get(PERMITS, {"window": "soon"}).json()["count"] == 5

    ahead = client.get(AHEAD, {"term": str(second_term.pk), "currency": "SDG"}).json()
    assert ahead["count"] == 1
    assert ahead["results"][0] == {
        "enrollment": planned["ahead"].pk,
        "student": planned["ahead"].student_id,
        "system_no": planned["ahead"].student.system_no,
        "name_ar": "طالب الأقساط 5",
        "department_name": planned["ahead"].program.department.name,
        "term": {
            "id": second_term.pk,
            "year_name": second_term.year.name,
            "half_label": second_term.get_half_display(),
        },
        "currency": "SDG",
        "registration": "50000.00",
        "tuition": "300000.00",
        "paid": "350000.00",
    }
    assert client.get(AHEAD, {"currency": "USD"}).json()["count"] == 0
    assert (
        client.get(AHEAD, {"term": str(planned["late"].lines.first().charge.term_id)}).json()[
            "count"
        ]
        == 0
    )

    refused = client_for(registrar)
    for path in (REPORT, PERMITS, AHEAD):
        assert refused.get(path).status_code == 403
