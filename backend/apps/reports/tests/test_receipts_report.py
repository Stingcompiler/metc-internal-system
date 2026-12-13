"""The receipts collected over a period (finance's own report): the period's receipts one
by one with what each settled and how it came in, what each day or month took in, and
what the whole period did, every currency on its own."""

from datetime import date, timedelta
from decimal import Decimal
from typing import Any

import pytest
from django.utils import timezone

from apps.college.models import Department
from apps.identity.models import User
from apps.kernel.errors import NotAllowed
from apps.payments.models import Receipt
from apps.payments.tests.conftest import ba_accountant  # noqa: F401 - a fixture
from apps.reports import services
from apps.reports.tests.test_collection_report import collected  # noqa: F401 - a fixture
from apps.treasury.tests.conftest import keeper  # noqa: F401 - opens the box
from conftest import ClientFor

D = Decimal
REPORT = "/api/v1/reports/receipts/"
RECEIPTS = "/api/v1/reports/receipts/list/"


def today() -> date:
    return timezone.localdate()


def summary(user: User, **filters: Any) -> services.CollectedReceipts:
    return services.collected_summary(user, since=today(), until=today(), **filters)


def numbers(user: User, **filters: Any) -> list[int]:
    found = services.collected_receipts(user, since=today(), until=today(), **filters)
    return [receipt.number for receipt in found]


def totals(found: services.CollectedReceipts) -> list[tuple[str, int, Decimal]]:
    return [(row.currency, row.receipts, row.amount) for row in found.totals]


@pytest.mark.django_db
def test_the_periods_receipts_total_and_day_by_day_each_currency_apart(
    finance_manager: User,
    collected: dict[str, Receipt],  # noqa: F811
) -> None:
    business = collected["in_pounds"].total
    found = summary(finance_manager)
    assert totals(found) == [("SDG", 2, D("350000.00") + business), ("USD", 1, D("350.00"))]
    assert [(row.start, row.currency, row.receipts, row.amount) for row in found.spans] == [
        (today(), "SDG", 2, D("350000.00") + business),
        (today(), "USD", 1, D("350.00")),
    ]
    assert [one.name for one in found.collectors] == [
        "المدير المالي",
        "محاسب إدارة الأعمال",
        "محاسب تقانة المعلومات",
    ]
    # By the month, a day's receipts stand under the first of its month.
    monthly = summary(finance_manager, by_month=True)
    assert {row.start for row in monthly.spans} == {today().replace(day=1)}
    assert totals(monthly) == totals(found)


@pytest.mark.django_db
def test_counted_within_the_business_days_of_the_period(
    finance_manager: User,
    collected: dict[str, Receipt],  # noqa: F811
) -> None:
    def over(since: date, until: date) -> services.CollectedReceipts:
        return services.collected_summary(finance_manager, since=since, until=until)

    week = timedelta(days=7)
    day = timedelta(days=1)
    assert len(over(today() - week, today()).spans) == 2
    assert len(over(today(), today() + week).spans) == 2
    # A period that ends the day before, or starts the day after, holds none of them.
    for empty in (over(today() - week, today() - day), over(today() + day, today() + week)):
        assert (empty.totals, empty.spans, empty.collectors) == ([], [], [])
    listed = services.collected_receipts(finance_manager, since=today() - week, until=today() - day)
    assert list(listed) == []


@pytest.mark.django_db
def test_narrowed_by_department_collector_method_and_currency(
    finance_manager: User,
    accountant: User,
    business_department: Department,
    collected: dict[str, Receipt],  # noqa: F811
) -> None:
    in_dollars = collected["in_dollars"].number
    transferred = collected["transferred"].number
    in_pounds = collected["in_pounds"].number
    # The latest first.
    assert numbers(finance_manager) == [in_pounds, transferred, in_dollars]
    assert numbers(finance_manager, department_id=business_department.pk) == [in_pounds]
    assert numbers(finance_manager, collector_id=accountant.pk) == [in_dollars]
    assert numbers(finance_manager, method="bank") == [transferred]
    assert numbers(finance_manager, method="cash") == [in_pounds, in_dollars]
    # The currency is the receipt's: the pound receipt paid partly in dollars is a pound one.
    assert numbers(finance_manager, currency="USD") == [transferred]
    assert totals(summary(finance_manager, method="bank")) == [("USD", 1, D("350.00"))]
    narrowed = summary(finance_manager, collector_id=accountant.pk)
    assert totals(narrowed) == [("SDG", 1, D("350000.00"))]
    # Everyone who collected stays on offer, whoever is chosen.
    assert len(narrowed.collectors) == 3


