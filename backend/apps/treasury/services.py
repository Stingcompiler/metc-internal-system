"""Commands and readings on the cash box and the ledger.

Opening and closing a session write no financial document, so they take no
attempt key: sent twice, the second arrival is told the session is already
open, or already closed, and nothing changes. Cash itself moves only through
`take_cash`, which a collecting command calls inside its own transaction after
locking the open session with `lock_open_session`. The box is opened and closed
at any time; a session left open closes on its own 24 hours after it opened
(`close_run_out`), and until that is written every command already takes it
for closed. A transfer comes into a
bank account only through `take_into_bank`, after `lock_receiving_accounts`.
A deposit moves cash from the box to a bank through both, in one transaction.
"""

from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass, field, replace
from datetime import date, datetime, timedelta
from decimal import ROUND_DOWN, ROUND_HALF_UP, Decimal

from django.db import IntegrityError, connection, models, transaction
from django.db.models import Case, DecimalField, F, Sum, Value, When
from django.db.models.functions import Coalesce
from django.utils import timezone

from apps.access import policy
from apps.access.models import Role
from apps.audit import attempts
from apps.audit.services import record
from apps.identity.models import User
from apps.kernel.errors import Conflict, InvalidInput, InvalidState, NotAllowed
from apps.kernel.money import MONEY_DIGITS, MONEY_PLACES
from apps.treasury.models import (
    BANK_DATE_LAG_DAYS,
    RATE_DIGITS,
    RATE_PLACES,
    SESSION_HOURS,
    BankAccount,
    BankFee,
    BankReconciliation,
    BankWithdrawal,
    CashCount,
    CashSession,
    Currency,
    ExchangeRate,
    MoneyMovement,
    Transfer,
)

ZERO = Decimal("0.00")
_CENT = Decimal("0.01")


@dataclass(frozen=True)
class Count:
    """What a clerk counted in one currency, and why it differs from what was expected."""

    currency: str
    counted: Decimal
    explanation: str = ""


@dataclass(frozen=True)
class Flow:
    """Cash that moved one way in one currency against one kind of document, and how many."""

    document_type: str
    direction: str
    documents: int
    total: Decimal


@dataclass
class Figures:
    """One currency of one session: what it opened with, what moved, and how it closed."""

    currency: str
    opening_expected: Decimal = ZERO
    opening_counted: Decimal = ZERO
    opening_explanation: str = ""
    cash_in: Decimal = ZERO
    cash_out: Decimal = ZERO
    closing_counted: Decimal | None = None
    closing_explanation: str = ""
    # What came in first, then what went out, each by kind of document: what the day's
    # receipts and deposits are matched against.
    flows: list[Flow] = field(default_factory=list)

    @property
    def opening_difference(self) -> Decimal:
        return self.opening_counted - self.opening_expected

    @property
    def expected(self) -> Decimal:
        """What should be in the box now, or should have been at closing."""
        return self.opening_counted + self.cash_in - self.cash_out

    @property
    def closing_difference(self) -> Decimal | None:
        return None if self.closing_counted is None else self.closing_counted - self.expected


@dataclass
class _Tally:
    figures: dict[str, Figures] = field(default_factory=dict)

    def of(self, currency: str) -> Figures:
        return self.figures.setdefault(currency, Figures(currency=currency))


# Reading.


def sessions_for(user: User) -> models.QuerySet[CashSession]:
    """Sessions, latest first, for whoever may read the cash box.

    A session that ran its hours is written closed first, so nobody reads as
    open a box that takes no cash.
    """
    policy.require_treasury(user)
    close_run_out()
    return CashSession.objects.select_related("opened_by", "closed_by").prefetch_related("counts")


def attach_figures(sessions: Iterable[CashSession]) -> None:
    """Set `figures` on each session: one row per currency, in two queries whatever the count."""
    sessions = list(sessions)
    tallies = {session.pk: _Tally() for session in sessions}
    for session in sessions:
        for count in session.counts.all():
            figures = tallies[session.pk].of(count.currency_id)
            if count.kind == CashCount.Kind.OPENING:
                figures.opening_expected = count.expected
                figures.opening_counted = count.counted
                figures.opening_explanation = count.explanation
            else:
                figures.closing_counted = count.counted
                figures.closing_explanation = count.explanation
    moved = (
        MoneyMovement.objects.filter(session__in=tallies, account_kind=MoneyMovement.Account.CASH)
        .values("session_id", "currency_id", "direction", "document_type")
        .annotate(total=Sum("amount"), documents=models.Count("document_id", distinct=True))
        # In before out, then by kind of document.
        .order_by("session_id", "currency_id", "direction", "document_type")
    )
    for row in moved:
        figures = tallies[row["session_id"]].of(str(row["currency_id"]))
        flow = Flow(
            document_type=row["document_type"],
            direction=row["direction"],
            documents=row["documents"],
            total=Decimal(row["total"]),
        )
        figures.flows.append(flow)
        if flow.direction == MoneyMovement.Direction.IN:
            figures.cash_in += flow.total
        else:
            figures.cash_out += flow.total
    for session in sessions:
        session.figures = sorted(  # type: ignore[attr-defined]
            tallies[session.pk].figures.values(), key=lambda figures: figures.currency
        )


def movements_for(user: User) -> models.QuerySet[MoneyMovement]:
    """The ledger, latest first, for whoever may read the cash box."""
    policy.require_treasury(user)
    return MoneyMovement.objects.select_related("session", "bank_account", "created_by")


def _last_closing() -> dict[str, Decimal]:
    """What the box was left with: the last closing count, or what the ledger says.

    A session closed on its own was never counted, so the next opening is
    counted against what its ledger expected. That session still takes the paper
    receipts of its days until the box opens again, so it is locked here: an
    opening waits for a paper being posted, and a paper posted after finds the
    box opened.
    """
    last = (
        CashSession.objects.select_for_update()
        .filter(status=CashSession.Status.CLOSED)
        .order_by("-opened_at", "-id")
        .first()
    )
    if last is None:
        return {}
    attach_figures([last])
    return {
        row.currency: row.expected if row.closing_counted is None else row.closing_counted
        for row in last.figures  # type: ignore[attr-defined]
    }


# The hours a session stays open.

CLOSE_ON_ITS_OWN = policy.BOX_CLOSED_ON_ITS_OWN


def _ran_out(session: CashSession) -> bool:
    """Whether an open session has run its hours and takes no more cash.

    By the clock, and by the calendar too: its documents carry the day they are
    written, the day it opened or the one after, and none later.
    """
    return (
        timezone.now() >= session.closes_at
        or timezone.localdate() > session.business_date + timedelta(days=1)
    )


def _opened(session: CashSession) -> str:
    return timezone.localtime(session.opened_at).strftime("%Y-%m-%d %H:%M")


@transaction.atomic
def close_run_out() -> CashSession | None:
    """Close the open session if it has run its hours, and say which; None otherwise.

    Nobody counted it, so it closes with no closing count, by no one, at the
    end of its hours whenever this is noticed. What the box holds is counted
    when it is opened again.
    """
    session = CashSession.objects.select_for_update().filter(status=CashSession.Status.OPEN).first()
    if session is None or not _ran_out(session):
        return None
    session.status = CashSession.Status.CLOSED
    session.closed_at = session.closes_at
    session.closed_automatically = True
    session.save(update_fields=["status", "closed_at", "closed_automatically"])
    record(
        actor=None,
        action=CLOSE_ON_ITS_OWN,
        summary=(
            f"أُقفلت تلقائياً خزينة فُتحت {_opened(session)}: مرّت عليها "
            f"{SESSION_HOURS} ساعة مفتوحة، بلا جرد"
        ),
        target=session,
        data={
            "business_date": session.business_date.isoformat(),
            "opened_at": session.opened_at.isoformat(),
            "closed_at": session.closes_at.isoformat(),
        },
    )
    return session


def _refuse_ran_out(session: CashSession) -> None:
    if _ran_out(session):
        raise InvalidState(
            "SESSION_RAN_OUT",
            f"مرّت {SESSION_HOURS} ساعة على فتح الخزينة فأُقفلت تلقائياً بلا جرد. "
            "تُفتح من جديد بعدّ ما فيها.",
            session_id=session.pk,
            opened_at=session.opened_at.isoformat(),
        )


