"""Cash taken through the day's session, as a collection will take it."""

import threading
import time
from datetime import timedelta
from decimal import Decimal

import pytest
from django.db import connection, transaction
from django.utils import timezone

from apps.identity.models import User
from apps.kernel.errors import DomainError, InvalidState
from apps.treasury import services
from apps.treasury.models import CashSession, MoneyMovement
from apps.treasury.tests.conftest import counts, open_today, opened_ago, past_day, take


@pytest.mark.django_db
def test_cash_is_written_to_the_ledger_against_its_document_and_day(
    keeper: User, finance_manager: User
) -> None:
    # Opened by one clerk and taken by another: the movement names who took it.
    session = open_today(finance_manager)

    with transaction.atomic():
        locked = services.lock_open_session()
        movement = take(keeper, locked, "USD", "300.00")

    assert (movement.document_type, movement.document_id) == ("treasury.cashsession", session.pk)
    assert (movement.account_kind, movement.direction, movement.currency_id) == (
        "cash",
        "in",
        "USD",
    )
    assert (movement.amount, movement.business_date, movement.session) == (
        Decimal("300.00"),
        timezone.localdate(),
        session,
    )
    assert movement.created_by == keeper


@pytest.mark.django_db
def test_no_cash_is_taken_while_the_box_is_not_open(keeper: User) -> None:
    with pytest.raises(InvalidState) as refusal:
        services.lock_open_session()
    assert refusal.value.code == "NO_OPEN_SESSION"
    assert "مقفلة" in refusal.value.message

    past_day(keeper, 1, {"SDG": "0.00", "USD": "0.00"})
    with pytest.raises(InvalidState) as refusal:
        services.lock_open_session()
    assert refusal.value.code == "NO_OPEN_SESSION"


@pytest.mark.django_db
def test_a_session_takes_cash_whatever_the_day_while_within_its_hours(keeper: User) -> None:
    # Opened 23 hours ago: yesterday by the calendar, and still the open box.
    session = opened_ago(keeper, {"SDG": "0.00", "USD": "0.00"}, hours=23)

    assert services.lock_open_session() == session
    moved = take(keeper, session, "SDG", "100.00")

    # The cash carries the day it was taken, not the day the box opened.
    assert moved.business_date == timezone.localdate()
    assert services.cash_on_hand(session, "SDG") == Decimal("100.00")


@pytest.mark.django_db
def test_a_session_past_its_hours_takes_no_cash_and_says_why(keeper: User) -> None:
    session = opened_ago(keeper, {"SDG": "0.00", "USD": "0.00"}, hours=24, minutes=1)

    with pytest.raises(InvalidState) as refusal:
        services.lock_open_session()

    assert refusal.value.code == "NO_OPEN_SESSION"
    assert refusal.value.state == {"session_id": session.pk, "ran_out": True}
    assert "24 ساعة" in refusal.value.message


@pytest.mark.django_db
def test_no_cash_is_taken_in_a_closed_session(keeper: User) -> None:
    session = open_today(keeper)
    services.close_session(actor=keeper, session_id=session.pk, counts=counts())
    session.refresh_from_db()

    with pytest.raises(InvalidState) as refusal:
        take(keeper, session, "SDG", "10.00")

    assert refusal.value.code == "NO_OPEN_SESSION"
    assert not MoneyMovement.objects.exists()


@pytest.mark.django_db
def test_cash_out_is_limited_to_what_the_box_holds(keeper: User) -> None:
    session = open_today(keeper, "1000.00", why_sdg="رصيد افتتاحي")
    take(keeper, session, "SDG", "500.00")

    assert services.cash_on_hand(session, "SDG") == Decimal("1500.00")
    assert services.cash_on_hand(session, "EUR") == 0
    take(keeper, session, "SDG", "1500.00", direction="out")
    with pytest.raises(InvalidState) as refusal:
        take(keeper, session, "SDG", "0.01", direction="out")

    assert refusal.value.code == "CASH_SHORT"
    assert refusal.value.state == {"currency": "SDG", "available": "0.00"}
    assert MoneyMovement.objects.count() == 2


@pytest.mark.django_db(transaction=True)
def test_cash_taken_while_the_box_is_counted_waits_and_is_then_refused(keeper: User) -> None:
    session = open_today(keeper)
    closing = threading.Event()
    outcomes: list[str] = []

    def count_and_close() -> None:
        try:
            with transaction.atomic():
                CashSession.objects.select_for_update().get(pk=session.pk)
                closing.set()
                time.sleep(0.5)
                services.close_session(actor=keeper, session_id=session.pk, counts=counts())
        finally:
            connection.close()

    def collect() -> None:
        try:
            closing.wait(timeout=10)
            with transaction.atomic():
                take(keeper, services.lock_open_session(), "SDG", "100.00")
            outcomes.append("taken")
        except DomainError as error:
            outcomes.append(error.code)
        finally:
            connection.close()

    threads = [threading.Thread(target=count_and_close), threading.Thread(target=collect)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=20)

    assert outcomes == ["NO_OPEN_SESSION"]
    assert not MoneyMovement.objects.exists()


@pytest.mark.django_db(transaction=True)
def test_a_closing_waits_for_cash_being_taken_and_counts_it(keeper: User) -> None:
    session = open_today(keeper)
    taking = threading.Event()
    outcomes: list[str] = []

    def collect() -> None:
        try:
            with transaction.atomic():
                locked = services.lock_open_session()
                taking.set()
                time.sleep(0.5)
                take(keeper, locked, "SDG", "100.00")
        finally:
            connection.close()

    def close_without_it() -> None:
        try:
            taking.wait(timeout=10)
            services.close_session(actor=keeper, session_id=session.pk, counts=counts())
            outcomes.append("closed")
        except DomainError as error:
            outcomes.append(error.code)
        finally:
            connection.close()

    threads = [threading.Thread(target=collect), threading.Thread(target=close_without_it)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=20)

    # The count of nothing no longer matches: the hundred taken meanwhile is expected.
    assert outcomes == ["DIFFERENCE_UNEXPLAINED"]
    session.refresh_from_db()
    assert session.status == "open"


@pytest.mark.django_db
def test_a_session_holds_the_day_it_opened_and_the_one_after_and_no_later(
    keeper: User, monkeypatch: pytest.MonkeyPatch
) -> None:
    session = open_today(keeper)
    today = timezone.localdate()
    # Past midnight it is still the open box, and its cash carries the new day.
    monkeypatch.setattr(timezone, "localdate", lambda: today + timedelta(days=1))
    assert services.lock_open_session() == session
    assert take(keeper, session, "SDG", "10.00").business_date == today + timedelta(days=1)

    monkeypatch.setattr(timezone, "localdate", lambda: today + timedelta(days=2))
    with pytest.raises(InvalidState) as refusal:
        services.lock_open_session()

    assert refusal.value.code == "NO_OPEN_SESSION"
