"""The day's collection (plan §7, finance): what the receipts of the business days took in,
by the employee who collected, by the fee each settled, and by how it came in, cash or
a transfer into each bank account, every currency on its own. Every number opens the
receipts it is made of."""

from datetime import date, timedelta
from decimal import Decimal
from typing import Any
from unittest import mock

import pytest
from django.utils import timezone

from apps.college.models import AcademicYear, Department, Program, Term
from apps.fees import services as fees
from apps.identity.models import User
from apps.kernel.errors import NotAllowed
from apps.payments import services as payments
from apps.payments.models import Receipt
from apps.payments.tests.conftest import ba_accountant, collect  # noqa: F401 - a fixture
from apps.permits.tests.conftest import issue
from apps.reports import services
from apps.students.models import Enrollment
from apps.students.tests.conftest import admit, certificate
from apps.treasury import services as treasury
from apps.treasury.tests.conftest import keeper, open_today  # noqa: F401 - opens the box
from conftest import ClientFor

D = Decimal
REPORT = "/api/v1/reports/collection/"
RECEIPTS = "/api/v1/reports/collection/receipts/"


def student(
    registrar: User, program: Program, year: AcademicYear, n: int, **changes: Any
) -> Enrollment:
    return admit(
        registrar,
        program,
        year,
        id_document_no=f"P55000{n:02d}",
        name_ar=f"طالب التحصيل {n}",
        name_en=f"Collection Student {n}",
        **changes,
    ).enrollments.get()


@pytest.fixture
def collected(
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
) -> dict[str, Receipt]:
    """Today's receipts, each of the first term's 50 registration and 300 tuition:

    - an IT student's 350,000 pounds, paid by the IT accountant in cash, 100 dollars at
      2,500 and 102,500 pounds, and 2,500 pounds handed back from the box;
    - an IT student's 350 dollars, paid by the finance manager by a 360 dollar transfer
      into the dollar account, 10 of them to the student's credit;
    - a business student's pounds, paid by the business accountant in pounds cash.
    """
    rate = treasury.set_rate(actor=finance_manager, currency="USD", rate=D("2500"))
    open_today(keeper, sdg="200000.00", why_sdg="عهدة الباقي")
    account = treasury.open_bank_account(
        actor=finance_manager,
        new=treasury.NewBankAccount(
            bank_name="بنك الخرطوم",
            account_name="حساب الدولار",
            account_no="7101",
            currency="USD",
            opening_balance=D("0.00"),
            opening_date=date(2026, 11, 30),
            opening_reference="كشف 30 نوفمبر",
        ),
        attempt_key="report-collection-account-1",
    )
    pounds = student(registrar, program, year, 1)
    dollars = student(
        registrar, program, year, 2, prior_certificate_type_id=certificate("foreign").pk
    )
    for enrollment in (pounds, dollars, ba_enrollment):
        fees.register_for_term(
            actor=chief, enrollment_id=enrollment.pk, term_id=first_term.pk, semester_no=1
        )

    in_dollars = collect(
        accountant,
        issue(registrar, pounds, first_term, attempt_key="report-collection-key-1"),
        parts=[
            payments.Part("cash", "USD", D("100.00")),
            payments.Part("cash", "SDG", D("102500.00")),
        ],
        rate_id=rate.pk,
        attempt_key="report-collection-pay-1",
    )
    transferred = collect(
        finance_manager,
        issue(registrar, dollars, first_term, attempt_key="report-collection-key-2"),
        parts=[payments.Part("bank", "USD", D("360.00"), account.pk, "FT-2612-0101")],
        attempt_key="report-collection-pay-2",
    )
    business = issue(ba_registrar, ba_enrollment, first_term, attempt_key="report-collection-key-3")
    in_pounds = collect(
        ba_accountant,
        business,
        parts=[payments.Part("cash", "SDG", business.total)],
        attempt_key="report-collection-pay-3",
    )
    return {
        "in_dollars": in_dollars,
        "transferred": transferred,
        "in_pounds": in_pounds,
        "account": account,  # type: ignore[dict-item]
    }


def totals(found: services.Collection) -> list[tuple[str, int, Decimal]]:
    return [(row.currency, row.receipts, row.amount) for row in found.totals]


def collectors(found: services.Collection) -> set[tuple[str, str, int, Decimal]]:
    return {
        (row.collector_name, row.currency, row.receipts, row.amount) for row in found.collectors
    }


