"""The cash count (plan §7, finance): each day of the box in each currency, as its session
shows it, counted at opening against the last closing, the cash in and out, what was
expected, and what was counted at closing, each difference with what explains it."""

from datetime import timedelta
from decimal import Decimal
from typing import Any

import pytest
from django.utils import timezone
from django.utils.dateparse import parse_datetime

from apps.identity.models import User
from apps.kernel.errors import NotAllowed
from apps.reports import services
from apps.treasury import services as treasury
from apps.treasury.models import CashSession
from apps.treasury.tests.conftest import (  # noqa: F401
    keeper,
    open_today,
    opened_ago,
    past_day,
    take,
)
from conftest import ClientFor

D = Decimal
REPORT = "/api/v1/reports/cash-counts/"


@pytest.fixture
def box(keeper: User) -> dict[str, CashSession]:  # noqa: F811
    """Ten days ago and three and one day ago closed even. Today opened 5,000 pounds short
    of yesterday's closing, took 30,000 in and paid 10,000 out, and closed 1,000 short; it
    opened 10 dollars over, and closed even with that."""
    past_day(keeper, 10, {"SDG": "90000.00", "USD": "50.00"})
    three = past_day(keeper, 3, {"SDG": "100000.00", "USD": "50.00"})
    one = past_day(keeper, 1, {"SDG": "200000.00", "USD": "50.00"})
    today = open_today(
        keeper,
        sdg="195000.00",
        usd="60.00",
        why_sdg="نقص عن إقفال أمس",
        why_usd="زيادة عن إقفال أمس",
    )
    take(keeper, today, "SDG", "30000.00")
    take(keeper, today, "SDG", "10000.00", "out")
    treasury.close_session(
        actor=keeper,
        session_id=today.pk,
        counts=[
            treasury.Count("SDG", D("214000.00"), "ألف ناقصة عند العد"),
            treasury.Count("USD", D("60.00")),
        ],
    )
    return {"three": three, "one": one, "today": today}


def week() -> dict[str, Any]:
    today = timezone.localdate()
    return {"since": today - timedelta(days=5), "until": today}


@pytest.mark.django_db
def test_each_day_in_each_currency_the_latest_first(
    keeper: User,  # noqa: F811
    box: dict[str, CashSession],
) -> None:
    found = services.cash_counts(keeper, **week())

    assert [(day.session, day.currency) for day in found.days] == [
        (box["today"].pk, "SDG"),
        (box["today"].pk, "USD"),
        (box["one"].pk, "SDG"),
        (box["one"].pk, "USD"),
        (box["three"].pk, "SDG"),
        (box["three"].pk, "USD"),
    ]
    pounds = found.days[0]
    assert pounds.business_date == timezone.localdate()
    assert pounds.status == "closed"
    assert (pounds.opening_counted, pounds.opening_difference) == (D("195000.00"), D("-5000.00"))
    assert pounds.opening_explanation == "نقص عن إقفال أمس"
    assert (pounds.cash_in, pounds.cash_out, pounds.expected) == (
        D("30000.00"),
        D("10000.00"),
        D("215000.00"),
    )
    assert (pounds.closing_counted, pounds.closing_difference) == (D("214000.00"), D("-1000.00"))
    assert pounds.closing_explanation == "ألف ناقصة عند العد"
    even = found.days[2]
    assert (even.opening_difference, even.closing_difference) == (D("0.00"), D("0.00"))
    # Days after the last asked for are left out.
    yesterday = timezone.localdate() - timedelta(days=1)
    earlier = services.cash_counts(keeper, since=week()["since"], until=yesterday)
    assert [day.session for day in earlier.days[::2]] == [box["one"].pk, box["three"].pk]


@pytest.mark.django_db
def test_the_totals_of_each_currency_over_the_days(
    keeper: User,  # noqa: F811
    box: dict[str, CashSession],
) -> None:
    totals = services.cash_counts(keeper, **week()).totals

    assert [
        (row.currency, row.days, row.cash_in, row.cash_out, row.differences, row.difference)
        for row in totals
    ] == [
        ("SDG", 3, D("30000.00"), D("10000.00"), 1, D("-6000.00")),
        ("USD", 3, D("0.00"), D("0.00"), 1, D("10.00")),
    ]


@pytest.mark.django_db
def test_the_days_that_differed_alone_the_totals_still_of_every_day(
    keeper: User,  # noqa: F811
    box: dict[str, CashSession],
) -> None:
    found = services.cash_counts(keeper, **week(), differences_only=True)

    # Dollars differed at opening alone.
    assert [(day.session, day.currency) for day in found.days] == [
        (box["today"].pk, "SDG"),
        (box["today"].pk, "USD"),
    ]
    assert [(row.currency, row.days) for row in found.totals] == [("SDG", 3), ("USD", 3)]


