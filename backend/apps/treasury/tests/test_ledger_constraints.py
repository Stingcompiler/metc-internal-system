"""What the database refuses on its own about the box and the ledger."""

from collections.abc import Callable
from datetime import timedelta
from decimal import Decimal
from typing import Any

import pytest
from django.db import DataError, IntegrityError, connection, transaction
from django.utils import timezone

from apps.identity.models import User
from apps.treasury import services
from apps.treasury.models import CashCount, CashSession, DocumentKind, MoneyMovement
from apps.treasury.tests.conftest import counts, open_today, opened_ago, stand_in, take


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
    stand_in("treasury.cashsession")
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
@pytest.mark.parametrize("unknown", ["x.y", "payments.reciept", "treasury.cashcount"])
def test_a_movement_names_a_kind_of_document_the_ledger_knows(keeper: User, unknown: str) -> None:
    session = open_today(keeper)

    assert refused(lambda: movement(session, keeper, document_type=unknown))


@pytest.mark.django_db
def test_the_ledger_knows_the_documents_that_move_money() -> None:
    assert set(DocumentKind.objects.values_list("code", flat=True)) >= {
        "expenses.expensevoucher",
        "payments.emergencyreceipt",
        "payments.receipt",
        "treasury.bankaccount",
        "treasury.bankfee",
        "treasury.bankwithdrawal",
        "treasury.transfer",
    }


@pytest.mark.django_db
def test_a_kind_of_document_keeps_its_code_and_is_never_removed() -> None:
    kind = DocumentKind.objects.get(code="payments.receipt")

    assert refused(lambda: DocumentKind.objects.filter(pk=kind.pk).update(code="payments.other"))
    assert refused(lambda: DocumentKind.objects.filter(pk=kind.pk).delete())


@pytest.mark.django_db
def test_cash_moves_only_through_a_session(keeper: User) -> None:
    assert refused(lambda: movement(None, keeper))


@pytest.mark.django_db
def test_cash_does_not_move_in_a_closed_session_or_on_a_day_it_does_not_hold(
    keeper: User,
) -> None:
    session = open_today(keeper)
    opened = session.business_date

    # A session holds the day it opened and, past midnight, the one after.
    assert refused(lambda: movement(session, keeper, business_date=opened - timedelta(days=1)))
    assert refused(lambda: movement(session, keeper, business_date=opened + timedelta(days=2)))
    assert not refused(lambda: movement(session, keeper, business_date=opened + timedelta(days=1)))

    session = services.close_session(
        actor=keeper, session_id=session.pk, counts=counts("10.00", why_sdg="دخل عشرة")
    )
    assert refused(lambda: movement(session, keeper))


@pytest.mark.django_db
def test_cash_does_not_move_in_a_session_once_its_24_hours_are_over(keeper: User) -> None:
    session = opened_ago(keeper, {"SDG": "0.00"}, hours=30)
    over = session.opened_at + timedelta(hours=24)

    assert not refused(lambda: movement(session, keeper, created_at=over - timedelta(seconds=1)))
    assert refused(lambda: movement(session, keeper, created_at=over))
    # Written now, six hours late.
    assert refused(lambda: movement(session, keeper, business_date=timezone.localdate()))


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
    session = open_today(keeper, "100.00", why_sdg="رصيد افتتاحي")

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


def closing_count(session: CashSession, currency: str, counted: str, expected: str) -> CashCount:
    return CashCount.objects.create(
        session=session,
        currency_id=currency,
        kind="closing",
        counted=counted,
        expected=expected,
        difference=str(Decimal(counted) - Decimal(expected)),
        explanation="" if counted == expected else "فرق عند العد",
    )


@pytest.mark.django_db
def test_a_closing_count_expects_what_the_ledger_says(keeper: User) -> None:
    # Review finding F-011: a closing count could expect any figure, and the difference
    # it states was then a difference from nothing.
    session = open_today(keeper, "1000.00", why_sdg="رصيد افتتاحي")
    take(keeper, session, "SDG", "700.00")
    take(keeper, session, "SDG", "200.00", "out")

    for expected in ("1.00", "1000.00", "700.00", "1700.00"):
        with (
            pytest.raises(IntegrityError, match=r"and the ledger says 1500\.00"),
            transaction.atomic(),
        ):
            closing_count(session, "SDG", expected, expected)

    # Counted short, against what the ledger says: the difference is a real one.
    closing_count(session, "SDG", "1490.00", "1500.00")
    assert CashCount.objects.filter(kind="closing").count() == 1


@pytest.mark.django_db
def test_a_session_is_closed_only_once_every_currency_it_held_is_counted(keeper: User) -> None:
    session = open_today(keeper, "1000.00", why_sdg="رصيد افتتاحي")
    take(keeper, session, "USD", "50.00")
    rows = CashSession.objects.filter(pk=session.pk)
    closed = {"status": "closed", "closed_by": keeper, "closed_at": timezone.now()}

    def close() -> None:
        with transaction.atomic():
            rows.update(**closed)

    with pytest.raises(IntegrityError, match="in: SDG, USD"):
        close()
    closing_count(session, "SDG", "1000.00", "1000.00")
    with pytest.raises(IntegrityError, match="in: USD"):
        close()
    closing_count(session, "USD", "50.00", "50.00")
    # Cash that moves after the count leaves the session open: the count is no longer of it.
    take(keeper, session, "SDG", "10.00")
    with pytest.raises(IntegrityError, match="in: SDG"):
        close()

    session.refresh_from_db()
    assert session.status == "open"