def fee_rows(found: services.Collection) -> list[tuple[str, str, str, Decimal]]:
    return [(row.fee_type, row.fee_label, row.currency, row.amount) for row in found.fees]


def methods(found: services.Collection) -> list[tuple[str, str, str, Decimal]]:
    return [(row.method, row.bank_account_name, row.currency, row.amount) for row in found.methods]


def amounts(rows: list[services.CurrencyAmount]) -> list[tuple[str, Decimal]]:
    return [(row.currency, row.amount) for row in rows]


@pytest.mark.django_db
def test_the_days_collection_by_employee_fee_and_method_each_currency_apart(
    accountant: User, collected: dict[str, Receipt]
) -> None:
    found = services.collection(accountant)
    # Today by default. The business student's receipt is another department's.
    assert totals(found) == [("SDG", 1, D("350000.00")), ("USD", 1, D("350.00"))]
    assert collectors(found) == {
        ("محاسب تقانة المعلومات", "SDG", 1, D("350000.00")),
        ("المدير المالي", "USD", 1, D("350.00")),
    }
    assert fee_rows(found) == [
        ("registration", "رسوم التسجيل", "SDG", D("50000.00")),
        ("registration", "رسوم التسجيل", "USD", D("50.00")),
        ("tuition", "رسوم الدراسة", "SDG", D("300000.00")),
        ("tuition", "رسوم الدراسة", "USD", D("300.00")),
    ]
    # The transfer's ten dollars over its permit went to the student's credit.
    assert amounts(found.credited) == [("USD", D("10.00"))]
    # The dollars handed over in cash count as dollars; the pounds handed back as pounds.
    assert methods(found) == [
        ("bank", "بنك الخرطوم · حساب الدولار", "USD", D("360.00")),
        ("cash", "", "SDG", D("102500.00")),
        ("cash", "", "USD", D("100.00")),
    ]
    assert amounts(found.change) == [("SDG", D("2500.00"))]


@pytest.mark.django_db
def test_each_reads_the_receipts_of_the_departments_it_collects_for(
    finance_manager: User,
    ba_accountant: User,  # noqa: F811
    business_department: Department,
    collected: dict[str, Receipt],
) -> None:
    business = collected["in_pounds"].total
    assert totals(services.collection(finance_manager)) == [
        ("SDG", 2, D("350000.00") + business),
        ("USD", 1, D("350.00")),
    ]
    narrowed = services.collection(finance_manager, department_id=business_department.pk)
    assert totals(narrowed) == [("SDG", 1, business)]
    assert methods(narrowed) == [("cash", "", "SDG", business)]
    assert narrowed.change == []
    assert narrowed.credited == []
    assert collectors(services.collection(ba_accountant)) == {
        ("محاسب إدارة الأعمال", "SDG", 1, business)
    }


@pytest.mark.django_db
def test_counted_on_the_business_days_asked_for(
    accountant: User, collected: dict[str, Receipt]
) -> None:
    today = timezone.localdate()
    assert totals(services.collection(accountant, since=today, until=today))[0][1] == 1
    later = services.collection(accountant, since=today + timedelta(days=1))
    assert (later.totals, later.collectors, later.fees, later.methods) == ([], [], [], [])
    assert services.collection(accountant, until=today - timedelta(days=1)).totals == []
    assert len(services.collection(accountant, until=today).totals) == 2


@pytest.mark.django_db
def test_the_receipts_behind_a_number(
    accountant: User,
    finance_manager: User,
    collected: dict[str, Receipt],
) -> None:
    def numbers(user: User = accountant, **filters: Any) -> list[int]:
        return [receipt.number for receipt in services.collection_behind(user, **filters)]

    in_dollars = collected["in_dollars"].number
    transferred = collected["transferred"].number
    in_pounds = collected["in_pounds"].number
    # The latest first.
    assert numbers() == [transferred, in_dollars]
    assert numbers(collector_id=accountant.pk) == [in_dollars]
    assert numbers(fee="tuition", currency="USD") == [transferred]
    assert numbers(fee="exam") == []
    # By how it came in, in the currency of the part.
    assert numbers(method="cash", currency="USD") == [in_dollars]
    assert numbers(method="bank", currency="SDG") == []
    assert numbers(finance_manager, method="cash", currency="SDG") == [in_pounds, in_dollars]
    assert numbers(method="bank", account_id=collected["account"].pk) == [transferred]
    # The change in the currency handed back, and what went to credit.
    assert numbers(change=True, currency="SDG") == [in_dollars]
    assert numbers(change=True, currency="USD") == []
    assert numbers(credited=True) == [transferred]
    # Otherwise the currency is the receipt's.
    assert numbers(currency="SDG") == [in_dollars]


