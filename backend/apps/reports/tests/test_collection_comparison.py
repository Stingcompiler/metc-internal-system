"""Collection compared by year and department (plan §7, analysis): what the receipts took
in, year by year and department by department, each currency apart and each year worth its
receipts in pounds at the rate when each was posted. Every number opens its receipts."""

from datetime import date, timedelta
from decimal import Decimal
from typing import Any
from unittest import mock

import pytest
from django.utils import timezone

from apps.college.models import AcademicYear, Department, Program, ProgramTariff, Term
from apps.fees import services as fees
from apps.fees.tests.conftest import set_fee
from apps.identity.models import User
from apps.payments import services as payments
from apps.payments.models import Receipt
from apps.payments.tests.conftest import ba_accountant, collect  # noqa: F401 - a fixture
from apps.permits.tests.conftest import issue
from apps.reports import services
from apps.students.models import Enrollment
from apps.students.tests.conftest import TUITION, admit, certificate
from apps.treasury import services as treasury
from apps.treasury.tests.conftest import keeper, open_today  # noqa: F401 - opens the box
from conftest import ClientFor

D = Decimal
REPORT = "/api/v1/reports/collection/comparison/"
RECEIPTS = "/api/v1/reports/collection/receipts/"


def student(
    registrar: User, program: Program, year: AcademicYear, n: int, **changes: Any
) -> Enrollment:
    return admit(
        registrar,
        program,
        year,
        id_document_no=f"P56000{n:02d}",
        name_ar=f"طالب المقارنة {n}",
        name_en=f"Comparison Student {n}",
        **changes,
    ).enrollments.get()


@pytest.fixture
def earlier(chief: User, program: Program) -> AcademicYear:
    """2025-2026, made after 2026-2027, so its number comes later while its years come first."""
    year = AcademicYear.objects.create(start_year=2025, opened_by=chief)
    for half in Term.Half:
        Term.objects.create(year=year, half=half)
    set_fee(year, chief)
    for currency, amount in TUITION.items():
        ProgramTariff.objects.create(
            program=program,
            cohort_year=year,
            currency_id=currency,
            annual_amount=amount,
            set_by=chief,
        )
    return year


@pytest.fixture
def compared(
    registrar: User,
    ba_registrar: User,
    chief: User,
    accountant: User,
    ba_accountant: User,  # noqa: F811
    finance_manager: User,
    keeper: User,  # noqa: F811
    program: Program,
    ba_enrollment: Enrollment,
    year: AcademicYear,
    first_term: Term,
    earlier: AcademicYear,
) -> dict[str, Any]:
    """Each permit is its first term's 50 registration and 300 tuition:

    - 2025-2026: an IT student's 350,000 pounds in cash, and an IT student's 350 dollars by
      transfer, posted before the dollar had a rate;
    - 2026-2027: two IT students' 350,000 pounds each in cash, an IT student's 360 dollars
      by transfer at 2,500, and a business student's pounds.

    A receipt counts what it settled of its permit, as the day's collection does: the 10
    dollars beyond the permit went to the student's credit and are not counted.
    """
    open_today(keeper)
    account = treasury.open_bank_account(
        actor=finance_manager,
        new=treasury.NewBankAccount(
            bank_name="بنك الخرطوم",
            account_name="حساب الدولار",
            account_no="7201",
            currency="USD",
            opening_balance=D("0.00"),
            opening_date=date(2026, 11, 30),
            opening_reference="كشف 30 نوفمبر",
        ),
        attempt_key="report-comparison-account-1",
    )
    foreign = {"prior_certificate_type_id": certificate("foreign").pk}
    before = earlier.terms.get(half=1)
    old_pounds = student(registrar, program, earlier, 1)
    old_dollars = student(registrar, program, earlier, 2, **foreign)
    pounds = student(registrar, program, year, 3)
    more_pounds = student(registrar, program, year, 4)
    dollars = student(registrar, program, year, 5, **foreign)
    for enrollment, term in (
        (old_pounds, before),
        (old_dollars, before),
        (pounds, first_term),
        (more_pounds, first_term),
        (dollars, first_term),
        (ba_enrollment, first_term),
    ):
        fees.register_for_term(
            actor=chief, enrollment_id=enrollment.pk, term_id=term.pk, semester_no=1
        )

    def by_transfer(enrollment: Enrollment, term: Term, amount: str, n: int) -> Receipt:
        return collect(
            finance_manager,
            issue(registrar, enrollment, term, attempt_key=f"report-comparison-key-{n}"),
            parts=[payments.Part("bank", "USD", D(amount), account.pk, f"FT-2612-02{n:02d}")],
            attempt_key=f"report-comparison-pay-{n}",
        )

    def in_cash(actor: User, by: User, enrollment: Enrollment, term: Term, n: int) -> Receipt:
        return collect(
            actor,
            issue(by, enrollment, term, attempt_key=f"report-comparison-key-{n}"),
            attempt_key=f"report-comparison-pay-{n}",
        )

    unrated = by_transfer(old_dollars, before, "350.00", 1)
    treasury.set_rate(actor=finance_manager, currency="USD", rate=D("2500"))
    return {
        "unrated": unrated,
        "old_pounds": in_cash(accountant, registrar, old_pounds, before, 2),
        "pounds": in_cash(accountant, registrar, pounds, first_term, 3),
        "more_pounds": in_cash(accountant, registrar, more_pounds, first_term, 4),
        "dollars": by_transfer(dollars, first_term, "360.00", 5),
        "business": in_cash(ba_accountant, ba_registrar, ba_enrollment, first_term, 6),
    }