def _checked(counts: Iterable[Count], currencies: set[str], *, what: str) -> dict[str, Count]:
    """One count for each currency held, each in plain cents and none below zero."""
    by_currency: dict[str, Count] = {}
    for count in counts:
        if count.currency in by_currency:
            raise InvalidInput(
                "COUNT_REPEATED", f"عُدّت عملة {count.currency} مرتين. اكتبها مرة واحدة."
            )
        if count.counted < 0 or count.counted != count.counted.quantize(_CENT):
            raise InvalidInput(
                "COUNT_INVALID",
                f"المعدود بعملة {count.currency} مبلغ لا يقل عن صفر وبخانتين عشريتين على الأكثر.",
            )
        by_currency[count.currency] = Count(
            count.currency, count.counted, count.explanation.strip()
        )
    if set(by_currency) != currencies:
        raise InvalidInput(
            "COUNTS_INCOMPLETE",
            f"{what} يُعدّ بكل عملة في الخزينة: {'، '.join(sorted(currencies))}.",
            currencies=sorted(currencies),
        )
    return by_currency


def _difference_explained(count: Count, expected: Decimal) -> None:
    if count.counted != expected and not count.explanation:
        raise InvalidInput(
            "DIFFERENCE_UNEXPLAINED",
            f"المعدود بعملة {count.currency} {count.counted} والمتوقع {expected}. "
            "اكتب تفسير الفرق.",
            currency=count.currency,
            expected=str(expected),
            counted=str(count.counted),
        )


def _write_count(session: CashSession, kind: str, count: Count, expected: Decimal) -> CashCount:
    """An explanation is kept only where there is a difference to explain."""
    return CashCount.objects.create(
        session=session,
        currency_id=count.currency,
        kind=kind,
        counted=count.counted,
        expected=expected,
        difference=count.counted - expected,
        explanation=count.explanation if count.counted != expected else "",
    )


def _as_text(counts: Mapping[str, CashCount]) -> list[dict[str, str]]:
    return [
        {
            "currency": currency,
            "expected": str(count.expected),
            "counted": str(count.counted),
            "difference": str(count.difference),
            "explanation": count.explanation,
        }
        for currency, count in sorted(counts.items())
    ]


# Commands.


@transaction.atomic
def open_session(*, actor: User, counts: Iterable[Count]) -> CashSession:
    """Open the cash box with what is counted in it, in each currency.

    At any time, and again after a closing on the same day. What is expected is
    what the last session closed with, or what its ledger said if it closed on
    its own. A difference is kept with its explanation, and the box opens all
    the same: the cash is there.
    """
    policy.require_treasury(actor, keep=True)
    # A session that ran its hours is closed here and now, and the box opens after it.
    close_run_out()
    today = timezone.localdate()
    held = CashSession.objects.filter(status=CashSession.Status.OPEN).first()
    if held is not None:
        _refuse_held(held)
    currencies = set(Currency.objects.filter(is_active=True).values_list("code", flat=True))
    checked = _checked(counts, currencies, what="فتح الخزينة")
    expected = _last_closing()
    for count in checked.values():
        _difference_explained(count, expected.get(count.currency, ZERO))

    try:
        with transaction.atomic():
            session = CashSession.objects.create(business_date=today, opened_by=actor)
    except IntegrityError:
        # Another clerk opened the box between the check above and this write.
        held = CashSession.objects.filter(status=CashSession.Status.OPEN).first()
        if held is not None:
            _refuse_held(held)
        raise
    written = {
        count.currency: _write_count(
            session, CashCount.Kind.OPENING, count, expected.get(count.currency, ZERO)
        )
        for count in checked.values()
    }
    record(
        actor=actor,
        action="treasury.session.open",
        summary=f"فتح الخزينة {_opened(session)}",
        target=session,
        data={"business_date": today.isoformat(), "counts": _as_text(written)},
    )
    return session


def _refuse_held(held: CashSession) -> None:
    raise Conflict(
        "SESSION_ALREADY_OPEN",
        f"الخزينة مفتوحة من قبل، منذ {_opened(held)}.",
        session_id=held.pk,
        business_date=held.business_date.isoformat(),
    )


ClosingCheck = Callable[[CashSession], None]
_CLOSING_CHECKS: list[ClosingCheck] = []


def before_closing(check: ClosingCheck) -> None:
    """Let a module above this one hold a box open until what it keeps for the day is done.

    The check is given the session, locked, when someone closes it by hand, and raises to
    refuse. It reads its own tables: this module never does. A box that closes on its own
    was never counted, and asks no one.
    """
    if check not in _CLOSING_CHECKS:
        _CLOSING_CHECKS.append(check)


@transaction.atomic
def close_session(*, actor: User, session_id: int, counts: Iterable[Count]) -> CashSession:
    """Close a session with what is counted at the end, compared with what the ledger expects.

    The session is locked first, so no cash can be taken in it while it is counted.
    """
    policy.require_treasury(actor, keep=True)
    session = CashSession.objects.select_for_update().filter(pk=session_id).first()
    if session is None:
        raise InvalidState("SESSION_NOT_FOUND", "جلسة الخزينة غير موجودة.")
    if not session.is_open:
        raise InvalidState(
            "SESSION_CLOSED",
            f"الجلسة التي فُتحت {_opened(session)} مقفلة من قبل.",
            status=session.status,
        )
    # Past its hours it is closed already, uncounted: a count now belongs to the next opening.
    _refuse_ran_out(session)
    # The plan, section 4: the day is not closed before its paper receipts are posted and matched.
    for check in _CLOSING_CHECKS:
        check(session)
    attach_figures([session])
    figures = {row.currency: row for row in session.figures}  # type: ignore[attr-defined]
    checked = _checked(counts, set(figures), what="إقفال الخزينة")
    for count in checked.values():
        _difference_explained(count, figures[count.currency].expected)

    written = {
        count.currency: _write_count(
            session, CashCount.Kind.CLOSING, count, figures[count.currency].expected
        )
        for count in checked.values()
    }
    session.status = CashSession.Status.CLOSED
    session.closed_by = actor
    session.closed_at = timezone.now()
    session.save(update_fields=["status", "closed_by", "closed_at"])
    record(
        actor=actor,
        action="treasury.session.close",
        summary=f"أقفل الخزينة التي فُتحت {_opened(session)}",
        target=session,
        data={"business_date": session.business_date.isoformat(), "counts": _as_text(written)},
    )
    return session


# For collecting commands, inside their own transaction.


def lock_open_session() -> CashSession:
    """The open session, locked until the calling transaction ends.

    Locked so a closing waits for the cash being taken, and cash taken after a
    closing finds the session closed. A session past its hours is closed as far
    as any command goes, whether or not that is written yet.
    """
    session = CashSession.objects.select_for_update().filter(status=CashSession.Status.OPEN).first()
    if session is None:
        raise InvalidState(
            "NO_OPEN_SESSION",
            "الخزينة مقفلة. يفتحها المدير المالي أو من له صلاحية الخزينة.",
        )
    if _ran_out(session):
        raise InvalidState(
            "NO_OPEN_SESSION",
            f"مرّت {SESSION_HOURS} ساعة على فتح الخزينة فأُقفلت تلقائياً. "
            "يفتحها من جديد المدير المالي أو من له صلاحية الخزينة.",
            session_id=session.pk,
            ran_out=True,
        )
    return session


