"""What holds of an amount turned into another currency, whatever the amount and the rate.

The examples are drawn at random by hypothesis: a rule that holds for 600 and 2,500 and
fails for 0.07 and 2,438.5 is found here. Whether `paying` asks for the *least* amount is
not asserted: it does not when the paying currency is the finer one, which waits on the
rounding policy (review finding F-018).
"""

from decimal import Decimal

from hypothesis import given
from hypothesis import strategies as st

from apps.treasury.models import ExchangeRate
from apps.treasury.services import paying, worth

CENT = Decimal("0.01")
HALF = Decimal("0.005")
AMOUNTS = st.decimals(min_value=CENT, max_value=Decimal("999999999.99"), places=2)
RATES = st.decimals(min_value=Decimal("0.000001"), max_value=Decimal("99999.999999"), places=6)
# The two ways a pair is read: the base and the priced currency, each turned into the other.
PAIRS = st.sampled_from([("USD", "SDG"), ("SDG", "USD")])


def approved(rate: Decimal) -> ExchangeRate:
    """A rate of the dollar against the pound, as approved but not written anywhere."""
    return ExchangeRate(currency_id="USD", rate=rate)


def exact(amount: Decimal, currency: str, rate: Decimal) -> Decimal:
    return amount * rate if currency == "USD" else amount / rate


@given(amount=AMOUNTS, currency=st.sampled_from(["SDG", "USD"]))
def test_an_amount_in_its_own_currency_is_itself(amount: Decimal, currency: str) -> None:
    assert worth(amount, currency, currency, None) == amount
    assert paying(amount, currency, currency, None) == amount


@given(amount=AMOUNTS, rate=RATES, pair=PAIRS)
def test_what_an_amount_is_worth_is_within_half_a_cent_of_the_exact_figure(
    amount: Decimal, rate: Decimal, pair: tuple[str, str]
) -> None:
    currency, into = pair

    found = worth(amount, currency, into, approved(rate))

    assert found == found.quantize(CENT)
    # Half up: never more than half a cent over, and less than half a cent under.
    assert -HALF < found - exact(amount, currency, rate) <= HALF


@given(amount=AMOUNTS, rate=RATES, pair=PAIRS)
def test_what_is_asked_for_in_another_currency_never_falls_short_of_the_amount(
    amount: Decimal, rate: Decimal, pair: tuple[str, str]
) -> None:
    into, currency = pair

    asked = paying(amount, into, currency, approved(rate))

    assert asked == asked.quantize(CENT)
    assert worth(asked, currency, into, approved(rate)) >= amount


@given(amount=AMOUNTS, rate=RATES, pair=PAIRS)
def test_what_is_asked_for_is_less_than_a_cent_over_the_exact_figure(
    amount: Decimal, rate: Decimal, pair: tuple[str, str]
) -> None:
    """Unless a cent of the paying currency is worth more than a cent of the amount's."""
    into, currency = pair

    asked = paying(amount, into, currency, approved(rate))

    over = asked - exact(amount, into, rate)
    # One more cent is asked for while the worth, rounded, still falls short; each cent
    # is worth `per_cent` cents of the amount's currency, so half a cent is made up in
    # at most this many steps.
    per_cent = exact(CENT, currency, rate) / CENT
    assert over < CENT * max(Decimal(1), Decimal(1) / per_cent)


@given(low=AMOUNTS, high=AMOUNTS, rate=RATES, pair=PAIRS)
def test_more_money_is_never_worth_less_and_never_asks_for_less(
    low: Decimal, high: Decimal, rate: Decimal, pair: tuple[str, str]
) -> None:
    low, high = sorted((low, high))
    currency, into = pair

    assert worth(low, currency, into, approved(rate)) <= worth(high, currency, into, approved(rate))
    assert paying(low, into, currency, approved(rate)) <= paying(
        high, into, currency, approved(rate)
    )
