"""Opening and closing the cash box: what is counted, what was expected, and who may."""

import threading
from datetime import timedelta
from decimal import Decimal

import pytest
from django.db import connection
from django.utils import timezone

from apps.audit.models import AuditEvent
from apps.identity.models import User
from apps.kernel.errors import Conflict, DomainError, InvalidInput, InvalidState, NotAllowed
from apps.treasury import services
from apps.treasury.models import CashCount, CashSession
from apps.treasury.tests.conftest import (
    counts,
    open_today,
    opened_ago,
    past_day,
    stand_in,
    take,
    took_earlier,
)


def figures(session: CashSession) -> dict[str, services.Figures]:
    services.attach_figures([session])
    return {row.currency: row for row in session.figures}  # type: ignore[attr-defined]


def close(actor: User, session: CashSession, sdg: str, usd: str, **why: str) -> CashSession:
    return services.close_session(
        actor=actor, session_id=session.pk, counts=counts(sdg, usd, **why)
    )


# Opening.


@pytest.mark.django_db
def test_the_first_session_opens_for_today_expecting_nothing(keeper: User) -> None:
    session = open_today(keeper, "1000.00", why_sdg="الرصيد الافتتاحي للخزينة")

    assert (session.business_date, session.status, session.opened_by) == (
        timezone.localdate(),
        "open",
        keeper,
    )
    row = figures(session)["SDG"]
    assert (row.opening_expected, row.opening_counted, row.opening_difference) == (
        Decimal("0.00"),
        Decimal("1000.00"),
        Decimal("1000.00"),
    )
    assert row.opening_explanation == "الرصيد الافتتاحي للخزينة"
    usd = figures(session)["USD"]
    assert (usd.opening_counted, usd.opening_explanation) == (Decimal("0.00"), "")

    event = AuditEvent.objects.get(action="treasury.session.open")
    assert (event.actor, event.object_id) == (keeper, str(session.pk))
    assert event.data["counts"][0] == {
        "currency": "SDG",
        "expected": "0.00",
        "counted": "1000.00",
        "difference": "1000.00",
        "explanation": "الرصيد الافتتاحي للخزينة",
    }


@pytest.mark.django_db
def test_a_session_expects_what_the_last_one_closed_with(keeper: User) -> None:
    past_day(keeper, 3, {"SDG": "5000.00", "USD": "40.00"})
    past_day(keeper, 1, {"SDG": "7000.00", "USD": "50.00"})

    session = open_today(keeper, "7000.00", "50.00")

    sdg, usd = figures(session)["SDG"], figures(session)["USD"]
    assert (sdg.opening_expected, sdg.opening_difference) == (Decimal("7000.00"), Decimal(0))
    assert (usd.opening_expected, usd.opening_difference) == (Decimal("50.00"), Decimal(0))


@pytest.mark.django_db
def test_a_difference_at_opening_needs_an_explanation_and_is_kept_with_it(keeper: User) -> None:
    past_day(keeper, 1, {"SDG": "7000.00", "USD": "50.00"})

    with pytest.raises(InvalidInput) as refusal:
        open_today(keeper, "6900.00", "50.00")
    assert refusal.value.code == "DIFFERENCE_UNEXPLAINED"
    assert refusal.value.state == {"currency": "SDG", "expected": "7000.00", "counted": "6900.00"}
    assert CashSession.objects.filter(status="open").count() == 0

    session = open_today(keeper, "6900.00", "50.00", why_sdg="  ورقة نقدية تالفة سُلّمت للبنك ")
    row = figures(session)["SDG"]
    assert (row.opening_difference, row.opening_explanation) == (
        Decimal("-100.00"),
        "ورقة نقدية تالفة سُلّمت للبنك",
    )


@pytest.mark.django_db
def test_an_explanation_without_a_difference_is_not_kept(keeper: User) -> None:
    session = open_today(keeper, why_sdg="لا فرق")

    assert figures(session)["SDG"].opening_explanation == ""