def lock_session_on(day: date) -> CashSession:
    """The session that held the box on a day and still takes its paper receipts, locked.

    For cash taken on paper while the system was out of reach. The open box
    takes the papers of its days: the day it opened and, within its hours, the
    one after. A box that closed on its own was never counted, so it takes them
    too, until the box is opened again: that opening counts what the ledger
    says, papers included. A box counted and closed by someone takes none.

    Nor does the box after it, for a day both held: a paper carries a day and no hour,
    its cash may be in the closing count of the first, and the second would count it
    again (decision of 2026-12-16, L1-011).
    """
    # A session past its hours is written closed first, so there is one answer below.
    close_run_out()
    last = CashSession.objects.select_for_update().order_by("-opened_at", "-id").first()
    earlier = CashSession.objects.filter(business_date__in=[day, day - timedelta(days=1)]).order_by(
        "-opened_at", "-id"
    )

    def held_the_day(one: CashSession) -> bool:
        return (
            one.business_date == day
            or timezone.localtime(one.closed_at or one.closes_at).date() >= day
        )

    if (
        last is not None
        and (last.is_open or last.closed_automatically)
        and last.business_date <= day <= min(timezone.localdate(), last.closes_on)
    ):
        counted = next(
            (
                one
                for one in earlier.filter(
                    opened_at__lt=last.opened_at,
                    status=CashSession.Status.CLOSED,
                    closed_automatically=False,
                )
                if held_the_day(one)
            ),
            None,
        )
        if counted is None:
            return last
        held: CashSession | None = counted
    else:
        held = next((one for one in earlier if held_the_day(one)), None)
    if held is None:
        raise InvalidState(
            "NO_SESSION_ON_DAY",
            f"لم تُفتح الخزينة يوم {day.isoformat()}، فلا يُرحَّل إليه نقد.",
            day=day.isoformat(),
        )
    if held.closed_automatically:
        # It took its papers until the box opened again, and that opening counted without them.
        message = (
            f"الخزينة التي كانت مفتوحة يوم {day.isoformat()} أُقفلت تلقائياً، ثم فُتحت الخزينة "
            "من جديد قبل ترحيل إيصالاته الورقية."
        )
    else:
        message = (
            f"أُقفلت الخزينة التي كانت مفتوحة يوم {day.isoformat()} قبل ترحيل إيصالاته الورقية."
        )
    raise InvalidState(
        "SESSION_CLOSED_ON_DAY",
        message,
        day=day.isoformat(),
        session_id=held.pk,
        closed_automatically=held.closed_automatically,
    )


def lock_count_without_papers(*, session: CashSession, currency: str) -> CashCount | None:
    """The count that counted a closed box without the papers posted since, locked.

    A box counted and closed by someone: its own closing count. A box that closed on its
    own was never counted: the opening count of the box opened after it. Cash taken on a
    paper that was not posted by then was in the drawer and not in the ledger, so that
    count found it as a difference, kept with its explanation. None while the box still
    takes its papers, or when that currency was not counted.
    """
    if session.is_open:
        return None
    counted = CashCount.objects.select_for_update().filter(currency_id=currency)
    if not session.closed_automatically:
        return counted.filter(session=session, kind=CashCount.Kind.CLOSING).first()
    after = (
        CashSession.objects.filter(opened_at__gte=session.opened_at)
        .exclude(pk=session.pk)
        .order_by("opened_at", "id")
        .first()
    )
    if after is None:
        return None
    return counted.filter(session=after, kind=CashCount.Kind.OPENING).first()


def cash_on_hand(session: CashSession, currency: str) -> Decimal:
    """What should be in the box in one currency now. Call it with the session locked."""
    attach_figures([session])
    held: list[Figures] = session.figures  # type: ignore[attr-defined]
    return next((row.expected for row in held if row.currency == currency), ZERO)


def take_cash(
    *,
    actor: User,
    session: CashSession,
    document: models.Model,
    currency: str,
    amount: Decimal,
    direction: str = MoneyMovement.Direction.IN,
    on: date | None = None,
) -> MoneyMovement:
    """Write one cash amount into or out of the box, against the document it belongs to.

    It carries the day it is written, or the day of the paper it was taken on.
    """
    # Cash taken on paper comes into the box that closed on its own; nothing else does.
    late = (
        session.closed_automatically and on is not None and direction == MoneyMovement.Direction.IN
    )
    if not session.is_open and not late:
        raise InvalidState(
            "NO_OPEN_SESSION",
            "جلسة الخزينة مقفلة، فلا يدخلها نقد ولا يخرج منها. افتح الخزينة أولاً.",
        )
    if direction == MoneyMovement.Direction.OUT and amount > cash_on_hand(session, currency):
        raise InvalidState(
            "CASH_SHORT",
            f"المتاح في الخزينة بعملة {currency} {cash_on_hand(session, currency)}، "
            f"ولا يكفي لإخراج {amount}.",
            currency=currency,
            available=str(cash_on_hand(session, currency)),
        )
    return MoneyMovement.objects.create(
        document_type=document._meta.label_lower,
        document_id=document.pk,
        account_kind=MoneyMovement.Account.CASH,
        currency_id=currency,
        direction=direction,
        amount=amount,
        business_date=on or timezone.localdate(),
        session=session,
        created_by=actor,
    )


# The approved rate of each currency in the base currency.


def rate_between(one: str, other: str) -> ExchangeRate | None:
    """The rate in force that turns one currency into the other, or None for the same one.

    Rates are approved against the base currency, so a pair is the base and one
    other currency, whose rate it is. Inside a transaction, the priced currency
    is held so no rate is approved for it until the transaction ends: a receipt
    valued at a rate is posted while that rate is still the one in force.
    """
    if one == other:
        return None
    base = Currency.objects.get(is_base=True).code
    if base not in (one, other):
        raise InvalidInput(
            "CURRENCY_PAIR_UNSUPPORTED",
            f"لا سعر معتمد بين {one} و{other}: الأسعار تُعتمد مقابل {base}.",
        )
    priced = other if one == base else one
    if connection.in_atomic_block:
        # FOR SHARE: collections at one rate do not wait on each other, only `set_rate` does.
        with connection.cursor() as cursor:
            cursor.execute("SELECT 1 FROM treasury_currency WHERE code = %s FOR SHARE", [priced])
    rate = current_rate(priced)
    if rate is None:
        raise InvalidState(
            "RATE_NOT_SET",
            f"لا سعر معتمد لعملة {priced} بعد، فلا يُقبض بها ولا يُرد."
            " يعتمده المدير المالي من «أسعار الصرف المعتمدة».",
            currency=priced,
        )
    return rate


def worth(amount: Decimal, currency: str, into: str, rate: ExchangeRate | None) -> Decimal:
    """What an amount is worth in another currency at a rate, rounded to the cent half up."""
    if currency == into:
        return amount
    if rate is None:
        raise ValueError(f"no rate between {currency} and {into}")
    exact = amount * rate.rate if rate.currency_id == currency else amount / rate.rate
    return exact.quantize(_CENT, rounding=ROUND_HALF_UP)


def paying(amount: Decimal, into: str, currency: str, rate: ExchangeRate | None) -> Decimal:
    """An amount in another currency, rounded up to the cent, worth at least the amount given."""
    if currency == into:
        return amount
    if rate is None:
        raise ValueError(f"no rate between {into} and {currency}")
    exact = amount * rate.rate if rate.currency_id == into else amount / rate.rate
    least = exact.quantize(_CENT, rounding=ROUND_DOWN)
    while worth(least, currency, into, rate) < amount:
        least += _CENT
    return least


SET_RATE = "treasury.rate.set"
RATE_HISTORY = 10
_RATE_STEP = Decimal(1).scaleb(-RATE_PLACES)


@dataclass(frozen=True)
class RateBoard:
    """A currency with the rate that holds now, and the ones before it, latest first."""

    currency: Currency
    current: ExchangeRate | None
    history: list[ExchangeRate]


def current_rate(currency: str, at: datetime | None = None) -> ExchangeRate | None:
    """The rate approved last for a currency, up to a moment (now by default)."""
    return (
        ExchangeRate.objects.filter(currency_id=currency, effective_at__lte=at or timezone.now())
        .select_related("set_by")
        .order_by("-effective_at", "-id")
        .first()
    )


def rate_boards(user: User) -> tuple[Currency, list[RateBoard]]:
    """The base currency, and every other active currency with its rate now and before.

    Read by whoever has a part in the cash box, since a clerk confirms the rate
    before taking money in another currency.
    """
    policy.require_treasury(user)
    base = Currency.objects.get(is_base=True)
    boards: list[RateBoard] = []
    for currency in Currency.objects.filter(is_active=True, is_base=False):
        history = list(
            ExchangeRate.objects.filter(currency=currency, effective_at__lte=timezone.now())
            .select_related("set_by")
            .order_by("-effective_at", "-id")[: RATE_HISTORY + 1]
        )
        boards.append(RateBoard(currency, history[0] if history else None, history[1:]))
    return base, boards


def _checked_rate(rate: Decimal) -> Decimal:
    whole = RATE_DIGITS - RATE_PLACES
    if rate <= 0 or rate != rate.quantize(_RATE_STEP) or rate >= Decimal(10) ** whole:
        raise InvalidInput(
            "RATE_INVALID",
            f"السعر أكبر من صفر، وبست خانات عشرية على الأكثر، وأقل من {whole} خانة صحيحة.",
        )
    return rate.quantize(_RATE_STEP)


