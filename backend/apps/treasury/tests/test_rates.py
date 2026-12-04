"""The approved rate of a currency: who sets it, what holds, and what can never change."""

import threading
from collections.abc import Callable
from datetime import datetime, timedelta
from decimal import Decimal
from typing import Any

import pytest
from django.db import DataError, IntegrityError, connection, transaction
from django.utils import timezone

from apps.audit.models import AuditEvent
from apps.identity.models import User
from apps.kernel.errors import Conflict, DomainError, InvalidInput, NotAllowed
from apps.treasury import services
from apps.treasury.models import Currency, ExchangeRate
from conftest import ClientFor

RATES = "/api/v1/treasury/rates/"


def approve(actor: User, rate: str, currency: str = "USD", note: str = "") -> ExchangeRate:
    return services.set_rate(actor=actor, currency=currency, rate=Decimal(rate), note=note)


# Setting a rate.


@pytest.mark.django_db
def test_the_finance_manager_approves_a_rate_that_holds_from_now(finance_manager: User) -> None:
    before = timezone.now()

    approved = approve(finance_manager, "2500", note="  نشرة البنك المركزي  ")

    assert (approved.currency_id, approved.rate, approved.set_by) == (
        "USD",
        Decimal("2500.000000"),
        finance_manager,
    )
    assert approved.note == "نشرة البنك المركزي"
    assert before <= approved.effective_at <= timezone.now()
    assert services.current_rate("USD") == approved

    event = AuditEvent.objects.get(action="treasury.rate.set")
    assert (event.actor, event.object_id) == (finance_manager, str(approved.pk))
    assert event.data == {
        "currency": "USD",
        "rate": "2500.000000",
        "previous": None,
        "effective_at": approved.effective_at.isoformat(),
    }


@pytest.mark.django_db
def test_a_new_rate_replaces_the_one_before_and_keeps_it(finance_manager: User) -> None:
    first = approve(finance_manager, "2500")
    second = approve(finance_manager, "2650.5")

    assert services.current_rate("USD") == second
    # The one before still answers for the moments it held.
    assert services.current_rate("USD", at=first.effective_at) == first
    assert services.current_rate("USD", at=first.effective_at - timedelta(seconds=1)) is None
    first.refresh_from_db()
    assert first.rate == Decimal("2500.000000")

    event = AuditEvent.objects.filter(action="treasury.rate.set").latest("id")
    assert (event.data["rate"], event.data["previous"]) == ("2650.500000", "2500.000000")
    assert "بدل 2500.000000" in event.summary


@pytest.mark.django_db
def test_the_same_rate_sent_again_is_refused_and_adds_nothing(finance_manager: User) -> None:
    approved = approve(finance_manager, "2500")

    with pytest.raises(Conflict) as refusal:
        approve(finance_manager, "2500.000")

    assert refusal.value.code == "RATE_UNCHANGED"
    assert refusal.value.message.startswith("السعر 2500 هو النافذ لعملة")
    assert refusal.value.state == {"rate_id": approved.pk, "rate": "2500.000000"}
    assert ExchangeRate.objects.count() == 1
    assert AuditEvent.objects.filter(action="treasury.rate.set").count() == 1


@pytest.mark.django_db
def test_only_the_finance_manager_sets_a_rate(
    keeper: User, accountant: User, registrar: User
) -> None:
    for actor in (keeper, accountant, registrar):
        with pytest.raises(NotAllowed) as refusal:
            approve(actor, "2500")
        assert refusal.value.code == "ROLE_REQUIRED"

    assert not ExchangeRate.objects.exists()
    assert not AuditEvent.objects.filter(action="treasury.rate.set").exists()


@pytest.mark.django_db
def test_the_base_currency_has_no_rate(finance_manager: User) -> None:
    with pytest.raises(InvalidInput) as refusal:
        approve(finance_manager, "1", currency="SDG")

    assert refusal.value.code == "RATE_FOR_BASE"
    assert not ExchangeRate.objects.exists()


@pytest.mark.django_db
def test_an_unknown_or_retired_currency_is_refused(finance_manager: User) -> None:
    Currency.objects.create(code="EUR", name="يورو", is_active=False)

    for code in ("GBP", "EUR"):
        with pytest.raises(InvalidInput) as refusal:
            approve(finance_manager, "3000", currency=code)
        assert refusal.value.code == "CURRENCY_UNKNOWN"

    # A code written loosely is still the currency.
    assert approve(finance_manager, "2500", currency=" usd ").currency_id == "USD"


@pytest.mark.django_db
@pytest.mark.parametrize(
    "rate", ["0", "-1", "2500.0000001", "1000000000000", "1E+20"], ids=lambda r: r
)
def test_a_rate_is_above_zero_with_six_places_at_most(finance_manager: User, rate: str) -> None:
    with pytest.raises(InvalidInput) as refusal:
        approve(finance_manager, rate)

    assert refusal.value.code == "RATE_INVALID"
    assert not ExchangeRate.objects.exists()


@pytest.mark.django_db
def test_the_largest_rate_with_six_places_is_kept_exactly(finance_manager: User) -> None:
    assert approve(finance_manager, "999999999999.999999").rate == Decimal("999999999999.999999")


@pytest.mark.django_db(transaction=True)
def test_two_approvals_at_once_of_the_same_rate_keep_one(finance_manager: User) -> None:
    start = threading.Barrier(2)
    outcomes: list[str] = []

    def attempt() -> None:
        try:
            start.wait(timeout=10)
            approve(finance_manager, "2500")
            outcomes.append("approved")
        except DomainError as error:
            outcomes.append(error.code)
        finally:
            connection.close()

    threads = [threading.Thread(target=attempt) for _ in range(2)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=20)

    assert sorted(outcomes) == ["RATE_UNCHANGED", "approved"]
    assert ExchangeRate.objects.count() == 1