@pytest.mark.django_db
def test_no_one_outside_collection_reads_it(registrar: User, chief: User) -> None:
    for user in (registrar, chief):
        with pytest.raises(NotAllowed):
            services.collection(user)
        with pytest.raises(NotAllowed):
            services.collection_behind(user)


@pytest.mark.django_db
def test_over_http(
    client_for: ClientFor,
    accountant: User,
    registrar: User,
    collected: dict[str, Receipt],
) -> None:
    today = timezone.localdate()
    report = client_for(accountant).get(REPORT).json()
    assert (report["since"], report["until"], report["department"]) == (
        str(today),
        str(today),
        None,
    )
    assert report["totals"] == [
        {"currency": "SDG", "receipts": 1, "amount": "350000.00"},
        {"currency": "USD", "receipts": 1, "amount": "350.00"},
    ]
    (mine,) = [row for row in report["collectors"] if row["collector"] == accountant.pk]
    assert mine == {
        "collector": accountant.pk,
        "collector_name": "محاسب تقانة المعلومات",
        "currency": "SDG",
        "receipts": 1,
        "amount": "350000.00",
    }
    assert report["fees"][0] == {
        "fee_type": "registration",
        "fee_label": "رسوم التسجيل",
        "currency": "SDG",
        "amount": "50000.00",
    }
    assert report["credited"] == [{"currency": "USD", "amount": "10.00"}]
    assert report["methods"] == [
        {
            "method": "bank",
            "method_label": "تحويل بنكي",
            "bank_account": collected["account"].pk,
            "bank_account_name": "بنك الخرطوم · حساب الدولار",
            "currency": "USD",
            "amount": "360.00",
        },
        {
            "method": "cash",
            "method_label": "نقد",
            "bank_account": None,
            "bank_account_name": "",
            "currency": "SDG",
            "amount": "102500.00",
        },
        {
            "method": "cash",
            "method_label": "نقد",
            "bank_account": None,
            "bank_account_name": "",
            "currency": "USD",
            "amount": "100.00",
        },
    ]
    assert report["change"] == [{"currency": "SDG", "amount": "2500.00"}]
    # Only a later day is asked for: nothing was collected on it.
    tomorrow = str(today + timedelta(days=1))
    later = client_for(accountant).get(REPORT, {"from": tomorrow}).json()
    assert (later["since"], later["until"], later["totals"]) == (tomorrow, None, [])
    # Without days, the day is today's when the report is read.
    with mock.patch("django.utils.timezone.localdate", return_value=today + timedelta(days=1)):
        assert client_for(accountant).get(REPORT).json()["totals"] == []

    page = client_for(accountant).get(RECEIPTS, {"method": "cash", "currency": "usd"}).json()
    assert page["count"] == 1
    (row,) = page["results"]
    receipt = collected["in_dollars"]
    assert row == {
        "id": receipt.pk,
        "number": receipt.number,
        "business_date": str(today),
        "posted_at": row["posted_at"],
        "source": "direct",
        "source_label": "مباشر",
        "student": receipt.enrollment.student_id,
        "system_no": receipt.enrollment.student.system_no,
        "name_ar": "طالب التحصيل 1",
        "program_name": "علوم الحاسوب",
        "received_by_name": "محاسب تقانة المعلومات",
        "total": "350000.00",
        "credited": "0.00",
        "currency": "SDG",
    }
    client = client_for(accountant)
    assert client.get(RECEIPTS, {"credited": "1"}).json()["count"] == 1
    assert client.get(RECEIPTS, {"change": "1", "currency": "SDG"}).json()["count"] == 1
    # No change was handed back in dollars, though a receipt is in them.
    assert client.get(RECEIPTS, {"change": "1", "currency": "USD"}).json()["count"] == 0
    assert client.get(RECEIPTS, {"collector": str(accountant.pk)}).json()["count"] == 1
    assert client.get(RECEIPTS, {"fee": "registration", "currency": "USD"}).json()["count"] == 1
    # What is not a fee or a method filters nothing.
    assert client.get(RECEIPTS, {"fee": "gift", "method": "barter"}).json()["count"] == 2
    assert client.get(RECEIPTS, {"from": tomorrow}).json()["count"] == 0

    assert client_for(registrar).get(REPORT).status_code == 403
    assert client_for(registrar).get(RECEIPTS).status_code == 403
