"""The cash box and the ledger over HTTP: what is returned, and to whom."""

from datetime import timedelta
from typing import Any

import pytest
from django.db import connection
from django.test.utils import CaptureQueriesContext
from django.utils.dateparse import parse_datetime

from apps.identity.models import User
from apps.treasury.models import CashSession
from apps.treasury.tests.conftest import open_today, opened_ago, past_day, take
from conftest import ClientFor, MakeUser

SESSIONS = "/api/v1/treasury/sessions/"
MOVEMENTS = "/api/v1/treasury/movements/"


def counted(sdg: str, usd: str, why_sdg: str = "") -> dict[str, Any]:
    """A count in both currencies, one code written loosely as a clerk might type it."""
    return {
        "counts": [
            {"currency": "SDG", "counted": sdg, "explanation": why_sdg},
            {"currency": "usd ", "counted": usd},
        ]
    }


@pytest.mark.django_db
def test_opening_and_closing_over_http_return_the_session_with_money_as_text(
    client_for: ClientFor, keeper: User
) -> None:
    client = client_for(keeper)

    payload = counted("1000.00", "0.00", why_sdg="رصيد افتتاحي")
    opened = client.post(SESSIONS, payload, format="json")

    assert opened.status_code == 201, opened.content
    body = opened.json()
    assert (body["status"], body["status_label"], body["opened_by"]) == (
        "open",
        "مفتوحة",
        keeper.full_name,
    )
    assert (body["closed_by"], body["closed_at"]) == (None, None)
    sdg, usd = body["figures"]
    assert sdg == {
        "currency": "SDG",
        "opening_expected": "0.00",
        "opening_counted": "1000.00",
        "opening_difference": "1000.00",
        "opening_explanation": "رصيد افتتاحي",
        "cash_in": "0.00",
        "cash_out": "0.00",
        "flows": [],
        "expected": "1000.00",
        "closing_counted": None,
        "closing_difference": None,
        "closing_explanation": "",
    }
    assert usd["currency"] == "USD"

    session = CashSession.objects.get()
    take(keeper, session, "USD", "300.00")
    closed = client.post(
        f"{SESSIONS}{session.pk}/close/", counted("1000.00", "300.00"), format="json"
    )

    assert closed.status_code == 200, closed.content
    body = closed.json()
    assert (body["status"], body["closed_by"]) == ("closed", keeper.full_name)
    usd = body["figures"][1]
    assert (usd["cash_in"], usd["expected"], usd["closing_counted"], usd["closing_difference"]) == (
        "300.00",
        "300.00",
        "300.00",
        "0.00",
    )
    assert usd["flows"] == [
        {
            "document_type": "treasury.cashsession",
            "direction": "in",
            "documents": 1,
            "total": "300.00",
        }
    ]


@pytest.mark.django_db
def test_a_bad_count_names_its_field_and_a_refusal_carries_the_state(
    client_for: ClientFor, keeper: User
) -> None:
    client = client_for(keeper)

    bad = client.post(
        SESSIONS,
        {"counts": [{"currency": "SDG", "counted": 5}, {"currency": "USD"}]},
        format="json",
    )
    assert bad.status_code == 400
    assert set(bad.json()["field_errors"]) == {"counts.0.counted", "counts.1.counted"}

    short = client.post(SESSIONS, {"counts": [{"currency": "SDG", "counted": "0"}]}, format="json")
    assert (short.status_code, short.json()["code"]) == (400, "COUNTS_INCOMPLETE")
    assert short.json()["current_state"] == {"currencies": ["SDG", "USD"]}

    client.post(SESSIONS, counted("0.00", "0.00"), format="json")
    again = client.post(SESSIONS, counted("0.00", "0.00"), format="json")
    assert (again.status_code, again.json()["code"]) == (409, "SESSION_ALREADY_OPEN")

    session = CashSession.objects.get()
    unexplained = client.post(
        f"{SESSIONS}{session.pk}/close/", counted("5.00", "0.00"), format="json"
    )
    assert (unexplained.status_code, unexplained.json()["code"]) == (400, "DIFFERENCE_UNEXPLAINED")
    assert unexplained.json()["current_state"]["expected"] == "0.00"


@pytest.mark.django_db
def test_finance_reads_the_box_and_only_its_keepers_open_and_close_it(
    client_for: ClientFor,
    keeper: User,
    finance_manager: User,
    accountant: User,
    registrar: User,
    make_user: MakeUser,
) -> None:
    session = open_today(keeper)
    take(keeper, session, "SDG", "100.00")

    for reader in (keeper, finance_manager, accountant):
        client = client_for(reader)
        assert client.get(SESSIONS).status_code == 200
        assert client.get(f"{SESSIONS}{session.pk}/").status_code == 200
        assert client.get(MOVEMENTS).status_code == 200

    for outsider in (registrar, make_user("موظف بلا دور")):
        client = client_for(outsider)
        for response in (
            client.get(SESSIONS),
            client.get(f"{SESSIONS}{session.pk}/"),
            client.get(MOVEMENTS),
            client.post(SESSIONS, counted("0.00", "0.00"), format="json"),
        ):
            assert (response.status_code, response.json()["code"]) == (403, "ROLE_REQUIRED")

    refused = client_for(accountant).post(
        f"{SESSIONS}{session.pk}/close/", counted("100.00", "0.00"), format="json"
    )
    assert (refused.status_code, refused.json()["code"]) == (403, "ROLE_REQUIRED")
    session.refresh_from_db()
    assert session.status == "open"
    assert client_for(keeper).get(f"{SESSIONS}987654/").status_code == 404