def cells(found: services.CollectionComparison) -> list[tuple[str, str, str, int, Decimal]]:
    years = {one.id: one.name for one in found.years}
    departments = {one.id: one.name for one in found.departments}
    return [
        (years[row.year], departments[row.department], row.currency, row.receipts, row.amount)
        for row in found.cells
    ]


def totals(found: services.CollectionComparison) -> list[tuple[str, str, int, Decimal]]:
    years = {one.id: one.name for one in found.years}
    return [(years[row.year], row.currency, row.receipts, row.amount) for row in found.totals]


def base_totals(found: services.CollectionComparison) -> list[tuple[str, Decimal | None]]:
    years = {one.id: one.name for one in found.years}
    return [(years[row.year], row.amount) for row in found.base_totals]


@pytest.mark.django_db
def test_each_year_and_department_in_each_currency_and_each_year_in_pounds(
    finance_manager: User, compared: dict[str, Any]
) -> None:
    business = compared["business"].total
    found = services.collection_comparison(finance_manager)

    assert found.base_currency == "SDG"
    assert [one.name for one in found.years] == ["2025-2026", "2026-2027"]
    # Departments by their code, business before IT.
    assert [one.name for one in found.departments] == ["إدارة الأعمال", "تقانة المعلومات"]
    assert cells(found) == [
        ("2026-2027", "إدارة الأعمال", "SDG", 1, business),
        ("2025-2026", "تقانة المعلومات", "SDG", 1, D("350000.00")),
        ("2026-2027", "تقانة المعلومات", "SDG", 2, D("700000.00")),
        ("2025-2026", "تقانة المعلومات", "USD", 1, D("350.00")),
        ("2026-2027", "تقانة المعلومات", "USD", 1, D("350.00")),
    ]
    assert totals(found) == [
        ("2025-2026", "SDG", 1, D("350000.00")),
        ("2026-2027", "SDG", 3, D("700000.00") + business),
        ("2025-2026", "USD", 1, D("350.00")),
        ("2026-2027", "USD", 1, D("350.00")),
    ]
    # 2025-2026 had a dollar receipt posted before the dollar had a rate.
    assert base_totals(found) == [
        ("2025-2026", None),
        ("2026-2027", D("700000.00") + business + D("875000.00")),
    ]