@transaction.atomic
def set_rate(*, actor: User, currency: str, rate: Decimal, note: str = "") -> ExchangeRate:
    """Approve the rate of a currency from now on. The ones before it are kept as they were.

    It writes no financial document, so it takes no attempt key: sent twice, the
    second finds the same rate holding and is refused, and nothing changes.
    """
    policy.require_role(actor, Role.FINANCE_MANAGER)
    code = currency.strip().upper()
    rate = _checked_rate(rate)
    # Locked so two approvals of one currency come one after the other.
    found = Currency.objects.select_for_update().filter(code=code, is_active=True).first()
    if found is None:
        raise InvalidInput("CURRENCY_UNKNOWN", f"لا عملة نشطة بالرمز {code}.", currency=code)
    if found.is_base:
        raise InvalidInput(
            "RATE_FOR_BASE",
            f"{found.name} عملة الأساس، وبها تُقوَّم العملات الأخرى فلا سعر لها.",
            currency=code,
        )
    holding = current_rate(code)
    if holding is not None and holding.rate == rate:
        raise Conflict(
            "RATE_UNCHANGED",
            f"السعر {holding.rate.normalize():f} هو النافذ لعملة {found.name} من قبل، "
            "فلا يُعتمد ثانية.",
            rate_id=holding.pk,
            rate=str(holding.rate),
        )
    approved = ExchangeRate.objects.create(
        currency=found, rate=rate, set_by=actor, note=note.strip()
    )
    record(
        actor=actor,
        action=SET_RATE,
        summary=(
            f"اعتمد سعر {found.name}: {rate}"
            + (f" بدل {holding.rate}" if holding is not None else "")
        ),
        target=approved,
        data={
            "currency": code,
            "rate": str(rate),
            "previous": None if holding is None else str(holding.rate),
            "effective_at": approved.effective_at.isoformat(),
        },
    )
    return approved


# Bank accounts. Their balance is the sum of their rows in the ledger.

OPEN_BANK_ACCOUNT = "treasury.bank.open"


@dataclass(frozen=True)
class NewBankAccount:
    """What the finance manager writes to add an account, with its balance on a day."""

    bank_name: str
    account_name: str
    account_no: str
    currency: str
    opening_balance: Decimal
    opening_date: date
    opening_reference: str = ""


def _signed() -> Case:
    return Case(
        When(movements__direction=MoneyMovement.Direction.IN, then=F("movements__amount")),
        default=-F("movements__amount"),
    )


def bank_accounts_for(user: User) -> models.QuerySet[BankAccount]:
    """Every bank account with `balance`, the sum of its rows in the ledger, `available`,
    the sum of those dated today or before: what may leave it today, and
    `reconciled_through`, the last day matched with the bank's statement.

    Read by whoever has a part in the cash box, since a clerk picks the account
    a transfer came into.
    """
    policy.require_treasury(user)
    money = DecimalField(max_digits=MONEY_DIGITS, decimal_places=MONEY_PLACES)
    today = timezone.localdate()
    return BankAccount.objects.select_related("opened_by", "currency").annotate(
        reconciled_through=models.Subquery(
            BankReconciliation.objects.filter(bank_account_id=models.OuterRef("pk"))
            .order_by("-statement_date")
            .values("statement_date")[:1]
        ),
        balance=Coalesce(Sum(_signed(), output_field=money), Value(ZERO), output_field=money),
        available=Coalesce(
            Sum(
                _signed(),
                filter=models.Q(movements__business_date__lte=today),
                output_field=money,
            ),
            Value(ZERO),
            output_field=money,
        ),
    )


def bank_balance(account: BankAccount, *, on: date | None = None) -> Decimal:
    """What the ledger says the account holds: every row, or only those up to a day.

    A deposit the bank enters on a later day is in the account from that day,
    so what the account holds today leaves out rows dated after it.
    """
    moved = MoneyMovement.objects.filter(bank_account=account)
    if on is not None:
        moved = moved.filter(business_date__lte=on)
    rows = moved.aggregate(
        held=Sum(
            Case(
                When(direction=MoneyMovement.Direction.IN, then=F("amount")),
                default=-F("amount"),
            )
        )
    )
    return Decimal(rows["held"] or ZERO)


def bank_opening(account: BankAccount) -> Decimal:
    """What the account was opened with: the one row its opening wrote, or nothing.

    Not what it held at the end of its opening day: a deposit or a transfer of
    that same day is no part of the balance the finance manager entered.
    """
    rows = MoneyMovement.objects.filter(
        bank_account=account,
        document_type=account._meta.label_lower,
        document_id=account.pk,
    ).aggregate(opened=Sum("amount"))
    return Decimal(rows["opened"] or ZERO)


def _checked_account(new: NewBankAccount) -> NewBankAccount:
    named = NewBankAccount(
        bank_name=" ".join(new.bank_name.split()),
        account_name=" ".join(new.account_name.split()),
        account_no="".join(new.account_no.split()),
        currency=new.currency.strip().upper(),
        opening_balance=new.opening_balance,
        opening_date=new.opening_date,
        opening_reference=new.opening_reference.strip(),
    )
    missing = [
        field
        for field, value in (
            ("bank_name", named.bank_name),
            ("account_name", named.account_name),
            ("account_no", named.account_no),
        )
        if not value
    ]
    if missing:
        raise InvalidInput(
            "BANK_ACCOUNT_INCOMPLETE", "اكتب اسم البنك واسم الحساب ورقمه.", missing=missing
        )
    balance = named.opening_balance
    if balance < 0 or balance != balance.quantize(_CENT):
        raise InvalidInput(
            "OPENING_BALANCE_INVALID",
            "الرصيد الافتتاحي مبلغ لا يقل عن صفر وبخانتين عشريتين على الأكثر.",
        )
    if named.opening_date > timezone.localdate():
        raise InvalidInput("OPENING_DATE_AHEAD", "تاريخ الرصيد الافتتاحي لا يكون بعد اليوم.")
    if balance > 0 and not named.opening_reference:
        raise InvalidInput(
            "OPENING_REFERENCE_REQUIRED",
            "اكتب المستند الذي أُخذ منه الرصيد الافتتاحي، مثل كشف البنك بتاريخه.",
        )
    return named


@transaction.atomic
def open_bank_account(*, actor: User, new: NewBankAccount, attempt_key: str) -> BankAccount:
    """Add a bank account of the college, with its balance on a day as its first ledger row.

    The opening balance is money the college already held, not money collected,
    so it is a movement of its own kind: the account is its document.
    """
    policy.require_role(actor, Role.FINANCE_MANAGER)
    named = _checked_account(new)
    attempt = attempts.claim(
        actor=actor,
        command=OPEN_BANK_ACCOUNT,
        key=attempt_key,
        payload={
            "bank_name": named.bank_name,
            "account_no": named.account_no,
            "currency": named.currency,
            "opening_balance": str(named.opening_balance.quantize(_CENT)),
            "opening_date": named.opening_date.isoformat(),
            **attempts.typed(
                account_name=named.account_name, opening_reference=named.opening_reference
            ),
        },
    )
    if attempt.replayed:
        account: BankAccount = attempt.result()
        return account

    currency = Currency.objects.filter(code=named.currency, is_active=True).first()
    if currency is None:
        raise InvalidInput(
            "CURRENCY_UNKNOWN", f"لا عملة نشطة بالرمز {named.currency}.", currency=named.currency
        )
    held = BankAccount.objects.filter(
        bank_name=named.bank_name, account_no=named.account_no
    ).first()
    if held is not None:
        raise Conflict(
            "BANK_ACCOUNT_EXISTS",
            f"الحساب {named.account_no} في {named.bank_name} مضاف من قبل باسم {held.account_name}.",
            bank_account_id=held.pk,
        )
    try:
        with transaction.atomic():
            account = BankAccount.objects.create(
                bank_name=named.bank_name,
                account_name=named.account_name,
                account_no=named.account_no,
                currency=currency,
                opening_date=named.opening_date,
                opening_reference=named.opening_reference,
                opened_by=actor,
            )
    except IntegrityError:
        # Another clerk added the same account between the check above and this write.
        raise Conflict(
            "BANK_ACCOUNT_EXISTS",
            f"الحساب {named.account_no} في {named.bank_name} مضاف من قبل.",
        ) from None
    if named.opening_balance > 0:
        MoneyMovement.objects.create(
            document_type=account._meta.label_lower,
            document_id=account.pk,
            account_kind=MoneyMovement.Account.BANK,
            bank_account=account,
            currency=currency,
            direction=MoneyMovement.Direction.IN,
            amount=named.opening_balance,
            business_date=named.opening_date,
            created_by=actor,
        )
    record(
        actor=actor,
        action=OPEN_BANK_ACCOUNT,
        summary=(
            f"أضاف الحساب {account.account_no} في {account.bank_name} "
            f"برصيد افتتاحي {named.opening_balance} {currency.code} في {named.opening_date}"
        ),
        target=account,
        data={
            "bank_name": account.bank_name,
            "account_name": account.account_name,
            "account_no": account.account_no,
            "currency": currency.code,
            "opening_balance": str(named.opening_balance),
            "opening_date": named.opening_date.isoformat(),
            "opening_reference": account.opening_reference,
        },
    )
    attempt.complete(account)
    return account