@pytest.mark.django_db
def test_sessions_are_listed_latest_first_and_narrowed_to_a_state(
    client_for: ClientFor, keeper: User
) -> None:
    older = past_day(keeper, 2, {"SDG": "0.00", "USD": "0.00"})
    last = past_day(keeper, 1, {"SDG": "0.00", "USD": "0.00"})
    today = open_today(keeper)
    client = client_for(keeper)

    def listed(**params: str) -> list[int]:
        return [row["id"] for row in client.get(SESSIONS, params).json()["results"]]

    assert listed() == [today.pk, last.pk, older.pk]
    assert listed(status="open") == [today.pk]
    assert listed(status="closed") == [last.pk, older.pk]
    assert listed(status="other") == [today.pk, last.pk, older.pk]


@pytest.mark.django_db
def test_an_open_session_says_when_it_closes_on_its_own(
    client_for: ClientFor, keeper: User
) -> None:
    opened = client_for(keeper).post(SESSIONS, counted("0.00", "0.00"), format="json").json()

    session = CashSession.objects.get(pk=opened["id"])
    assert session.closes_at == session.opened_at + timedelta(hours=24)
    assert parse_datetime(opened["closes_at"]) == session.closes_at
    assert (opened["closed_automatically"], opened["closed_by"]) == (False, None)


@pytest.mark.django_db
def test_a_session_left_past_its_hours_reads_closed_on_its_own_and_the_box_opens_again(
    client_for: ClientFor, keeper: User
) -> None:
    client = client_for(keeper)
    left = opened_ago(keeper, {"SDG": "100.00", "USD": "0.00"}, hours=26)

    # Reading it is enough to find it closed, by no one and with no closing count.
    read = client.get(f"{SESSIONS}{left.pk}/").json()

    assert (read["status"], read["closed_by"], read["closed_automatically"]) == (
        "closed",
        None,
        True,
    )
    assert parse_datetime(read["closed_at"]) == left.opened_at + timedelta(hours=24)
    pounds = next(row for row in read["figures"] if row["currency"] == "SDG")
    assert (pounds["expected"], pounds["closing_counted"]) == ("100.00", None)
    assert client.get(SESSIONS, {"status": "open"}).json()["results"] == []
    # The box opens again at once, counted against what the ledger said.
    again = client.post(SESSIONS, counted("100.00", "0.00"), format="json")
    assert again.status_code == 201, again.content
    pounds = next(row for row in again.json()["figures"] if row["currency"] == "SDG")
    assert (pounds["opening_expected"], pounds["opening_difference"]) == ("100.00", "0.00")


@pytest.mark.django_db
def test_the_ledger_lists_each_movement_and_narrows_to_a_session_and_currency(
    client_for: ClientFor, keeper: User, accountant: User
) -> None:
    session = open_today(keeper)
    first = take(keeper, session, "SDG", "350000.00")
    second = take(keeper, session, "USD", "300.00")
    third = take(keeper, session, "SDG", "2000.00", direction="out")
    client = client_for(accountant)

    rows = client.get(MOVEMENTS).json()["results"]
    assert [row["id"] for row in rows] == [third.pk, second.pk, first.pk]
    assert rows[0] == {
        "id": third.pk,
        "document_type": "treasury.cashsession",
        "document_id": session.pk,
        "account_kind": "cash",
        "account_label": "الخزينة",
        "direction": "out",
        "direction_label": "خروج",
        "currency": "SDG",
        "amount": "2000.00",
        "business_date": session.business_date.isoformat(),
        "session_id": session.pk,
        "bank_account_id": None,
        "bank_account": None,
        "created_by": keeper.full_name,
        "created_at": rows[0]["created_at"],
    }

    def listed(**params: Any) -> list[int]:
        return [row["id"] for row in client.get(MOVEMENTS, params).json()["results"]]

    assert listed(currency="usd") == [second.pk]
    assert listed(session=session.pk) == [third.pk, second.pk, first.pk]
    assert listed(session=987654) == []
    assert listed(session="abc") == [third.pk, second.pk, first.pk]


@pytest.mark.django_db
def test_listing_many_sessions_costs_the_same_few_queries(
    client_for: ClientFor, keeper: User
) -> None:
    client = client_for(keeper)
    past_day(keeper, 1, {"SDG": "0.00", "USD": "0.00"})
    with CaptureQueriesContext(connection) as few:
        client.get(SESSIONS)
    for days_ago in range(2, 9):
        past_day(keeper, days_ago, {"SDG": "0.00", "USD": "0.00"})
    session = open_today(keeper)
    take(keeper, session, "SDG", "10.00")

    with CaptureQueriesContext(connection) as many:
        response = client.get(SESSIONS)

    assert response.json()["count"] == 9
    assert len(many) == len(few)