@pytest.mark.django_db
@pytest.mark.parametrize(
    ("given", "code"),
    [
        ([services.Count("SDG", Decimal("0.00"))], "COUNTS_INCOMPLETE"),
        (
            [*counts(), services.Count("EUR", Decimal("0.00"))],
            "COUNTS_INCOMPLETE",
        ),
        ([*counts(), services.Count("USD", Decimal("1.00"))], "COUNT_REPEATED"),
        ([services.Count("SDG", Decimal("-1.00")), counts()[1]], "COUNT_INVALID"),
        ([services.Count("SDG", Decimal("1.005")), counts()[1]], "COUNT_INVALID"),
    ],
)
def test_a_count_is_made_once_in_each_currency_held(
    keeper: User, given: list[services.Count], code: str
) -> None:
    with pytest.raises(InvalidInput) as refusal:
        services.open_session(actor=keeper, counts=given)

    assert refusal.value.code == code
    assert not CashSession.objects.exists()


@pytest.mark.django_db
def test_opening_twice_names_the_open_session_and_adds_nothing(keeper: User) -> None:
    session = open_today(keeper)

    with pytest.raises(Conflict) as refusal:
        open_today(keeper)

    assert refusal.value.code == "SESSION_ALREADY_OPEN"
    assert refusal.value.state == {
        "session_id": session.pk,
        "business_date": timezone.localdate().isoformat(),
    }
    assert (CashSession.objects.count(), CashCount.objects.count()) == (1, 2)
    assert AuditEvent.objects.filter(action="treasury.session.open").count() == 1


@pytest.mark.django_db
def test_the_box_opens_again_the_same_day_expecting_what_it_closed_with(keeper: User) -> None:
    first = open_today(keeper)
    take(keeper, first, "SDG", "500.00")
    close(keeper, first, "500.00", "0.00")

    second = open_today(keeper, "500.00")

    assert second.pk != first.pk
    assert (second.business_date, second.status) == (timezone.localdate(), "open")
    assert figures(second)["SDG"].opening_expected == Decimal("500.00")
    assert CashSession.objects.filter(business_date=timezone.localdate()).count() == 2
    # And a third time, after a second closing.
    close(keeper, second, "500.00", "0.00")
    assert open_today(keeper, "500.00").status == "open"


@pytest.mark.django_db
def test_a_session_within_its_hours_is_the_open_one_whatever_day_it_opened(
    keeper: User,
) -> None:
    held = opened_ago(keeper, {"SDG": "100.00", "USD": "0.00"}, hours=23)

    with pytest.raises(Conflict) as refusal:
        open_today(keeper, "100.00")

    assert refusal.value.code == "SESSION_ALREADY_OPEN"
    assert refusal.value.state["session_id"] == held.pk
    # It is counted and closed at any time, and the box opens after it.
    close(keeper, held, "100.00", "0.00")
    assert open_today(keeper, "100.00").business_date == timezone.localdate()


# A session left open closes on its own 24 hours after it opened.


@pytest.mark.django_db
def test_a_session_left_open_closes_on_its_own_at_the_end_of_its_hours(keeper: User) -> None:
    held = opened_ago(keeper, {"SDG": "100.00", "USD": "0.00"}, hours=30)
    assert services.close_run_out() == held

    held.refresh_from_db()
    assert (held.status, held.closed_by, held.closed_automatically) == ("closed", None, True)
    # At the end of its hours, whenever it was noticed.
    assert held.closed_at == held.opened_at + timedelta(hours=24)
    # Nobody counted it.
    assert not held.counts.filter(kind=CashCount.Kind.CLOSING).exists()
    event = AuditEvent.objects.get(action="treasury.session.close_automatically")
    assert (event.actor, event.object_id) == (None, str(held.pk))
    assert "24 ساعة" in event.summary
    # Once written it is not written again.
    assert services.close_run_out() is None
    assert AuditEvent.objects.filter(action="treasury.session.close_automatically").count() == 1


@pytest.mark.django_db
def test_a_session_within_its_hours_is_left_open(keeper: User) -> None:
    held = opened_ago(keeper, {"SDG": "0.00", "USD": "0.00"}, hours=23, minutes=59)

    assert services.close_run_out() is None

    held.refresh_from_db()
    assert held.status == "open"
    assert not AuditEvent.objects.filter(action="treasury.session.close_automatically").exists()