@pytest.mark.django_db
def test_a_session_counted_in_every_currency_closes_and_none_is_written_closed(
    keeper: User,
) -> None:
    session = open_today(keeper, "1000.00", why_sdg="رصيد افتتاحي")
    closing_count(session, "SDG", "1000.00", "1000.00")
    closing_count(session, "USD", "0.00", "0.00")

    CashSession.objects.filter(pk=session.pk).update(
        status="closed", closed_by=keeper, closed_at=timezone.now()
    )

    session.refresh_from_db()
    assert session.status == "closed"
    with (
        pytest.raises(IntegrityError, match="closed only once it is counted"),
        transaction.atomic(),
    ):
        CashSession.objects.create(
            business_date=session.business_date - timedelta(days=1),
            status="closed",
            opened_by=keeper,
            closed_by=keeper,
            closed_at=timezone.now(),
        )


@pytest.mark.django_db
def test_the_database_pays_no_more_cash_out_of_the_box_than_it_holds(keeper: User) -> None:
    # Review finding F-010: the plan has the server refuse more than the box holds, and
    # only the command did: a row took 99,999,999,999 out of a box holding 360,000,000.
    session = open_today(keeper, "1000.00", why_sdg="رصيد افتتاحي")
    take(keeper, session, "SDG", "500.00")

    def out(currency: str, amount: str) -> None:
        with transaction.atomic():
            movement(session, keeper, currency_id=currency, direction="out", amount=amount)

    with pytest.raises(IntegrityError, match=r"holds 1500\.00 SDG"):
        out("SDG", "1500.01")
    with pytest.raises(IntegrityError, match=r"holds 0\.00 USD"):
        out("USD", "0.01")
    # All of it goes out, and then nothing more.
    out("SDG", "1500.00")
    with pytest.raises(IntegrityError, match=r"holds 0\.00 SDG"):
        out("SDG", "0.01")

    assert MoneyMovement.objects.filter(direction="out").count() == 1


@pytest.mark.django_db
def test_one_session_is_open_at_a_time_and_a_day_holds_as_many_as_were_opened(
    keeper: User,
) -> None:
    session = open_today(keeper)
    today = session.business_date
    yesterday = today - timedelta(days=1)

    assert refused(lambda: CashSession.objects.create(business_date=yesterday, opened_by=keeper))
    assert refused(lambda: CashSession.objects.create(business_date=today, opened_by=keeper))
    # None is written closed to begin with.
    assert refused(
        lambda: CashSession.objects.create(
            business_date=today,
            status="closed",
            opened_by=keeper,
            closed_by=keeper,
            closed_at=timezone.now(),
        )
    )

    services.close_session(actor=keeper, session_id=session.pk, counts=counts())
    assert not refused(lambda: CashSession.objects.create(business_date=today, opened_by=keeper))
    assert CashSession.objects.filter(business_date=today).count() == 2


@pytest.mark.django_db
def test_a_session_is_closed_by_someone_at_some_time(keeper: User) -> None:
    session = open_today(keeper)
    rows = CashSession.objects.filter(pk=session.pk)

    assert refused(lambda: rows.update(status="closed"))
    assert refused(lambda: rows.update(status="closed", closed_by=keeper))
    assert refused(lambda: rows.update(closed_by=keeper, closed_at=timezone.now()))
    # Closed by someone is not closed on its own, and an open session is neither.
    assert refused(
        lambda: rows.update(
            status="closed",
            closed_by=keeper,
            closed_at=session.opened_at + timedelta(hours=24),
            closed_automatically=True,
        )
    )
    assert refused(lambda: rows.update(closed_automatically=True))


@pytest.mark.django_db
def test_a_session_closes_on_its_own_only_at_the_end_of_its_24_hours_by_no_one(
    keeper: User,
) -> None:
    session = opened_ago(keeper, {"SDG": "100.00"}, hours=30)
    rows = CashSession.objects.filter(pk=session.pk)
    over = session.opened_at + timedelta(hours=24)

    # Not at another moment: a close that names no counter is the 24-hour rule and nothing else.
    assert refused(
        lambda: rows.update(status="closed", closed_at=timezone.now(), closed_automatically=True)
    )
    assert refused(
        lambda: rows.update(
            status="closed", closed_at=over - timedelta(hours=1), closed_automatically=True
        )
    )
    # By someone it is still closed against its counts, and it has none.
    assert refused(lambda: rows.update(status="closed", closed_by=keeper, closed_at=over))

    assert not refused(
        lambda: rows.update(status="closed", closed_at=over, closed_automatically=True)
    )
    session.refresh_from_db()
    assert (session.status, session.closed_by, session.closed_automatically) == (
        "closed",
        None,
        True,
    )
    # Closed, it is not opened or touched again.
    assert refused(lambda: rows.update(closed_automatically=False, closed_by=keeper))


@pytest.mark.django_db
def test_a_session_keeps_its_day_and_opening_and_is_not_touched_once_closed(
    keeper: User,
) -> None:
    session = open_today(keeper)
    rows = CashSession.objects.filter(pk=session.pk)

    assert refused(lambda: rows.update(business_date=timezone.localdate() + timedelta(days=1)))
    assert refused(lambda: rows.update(opened_at=timezone.now()))
    services.close_session(actor=keeper, session_id=session.pk, counts=counts())
    assert refused(lambda: rows.update(status="open", closed_by=None, closed_at=None))
    removal = pytest.raises(IntegrityError, match="never removed")
    with connection.cursor() as cursor, removal, transaction.atomic():
        cursor.execute("DELETE FROM treasury_cashsession WHERE id = %s", [session.pk])