@pytest.mark.django_db
def test_only_the_departments_one_collects_for_or_asks_for(
    accountant: User,
    ba_accountant: User,  # noqa: F811
    finance_manager: User,
    business_department: Department,
    compared: dict[str, Any],
) -> None:
    business = compared["business"].total
    mine = services.collection_comparison(accountant)
    assert [one.name for one in mine.departments] == ["تقانة المعلومات"]
    assert totals(mine)[1] == ("2026-2027", "SDG", 2, D("700000.00"))

    theirs = services.collection_comparison(ba_accountant)
    assert [one.name for one in theirs.years] == ["2026-2027"]
    assert cells(theirs) == [("2026-2027", "إدارة الأعمال", "SDG", 1, business)]
    assert base_totals(theirs) == [("2026-2027", business)]

    asked = services.collection_comparison(finance_manager, department_id=business_department.pk)
    assert cells(asked) == cells(theirs)
    # The IT accountant asking for business finds nothing of it.
    assert services.collection_comparison(accountant, department_id=business_department.pk) == (
        services.CollectionComparison("SDG", [], [], [], [], [])
    )


@pytest.mark.django_db
def test_the_receipts_behind_a_year(
    finance_manager: User, earlier: AcademicYear, year: AcademicYear, compared: dict[str, Any]
) -> None:
    def numbers(**filters: Any) -> set[int]:
        return {one.number for one in services.collection_behind(finance_manager, **filters)}

    assert numbers(year_id=earlier.pk) == {
        compared["unrated"].number,
        compared["old_pounds"].number,
    }
    assert numbers(year_id=earlier.pk, currency="USD") == {compared["unrated"].number}
    assert numbers(year_id=year.pk, currency="SDG") == {
        compared[name].number for name in ("pounds", "more_pounds", "business")
    }


@pytest.mark.django_db
def test_the_api_compares_and_opens_a_whole_year(
    client_for: ClientFor,
    finance_manager: User,
    accountant: User,
    it_department: Department,
    earlier: AcademicYear,
    compared: dict[str, Any],
) -> None:
    client = client_for(finance_manager)
    body = client.get(REPORT).json()
    assert body["base_currency"] == "SDG"
    assert body["department"] is None
    assert body["extracted_at"]
    assert [one["name"] for one in body["years"]] == ["2025-2026", "2026-2027"]
    assert body["cells"][1] == {
        "year": earlier.pk,
        "department": it_department.pk,
        "currency": "SDG",
        "receipts": 1,
        "amount": "350000.00",
    }
    assert body["base_totals"][0] == {"year": earlier.pk, "amount": None}

    only_it = client.get(REPORT, {"department": it_department.pk}).json()
    assert only_it["department"] == it_department.pk
    assert [one["name"] for one in only_it["departments"]] == ["تقانة المعلومات"]

    # A year stands for all its days: read three days later it still opens its receipts,
    # while without the year only that day's are listed.
    later = timezone.localdate() + timedelta(days=3)
    with mock.patch("django.utils.timezone.localdate", return_value=later):
        found = client.get(RECEIPTS, {"year": str(earlier.pk), "currency": "USD"}).json()
        assert [row["number"] for row in found["results"]] == [compared["unrated"].number]
        assert client.get(RECEIPTS, {"currency": "USD"}).json()["count"] == 0
        # Days asked for alongside the year still hold.
        today = (later - timedelta(days=3)).isoformat()
        assert (
            client.get(RECEIPTS, {"year": str(earlier.pk), "from": today, "to": today}).json()[
                "count"
            ]
            == 2
        )
        assert (
            client.get(RECEIPTS, {"year": str(earlier.pk), "from": later.isoformat()}).json()[
                "count"
            ]
            == 0
        )

    assert client_for(accountant).get(REPORT).status_code == 200
