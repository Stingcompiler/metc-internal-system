"""A paper found after the box of its day was counted.

Review of 2026-12-29, finding 04, and the developer's decision of that day: the box was
counted and closed with 350 over, explained as "from the paper book", and the paper was
then refused because its day was closed. Its cash is in that count. The paper is posted
against what the count found over: no cash comes in again, no permit is collected in a
box already counted, and the money is credit held until the finance manager decides it.
With nothing over to cover it the paper is refused as before.
"""

from decimal import Decimal
from typing import Any

import pytest
from django.utils import timezone

from apps.audit.models import AuditEvent
from apps.college.models import Term
from apps.fees import services as fees
from apps.identity.models import User
from apps.kernel.errors import InvalidState, NotAllowed
from apps.payments import services
from apps.payments.models import EmergencyReceipt
from apps.payments.tests.test_emergency import (
    KEY,
    OTHER_KEY,
    db_refuses,
    held,
    its_cash,
    left_open,
    post,
    refused,
)
from apps.permits.models import Permit
from apps.permits.tests.conftest import issue
from apps.students.models import Enrollment
from apps.treasury import services as treasury
from apps.treasury.models import CashCount, CashSession, MoneyMovement
from apps.treasury.tests.conftest import counts, open_today
from conftest import ClientFor

D = Decimal
THIRD_KEY = "paper-attempt-key-0003"


def counted_and_closed(keeper: User, usd: str = "350.00", sdg: str = "0.00") -> CashSession:
    """Today's box, opened empty and closed by hand with this much found over."""
    box = open_today(keeper)
    why = {
        "why_usd": "من دفتر الطوارئ" if D(usd) else "",
        "why_sdg": "من دفتر الطوارئ" if D(sdg) else "",
    }
    return treasury.close_session(
        actor=keeper, session_id=box.pk, counts=counts(sdg=sdg, usd=usd, **why)
    )


def closing(box: CashSession, currency: str = "USD") -> CashCount:
    return CashCount.objects.get(session=box, kind="closing", currency_id=currency)


@pytest.fixture
def permit(registrar: User, registered: Enrollment, first_term: Term) -> Permit:
    """A permit for the first term's 50 registration and 300 tuition, in dollars."""
    return issue(registrar, registered, first_term)


# The review's case.


@pytest.mark.django_db
def test_a_paper_found_after_the_count_is_credit_held_against_what_the_count_found_over(
    keeper: User,
    accountant: User,
    finance_manager: User,
    registered: Enrollment,
    permit: Permit,
) -> None:
    box = counted_and_closed(keeper)

    late = post(accountant, written_permit=permit.number)

    # Posted, for its student, against the count that found its cash: no cash comes in again.
    assert (late.outcome, late.reason) == ("credited", "AFTER_COUNT")
    assert (late.session, late.counted_in) == (box, closing(box))
    assert late.receipt is None
    assert not MoneyMovement.objects.exists()
    # A box already counted takes no receipt: the permit stands, and the credit is held.
    permit.refresh_from_db()
    assert permit.status == Permit.Status.ISSUED
    assert (fees.credit_held(registered), fees.credit_available(registered)) == (
        D("350.00"),
        D("0.00"),
    )
    event = AuditEvent.objects.get(action=services.POST_EMERGENCY)
    assert (event.data["counted_in"], event.data["counted_session_id"]) == (
        closing(box).pk,
        box.pk,
    )
    assert "في زيادة جرد" in event.summary

    # The cash is where the count left it: the next opening expects it, and finds it.
    again = treasury.open_session(actor=keeper, counts=counts(usd="350.00"))
    opening = CashCount.objects.get(session=again, kind="opening", currency_id="USD")
    assert (opening.expected, opening.difference) == (D("350.00"), D("0.00"))

    # The finance manager decides it, as any credit a paper brought.
    services.decide_emergency_credit(
        actor=finance_manager,
        emergency_id=late.pk,
        outcome="released",
        note="طابقتُ الورقة بتفسير فرق الجرد",
        attempt_key="paper-decision-key-0001",
    )
    assert fees.credit_available(registered) == D("350.00")


