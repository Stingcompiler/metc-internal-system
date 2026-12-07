"""The monthly budget (plan §5 and §7, finance): the month's revenue from students by fee and
its spending by kind, each currency on its own, and what each is worth in pounds at the
rate in force when its document was posted. Every amount opens its documents."""

from datetime import date, timedelta
from decimal import Decimal
from typing import Any

import pytest
from django.utils import timezone

from apps.college.models import AcademicYear, Program, Term
from apps.expenses import services as expenses
from apps.expenses.models import ExpenseVoucher
from apps.fees import services as fees
from apps.identity.models import User
from apps.kernel.errors import NotAllowed
from apps.payments import services as payments
from apps.payments.models import Receipt
from apps.payments.tests.conftest import ba_accountant, collect  # noqa: F401 - a fixture
from apps.permits.tests.conftest import issue
from apps.reports import services
from apps.reports.tests.test_collection_report import (
    collected,  # noqa: F401 - a fixture
    student,
)
from apps.students.tests.conftest import certificate
from apps.treasury import services as treasury
from apps.treasury.tests.conftest import keeper, open_today  # noqa: F401 - a fixture
from conftest import ClientFor

D = Decimal
REPORT = "/api/v1/reports/budget/"
VOUCHERS = "/api/v1/reports/budget/vouchers/"
KEYS = iter(f"budget-attempt-{n:04d}" for n in range(1, 10_000))


def spend(manager: User, cashier: User, kind: str, amount: str, currency: str) -> ExpenseVoucher:
    """Approve and pay a request of a kind, adding the kind the first time."""
    found = expenses.expense_types_for(manager).filter(name=kind).first()
    kind_row = found or expenses.add_expense_type(actor=manager, name=kind)
    request = expenses.submit_expense_request(
        actor=cashier,
        new=expenses.NewRequest(
            type_id=kind_row.pk,
            payee="شركة النيل",
            purpose="مصروف الشهر",
            expense_date=timezone.localdate(),
            currency=currency,
            amount=D(amount),
        ),
        attempt_key=next(KEYS),
    )
    expenses.record_paper_approval(
        actor=manager,
        request_id=request.pk,
        version=request.version,
        reference="ع/٢٠٢٦/٢٠",
        approved_on=timezone.localdate(),
        attempt_key=next(KEYS),
    )
    return expenses.pay_expense_request(
        actor=cashier,
        request_id=request.pk,
        attempt_key=next(KEYS),
        version=request.version,
        note="",
    )


@pytest.fixture
def month(
    finance_manager: User,
    keeper: User,  # noqa: F811
    collected: dict[str, Receipt],  # noqa: F811
) -> dict[str, Any]:
    """The collection day's receipts at 2,500 pounds the dollar, then the dollar approved at
    3,000, then 150,000 pounds for maintenance and 40 dollars of stationery paid out."""
    treasury.set_rate(actor=finance_manager, currency="USD", rate=D("3000"))
    pounds = spend(finance_manager, keeper, "صيانة المباني", "150000.00", "SDG")
    dollars = spend(finance_manager, keeper, "قرطاسية", "40.00", "USD")
    return {**collected, "pounds": pounds, "dollars": dollars}


def lines(found: list[services.BudgetLine]) -> list[tuple[Any, ...]]:
    return [
        (line.key, line.label, line.currency, line.amount, line.base_amount, line.unrated)
        for line in found
    ]


def kinds(month: dict[str, Any]) -> dict[str, str]:
    return {
        voucher.request.type.name: str(voucher.request.type_id)
        for voucher in (month["pounds"], month["dollars"])
    }


