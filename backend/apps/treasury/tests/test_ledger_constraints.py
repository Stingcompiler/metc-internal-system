"""What the database refuses on its own about the box and the ledger."""

from collections.abc import Callable
from datetime import timedelta
from typing import Any

import pytest
from django.db import DataError, IntegrityError, connection, transaction
from django.utils import timezone

from apps.identity.models import User
from apps.treasury.models import CashCount, CashSession, MoneyMovement
from apps.treasury.tests.conftest import open_today, take


def refused(action: Callable[[], Any]) -> bool:
    """True when the database refuses the action, its end-of-transaction checks included."""
    try:
        with transaction.atomic():
            action()
            with connection.cursor() as cursor:
                cursor.execute("SET CONSTRAINTS ALL IMMEDIATE")
                cursor.execute("SET CONSTRAINTS ALL DEFERRED")
    except (IntegrityError, DataError):
        return True
    return False


def movement(session: CashSession | None, actor: User, **changes: Any) -> MoneyMovement:
    # The session stands in for a document, as it does in `take`.
    values: dict[str, Any] = {
        "document_type": "treasury.cashsession",
        "document_id": session.pk if session else 1,
        "account_kind": "cash",
        "currency_id": "SDG",
        "direction": "in",
        "amount": "10.00",
        "business_date": session.business_date if session else timezone.localdate(),
        "session": session,
        "created_by": actor,
    }
    return MoneyMovement.objects.create(**{**values, **changes})


@pytest.mark.django_db
def test_a_sound_movement_written_directly_is_accepted(keeper: User) -> None:
    session = open_today(keeper)

    assert not refused(lambda: movement(session, keeper))


@pytest.mark.django_db
@pytest.mark.parametrize(
    "change",
    [
        {"amount": "0.00"},
        {"amount": "-1.00"},
        # Short enough to fit the column, so only the rule on direction refuses it.
        {"direction": "up"},
        {"document_type": ""},
        {"currency_id": "XXX"},
    ],
)
def test_a_movement_is_a_real_amount_in_or_out_of_a_known_currency_for_a_document(
    keeper: User, change: dict[str, Any]
) -> None:
    session = open_today(keeper)

    assert refused(lambda: movement(session, keeper, **change))


@pytest.mark.django_db
def test_cash_moves_only_through_a_session(keeper: User) -> None:
    assert refused(lambda: movement(None, keeper))


@pytest.mark.django_db
def test_cash_does_not_move_in_a_closed_session_or_on_another_day(keeper: User) -> None:
    session = open_today(keeper)
    other_day = timezone.localdate() - timedelta(days=1)

    assert refused(lambda: movement(session, keeper, business_date=other_day))

    CashSession.objects.filter(pk=session.pk).update(
        status="closed", closed_by=keeper, closed_at=timezone.now()
    )
    session.refresh_from_db()
    assert refused(lambda: movement(session, keeper))


@pytest.mark.django_db
def test_a_movement_is_never_changed_or_removed(keeper: User) -> None:
    session = open_today(keeper)
    row = take(keeper, session, "SDG", "10.00")

    assert refused(lambda: MoneyMovement.objects.filter(pk=row.pk).update(amount="11.00"))
    assert refused(lambda: MoneyMovement.objects.filter(pk=row.pk).delete())


@pytest.mark.django_db
def test_a_count_is_never_changed_or_removed(keeper: User) -> None:
    session = open_today(keeper)
    row = session.counts.first()
    assert row is not None

    assert refused(lambda: CashCount.objects.filter(pk=row.pk).update(explanation="تغيير"))
    assert refused(lambda: CashCount.objects.filter(pk=row.pk).delete())


@pytest.mark.django_db
def test_a_count_states_its_difference_and_explains_it(keeper: User) -> None:
    session = open_today(keeper)

    def count(**changes: Any) -> CashCount:
        values: dict[str, Any] = {
            "session": session,
            "currency_id": "SDG",
            "kind": "closing",
            "counted": "90.00",
            "expected": "100.00",
            "difference": "-10.00",
            "explanation": "نقص",
        }
        return CashCount.objects.create(**{**values, **changes})

    assert refused(lambda: count(difference="-9.00"))
    assert refused(lambda: count(explanation=""))
    assert refused(lambda: count(counted="-1.00", difference="-101.00"))
    assert refused(lambda: count(kind="opening", counted="0.00", difference="-100.00"))
    assert not refused(lambda: count())
    assert refused(lambda: count())


@pytest.mark.django_db
def test_one_session_is_open_at_a_time_and_a_day_has_one_session(keeper: User) -> None:
    session = open_today(keeper)
    yesterday = timezone.localdate() - timedelta(days=1)

    assert refused(lambda: CashSession.objects.create(business_date=yesterday, opened_by=keeper))
    assert refused(
        lambda: CashSession.objects.create(
            business_date=session.business_date,
            status="closed",
            opened_by=keeper,
            closed_by=keeper,
            closed_at=timezone.now(),
        )
    )


@pytest.mark.django_db
def test_a_session_is_closed_by_someone_at_some_time(keeper: User) -> None:
    session = open_today(keeper)
    rows = CashSession.objects.filter(pk=session.pk)

    assert refused(lambda: rows.update(status="closed"))
    assert refused(lambda: rows.update(status="closed", closed_by=keeper))
    assert refused(lambda: rows.update(closed_by=keeper, closed_at=timezone.now()))


@pytest.mark.django_db
def test_a_session_keeps_its_day_and_opening_and_is_not_touched_once_closed(
    keeper: User,
) -> None:
    session = open_today(keeper)
    rows = CashSession.objects.filter(pk=session.pk)

    assert refused(lambda: rows.update(business_date=timezone.localdate() + timedelta(days=1)))
    assert refused(lambda: rows.update(opened_at=timezone.now()))
    rows.update(status="closed", closed_by=keeper, closed_at=timezone.now())
    assert refused(lambda: rows.update(status="open", closed_by=None, closed_at=None))
    removal = pytest.raises(IntegrityError, match="never removed")
    with connection.cursor() as cursor, removal, transaction.atomic():
        cursor.execute("DELETE FROM treasury_cashsession WHERE id = %s", [session.pk])