@pytest.mark.django_db
def test_each_reads_the_receipts_of_the_departments_it_collects_for(
    accountant: User,
    ba_accountant: User,  # noqa: F811
    collected: dict[str, Receipt],  # noqa: F811
) -> None:
    assert numbers(accountant) == [collected["transferred"].number, collected["in_dollars"].number]
    assert numbers(ba_accountant) == [collected["in_pounds"].number]
    assert [one.name for one in summary(ba_accountant).collectors] == ["محاسب إدارة الأعمال"]
    # Asking for another department's collector or department opens nothing of theirs.
    assert numbers(ba_accountant, collector_id=accountant.pk) == []
    business = collected["in_pounds"].enrollment.program.department_id
    assert totals(summary(accountant, department_id=business)) == []


@pytest.mark.django_db
def test_no_one_outside_collection_reads_it(registrar: User, chief: User) -> None:
    for user in (registrar, chief):
        with pytest.raises(NotAllowed):
            summary(user)
        with pytest.raises(NotAllowed):
            numbers(user)


@pytest.mark.django_db
def test_over_http(
    client_for: ClientFor,
    accountant: User,
    finance_manager: User,
    registrar: User,
    collected: dict[str, Receipt],  # noqa: F811
    django_assert_max_num_queries: Any,
) -> None:
    day = str(today())
    report = client_for(accountant).get(REPORT).json()
    assert (report["since"], report["until"], report["by"]) == (day, day, "day")
    assert report["totals"] == [
        {"currency": "SDG", "receipts": 1, "amount": "350000.00"},
        {"currency": "USD", "receipts": 1, "amount": "350.00"},
    ]
    assert report["spans"][0] == {
        "start": day,
        "currency": "SDG",
        "receipts": 1,
        "amount": "350000.00",
    }
    assert {"id": accountant.pk, "name": "محاسب تقانة المعلومات"} in report["collectors"]
    monthly = client_for(accountant).get(REPORT, {"from": day, "to": day, "by": "month"}).json()
    assert (monthly["by"], monthly["spans"][0]["start"]) == ("month", day[:8] + "01")

    manager = client_for(finance_manager)
    with django_assert_max_num_queries(12):
        listed = manager.get(RECEIPTS).json()
    assert listed["count"] == 3
    rows = {row["number"]: row for row in listed["results"]}
    mixed = rows[collected["in_dollars"].number]
    assert (mixed["fees"], mixed["methods"]) == (["رسوم التسجيل", "رسوم الدراسة"], ["نقد"])
    assert (mixed["total"], mixed["currency"], mixed["received_by_name"]) == (
        "350000.00",
        "SDG",
        "محاسب تقانة المعلومات",
    )
    assert rows[collected["transferred"].number]["methods"] == ["تحويل بنكي"]
    assert manager.get(RECEIPTS, {"method": "bank"}).json()["count"] == 1
    assert manager.get(RECEIPTS, {"from": "2020-01-01", "to": "2020-01-31"}).json()["count"] == 0

    backwards = manager.get(REPORT, {"from": "2026-12-10", "to": "2026-12-01"})
    assert (backwards.status_code, backwards.json()["code"]) == (400, "INVALID_PERIOD")
    assert manager.get(RECEIPTS, {"from": "2026-12-10", "to": "2026-12-01"}).status_code == 400
    assert client_for(registrar).get(REPORT).status_code == 403
    assert client_for(registrar).get(RECEIPTS).status_code == 403