def lock_receiving_accounts(currencies: Mapping[int, str]) -> dict[int, BankAccount]:
    """Lock the accounts a collection's transfers came into, refusing one that cannot take them.

    `currencies` names each account by its id with the currency of its transfer.

    Called by the collecting command inside its transaction, after it locks the
    day's session. Locking the account makes collections into it wait their
    turn, so a transfer's reference is found taken before it is taken twice.
    Accounts are locked in the order of their ids, so two collections never
    deadlock.
    """
    wanted = sorted(currencies)
    found = {
        account.pk: account
        for account in BankAccount.objects.select_for_update().filter(pk__in=wanted).order_by("pk")
    }
    for account_id in wanted:
        account = found.get(account_id)
        if account is None:
            raise InvalidInput(
                "BANK_ACCOUNT_UNKNOWN", "الحساب البنكي غير موجود.", bank_account_id=account_id
            )
        if not account.is_active:
            raise InvalidState(
                "BANK_ACCOUNT_INACTIVE",
                f"الحساب {account.label} موقوف ولا يدخله مال.",
                bank_account_id=account_id,
            )
        if account.currency_id != currencies[account_id]:
            raise InvalidInput(
                "BANK_ACCOUNT_CURRENCY",
                f"الحساب {account.label} بعملة {account.currency_id}، "
                f"والتحويل بعملة {currencies[account_id]}.",
                bank_account_id=account_id,
                currency=account.currency_id,
            )
    return found


def take_into_bank(
    *,
    actor: User,
    account: BankAccount,
    document: models.Model,
    amount: Decimal,
    business_date: date,
) -> MoneyMovement:
    """Write one transfer into a locked account, against the document it belongs to."""
    return MoneyMovement.objects.create(
        document_type=document._meta.label_lower,
        document_id=document.pk,
        account_kind=MoneyMovement.Account.BANK,
        bank_account=account,
        currency_id=account.currency_id,
        direction=MoneyMovement.Direction.IN,
        amount=amount,
        business_date=business_date,
        created_by=actor,
    )


# Moving money between the college's own accounts.

DEPOSIT = "treasury.deposit"


@dataclass(frozen=True)
class NewDeposit:
    """What the clerk writes to take cash from the box to the bank."""

    bank_account_id: int
    currency: str
    amount: Decimal
    reference: str
    bank_date: date | None = None
    note: str = ""


def transfers_for(user: User) -> models.QuerySet[Transfer]:
    """Transfers between the college's accounts, latest first, for whoever may read the cash box."""
    policy.require_treasury(user)
    return _with_reconciled(
        Transfer.objects.select_related(
            "session", "from_account", "to_account", "rate", "created_by"
        ).prefetch_related("fees__bank_account")
    )


def _with_reconciled(transfers: models.QuerySet[Transfer]) -> models.QuerySet[Transfer]:
    """Mark each transfer whose receiving account is reconciled through the day it entered."""
    return transfers.annotate(
        reconciled=models.Exists(
            BankReconciliation.objects.filter(
                bank_account_id=models.OuterRef("to_account_id"),
                statement_date__gte=models.OuterRef("bank_date"),
            )
        )
    )


def _checked_deposit(new: NewDeposit, today: date) -> NewDeposit:
    amount = new.amount
    if amount <= 0 or amount != amount.quantize(_CENT):
        raise InvalidInput(
            "AMOUNT_INVALID", "المبلغ المودع أكبر من صفر وبخانتين عشريتين على الأكثر."
        )
    reference = " ".join(new.reference.split())
    if not reference:
        raise InvalidInput("REFERENCE_REQUIRED", "اكتب رقم إشعار الإيداع من البنك.")
    bank_date = new.bank_date or today
    latest = today + timedelta(days=BANK_DATE_LAG_DAYS)
    if not today <= bank_date <= latest:
        raise InvalidInput(
            "BANK_DATE_INVALID",
            f"تاريخ القيد البنكي من يوم الإيداع {today.isoformat()} "
            f"إلى {BANK_DATE_LAG_DAYS} يوماً بعده.",
            earliest=today.isoformat(),
            latest=latest.isoformat(),
        )
    return NewDeposit(
        bank_account_id=new.bank_account_id,
        currency=new.currency.strip().upper(),
        amount=amount,
        reference=reference,
        bank_date=bank_date,
        note=new.note.strip(),
    )


@transaction.atomic
def deposit(*, actor: User, new: NewDeposit, attempt_key: str) -> Transfer:
    """Take cash out of today's box into a bank account of the same currency.

    Neither collected nor spent: the box gives what the account takes, so the
    box's expected count falls by it and the account's balance rises by it.
    The bank may enter it on a later day than it left the box; until the two
    are matched, the deposit says it is pending reconciliation.

    The day's session is locked first, so the cash on hand is read with no
    collection or closing beside it; then the account, so its references are
    read with no other deposit into it beside this one.
    """
    if not policy.can_keep_treasury(actor):
        raise NotAllowed(
            "ROLE_REQUIRED",
            "الإيداع في البنك للمدير المالي ومن له صلاحية الخزينة.",
            required_roles=list(policy.TREASURY_KEEPERS),
        )
    today = timezone.localdate()
    checked = _checked_deposit(new, today)
    bank_date = checked.bank_date or today
    attempt = attempts.claim(
        actor=actor,
        command=DEPOSIT,
        key=attempt_key,
        payload={
            "bank_account_id": checked.bank_account_id,
            "currency": checked.currency,
            "amount": str(checked.amount),
            "reference": checked.reference,
            "bank_date": bank_date.isoformat(),
            **attempts.typed(note=checked.note),
        },
    )
    if attempt.replayed:
        replayed: Transfer = attempt.result()
        return replayed

    session = lock_open_session()
    account = lock_receiving_accounts({checked.bank_account_id: checked.currency})[
        checked.bank_account_id
    ]
    taken = Transfer.objects.filter(to_account=account, reference=checked.reference).first()
    if taken is not None:
        raise Conflict(
            "DEPOSIT_REFERENCE_TAKEN",
            f"الإشعار {checked.reference} مسجّل من قبل في الحساب {account.label}.",
            transfer_id=taken.pk,
        )
    transfer = Transfer.objects.create(
        kind=Transfer.Kind.DEPOSIT,
        session=session,
        business_date=today,
        to_account=account,
        currency_id=checked.currency,
        amount=checked.amount,
        reference=checked.reference,
        bank_date=bank_date,
        note=checked.note,
        created_by=actor,
    )
    take_cash(
        actor=actor,
        session=session,
        document=transfer,
        currency=checked.currency,
        amount=checked.amount,
        direction=MoneyMovement.Direction.OUT,
    )
    take_into_bank(
        actor=actor,
        account=account,
        document=transfer,
        amount=checked.amount,
        business_date=bank_date,
    )
    record(
        actor=actor,
        action=DEPOSIT,
        summary=(
            f"أودع {checked.amount} {checked.currency} من الخزينة يوم {today} "
            f"في الحساب {account.label} بالإشعار {checked.reference}"
        ),
        target=transfer,
        data={
            "bank_account_id": account.pk,
            "currency": checked.currency,
            "amount": str(checked.amount),
            "reference": checked.reference,
            "business_date": today.isoformat(),
            "bank_date": bank_date.isoformat(),
        },
    )
    attempt.complete(transfer)
    return transfer


BETWEEN = "treasury.transfer.between"


@dataclass(frozen=True)
class NewAccountTransfer:
    """What the clerk writes to move money from one bank account of the college to another.

    `received_amount` is what arrived, in the receiving account's currency; in one
    currency it is what left and may be left out. A fee the bank charged names the
    side that bore it: "from" for the sending account, "to" for the receiving one.
    """

    from_account_id: int
    to_account_id: int
    amount: Decimal
    reference: str
    received_amount: Decimal | None = None
    bank_date: date | None = None
    fee_amount: Decimal | None = None
    fee_side: str = ""
    note: str = ""


