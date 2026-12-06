"""What holds of every collection, whatever is handed over and whatever the rate.

Each example pays one permit in cash, part in its own currency and the rest in the other
at a rate drawn at random, with more than is owed as often as not. Whether the command
takes the money or refuses it, the books must agree with themselves: no piastre is made
and none is lost between the parts, the change, the allocations and the box.
"""

from decimal import Decimal

import pytest
from django.db import transaction
from hypothesis import HealthCheck, assume, event, given, settings
from hypothesis import strategies as st

from apps.fees.models import Charge
from apps.identity.models import User
from apps.kernel.errors import DomainError
from apps.payments import services
from apps.payments.models import Allocation, Receipt, ReceiptChange
from apps.payments.tests.conftest import collect
from apps.payments.tests.test_collect_other_currency import (  # noqa: F401 - fixture
    checked,
    nothing_written,
    pounds_permit,
    receipt_movements,
)
from apps.permits.models import Permit
from apps.treasury import services as treasury
from apps.treasury.tests.conftest import open_today

D = Decimal
CENT = D("0.01")
ZERO = D("0.00")
# A dollar from a tenth of a pound to a hundred thousand, to six places as rates are kept.
RATES = st.decimals(min_value=D("0.1"), max_value=D("100000"), places=6)
# How much of the permit is paid in its own currency, in hundredths of the whole.
SHARES = st.integers(min_value=0, max_value=100)
# What is handed over beyond the permit, in cents of the other currency.
EXTRAS = st.integers(min_value=0, max_value=500_000)
CHANGE_IN = st.sampled_from([None, "SDG", "USD"])
# Whether the box holds enough to hand change back from, or nothing at all.
STOCKED = st.booleans()


def other(currency: str) -> str:
    return "USD" if currency == "SDG" else "SDG"


def open_box(keeper: User, stocked: bool) -> None:
    if stocked:
        open_today(keeper, sdg="900000000.00", usd="900000.00", why_sdg="عهدة", why_usd="عهدة")
    else:
        open_today(keeper)


def pay(
    accountant: User,
    finance_manager: User,
    permit: Permit,
    rate: D,
    share: int,
    extra: int,
    change_in: str | None,
) -> None:
    """One collection and what it must leave behind, undone afterwards."""
    own, foreign = permit.currency_id, other(permit.currency_id)
    approved = treasury.set_rate(actor=finance_manager, currency="USD", rate=rate)
    in_own = (permit.total * share / 100).quantize(CENT)
    rest = permit.total - in_own
    in_foreign = (
        treasury.paying(rest, own, foreign, approved) + extra * CENT if rest or extra else ZERO
    )
    # A part worth nothing in the permit's currency is left out: the command lets it through
    # to the database's check instead of refusing it (review finding F-019).
    assume(in_foreign == 0 or treasury.worth(in_foreign, foreign, own, approved) > 0)
    parts = [
        services.Part("cash", currency, amount)
        for currency, amount in ((own, in_own), (foreign, in_foreign))
        if amount > 0
    ]
    paid_before = {
        line.charge_id: Charge.objects.get(pk=line.charge_id).paid for line in permit.lines.all()
    }

    try:
        receipt = collect(
            accountant, permit, parts=parts, rate_id=approved.pk, change_currency=change_in
        )
    except DomainError as refusal:
        # Refused whole: change too small to hand back, or more than the box holds.
        event(f"refused: {refusal.code}")
        nothing_written(permit)
        return
    checked()
    event("collected")

    # Rule 3: what the parts are worth, less the change and the credit, is the permit.
    worths = [
        part.amount if part.equivalent is None else part.equivalent for part in receipt.parts.all()
    ]
    change = ReceiptChange.objects.filter(receipt=receipt).first()
    back = change.equivalent if change else ZERO
    assert sum(worths, ZERO) - back - receipt.credited == permit.total == receipt.total
    assert receipt.credited == ZERO  # cash over a permit is handed back, never kept as credit
    # Every part in the other currency is worth what the rate in force says, to the cent.
    for part in receipt.parts.all():
        if part.currency_id != own:
            assert part.rate_value == approved.rate
            assert part.equivalent == treasury.worth(part.amount, foreign, own, approved)
    # The receipt is allocated as the permit's lines say, and each charge is paid by its line.
    lines = {line.charge_id: line.amount for line in permit.lines.all()}
    allocated = {row.charge_id: row.amount for row in Allocation.objects.filter(receipt=receipt)}
    assert allocated == lines
    assert sum(allocated.values(), ZERO) == permit.total
    for charge_id, amount in lines.items():
        assert Charge.objects.get(pk=charge_id).paid == paid_before[charge_id] + amount
    # The box takes in each part as handed over and gives back the change, and nothing else.
    moved = receipt_movements(receipt)
    assert sorted(row for row in moved if row[1] == "in") == sorted(
        ("cash", "in", part.currency, part.amount) for part in parts
    )
    assert [row for row in moved if row[1] == "out"] == (
        [("cash", "out", change.currency_id, change.amount)] if change else []
    )
    if change:
        event(f"change in {change.currency_id}")
        assert change.amount > 0
        # What is handed back is what was over. In the permit's own currency, to the cent.
        over = sum(worths, ZERO) - permit.total
        assert change.equivalent == over
        if change.currency_id == own:
            assert change.amount == over
        elif in_own == 0:
            # All paid in the other currency: what is kept is what the permit asks for in it.
            assert in_foreign - change.amount == treasury.paying(
                permit.total, own, foreign, approved
            )
        else:
            # A mix: what was over, at the rate, to within half a cent of the change's currency.
            exact = over / approved.rate if foreign == "USD" else over * approved.rate
            assert abs(change.amount - exact) <= CENT / 2
        assert change.currency_id == (change_in or "SDG")
    assert Receipt.objects.count() == 1


@pytest.mark.django_db
@settings(
    max_examples=60, deadline=None, suppress_health_check=[HealthCheck.function_scoped_fixture]
)
@given(rate=RATES, share=SHARES, extra=EXTRAS, change_in=CHANGE_IN, stocked=STOCKED)
def test_a_dollar_permit_paid_in_any_mix_of_cash_leaves_the_books_agreeing(
    accountant: User,
    finance_manager: User,
    keeper: User,
    permit: Permit,
    rate: D,
    share: int,
    extra: int,
    change_in: str | None,
    stocked: bool,
) -> None:
    with transaction.atomic():
        open_box(keeper, stocked)
        pay(accountant, finance_manager, permit, rate, share, extra, change_in)
        transaction.set_rollback(True)


@pytest.mark.django_db
@settings(
    max_examples=60, deadline=None, suppress_health_check=[HealthCheck.function_scoped_fixture]
)
@given(rate=RATES, share=SHARES, extra=EXTRAS, change_in=CHANGE_IN, stocked=STOCKED)
def test_a_pound_permit_paid_in_any_mix_of_cash_leaves_the_books_agreeing(
    accountant: User,
    finance_manager: User,
    keeper: User,
    pounds_permit: Permit,  # noqa: F811
    rate: D,
    share: int,
    extra: int,
    change_in: str | None,
    stocked: bool,
) -> None:
    with transaction.atomic():
        open_box(keeper, stocked)
        pay(accountant, finance_manager, pounds_permit, rate, share, extra, change_in)
        transaction.set_rollback(True)