@pytest.mark.django_db
def test_the_box_opens_after_a_session_that_ran_out_counted_against_its_ledger(
    keeper: User,
) -> None:
    held = opened_ago(keeper, {"SDG": "100.00", "USD": "0.00"}, hours=30)
    took_earlier(keeper, held, "SDG", "250.00")

    # Uncounted, what the box should hold is what its ledger says: 100 and the 250 taken.
    with pytest.raises(InvalidInput) as refusal:
        open_today(keeper, "300.00")
    assert refusal.value.code == "DIFFERENCE_UNEXPLAINED"

    following = open_today(keeper, "300.00", why_sdg="نقص خمسون عند العدّ بعد إقفال تلقائي")

    held.refresh_from_db()
    assert (held.status, held.closed_automatically) == ("closed", True)
    row = figures(following)["SDG"]
    assert (row.opening_expected, row.opening_counted) == (Decimal("350.00"), Decimal("300.00"))
    assert CashSession.objects.filter(status="open").count() == 1


@pytest.mark.django_db
def test_a_session_past_its_hours_is_not_closed_by_a_count(keeper: User) -> None:
    held = opened_ago(keeper, {"SDG": "100.00", "USD": "0.00"}, hours=25)

    with pytest.raises(InvalidState) as refusal:
        close(keeper, held, "100.00", "0.00")

    assert refusal.value.code == "SESSION_RAN_OUT"
    assert not CashCount.objects.filter(session=held, kind="closing").exists()


@pytest.mark.django_db
def test_reading_the_sessions_closes_the_one_that_ran_out(keeper: User) -> None:
    held = opened_ago(keeper, {"SDG": "0.00", "USD": "0.00"}, hours=24, minutes=1)

    listed = list(services.sessions_for(keeper))

    assert [(row.pk, row.status, row.closed_automatically) for row in listed] == [
        (held.pk, "closed", True)
    ]


@pytest.mark.django_db
def test_finance_manager_opens_and_whoever_closes_is_named(
    finance_manager: User, keeper: User
) -> None:
    session = open_today(finance_manager)
    assert session.opened_by == finance_manager

    # Whoever closes is named, not whoever opened.
    assert close(keeper, session, "0.00", "0.00").closed_by == keeper


@pytest.mark.django_db
def test_an_accountant_or_a_registrar_does_not_open_or_close_the_box(
    keeper: User, accountant: User, registrar: User
) -> None:
    for actor in (accountant, registrar):
        with pytest.raises(NotAllowed) as refusal:
            open_today(actor)
        assert refusal.value.code == "ROLE_REQUIRED"
    session = open_today(keeper)
    for actor in (accountant, registrar):
        with pytest.raises(NotAllowed):
            close(actor, session, "0.00", "0.00")

    session.refresh_from_db()
    assert session.status == "open"


@pytest.mark.django_db(transaction=True)
def test_two_clerks_opening_at_once_open_one_session(keeper: User, finance_manager: User) -> None:
    start = threading.Barrier(2)
    outcomes: list[str] = []

    def attempt(actor: User) -> None:
        try:
            start.wait(timeout=10)
            open_today(actor)
            outcomes.append("opened")
        except DomainError as error:
            outcomes.append(error.code)
        finally:
            connection.close()

    threads = [threading.Thread(target=attempt, args=(a,)) for a in (keeper, finance_manager)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=20)

    assert sorted(outcomes) == ["SESSION_ALREADY_OPEN", "opened"]
    assert (CashSession.objects.count(), CashCount.objects.count()) == (1, 2)


# Closing.


@pytest.mark.django_db
def test_what_moved_is_told_by_document_and_way_with_how_many_documents(
    keeper: User, finance_manager: User
) -> None:
    session = open_today(keeper)
    take(keeper, session, "SDG", "350000.00")
    take(keeper, session, "SDG", "2000.00", direction="out")
    take(keeper, session, "USD", "300.00")
    # Two documents of another kind, one of them in two parts.
    stand_in(keeper)
    for document, amount in ((keeper, "1000.00"), (keeper, "250.00"), (finance_manager, "500.00")):
        services.take_cash(
            actor=keeper, session=session, document=document, currency="SDG", amount=Decimal(amount)
        )
    services.take_cash(
        actor=keeper,
        session=session,
        document=finance_manager,
        currency="SDG",
        amount=Decimal("100.00"),
        direction="out",
    )
    other = keeper._meta.label_lower

    sdg, usd = figures(session)["SDG"], figures(session)["USD"]

    assert [
        (flow.document_type, flow.direction, flow.documents, flow.total) for flow in sdg.flows
    ] == [
        (other, "in", 2, Decimal("1750.00")),
        ("treasury.cashsession", "in", 1, Decimal("350000.00")),
        (other, "out", 1, Decimal("100.00")),
        ("treasury.cashsession", "out", 1, Decimal("2000.00")),
    ]
    assert (sdg.cash_in, sdg.cash_out) == (Decimal("351750.00"), Decimal("2100.00"))
    assert [(flow.document_type, flow.direction, flow.total) for flow in usd.flows] == [
        ("treasury.cashsession", "in", Decimal("300.00"))
    ]