FEE_SIDES = ("from", "to")


def _is_money(amount: Decimal) -> bool:
    return amount > 0 and amount == amount.quantize(_CENT)


def _checked_between(new: NewAccountTransfer, today: date) -> NewAccountTransfer:
    if not _is_money(new.amount):
        raise InvalidInput(
            "AMOUNT_INVALID", "المبلغ المحوَّل أكبر من صفر وبخانتين عشريتين على الأكثر."
        )
    if new.received_amount is not None and not _is_money(new.received_amount):
        raise InvalidInput(
            "RECEIVED_AMOUNT_INVALID",
            "المبلغ المستلم أكبر من صفر وبخانتين عشريتين على الأكثر.",
        )
    if new.from_account_id == new.to_account_id:
        raise InvalidInput("SAME_ACCOUNT", "الحساب المستلم غير الحساب المحوِّل.")
    reference = " ".join(new.reference.split())
    if not reference:
        raise InvalidInput("REFERENCE_REQUIRED", "اكتب رقم إشعار التحويل من البنك.")
    bank_date = new.bank_date or today
    latest = today + timedelta(days=BANK_DATE_LAG_DAYS)
    if not today <= bank_date <= latest:
        raise InvalidInput(
            "BANK_DATE_INVALID",
            f"تاريخ القيد في الحساب المستلم من يوم التحويل {today.isoformat()} "
            f"إلى {BANK_DATE_LAG_DAYS} يوماً بعده.",
            earliest=today.isoformat(),
            latest=latest.isoformat(),
        )
    fee = new.fee_amount
    side = new.fee_side.strip()
    if fee is not None and fee == 0:
        fee = None
    if fee is None and side:
        side = ""
    if fee is not None and (not _is_money(fee) or side not in FEE_SIDES):
        raise InvalidInput(
            "FEE_INVALID",
            "العمولة مبلغ أكبر من صفر بخانتين عشريتين، ومعها الحساب الذي تحملها.",
        )
    return NewAccountTransfer(
        from_account_id=new.from_account_id,
        to_account_id=new.to_account_id,
        amount=new.amount,
        reference=reference,
        received_amount=new.received_amount,
        bank_date=bank_date,
        fee_amount=fee,
        fee_side=side,
        note=new.note.strip(),
    )


def _lock_both(sending_id: int, receiving_id: int) -> tuple[BankAccount, BankAccount]:
    """Lock the two accounts in the order of their ids, so two transfers never deadlock.

    Money may leave an account that is no longer in use, to empty it; none enters one.
    """
    found = {
        account.pk: account
        for account in BankAccount.objects.select_for_update()
        .filter(pk__in=[sending_id, receiving_id])
        .order_by("pk")
    }
    for account_id in (sending_id, receiving_id):
        if account_id not in found:
            raise InvalidInput(
                "BANK_ACCOUNT_UNKNOWN", "الحساب البنكي غير موجود.", bank_account_id=account_id
            )
    receiving = found[receiving_id]
    if not receiving.is_active:
        raise InvalidState(
            "BANK_ACCOUNT_INACTIVE",
            f"الحساب {receiving.label} موقوف ولا يدخله مال.",
            bank_account_id=receiving_id,
        )
    return found[sending_id], receiving


def take_out_of_bank(
    *,
    actor: User,
    account: BankAccount,
    document: models.Model,
    amount: Decimal,
    business_date: date,
) -> MoneyMovement:
    """Write one amount leaving a locked account, against the document it belongs to."""
    return MoneyMovement.objects.create(
        document_type=document._meta.label_lower,
        document_id=document.pk,
        account_kind=MoneyMovement.Account.BANK,
        bank_account=account,
        currency_id=account.currency_id,
        direction=MoneyMovement.Direction.OUT,
        amount=amount,
        business_date=business_date,
        created_by=actor,
    )


@transaction.atomic
def move_between_accounts(*, actor: User, new: NewAccountTransfer, attempt_key: str) -> Transfer:
    """Move money from one bank account of the college to another.

    Neither collected nor spent. It leaves the sending account today and enters
    the receiving one on the bank's day, pending reconciliation until the two
    are matched. Across two currencies, what arrived is what the bank wrote, and
    the rate in force is kept beside it. A fee the bank charged is a line of its
    own out of the account that bore it, so the transfer itself is not changed.

    The sending account cannot give more than it holds today, the fee included
    when it bears it.
    """
    if not policy.can_keep_treasury(actor):
        raise NotAllowed(
            "ROLE_REQUIRED",
            "التحويل بين الحسابات للمدير المالي ومن له صلاحية الخزينة والبنوك.",
            required_roles=list(policy.TREASURY_KEEPERS),
        )
    today = timezone.localdate()
    checked = _checked_between(new, today)
    bank_date = checked.bank_date or today
    attempt = attempts.claim(
        actor=actor,
        command=BETWEEN,
        key=attempt_key,
        payload={
            "from_account_id": checked.from_account_id,
            "to_account_id": checked.to_account_id,
            "amount": str(checked.amount),
            "received_amount": (
                None if checked.received_amount is None else str(checked.received_amount)
            ),
            "reference": checked.reference,
            "bank_date": bank_date.isoformat(),
            "fee_amount": None if checked.fee_amount is None else str(checked.fee_amount),
            "fee_side": checked.fee_side,
            **attempts.typed(note=checked.note),
        },
    )
    if attempt.replayed:
        replayed: Transfer = attempt.result()
        return replayed

    sending, receiving = _lock_both(checked.from_account_id, checked.to_account_id)
    rate: ExchangeRate | None = None
    if sending.currency_id == receiving.currency_id:
        received = checked.received_amount or checked.amount
        if received != checked.amount:
            raise InvalidInput(
                "RECEIVED_AMOUNT_MISMATCH",
                "الحسابان بعملة واحدة، فما يدخل المستلم هو المحوَّل نفسه. ما خصمه البنك يُكتب عمولة.",
            )
    else:
        if checked.received_amount is None:
            raise InvalidInput(
                "RECEIVED_AMOUNT_REQUIRED",
                f"اكتب ما دخل الحساب {receiving.label} بعملة {receiving.currency_id} "
                "كما في إشعار البنك.",
            )
        received = checked.received_amount
        rate = rate_between(sending.currency_id, receiving.currency_id)

    fee_account = {"from": sending, "to": receiving}.get(checked.fee_side)
    leaving = checked.amount
    if fee_account is sending and checked.fee_amount is not None:
        leaving += checked.fee_amount
    available = bank_balance(sending, on=today)
    if leaving > available:
        raise InvalidState(
            "BANK_BALANCE_SHORT",
            f"في الحساب {sending.label} اليوم {available} {sending.currency_id}، "
            f"ولا يكفي لإخراج {leaving}.",
            currency=sending.currency_id,
            available=str(available),
        )
    taken = Transfer.objects.filter(to_account=receiving, reference=checked.reference).first()
    if taken is not None:
        raise Conflict(
            "TRANSFER_REFERENCE_TAKEN",
            f"الإشعار {checked.reference} مسجّل من قبل في الحساب {receiving.label}.",
            transfer_id=taken.pk,
        )

    transfer = Transfer.objects.create(
        kind=Transfer.Kind.BETWEEN,
        business_date=today,
        from_account=sending,
        to_account=receiving,
        currency_id=sending.currency_id,
        amount=checked.amount,
        received_amount=received,
        rate=rate,
        reference=checked.reference,
        bank_date=bank_date,
        note=checked.note,
        created_by=actor,
    )
    take_out_of_bank(
        actor=actor, account=sending, document=transfer, amount=checked.amount, business_date=today
    )
    take_into_bank(
        actor=actor, account=receiving, document=transfer, amount=received, business_date=bank_date
    )
    if fee_account is not None and checked.fee_amount is not None:
        charged_on = today if fee_account is sending else bank_date
        fee = BankFee.objects.create(
            transfer=transfer,
            bank_account=fee_account,
            currency_id=fee_account.currency_id,
            amount=checked.fee_amount,
            business_date=charged_on,
            created_by=actor,
        )
        take_out_of_bank(
            actor=actor,
            account=fee_account,
            document=fee,
            amount=checked.fee_amount,
            business_date=charged_on,
        )
    record(
        actor=actor,
        action=BETWEEN,
        summary=(
            f"حوّل {checked.amount} {sending.currency_id} من {sending.label} "
            f"إلى {receiving.label} ({received} {receiving.currency_id}) "
            f"بالإشعار {checked.reference}"
        ),
        target=transfer,
        data={
            "from_account_id": sending.pk,
            "to_account_id": receiving.pk,
            "amount": str(checked.amount),
            "currency": sending.currency_id,
            "received_amount": str(received),
            "received_currency": receiving.currency_id,
            "rate_id": None if rate is None else rate.pk,
            "reference": checked.reference,
            "business_date": today.isoformat(),
            "bank_date": bank_date.isoformat(),
            "fee_amount": None if checked.fee_amount is None else str(checked.fee_amount),
            "fee_account_id": None if fee_account is None else fee_account.pk,
        },
    )
    attempt.complete(transfer)
    return transfer


