"""Student credit (plan §7, finance): what the college owes each student today, paid
money no charge holds, by the student's standing and in each currency apart. The credit
of a student who left stays in sight. Every number opens the students it is made of."""

from datetime import date
from decimal import Decimal
from typing import Any

import pytest

from apps.college.models import AcademicYear, Program, Term
from apps.fees import services as fees
from apps.fees.models import CreditEntry
from apps.identity.models import User
from apps.kernel.errors import NotAllowed
from apps.payments import services as payments
from apps.payments.tests.conftest import ba_accountant, collect  # noqa: F401 - a fixture
from apps.permits import services as permits
from apps.permits.tests.conftest import issue
from apps.reports import services
from apps.students.models import Enrollment
from apps.students.tests.conftest import admit, certificate
from apps.treasury import services as treasury
from apps.treasury.models import BankAccount
from apps.treasury.tests.conftest import keeper, open_today  # noqa: F401 - opens the box
from conftest import ClientFor

D = Decimal
REPORT = "/api/v1/reports/credits/"
STUDENTS = "/api/v1/reports/credits/students/"


def student(
    registrar: User, program: Program, year: AcademicYear, n: int, **changes: Any
) -> Enrollment:
    return admit(
        registrar,
        program,
        year,
        id_document_no=f"P56000{n:02d}",
        name_ar=f"طالب الرصيد {n}",
        name_en=f"Credit Student {n}",
        **changes,
    ).enrollments.get()


def account(manager: User, currency: str, n: int) -> BankAccount:
    return treasury.open_bank_account(
        actor=manager,
        new=treasury.NewBankAccount(
            bank_name="بنك الخرطوم",
            account_name=f"حساب {currency}",
            account_no=f"72{n:02d}",
            currency=currency,
            opening_balance=D("0.00"),
            opening_date=date(2026, 11, 30),
            opening_reference="كشف 30 نوفمبر",
        ),
        attempt_key=f"report-credit-account-{n}",
    )


def overpay(
    collector: User,
    registrar: User,
    enrollment: Enrollment,
    term: Term,
    into: BankAccount,
    over: Decimal,
    n: int,
) -> None:
    """Collect the term's permit by a transfer `over` larger, the rest to the student's credit."""
    permit = issue(registrar, enrollment, term, attempt_key=f"report-credit-key-{n}")
    collect(
        collector,
        permit,
        parts=[
            payments.Part(
                "bank", into.currency_id, permit.total + over, into.pk, f"FT-2612-02{n:02d}"
            )
        ],
        attempt_key=f"report-credit-pay-{n}",
    )


@pytest.fixture
def held(
    registrar: User,
    ba_registrar: User,
    chief: User,
    ba_accountant: User,  # noqa: F811
    finance_manager: User,
    keeper: User,  # noqa: F811
    program: Program,
    ba_enrollment: Enrollment,
    year: AcademicYear,
    first_term: Term,
    second_term: Term,
) -> dict[str, Enrollment]:
    """Credit the students hold today, each brought by a transfer larger than its permit:

    - an IT student who has since withdrawn holds 50,000 pounds;
    - two IT students paying in dollars hold 10 dollars, and 30 left after the second
      term was paid from their credit;
    - a third IT dollar student was credited 20 and spent it all on the second term;
    - a business student holds 25,000 pounds.
    """
    open_today(keeper)
    pounds = account(finance_manager, "SDG", 1)
    dollars = account(finance_manager, "USD", 2)
    left = student(registrar, program, year, 1)
    foreign = certificate("foreign").pk
    ten, thirty, spent = (
        student(registrar, program, year, n, prior_certificate_type_id=foreign) for n in (2, 3, 4)
    )
    for enrollment in (left, ten, thirty, spent, ba_enrollment):
        fees.register_for_term(
            actor=chief, enrollment_id=enrollment.pk, term_id=first_term.pk, semester_no=1
        )
    overpay(finance_manager, registrar, left, first_term, pounds, D("50000.00"), 1)
    overpay(finance_manager, registrar, ten, first_term, dollars, D("10.00"), 2)
    # The second term is paid from its credit, the 30 beyond it kept.
    fees.register_for_term(
        actor=chief, enrollment_id=thirty.pk, term_id=second_term.pk, semester_no=2
    )
    then = sum((charge.remaining for charge in thirty.charges.filter(term=second_term)), D("0.00"))
    overpay(finance_manager, registrar, thirty, first_term, dollars, then + D("30.00"), 3)
    permits.spend_credit(
        actor=registrar,
        enrollment_id=thirty.pk,
        term_id=second_term.pk,
        attempt_key="report-credit-spend-3",
    )
    overpay(finance_manager, registrar, spent, first_term, dollars, D("20.00"), 4)
    overpay(ba_accountant, ba_registrar, ba_enrollment, first_term, pounds, D("25000.00"), 5)
    fees.register_for_term(
        actor=chief, enrollment_id=spent.pk, term_id=second_term.pk, semester_no=2
    )
    issue(registrar, spent, second_term, attempt_key="report-credit-key-6")
    Enrollment.objects.filter(pk=left.pk).update(admin_status=Enrollment.Admin.WITHDRAWN)
    return {"left": left, "ten": ten, "thirty": thirty, "spent": spent, "ba": ba_enrollment}