@pytest.mark.django_db
def test_a_receipts_worth_of_a_fee_is_rounded_once_however_many_charges_it_paid(
    registrar: User,
    chief: User,
    finance_manager: User,
    program: Program,
    year: AcademicYear,
    first_term: Term,
    second_term: Term,
    collected: dict[str, Receipt],  # noqa: F811
) -> None:
    """One receipt pays two terms ahead: 50 dollars of registration twice, at 2,500.0001.

    Each 50 is worth 125,000.005 pounds, and the 100 the receipt took for the fee is worth
    250,000.01. Rounding each charge's share alone would read 250,000.02, a cent the
    receipt never took.
    """
    treasury.set_rate(actor=finance_manager, currency="USD", rate=D("2500.0001"))
    ahead = student(
        registrar, program, year, 3, prior_certificate_type_id=certificate("foreign").pk
    )
    fees.register_for_term(
        actor=chief, enrollment_id=ahead.pk, term_id=first_term.pk, semester_no=1
    )
    permit = issue(registrar, ahead, first_term, advance=True, attempt_key="budget-ahead-key-1")
    receipt = collect(
        finance_manager,
        permit,
        parts=[payments.Part("cash", "USD", D("700.00"))],
        attempt_key="budget-ahead-pay-1",
    )
    assert sorted(
        receipt.allocations.filter(charge__fee_type="registration").values_list("amount", flat=True)
    ) == [D("50.00"), D("50.00")]

    found = services.budget(finance_manager, month=timezone.localdate())

    by_fee = {(line.key, line.currency): line for line in found.revenue}
    registration = by_fee["registration", "USD"]
    # The collection day's 50 at 2,500, and this receipt's 100 at 2,500.0001.
    assert (registration.amount, registration.base_amount) == (D("150.00"), D("375000.01"))
    tuition = by_fee["tuition", "USD"]
    assert (tuition.amount, tuition.base_amount) == (D("900.00"), D("2250000.06"))


@pytest.mark.django_db
def test_revenue_by_fee_and_spending_by_kind_each_at_its_own_rate(
    finance_manager: User, month: dict[str, Any]
) -> None:
    found = services.budget(finance_manager, month=timezone.localdate())

    assert found.base_currency == "SDG"
    # The fees at 2,500 the dollar, the rate when the receipts were posted, and what the
    # transfer paid beyond its permit.
    assert lines(found.revenue) == [
        ("registration", "رسوم التسجيل", "SDG", D("100000.00"), D("100000.00"), 0),
        ("registration", "رسوم التسجيل", "USD", D("50.00"), D("125000.00"), 0),
        ("tuition", "رسوم الدراسة", "SDG", D("600000.00"), D("600000.00"), 0),
        ("tuition", "رسوم الدراسة", "USD", D("300.00"), D("750000.00"), 0),
        ("credited", "زاد على الإذن رصيداً للطالب", "USD", D("10.00"), D("25000.00"), 0),
    ]
    # The stationery at 3,000, the rate when its voucher was paid. The kinds by name in the
    # order of their letters, whatever the database's collation.
    kind = kinds(month)
    assert lines(found.spending) == [
        (kind["صيانة المباني"], "صيانة المباني", "SDG", D("150000.00"), D("150000.00"), 0),
        (kind["قرطاسية"], "قرطاسية", "USD", D("40.00"), D("120000.00"), 0),
    ]
    assert [(row.currency, row.revenue, row.spending, row.net) for row in found.totals] == [
        ("SDG", D("700000.00"), D("150000.00"), D("550000.00")),
        ("USD", D("360.00"), D("40.00"), D("320.00")),
    ]
    assert (found.base_revenue, found.base_spending, found.base_net) == (
        D("1600000.00"),
        D("270000.00"),
        D("1330000.00"),
    )


@pytest.mark.django_db
def test_a_month_is_its_own_days(finance_manager: User, month: dict[str, Any]) -> None:
    today = timezone.localdate()
    earlier = services.budget(finance_manager, month=today.replace(day=1) - timedelta(days=1))
    assert (earlier.revenue, earlier.spending, earlier.totals) == ([], [], [])
    assert (earlier.base_revenue, earlier.base_net) == (D("0.00"), D("0.00"))
    later = services.budget(finance_manager, month=today.replace(day=28) + timedelta(days=5))
    assert later.revenue == []
    # Any day names its month, from its first day to its last.
    february = services.budget(finance_manager, month=date(2027, 2, 14))
    assert (february.since, february.until) == (date(2027, 2, 1), date(2027, 2, 28))
    december = services.budget(finance_manager, month=date(2026, 12, 31))
    assert (december.since, december.until) == (date(2026, 12, 1), date(2026, 12, 31))