WITHDRAW = "treasury.withdraw"
WITHDRAWAL_REFERENCE_LENGTH = 60
WITHDRAWAL_APPROVAL_LENGTH = 120
WITHDRAWAL_NOTE_LENGTH = 500


@dataclass(frozen=True)
class NewWithdrawal:
    """What the clerk writes when cash drawn from the bank reaches the box."""

    bank_account_id: int
    amount: Decimal
    reference: str
    approval_reference: str
    note: str = ""


def withdrawals_for(user: User) -> models.QuerySet[BankWithdrawal]:
    """Cash drawn from the bank into the box, latest first, for whoever may read the box."""
    policy.require_treasury(user)
    return BankWithdrawal.objects.select_related("from_account", "session", "created_by")


def _one_line(text: str) -> str:
    return " ".join(text.split())


def _checked_withdrawal(new: NewWithdrawal) -> NewWithdrawal:
    if not _is_money(new.amount):
        raise InvalidInput(
            "AMOUNT_INVALID", "المبلغ المسحوب أكبر من صفر وبخانتين عشريتين على الأكثر."
        )
    reference = _one_line(new.reference)
    if not reference:
        raise InvalidInput("REFERENCE_REQUIRED", "اكتب رقم الشيك أو إشعار السحب من البنك.")
    if len(reference) > WITHDRAWAL_REFERENCE_LENGTH:
        raise InvalidInput(
            "REFERENCE_TOO_LONG", f"مرجع البنك {WITHDRAWAL_REFERENCE_LENGTH} حرفاً على الأكثر."
        )
    approval = _one_line(new.approval_reference)
    if not approval:
        raise InvalidInput(
            "APPROVAL_REQUIRED",
            "لا يُسجَّل سحب من البنك بلا مرجع تصديق. اكتب مرجع التصديق الورقي.",
        )
    if len(approval) > WITHDRAWAL_APPROVAL_LENGTH:
        raise InvalidInput(
            "APPROVAL_REFERENCE_TOO_LONG",
            f"مرجع التصديق {WITHDRAWAL_APPROVAL_LENGTH} حرفاً على الأكثر.",
        )
    note = _one_line(new.note)
    if len(note) > WITHDRAWAL_NOTE_LENGTH:
        raise InvalidInput("NOTE_TOO_LONG", f"الملاحظة {WITHDRAWAL_NOTE_LENGTH} حرف على الأكثر.")
    return replace(new, reference=reference, approval_reference=approval, note=note)


@transaction.atomic
def withdraw(*, actor: User, new: NewWithdrawal, attempt_key: str) -> BankWithdrawal:
    """Write cash drawn from a bank account into today's box, when it is received.

    Neither collected nor spent: the account gives what the box takes, in the
    account's currency, both on the box's day. The bank's reference is taken
    once in an account; the dean's paper approval is named, or nothing is written.
    Money may leave an account no longer in use, to empty it.

    The day's session is locked first, as a deposit locks it, then the account,
    so its balance and its references are read with no other movement beside this.
    """
    if not policy.can_keep_treasury(actor):
        raise NotAllowed(
            "ROLE_REQUIRED",
            "السحب من البنك إلى الخزينة للمدير المالي ومن له صلاحية الخزينة.",
            required_roles=list(policy.TREASURY_KEEPERS),
        )
    checked = _checked_withdrawal(new)
    attempt = attempts.claim(
        actor=actor,
        command=WITHDRAW,
        key=attempt_key,
        payload={
            "bank_account_id": checked.bank_account_id,
            "amount": str(checked.amount),
            "reference": checked.reference,
            "approval_reference": checked.approval_reference,
            "note": checked.note,
        },
    )
    if attempt.replayed:
        replayed: BankWithdrawal = attempt.result()
        return replayed

    session = lock_open_session()
    account = BankAccount.objects.select_for_update().filter(pk=checked.bank_account_id).first()
    if account is None:
        raise InvalidInput(
            "BANK_ACCOUNT_UNKNOWN",
            "الحساب البنكي غير موجود.",
            bank_account_id=checked.bank_account_id,
        )
    today = timezone.localdate()
    available = bank_balance(account, on=today)
    if checked.amount > available:
        raise InvalidState(
            "BANK_BALANCE_SHORT",
            f"في الحساب {account.label} اليوم {available} {account.currency_id}، "
            f"ولا يكفي لسحب {checked.amount}.",
            currency=account.currency_id,
            available=str(available),
        )
    taken = BankWithdrawal.objects.filter(from_account=account, reference=checked.reference).first()
    if taken is not None:
        raise Conflict(
            "WITHDRAWAL_REFERENCE_TAKEN",
            f"المرجع {checked.reference} مسجّل من قبل لسحب من الحساب {account.label}.",
            withdrawal_id=taken.pk,
        )

    withdrawal = BankWithdrawal.objects.create(
        from_account=account,
        session=session,
        business_date=today,
        currency_id=account.currency_id,
        amount=checked.amount,
        reference=checked.reference,
        approval_reference=checked.approval_reference,
        note=checked.note,
        created_by=actor,
    )
    take_out_of_bank(
        actor=actor,
        account=account,
        document=withdrawal,
        amount=checked.amount,
        business_date=today,
    )
    take_cash(
        actor=actor,
        session=session,
        document=withdrawal,
        currency=account.currency_id,
        amount=checked.amount,
        direction=MoneyMovement.Direction.IN,
    )
    record(
        actor=actor,
        action=WITHDRAW,
        summary=(
            f"سحب {checked.amount} {account.currency_id} من الحساب {account.label} "
            f"إلى الخزينة يوم {today} بالمرجع {checked.reference}"
        ),
        target=withdrawal,
        data={
            "bank_account_id": account.pk,
            "currency": account.currency_id,
            "amount": str(checked.amount),
            "reference": checked.reference,
            "approval_reference": checked.approval_reference,
            "business_date": today.isoformat(),
            "note": checked.note,
        },
    )
    attempt.complete(withdrawal)
    return withdrawal


# The statement of a bank account: what the ledger says moved in it over a period.

STATEMENT_DAYS = 366


@dataclass(frozen=True)
class Described:
    """What a statement says of the document behind one of its rows.

    `number` is the document's own number where it has one, a receipt's.
    `counterpart` is the other account of the college that the money came from
    or went to; a deposit from the box names none.
    """

    number: int | None = None
    reference: str = ""
    counterpart_id: int | None = None
    counterpart: str = ""
    pending: bool = False


Describer = Callable[[BankAccount, list[int]], dict[int, Described]]
_DESCRIBERS: dict[str, Describer] = {}


def describe_bank_rows(document_type: str, describer: Describer) -> None:
    """Let a module above this one say what its documents are on a bank statement.

    The describer is given the account and the ids of its documents with rows in
    it, and answers for each id. It reads its own tables: this module never does.
    """
    _DESCRIBERS[document_type] = describer


@dataclass(frozen=True)
class StatementLine:
    movement: MoneyMovement
    balance: Decimal
    described: Described


@dataclass(frozen=True)
class Statement:
    account: BankAccount
    start: date
    end: date
    opening: Decimal
    closing: Decimal
    total_in: Decimal
    total_out: Decimal
    lines: list[StatementLine]


def _transfers_described(account: BankAccount, ids: list[int]) -> dict[int, Described]:
    found = _with_reconciled(
        Transfer.objects.select_related("from_account", "to_account").filter(pk__in=ids)
    )
    described = {}
    for transfer in found:
        sent = transfer.from_account_id == account.pk
        other = transfer.to_account if sent else transfer.from_account
        described[transfer.pk] = Described(
            reference=transfer.reference,
            counterpart_id=None if other is None else other.pk,
            counterpart="" if other is None else other.label,
            pending=not sent and transfer.pending_reconciliation,
        )
    return described