@pytest.mark.django_db
def test_a_day_differing_only_at_closing_is_one_that_differed(
    keeper: User,  # noqa: F811
) -> None:
    past_day(keeper, 1, {"SDG": "1000.00"})
    today = open_today(keeper, sdg="1000.00")
    treasury.close_session(
        actor=keeper,
        session_id=today.pk,
        counts=[
            treasury.Count("SDG", D("1500.00"), "زيادة عند العد"),
            treasury.Count("USD", D("0")),
        ],
    )
    found = services.cash_counts(keeper, **week(), differences_only=True)
    assert [(day.session, day.currency, day.closing_difference) for day in found.days] == [
        (today.pk, "SDG", D("500.00"))
    ]
    assert found.totals[0].difference == D("500.00")


@pytest.mark.django_db
def test_a_day_still_open_has_no_closing_yet(keeper: User) -> None:  # noqa: F811
    today = open_today(keeper, sdg="1000.00", why_sdg="عهدة الباقي")
    take(keeper, today, "SDG", "250.00")
    [pounds, dollars] = services.cash_counts(keeper, **week()).days

    assert pounds.status == "open"
    assert (pounds.expected, pounds.closing_counted, pounds.closing_difference) == (
        D("1250.00"),
        None,
        None,
    )
    assert dollars.currency == "USD"


@pytest.mark.django_db
def test_a_day_opened_twice_is_two_sessions_the_later_first(keeper: User) -> None:  # noqa: F811
    morning = open_today(keeper)
    take(keeper, morning, "SDG", "250.00")
    treasury.close_session(
        actor=keeper,
        session_id=morning.pk,
        counts=[treasury.Count("SDG", D("250.00")), treasury.Count("USD", D("0.00"))],
    )
    evening = open_today(keeper, sdg="250.00")

    found = services.cash_counts(keeper, **week())

    pounds = [day for day in found.days if day.currency == "SDG"]
    assert [(day.session, day.status) for day in pounds] == [
        (evening.pk, "open"),
        (morning.pk, "closed"),
    ]
    assert pounds[0].business_date == pounds[1].business_date == timezone.localdate()
    assert pounds[0].opened_at > pounds[1].opened_at
    assert next(total for total in found.totals if total.currency == "SDG").days == 2


@pytest.mark.django_db
def test_a_session_closed_on_its_own_has_no_closing_count(keeper: User) -> None:  # noqa: F811
    left = opened_ago(keeper, {"SDG": "100.00", "USD": "0.00"}, hours=26)
    since = left.business_date

    [pounds, _] = services.cash_counts(keeper, since=since, until=timezone.localdate()).days

    assert (pounds.status, pounds.closed_automatically) == ("closed", True)
    assert (pounds.expected, pounds.closing_counted, pounds.closing_difference) == (
        D("100.00"),
        None,
        None,
    )
    assert not pounds.differs


@pytest.mark.django_db
def test_an_accountant_reads_it_and_a_registrar_does_not(
    accountant: User,
    registrar: User,
    box: dict[str, CashSession],
) -> None:
    assert len(services.cash_counts(accountant, **week()).days) == 6
    with pytest.raises(NotAllowed):
        services.cash_counts(registrar, **week())


@pytest.mark.django_db
def test_the_report_over_the_api(
    client_for: ClientFor,
    keeper: User,  # noqa: F811
    registrar: User,
    box: dict[str, CashSession],
) -> None:
    client = client_for(keeper)
    today = timezone.localdate()
    since = today - timedelta(days=5)
    body = client.get(
        REPORT, {"from": since.isoformat(), "to": today.isoformat(), "differences": "1"}
    ).json()
    assert (body["since"], body["until"], body["differences_only"]) == (
        since.isoformat(),
        today.isoformat(),
        True,
    )
    assert [day["currency"] for day in body["days"]] == ["SDG", "USD"]
    opened_at = body["days"][0].pop("opened_at")
    assert parse_datetime(opened_at) == box["today"].opened_at
    assert body["days"][:1] == [
        {
            "session": box["today"].pk,
            "business_date": today.isoformat(),
            "status": "closed",
            "closed_automatically": False,
            "currency": "SDG",
            "opening_counted": "195000.00",
            "opening_difference": "-5000.00",
            "opening_explanation": "نقص عن إقفال أمس",
            "cash_in": "30000.00",
            "cash_out": "10000.00",
            "expected": "215000.00",
            "closing_counted": "214000.00",
            "closing_difference": "-1000.00",
            "closing_explanation": "ألف ناقصة عند العد",
        }
    ]
    assert body["totals"][0] == {
        "currency": "SDG",
        "days": 3,
        "cash_in": "30000.00",
        "cash_out": "10000.00",
        "differences": 1,
        "difference": "-6000.00",
    }
    # Without days it is the month so far.
    plain = client.get(REPORT).json()
    assert (plain["since"], plain["until"]) == (today.replace(day=1).isoformat(), today.isoformat())
    assert plain["differences_only"] is False
    assert client_for(registrar).get(REPORT).status_code == 403