@pytest.mark.django_db
def test_sent_again_with_its_key_it_is_the_same_paper_and_only_a_collector_posts_it(
    keeper: User, accountant: User, registrar: User, permit: Permit
) -> None:
    counted_and_closed(keeper)

    first = post(accountant, written_permit=permit.number)
    again = post(accountant, written_permit=permit.number)

    assert again.pk == first.pk
    assert EmergencyReceipt.objects.count() == 1
    assert (
        refused(
            NotAllowed, lambda: post(registrar, OTHER_KEY, paper_number="B-0002", written_name="x")
        ).code
        == "ROLE_REQUIRED"
    )


# What the count found over is what covers it, and no more.


@pytest.mark.django_db
def test_papers_set_against_one_count_never_add_up_to_more_than_it_found_over(
    keeper: User, accountant: User
) -> None:
    box = counted_and_closed(keeper, usd="500.00")

    first = post(accountant, written_name="منى")
    short = refused(
        InvalidState,
        lambda: post(accountant, OTHER_KEY, paper_number="B-0002", written_name="خالد"),
    )
    rest = post(
        accountant, THIRD_KEY, paper_number="B-0003", amount=D("150.00"), written_name="خالد"
    )
    none_left = refused(
        InvalidState,
        lambda: post(
            accountant,
            "paper-attempt-key-0004",
            paper_number="B-0004",
            amount=D("0.01"),
            written_name="سارة",
        ),
    )

    # A paper naming no one is held all the same, with its cash in the count.
    assert (first.outcome, first.reason, first.counted_in) == (
        "held",
        "STUDENT_UNKNOWN",
        closing(box),
    )
    assert rest.counted_in == closing(box)
    assert (short.code, short.state["surplus_left"]) == ("SESSION_CLOSED_ON_DAY", "150.00")
    assert "150.00 USD" in short.message
    # With nothing left over it is refused as it always was, word for word.
    assert none_left.state == {
        "day": box.business_date.isoformat(),
        "session_id": box.pk,
        "closed_automatically": False,
    }
    assert services.set_against(closing(box)) == D("500.00")
    assert not MoneyMovement.objects.exists()


@pytest.mark.django_db
@pytest.mark.parametrize(
    ("usd", "sdg"),
    [("0.00", "0.00"), ("0.00", "350.00")],
    ids=["counted even", "over in another currency"],
)
def test_with_nothing_over_in_its_currency_the_paper_is_refused_as_before(
    keeper: User, accountant: User, usd: str, sdg: str
) -> None:
    box = counted_and_closed(keeper, usd=usd, sdg=sdg)

    error = refused(InvalidState, lambda: post(accountant, written_name="منى"))

    assert error.code == "SESSION_CLOSED_ON_DAY"
    assert error.state == {
        "day": box.business_date.isoformat(),
        "session_id": box.pk,
        "closed_automatically": False,
    }
    assert not EmergencyReceipt.objects.exists()


@pytest.mark.django_db
def test_a_count_that_found_the_box_short_covers_no_paper(keeper: User, accountant: User) -> None:
    box = open_today(keeper, usd="100.00", why_usd="عهدة")
    treasury.close_session(
        actor=keeper, session_id=box.pk, counts=counts(usd="40.00", why_usd="نقص لم يُعرف سببه")
    )

    error = refused(InvalidState, lambda: post(accountant, amount=D("10.00"), written_name="منى"))

    assert (error.code, "surplus_left" in error.state) == ("SESSION_CLOSED_ON_DAY", False)


# Which count it is.


@pytest.mark.django_db
def test_when_the_box_was_opened_again_the_same_day_the_paper_is_set_against_the_first_count(
    keeper: User, accountant: User
) -> None:
    """The paper carries a day and no hour. The box open now is not touched: the cash is
    in the count that closed the first one."""
    first = counted_and_closed(keeper)
    second = treasury.open_session(actor=keeper, counts=counts(usd="350.00"))

    late = post(accountant, written_name="منى")

    assert (late.session, late.counted_in) == (first, closing(first))
    assert not MoneyMovement.objects.filter(session=second).exists()
    assert treasury.cash_on_hand(CashSession.objects.get(pk=second.pk), "USD") == D("350.00")