def _fees_described(account: BankAccount, ids: list[int]) -> dict[int, Described]:
    found = BankFee.objects.select_related("transfer").filter(pk__in=ids)
    return {fee.pk: Described(reference=fee.transfer.reference) for fee in found}


def _openings_described(account: BankAccount, ids: list[int]) -> dict[int, Described]:
    return {account.pk: Described(reference=account.opening_reference)} if account.pk in ids else {}


def _withdrawals_described(account: BankAccount, ids: list[int]) -> dict[int, Described]:
    found = BankWithdrawal.objects.filter(pk__in=ids)
    return {withdrawal.pk: Described(reference=withdrawal.reference) for withdrawal in found}


describe_bank_rows(Transfer._meta.label_lower, _transfers_described)
describe_bank_rows(BankWithdrawal._meta.label_lower, _withdrawals_described)
describe_bank_rows(BankFee._meta.label_lower, _fees_described)
describe_bank_rows(BankAccount._meta.label_lower, _openings_described)


def _statement_period(start: date | None, end: date | None, today: date) -> tuple[date, date]:
    """The days asked for: by default from the first of the month to today."""
    if end is None:
        end = today if start is None or start <= today else start
    if start is None:
        start = end.replace(day=1)
    if start > end:
        raise InvalidInput(
            "STATEMENT_PERIOD_INVALID",
            "بداية الكشف بعد نهايته.",
            start=start.isoformat(),
            end=end.isoformat(),
        )
    if (end - start).days >= STATEMENT_DAYS:
        raise InvalidInput(
            "STATEMENT_PERIOD_TOO_LONG",
            f"الكشف لا يزيد على {STATEMENT_DAYS} يوماً. اطلبه على فترات.",
            days=STATEMENT_DAYS,
        )
    return start, end


def bank_statement(
    user: User, *, account_id: int, start: date | None = None, end: date | None = None
) -> Statement | None:
    """What the ledger says moved in one account between two days, both included.

    Opens with what it held the day before, and gives each row the balance after
    it, the rows in the order of their day and then of their writing. None when
    no account has that id. Read by whoever may read the cash box.
    """
    policy.require_treasury(user)
    start, end = _statement_period(start, end, timezone.localdate())
    account = bank_accounts_for(user).filter(pk=account_id).first()
    if account is None:
        return None
    opening = bank_balance(account, on=start - timedelta(days=1))
    rows = list(
        MoneyMovement.objects.filter(
            bank_account=account, business_date__gte=start, business_date__lte=end
        ).order_by("business_date", "id")
    )
    wanted: dict[str, list[int]] = {}
    for row in rows:
        wanted.setdefault(row.document_type, []).append(row.document_id)
    described: dict[str, dict[int, Described]] = {}
    for document_type, ids in wanted.items():
        describer = _DESCRIBERS.get(document_type)
        described[document_type] = {} if describer is None else describer(account, sorted(set(ids)))
    lines = []
    balance = opening
    total_in = total_out = ZERO
    for row in rows:
        if row.direction == MoneyMovement.Direction.IN:
            balance += row.amount
            total_in += row.amount
        else:
            balance -= row.amount
            total_out += row.amount
        about = described[row.document_type].get(row.document_id, Described())
        lines.append(StatementLine(movement=row, balance=balance, described=about))
    return Statement(
        account=account,
        start=start,
        end=end,
        opening=opening,
        closing=balance,
        total_in=total_in,
        total_out=total_out,
        lines=lines,
    )


# Reconciling an account with the bank's own statement.

RECONCILE = "treasury.bank.reconcile"


@dataclass(frozen=True)
class NewReconciliation:
    """What the finance manager reads off the bank's statement for an account."""

    bank_account_id: int
    statement_date: date
    bank_balance: Decimal
    reference: str
    explanation: str = ""


def reconciliations_for(user: User, account_id: int) -> models.QuerySet[BankReconciliation]:
    """An account's reconciliations, the latest day first, for whoever may read the cash box."""
    policy.require_treasury(user)
    return BankReconciliation.objects.select_related("bank_account", "created_by").filter(
        bank_account_id=account_id
    )


def _checked_reconciliation(new: NewReconciliation) -> NewReconciliation:
    checked = replace(
        new, reference=" ".join(new.reference.split()), explanation=new.explanation.strip()
    )
    balance = checked.bank_balance
    if balance < 0 or balance != balance.quantize(_CENT):
        raise InvalidInput(
            "BANK_BALANCE_INVALID",
            "رصيد البنك مبلغ لا يقل عن صفر وبخانتين عشريتين على الأكثر.",
        )
    if not checked.reference:
        raise InvalidInput("REFERENCE_REQUIRED", "اكتب رقم كشف البنك أو تاريخه.")
    return checked


@transaction.atomic
def reconcile(*, actor: User, new: NewReconciliation, attempt_key: str) -> BankReconciliation:
    """Write what the bank's statement shows for an account at the end of a past day.

    The ledger's balance up to that day is taken beside it, and a difference
    must be explained. The day must be before today, so nothing more is written
    on it, and after the account's last reconciled day.
    """
    policy.require_role(actor, Role.FINANCE_MANAGER)
    checked = _checked_reconciliation(new)
    attempt = attempts.claim(
        actor=actor,
        command=RECONCILE,
        key=attempt_key,
        payload={
            "bank_account_id": checked.bank_account_id,
            "statement_date": checked.statement_date.isoformat(),
            "bank_balance": str(checked.bank_balance.quantize(_CENT)),
            "reference": checked.reference,
            **attempts.typed(explanation=checked.explanation),
        },
    )
    if attempt.replayed:
        found: BankReconciliation = attempt.result()
        return found

    account = BankAccount.objects.select_for_update().filter(pk=checked.bank_account_id).first()
    if account is None:
        raise InvalidInput(
            "BANK_ACCOUNT_UNKNOWN",
            "الحساب البنكي غير موجود.",
            bank_account_id=checked.bank_account_id,
        )
    today = timezone.localdate()
    if not account.opening_date <= checked.statement_date < today:
        raise InvalidInput(
            "STATEMENT_DATE_INVALID",
            f"يوم الكشف من تاريخ الرصيد الافتتاحي {account.opening_date.isoformat()} "
            "إلى أمس: ما يُكتب اليوم لم يكتمل في كشف البنك بعد.",
            earliest=account.opening_date.isoformat(),
            latest=(today - timedelta(days=1)).isoformat(),
        )
    latest = (
        BankReconciliation.objects.filter(bank_account=account)
        .order_by("-statement_date")
        .values_list("statement_date", flat=True)
        .first()
    )
    if latest is not None and checked.statement_date <= latest:
        raise InvalidState(
            "RECONCILED_ALREADY",
            f"الحساب {account.label} مطابق حتى {latest.isoformat()}. طابقه بكشف يوم بعده.",
            reconciled_through=latest.isoformat(),
        )
    ledger = bank_balance(account, on=checked.statement_date)
    difference = checked.bank_balance - ledger
    if difference and not checked.explanation:
        raise InvalidInput(
            "EXPLANATION_REQUIRED",
            f"رصيد البنك يختلف عن رصيد حركات النظام بـ{difference} {account.currency_id}. "
            "اكتب سبب الفرق، مثل رواتب صُرفت خارج النظام.",
            ledger_balance=str(ledger),
            difference=str(difference),
        )
    reconciliation = BankReconciliation.objects.create(
        bank_account=account,
        statement_date=checked.statement_date,
        bank_balance=checked.bank_balance,
        ledger_balance=ledger,
        difference=difference,
        reference=checked.reference,
        explanation=checked.explanation if difference else "",
        created_by=actor,
    )
    record(
        actor=actor,
        action=RECONCILE,
        summary=(
            f"طابق {account.label} بكشف {checked.reference} في {checked.statement_date}: "
            f"البنك {checked.bank_balance} والنظام {ledger} {account.currency_id}"
        ),
        target=reconciliation,
        data={
            "bank_account_id": account.pk,
            "statement_date": checked.statement_date.isoformat(),
            "bank_balance": str(checked.bank_balance),
            "ledger_balance": str(ledger),
            "difference": str(difference),
            "currency": account.currency_id,
            "reference": checked.reference,
            "explanation": reconciliation.explanation,
        },
    )
    attempt.complete(reconciliation)
    return reconciliation
