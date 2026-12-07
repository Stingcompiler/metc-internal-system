from datetime import date, timedelta
from decimal import Decimal
from typing import Any

import pytest
from django.utils import timezone

from apps.access.models import Role
from apps.college.models import Department
from apps.identity.models import User
from apps.treasury import services
from apps.treasury.models import CashCount, CashSession, DocumentKind, MoneyMovement
from conftest import Assign, MakeUser


@pytest.fixture
def keeper(make_user: MakeUser, assign: Assign) -> User:
    user = make_user("أمين الخزينة")
    assign(user, Role.TREASURY_OPERATOR)
    return user


@pytest.fixture
def finance_manager(make_user: MakeUser, assign: Assign) -> User:
    user = make_user("المدير المالي")
    assign(user, Role.FINANCE_MANAGER)
    return user


@pytest.fixture
def accountant(make_user: MakeUser, assign: Assign, it_department: Department) -> User:
    user = make_user("محاسب تقانة المعلومات")
    assign(user, Role.ACCOUNTANT, it_department)
    return user


@pytest.fixture
def registrar(make_user: MakeUser, assign: Assign, it_department: Department) -> User:
    user = make_user("مسجل تقانة المعلومات")
    assign(user, Role.REGISTRAR, it_department)
    return user


def counts(
    sdg: str = "0.00", usd: str = "0.00", *, why_sdg: str = "", why_usd: str = ""
) -> list[services.Count]:
    return [
        services.Count("SDG", Decimal(sdg), why_sdg),
        services.Count("USD", Decimal(usd), why_usd),
    ]


def open_today(actor: User, sdg: str = "0.00", usd: str = "0.00", **why: str) -> CashSession:
    """Open today's box. An explanation is passed as why_sdg or why_usd."""
    return services.open_session(actor=actor, counts=counts(sdg, usd, **why))


def past_day(actor: User, days_ago: int, closing: dict[str, str], **changes: Any) -> CashSession:
    """A session of an earlier day, written straight to the tables, closed with these counts."""
    day: date = timezone.localdate() - timedelta(days=days_ago)
    session = CashSession.objects.create(business_date=day, opened_by=actor)
    for currency, counted in closing.items():
        CashCount.objects.create(
            session=session,
            currency_id=currency,
            kind="opening",
            counted=counted,
            expected=counted,
            difference="0.00",
        )
    if changes.get("left_open"):
        return session
    for currency, counted in closing.items():
        CashCount.objects.create(
            session=session,
            currency_id=currency,
            kind="closing",
            counted=counted,
            expected=counted,
            difference="0.00",
        )
    CashSession.objects.filter(pk=session.pk).update(
        status="closed", closed_by=actor, closed_at=timezone.now()
    )
    session.refresh_from_db()
    return session


def stand_in(*documents: Any) -> None:
    """Lets a test's stand-in for a document into the ledger.

    The ledger takes rows only for the kinds of document that move money
    (`DocumentKind`), each with its own check against its document. A test of the box
    alone has no receipt to write against, so it names what it uses instead, a model or
    a kind's code, and that kind is known for the length of the test.
    """
    codes = [doc if isinstance(doc, str) else doc._meta.label_lower for doc in documents]
    DocumentKind.objects.bulk_create(
        [DocumentKind(code=code) for code in codes], ignore_conflicts=True
    )


def take(
    actor: User, session: CashSession, currency: str, amount: str, direction: str = "in"
) -> MoneyMovement:
    """Cash in or out, against the session itself standing in for a receipt."""
    stand_in(session)
    return services.take_cash(
        actor=actor,
        session=session,
        document=session,
        currency=currency,
        amount=Decimal(amount),
        direction=direction,
    )