@pytest.mark.django_db
def test_closing_compares_the_count_with_what_the_day_should_have_left(keeper: User) -> None:
    session = open_today(keeper, "1000.00", why_sdg="رصيد افتتاحي")
    take(keeper, session, "SDG", "350000.00")
    take(keeper, session, "SDG", "2000.00", direction="out")
    take(keeper, session, "USD", "300.00")

    # 1,000 opened + 350,000 in − 2,000 out = 349,000 expected; 348,000 counted.
    closed = close(keeper, session, "348000.00", "300.00", why_sdg="نقص ألف عند العد")

    assert (closed.status, closed.closed_by) == ("closed", keeper)
    assert closed.closed_at is not None
    sdg, usd = figures(closed)["SDG"], figures(closed)["USD"]
    assert (sdg.cash_in, sdg.cash_out, sdg.expected) == (
        Decimal("350000.00"),
        Decimal("2000.00"),
        Decimal("349000.00"),
    )
    assert (sdg.closing_counted, sdg.closing_difference, sdg.closing_explanation) == (
        Decimal("348000.00"),
        Decimal("-1000.00"),
        "نقص ألف عند العد",
    )
    assert (usd.expected, usd.closing_difference, usd.closing_explanation) == (
        Decimal("300.00"),
        Decimal("0.00"),
        "",
    )
    event = AuditEvent.objects.get(action="treasury.session.close")
    assert [row["difference"] for row in event.data["counts"]] == ["-1000.00", "0.00"]


@pytest.mark.django_db
def test_a_difference_at_closing_needs_an_explanation(keeper: User) -> None:
    session = open_today(keeper)
    take(keeper, session, "USD", "300.00")

    with pytest.raises(InvalidInput) as refusal:
        close(keeper, session, "0.00", "250.00")

    assert refusal.value.code == "DIFFERENCE_UNEXPLAINED"
    assert refusal.value.state == {"currency": "USD", "expected": "300.00", "counted": "250.00"}
    session.refresh_from_db()
    assert session.status == "open"
    assert not CashCount.objects.filter(kind="closing").exists()


@pytest.mark.django_db
def test_closing_counts_the_currencies_the_session_opened_with(keeper: User) -> None:
    session = open_today(keeper)

    with pytest.raises(InvalidInput) as refusal:
        services.close_session(actor=keeper, session_id=session.pk, counts=counts()[:1])

    assert refusal.value.code == "COUNTS_INCOMPLETE"


@pytest.mark.django_db
def test_closing_twice_says_so_and_changes_nothing(keeper: User) -> None:
    session = open_today(keeper)
    first = close(keeper, session, "0.00", "0.00")

    with pytest.raises(InvalidState) as refusal:
        close(keeper, session, "5.00", "0.00", why_sdg="عُدّ مرة أخرى")

    assert refusal.value.code == "SESSION_CLOSED"
    session.refresh_from_db()
    assert session.closed_at == first.closed_at
    assert CashCount.objects.filter(kind="closing").count() == 2
    assert AuditEvent.objects.filter(action="treasury.session.close").count() == 1


@pytest.mark.django_db
def test_an_unknown_session_is_refused(keeper: User) -> None:
    with pytest.raises(InvalidState) as refusal:
        services.close_session(actor=keeper, session_id=987654, counts=counts())

    assert refusal.value.code == "SESSION_NOT_FOUND"


@pytest.mark.django_db
def test_the_next_day_expects_what_this_one_closed_with(
    keeper: User, monkeypatch: pytest.MonkeyPatch
) -> None:
    session = open_today(keeper)
    take(keeper, session, "SDG", "350000.00")
    close(keeper, session, "350000.00", "0.00")

    tomorrow = timezone.localdate() + timedelta(days=1)
    monkeypatch.setattr(timezone, "localdate", lambda: tomorrow)
    following = open_today(keeper, "350000.00")

    assert figures(following)["SDG"].opening_expected == Decimal("350000.00")
    assert figures(following)["SDG"].cash_in == 0