def rows(found: services.Credits) -> list[tuple[str, str, str, int, Decimal]]:
    return [
        (row.admin_status, row.admin_status_label, row.currency, row.students, row.amount)
        for row in found.rows
    ]


def totals(found: services.Credits) -> list[tuple[str, int, Decimal]]:
    return [(row.currency, row.students, row.amount) for row in found.totals]


@pytest.mark.django_db
def test_finance_counts_the_credit_held_by_standing_each_currency_apart(
    finance_manager: User, held: dict[str, Enrollment]
) -> None:
    found = services.credits(finance_manager)

    # The credit spent on the second term is held by no one; the withdrawn student's stays.
    assert CreditEntry.objects.filter(enrollment=held["spent"]).count() == 2
    assert rows(found) == [
        ("active", "نشط", "SDG", 1, D("25000.00")),
        ("withdrawn", "منسحب", "SDG", 1, D("50000.00")),
        ("active", "نشط", "USD", 2, D("40.00")),
    ]
    assert totals(found) == [("SDG", 2, D("75000.00")), ("USD", 2, D("40.00"))]


@pytest.mark.django_db
def test_an_accountant_counts_the_students_of_their_departments_only(
    accountant: User, finance_manager: User, held: dict[str, Enrollment]
) -> None:
    assert totals(services.credits(accountant)) == [
        ("SDG", 1, D("50000.00")),
        ("USD", 2, D("40.00")),
    ]
    business = held["ba"].program.department_id
    assert rows(services.credits(finance_manager, department_id=business)) == [
        ("active", "نشط", "SDG", 1, D("25000.00")),
    ]
    assert [row.pk for row in services.credits_behind(accountant)] == [
        held["left"].pk,
        held["thirty"].pk,
        held["ten"].pk,
    ]


@pytest.mark.django_db
def test_who_does_not_collect_reads_no_credit(registrar: User, held: dict[str, Enrollment]) -> None:
    with pytest.raises(NotAllowed):
        services.credits(registrar)
    with pytest.raises(NotAllowed):
        services.credits_behind(registrar)


@pytest.mark.django_db
def test_the_students_behind_a_number_the_largest_credit_first(
    finance_manager: User, held: dict[str, Enrollment]
) -> None:
    found: list[Any] = list(
        services.credits_behind(finance_manager, status="active", currency="USD")
    )

    assert [(row.pk, row.held) for row in found] == [
        (held["thirty"].pk, D("30.00")),
        (held["ten"].pk, D("10.00")),
    ]
    # The day the credit last moved is the day it was last spent.
    moved = CreditEntry.objects.filter(enrollment=held["thirty"]).order_by("created_at")
    assert [row.source for row in moved] == ["overpaid", "applied", "applied"]
    assert found[0].last_moved_at == moved.last().created_at  # type: ignore[union-attr]
    assert found[0].last_moved_at != moved.first().created_at  # type: ignore[union-attr]
    assert [row.pk for row in services.credits_behind(finance_manager, status="withdrawn")] == [
        held["left"].pk
    ]
    assert [row.pk for row in services.credits_behind(finance_manager, currency="SDG")] == [
        held["left"].pk,
        held["ba"].pk,
    ]


@pytest.mark.django_db
def test_the_report_and_its_students_over_the_api(
    client_for: ClientFor, finance_manager: User, held: dict[str, Enrollment]
) -> None:
    client = client_for(finance_manager)
    report = client.get(REPORT)
    assert report.status_code == 200
    body = report.json()
    assert body["department"] is None
    assert body["rows"][1] == {
        "admin_status": "withdrawn",
        "admin_status_label": "منسحب",
        "currency": "SDG",
        "students": 1,
        "amount": "50000.00",
    }
    assert body["totals"] == [
        {"currency": "SDG", "students": 2, "amount": "75000.00"},
        {"currency": "USD", "students": 2, "amount": "40.00"},
    ]

    listed = client.get(STUDENTS, {"status": "withdrawn", "currency": "sdg"})
    assert listed.status_code == 200
    [left] = listed.json()["results"]
    assert left["enrollment"] == held["left"].pk
    assert left["student"] == held["left"].student_id
    assert left["name_ar"] == "طالب الرصيد 1"
    assert left["admin_status_label"] == "منسحب"
    assert left["held"] == "50000.00"
    assert left["currency"] == "SDG"
    assert left["last_moved_at"]
    business = held["ba"].program.department_id
    narrowed = client.get(REPORT, {"department": business}).json()
    assert narrowed["department"] == business
    assert narrowed["totals"] == [{"currency": "SDG", "students": 1, "amount": "25000.00"}]
    [only] = client.get(STUDENTS, {"department": business}).json()["results"]
    assert only["enrollment"] == held["ba"].pk
    # What it does not know narrows nothing.
    assert client.get(STUDENTS, {"status": "gone", "currency": "1"}).json()["count"] == 4


@pytest.mark.django_db
def test_who_does_not_collect_is_refused_over_the_api(
    client_for: ClientFor, registrar: User, held: dict[str, Enrollment]
) -> None:
    client = client_for(registrar)
    assert client.get(REPORT).status_code == 403
    assert client.get(STUDENTS).status_code == 403
