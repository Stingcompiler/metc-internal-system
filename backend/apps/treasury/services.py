"""Commands and readings on the cash box and the ledger.

Opening and closing a session write no financial document, so they take no
attempt key: sent twice, the second arrival is told the session is already
open, or already closed, and nothing changes. Cash itself moves only through
`take_cash`, which a collecting command calls inside its own transaction after
locking the day's session with `lock_todays_session`.
"""

from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal

from django.db import IntegrityError, models, transaction
from django.db.models import Sum
from django.utils import timezone

from apps.access import policy
from apps.audit.services import record
from apps.identity.models import User
from apps.kernel.errors import Conflict, InvalidInput, InvalidState
from apps.treasury.models import CashCount, CashSession, Currency, MoneyMovement

ZERO = Decimal("0.00")
_CENT = Decimal("0.01")


@dataclass(frozen=True)
class Count:
    """What a clerk counted in one currency, and why it differs from what was expected."""

    currency: str
    counted: Decimal
    explanation: str = ""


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
    """Sessions, latest first, for whoever may read the cash box."""
    policy.require_treasury(user)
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
        .values("session_id", "currency_id", "direction")
        .annotate(total=Sum("amount"))
    )
    for row in moved:
        figures = tallies[row["session_id"]].of(str(row["currency_id"]))
        total = Decimal(row["total"])
        if row["direction"] == MoneyMovement.Direction.IN:
            figures.cash_in = total
        else:
            figures.cash_out = total
    for session in sessions:
        session.figures = sorted(  # type: ignore[attr-defined]
            tallies[session.pk].figures.values(), key=lambda figures: figures.currency
        )


def movements_for(user: User) -> models.QuerySet[MoneyMovement]:
    """The ledger, latest first, for whoever may read the cash box."""
    policy.require_treasury(user)
    return MoneyMovement.objects.select_related("session", "created_by")


def _last_closing() -> dict[str, Decimal]:
    last = (
        CashSession.objects.filter(status=CashSession.Status.CLOSED)
        .order_by("-business_date")
        .first()
    )
    if last is None:
        return {}
    return {
        count.currency_id: count.counted
        for count in last.counts.filter(kind=CashCount.Kind.CLOSING)
    }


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
    """Open the cash box for today with what is counted in it, in each currency.

    What is expected is what the last session closed with. A difference is kept
    with its explanation, and the box opens all the same: the cash is there.
    """
    policy.require_treasury(actor, keep=True)
    today = timezone.localdate()
    held = CashSession.objects.filter(status=CashSession.Status.OPEN).first()
    if held is not None:
        _refuse_held(held, today)
    if CashSession.objects.filter(business_date=today).exists():
        raise Conflict(
            "SESSION_DAY_CLOSED",
            f"جلسة يوم {today.isoformat()} أُقفلت، ولا تُفتح للمرة الثانية.",
            business_date=today.isoformat(),
        )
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
            _refuse_held(held, today)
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
        summary=f"فتح خزينة يوم {today.isoformat()}",
        target=session,
        data={"business_date": today.isoformat(), "counts": _as_text(written)},
    )
    return session


def _refuse_held(held: CashSession, today: date) -> None:
    if held.business_date == today:
        raise Conflict(
            "SESSION_ALREADY_OPEN",
            "خزينة اليوم مفتوحة من قبل.",
            session_id=held.pk,
            business_date=held.business_date.isoformat(),
        )
    raise InvalidState(
        "PREVIOUS_SESSION_OPEN",
        f"جلسة يوم {held.business_date.isoformat()} لم تُقفل. تُجرد وتُقفل قبل فتح غيرها.",
        session_id=held.pk,
        business_date=held.business_date.isoformat(),
    )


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
            f"جلسة يوم {session.business_date.isoformat()} مقفلة من قبل.",
            status=session.status,
        )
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
        summary=f"أقفل خزينة يوم {session.business_date.isoformat()}",
        target=session,
        data={"business_date": session.business_date.isoformat(), "counts": _as_text(written)},
    )
    return session


# For collecting commands, inside their own transaction.


def lock_todays_session() -> CashSession:
    """Today's open session, locked until the calling transaction ends.

    Locked so a closing waits for the cash being taken, and cash taken after a
    closing finds the session closed.
    """
    today = timezone.localdate()
    session = CashSession.objects.select_for_update().filter(status=CashSession.Status.OPEN).first()
    if session is None or session.business_date != today:
        raise InvalidState(
            "NO_OPEN_SESSION",
            "الخزينة غير مفتوحة اليوم. يفتحها المدير المالي أو من له صلاحية الخزينة."
            if session is None
            else f"جلسة يوم {session.business_date.isoformat()} لم تُقفل، وخزينة اليوم لم تُفتح.",
        )
    return session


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
) -> MoneyMovement:
    """Write one cash amount into or out of the box, against the document it belongs to."""
    if not session.is_open:
        raise InvalidState("NO_OPEN_SESSION", "جلسة الخزينة مقفلة.")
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
        business_date=session.business_date,
        session=session,
        created_by=actor,
    )