@pytest.mark.django_db
def test_a_box_that_closed_on_its_own_was_counted_by_the_opening_after_it(
    keeper: User, accountant: User
) -> None:
    """Nobody counted it at its end. The next opening did, against the ledger without this
    paper, and found its cash over."""
    ran_out = left_open(keeper)
    treasury.close_run_out()
    again = treasury.open_session(
        actor=keeper, counts=counts(usd="350.00", why_usd="وُجدت في الدرج من دفتر الطوارئ")
    )
    found = CashCount.objects.get(session=again, kind="opening", currency_id="USD")

    late = post(accountant, business_date=ran_out.business_date, written_name="منى")

    assert (late.session, late.counted_in) == (ran_out, found)
    assert not MoneyMovement.objects.exists()
    assert treasury.cash_on_hand(CashSession.objects.get(pk=again.pk), "USD") == D("350.00")


@pytest.mark.django_db
def test_a_box_that_still_takes_its_papers_takes_this_one_as_cash(
    keeper: User, accountant: User
) -> None:
    box = open_today(keeper)

    posted = post(accountant, written_name="منى")

    assert (posted.session, posted.counted_in) == (box, None)
    assert MoneyMovement.objects.filter(session=box).count() == 1


# What the database keeps of it.


@pytest.mark.django_db
def test_the_database_keeps_a_counted_paper_out_of_the_box_and_within_its_count(
    keeper: User, accountant: User, registered: Enrollment
) -> None:
    box = counted_and_closed(keeper, usd="350.00", sdg="10.00")
    over = closing(box)
    late: dict[str, Any] = {"amount": D("350.00"), "counted_in": over}

    # With no cash movement of its own it holds: the count is where its cash is.
    assert not db_refuses(lambda: held(accountant, box, **late))
    # Its cash does not come in a second time: the closed box takes no movement, and the
    # paper's own check would refuse one too.
    assert db_refuses(
        lambda: its_cash(accountant, EmergencyReceipt.objects.get(paper_number="B-0099"), "350.00")
    )
    # Not more than the count found over, not another currency's count, not the opening
    # count of its own box.
    assert db_refuses(
        lambda: held(accountant, box, amount=D("0.01"), counted_in=over, paper_number="B-0101")
    )
    assert db_refuses(
        lambda: held(
            accountant, box, amount=D("5.00"), counted_in=closing(box, "SDG"), paper_number="B-0102"
        )
    )
    assert db_refuses(
        lambda: held(
            accountant,
            box,
            amount=D("5.00"),
            currency_id="SDG",
            counted_in=CashCount.objects.get(session=box, kind="opening", currency_id="SDG"),
            paper_number="B-0103",
        )
    )
    assert not db_refuses(
        lambda: held(
            accountant,
            box,
            amount=D("5.00"),
            currency_id="SDG",
            counted_in=closing(box, "SDG"),
            paper_number="B-0104",
        )
    )
    assert EmergencyReceipt.objects.count() == 2


@pytest.mark.django_db
def test_the_database_sets_no_paper_against_a_count_while_its_box_is_open(
    keeper: User, accountant: User
) -> None:
    box = open_today(keeper, usd="20.00", why_usd="عهدة")
    opening = CashCount.objects.get(session=box, kind="opening", currency_id="USD")

    assert db_refuses(lambda: held(accountant, box, counted_in=opening))


# Over HTTP.


@pytest.mark.django_db
def test_over_http_the_paper_says_which_count_found_its_cash(
    keeper: User, accountant: User, client_for: ClientFor
) -> None:
    box = counted_and_closed(keeper)
    client = client_for(accountant)
    sent = {
        "paper_number": "B-0001",
        "business_date": timezone.localdate().isoformat(),
        "currency": "USD",
        "amount": "350.00",
        "written_name": "منى",
        "attempt_key": KEY,
    }

    posted = client.post("/api/v1/payments/emergency-receipts/", sent, format="json")

    assert posted.status_code == 201, posted.content
    assert posted.json()["counted_in"] == {
        "session_id": box.pk,
        "opened_on": box.business_date.isoformat(),
        "kind": "closing",
        "kind_label": "إقفال",
        "difference": "350.00",
        "explanation": "من دفتر الطوارئ",
    }
    shown = client.get(f"/api/v1/payments/emergency-receipts/{posted.json()['id']}/").json()
    assert shown["counted_in"]["session_id"] == box.pk
    # And a paper whose cash came into the box names no count.
    again = sent | {"paper_number": "B-0002", "attempt_key": OTHER_KEY}
    refused_again = client.post("/api/v1/payments/emergency-receipts/", again, format="json")
    assert (refused_again.status_code, refused_again.json()["code"]) == (
        409,
        "SESSION_CLOSED_ON_DAY",
    )