# Reading the rates.


@pytest.mark.django_db
def test_the_board_shows_each_other_currency_with_its_rate_now_and_before(
    finance_manager: User, accountant: User
) -> None:
    approve(finance_manager, "2400")
    approve(finance_manager, "2500")
    current = approve(finance_manager, "2600")

    base, boards = services.rate_boards(accountant)

    assert base.code == "SDG"
    assert [board.currency.code for board in boards] == ["USD"]
    usd = boards[0]
    assert usd.current == current
    assert [row.rate for row in usd.history] == [Decimal("2500"), Decimal("2400")]


@pytest.mark.django_db
def test_a_currency_never_rated_shows_no_rate(finance_manager: User) -> None:
    Currency.objects.create(code="EUR", name="يورو")

    _, boards = services.rate_boards(finance_manager)

    assert [(b.currency.code, b.current, b.history) for b in boards] == [
        ("EUR", None, []),
        ("USD", None, []),
    ]


@pytest.mark.django_db
def test_the_board_keeps_the_last_ten_before_the_current(finance_manager: User) -> None:
    for step in range(13):
        approve(finance_manager, str(2000 + step))

    _, (usd,) = services.rate_boards(finance_manager)

    assert usd.current is not None
    assert usd.current.rate == Decimal("2012")
    assert [row.rate for row in usd.history] == [Decimal(2011 - n) for n in range(10)]


@pytest.mark.django_db
def test_whoever_has_no_part_in_the_box_does_not_read_the_rates(registrar: User) -> None:
    with pytest.raises(NotAllowed) as refusal:
        services.rate_boards(registrar)
    assert refusal.value.code == "ROLE_REQUIRED"


# What the database refuses on its own.


def refused(action: Callable[[], Any]) -> bool:
    try:
        with transaction.atomic():
            action()
    except (IntegrityError, DataError):
        return True
    return False


@pytest.mark.django_db
def test_a_rate_row_is_never_changed_or_removed(finance_manager: User) -> None:
    approved = approve(finance_manager, "2500")

    assert refused(lambda: ExchangeRate.objects.filter(pk=approved.pk).update(rate="1"))
    assert refused(lambda: ExchangeRate.objects.filter(pk=approved.pk).delete())
    approved.refresh_from_db()
    assert approved.rate == Decimal("2500")


@pytest.mark.django_db
def test_the_database_refuses_a_rate_for_the_base_or_at_zero(finance_manager: User) -> None:
    def row(currency: str, rate: str, at: datetime | None = None) -> ExchangeRate:
        return ExchangeRate.objects.create(
            currency_id=currency,
            rate=rate,
            set_by=finance_manager,
            effective_at=at or timezone.now(),
        )

    assert refused(lambda: row("SDG", "1"))
    assert refused(lambda: row("USD", "0"))
    moment = timezone.now()
    row("USD", "2500", moment)
    assert refused(lambda: row("USD", "2600", moment))
    assert ExchangeRate.objects.count() == 1


# Over HTTP.


@pytest.mark.django_db
def test_rates_over_http_are_text_both_ways(
    client_for: ClientFor, finance_manager: User, accountant: User
) -> None:
    set_ = client_for(finance_manager).post(
        RATES, {"currency": "usd", "rate": "2500.25", "note": "نشرة"}, format="json"
    )

    assert set_.status_code == 201, set_.content
    body = set_.json()
    assert (body["currency"], body["rate"], body["set_by"], body["note"]) == (
        "USD",
        "2500.250000",
        finance_manager.full_name,
        "نشرة",
    )

    board = client_for(accountant).get(RATES)
    assert board.status_code == 200, board.content
    data = board.json()
    assert data["base"] == {"code": "SDG", "name": data["base"]["name"], "is_base": True}
    (usd,) = data["currencies"]
    assert usd["currency"]["code"] == "USD"
    assert usd["current"]["id"] == body["id"]
    assert usd["current"]["rate"] == "2500.250000"
    assert usd["history"] == []


@pytest.mark.django_db
@pytest.mark.parametrize("rate", [2500, 2500.5, "2,500", "2500.1234567", " "])
def test_a_rate_over_http_is_plain_text(
    client_for: ClientFor, finance_manager: User, rate: object
) -> None:
    response = client_for(finance_manager).post(
        RATES, {"currency": "USD", "rate": rate}, format="json"
    )

    assert response.status_code == 400, response.content
    assert "rate" in response.json()["field_errors"]
    assert not ExchangeRate.objects.exists()


@pytest.mark.django_db
def test_setting_over_http_is_refused_outside_the_finance_manager(
    client_for: ClientFor, finance_manager: User, accountant: User
) -> None:
    refused_ = client_for(accountant).post(
        RATES, {"currency": "USD", "rate": "2500"}, format="json"
    )
    assert refused_.status_code == 403, refused_.content

    client = client_for(finance_manager)
    assert client.post(RATES, {"currency": "USD", "rate": "2500"}, format="json").status_code == 201
    again = client.post(RATES, {"currency": "USD", "rate": "2500"}, format="json")
    assert again.status_code == 409, again.content
    assert again.json()["code"] == "RATE_UNCHANGED"
    assert ExchangeRate.objects.count() == 1