@pytest.mark.django_db
def test_a_document_without_a_rate_leaves_the_worth_in_pounds_unknown(
    finance_manager: User,
    keeper: User,  # noqa: F811
) -> None:
    open_today(keeper, sdg="200000.00", usd="100.00", why_sdg="عهدة", why_usd="عهدة")
    spend(finance_manager, keeper, "صيانة المباني", "1000.00", "SDG")
    spend(finance_manager, keeper, "قرطاسية", "40.00", "USD")
    # A second dollar voucher once a rate is approved: the line is still not all priced.
    treasury.set_rate(actor=finance_manager, currency="USD", rate=D("2500"))
    spend(finance_manager, keeper, "قرطاسية", "10.00", "USD")

    found = services.budget(finance_manager, month=timezone.localdate())

    assert [
        (line.currency, line.amount, line.base_amount, line.unrated) for line in found.spending
    ] == [
        ("SDG", D("1000.00"), D("1000.00"), 0),
        ("USD", D("50.00"), None, 1),
    ]
    assert (found.base_revenue, found.base_spending, found.base_net) == (D("0.00"), None, None)


@pytest.mark.django_db
def test_the_finance_manager_alone_reads_it(
    accountant: User,
    keeper: User,  # noqa: F811
    registrar: User,
) -> None:
    for user in (accountant, keeper, registrar):
        with pytest.raises(NotAllowed):
            services.budget(user, month=timezone.localdate())
        with pytest.raises(NotAllowed):
            services.budget_vouchers(user, month=timezone.localdate())


@pytest.mark.django_db
def test_the_report_and_its_vouchers_over_the_api(
    client_for: ClientFor,
    finance_manager: User,
    accountant: User,
    month: dict[str, Any],
) -> None:
    client = client_for(finance_manager)
    today = timezone.localdate()
    body = client.get(REPORT).json()

    assert (body["since"], body["until"], body["base_currency"]) == (
        today.replace(day=1).isoformat(),
        services.budget(finance_manager, month=today).until.isoformat(),
        "SDG",
    )
    assert body["revenue"][1] == {
        "key": "registration",
        "name": "رسوم التسجيل",
        "currency": "USD",
        "amount": "50.00",
        "base_amount": "125000.00",
        "unrated": 0,
    }
    assert body["totals"][1] == {
        "currency": "USD",
        "revenue": "360.00",
        "spending": "40.00",
        "net": "320.00",
    }
    assert (body["base_revenue"], body["base_spending"], body["base_net"]) == (
        "1600000.00",
        "270000.00",
        "1330000.00",
    )
    assert client.get(REPORT, {"month": "2026-01"}).json()["since"] == "2026-01-01"
    assert client.get(REPORT, {"month": "January"}).status_code == 400

    # The vouchers behind a kind's spending in a currency.
    kind = kinds(month)
    vouchers = client.get(
        VOUCHERS, {"month": today.strftime("%Y-%m"), "type": kind["قرطاسية"], "currency": "USD"}
    ).json()
    dollars: ExpenseVoucher = month["dollars"]
    assert vouchers["count"] == 1
    assert vouchers["results"] == [
        {
            "id": dollars.pk,
            "number": dollars.number,
            "business_date": today.isoformat(),
            "type_name": "قرطاسية",
            "payee": "شركة النيل",
            "purpose": "مصروف الشهر",
            "currency": "USD",
            "amount": "40.00",
            "approval_reference": "ع/٢٠٢٦/٢٠",
        }
    ]
    every = client.get(VOUCHERS).json()
    assert [row["number"] for row in every["results"]] == [
        month["pounds"].number,
        dollars.number,
    ]
    assert client.get(VOUCHERS, {"currency": "SDG"}).json()["count"] == 1
    maintenance = client.get(VOUCHERS, {"type": kind["صيانة المباني"]}).json()
    assert [row["number"] for row in maintenance["results"]] == [month["pounds"].number]
    assert client_for(accountant).get(REPORT).status_code == 403
    assert client_for(accountant).get(VOUCHERS).status_code == 403
