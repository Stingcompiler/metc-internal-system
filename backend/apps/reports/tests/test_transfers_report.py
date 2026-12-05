"""Reconciliation and transfers (plan §7, finance): the money moved between the college's own
accounts on the days, from the box into the banks, between two accounts, from a bank into the
box, and what the banks charged, each currency apart; and every bank account with its balance
today and its last match with the bank's statement. A document is matched once every bank
account it touched is reconciled through the day it touched it."""

from decimal import Decimal
from typing import Any

import pytest
from django.utils import timezone

from apps.identity.models import User
from apps.kernel.errors import NotAllowed
from apps.reports import services
from apps.treasury import services as treasury
from apps.treasury.models import BankAccount, BankWithdrawal, MoneyMovement, Transfer
from apps.treasury.tests.conftest import keeper, open_today, past_day  # noqa: F401 - a fixture
from apps.treasury.tests.test_reconciliation import (
    account,
    checked,
    days_ago,
    reconcile,
    sent_earlier,
)
from conftest import ClientFor

D = Decimal
REPORT = "/api/v1/reports/transfers/"
LIST = "/api/v1/reports/transfers/list/"


def dollar_account(actor: User) -> BankAccount:
    return treasury.open_bank_account(
        actor=actor,
        new=treasury.NewBankAccount(
            bank_name="بنك الادخار",
            account_name="حساب الدولار",
            account_no="0099887766",
            currency="USD",
            opening_balance=D("0.00"),
            opening_date=days_ago(10),
            opening_reference="",
        ),
        attempt_key="bank-account-key-dollars",
    )


def deposited_earlier(actor: User, target: BankAccount, day: int) -> Transfer:
    """100,000 pounds from the box of an earlier day into the account, which the bank entered
    the same day, written straight to the tables with its two rows."""
    session = past_day(actor, day, {"SDG": "100000.00"}, left_open=True)
    moved = Transfer.objects.create(
        kind="deposit",
        session=session,
        business_date=days_ago(day),
        to_account=target,
        currency_id="SDG",
        amount=D("100000.00"),
        reference="إيداع سابق",
        bank_date=days_ago(day),
        created_by=actor,
    )
    for kind, direction in (("cash", "out"), ("bank", "in")):
        MoneyMovement.objects.create(
            document_type="treasury.transfer",
            document_id=moved.pk,
            account_kind=kind,
            session=session if kind == "cash" else None,
            bank_account=target if kind == "bank" else None,
            currency_id="SDG",
            direction=direction,
            amount=D("100000.00"),
            business_date=days_ago(day),
            created_by=actor,
        )
    checked()
    return moved


@pytest.fixture
def moved(finance_manager: User, keeper: User) -> dict[str, Any]:  # noqa: F811
    """Five days ago 200,000 pounds left the fees account for the running one, which the bank
    entered two days later; both sides are reconciled through those days, the running account
    with a difference. Today the box deposits 100,000 pounds and 40 dollars, 30,000 pounds go
    from the fees account to the running one at a fee of 500, and 50,000 are drawn from the
    running account into the box."""
    fees = account(finance_manager, "0011223344", opening="1000000.00", name="حساب الرسوم")
    running = account(finance_manager, "0055667788", name="حساب التشغيل")
    dollars = dollar_account(finance_manager)
    earlier = sent_earlier(finance_manager, fees, running, left=5, entered=3)
    reconcile(finance_manager, fees, statement_date=days_ago(4), bank_balance=D("800000.00"))
    reconcile(
        finance_manager,
        running,
        key="reconcile-key-0002",
        statement_date=days_ago(3),
        bank_balance=D("199000.00"),
        explanation="عمولة لم تُسجَّل",
    )

    open_today(keeper, sdg="500000.00", usd="100.00", why_sdg="عهدة", why_usd="عهدة")
    deposited = treasury.deposit(
        actor=keeper,
        new=treasury.NewDeposit(
            bank_account_id=fees.pk, currency="SDG", amount=D("100000.00"), reference="إيداع 1"
        ),
        attempt_key="deposit-key-0001",
    )
    treasury.deposit(
        actor=keeper,
        new=treasury.NewDeposit(
            bank_account_id=dollars.pk, currency="USD", amount=D("40.00"), reference="إيداع 2"
        ),
        attempt_key="deposit-key-0002",
    )
    between = treasury.move_between_accounts(
        actor=finance_manager,
        new=treasury.NewAccountTransfer(
            from_account_id=fees.pk,
            to_account_id=running.pk,
            amount=D("30000.00"),
            reference="تحويل 3",
            fee_amount=D("500.00"),
            fee_side="from",
        ),
        attempt_key="between-key-0001",
    )
    drawn = treasury.withdraw(
        actor=keeper,
        new=treasury.NewWithdrawal(
            bank_account_id=running.pk,
            amount=D("50000.00"),
            reference="شيك 4",
            approval_reference="ع/٢٠٢٦/٤١",
        ),
        attempt_key="withdraw-key-0001",
    )
    return {
        "fees": fees,
        "running": running,
        "dollars": dollars,
        "earlier": earlier,
        "deposited": deposited,
        "between": between,
        "drawn": drawn,
    }


def counts(found: list[services.MovedCount]) -> list[tuple[Any, ...]]:
    return [(row.kind, row.currency, row.count, row.amount, row.unreconciled) for row in found]


@pytest.mark.django_db
def test_the_days_moves_by_kind_in_each_currency_and_how_many_the_bank_has_not_matched(
    finance_manager: User, moved: dict[str, Any]
) -> None:
    found = services.transfers(finance_manager, since=days_ago(10), until=timezone.localdate())

    assert counts(found.moved) == [
        ("deposit", "SDG", 1, D("100000.00"), 1),
        # The earlier transfer is matched on both sides; today's is not.
        ("between", "SDG", 2, D("230000.00"), 1),
        ("withdrawal", "SDG", 1, D("50000.00"), 1),
        ("fee", "SDG", 1, D("500.00"), 1),
        ("deposit", "USD", 1, D("40.00"), 1),
    ]
    assert [row.kind_label for row in found.moved[:4]] == [
        "إيداع من الخزينة في البنك",
        "تحويل بين حسابين",
        "سحب من البنك إلى الخزينة",
        "عمولة بنكية",
    ]
    # Only today's.
    today = services.transfers(
        finance_manager, since=timezone.localdate(), until=timezone.localdate()
    )
    assert [(row.kind, row.count, row.unreconciled) for row in today.moved][:2] == [
        ("deposit", 1, 1),
        ("between", 1, 1),
    ]
    before = services.transfers(finance_manager, since=days_ago(10), until=days_ago(1))
    assert counts(before.moved) == [("between", "SDG", 1, D("200000.00"), 0)]


@pytest.mark.django_db
def test_each_account_with_its_balance_and_its_last_match_with_the_bank(
    finance_manager: User, moved: dict[str, Any]
) -> None:
    found = services.transfers(finance_manager, since=days_ago(10), until=timezone.localdate())

    assert [
        (
            row.account.pk,
            row.balance,
            row.reconciled_through,
            row.bank_balance,
            row.ledger_balance,
            row.difference,
            row.explanation,
            row.unreconciled_rows,
        )
        for row in found.accounts
    ] == [
        # Pounds first, by bank and then account name.
        (
            moved["running"].pk,
            D("180000.00"),
            days_ago(3),
            D("199000.00"),
            D("200000.00"),
            D("-1000.00"),
            "عمولة لم تُسجَّل",
            2,
        ),
        (
            moved["fees"].pk,
            D("869500.00"),
            days_ago(4),
            D("800000.00"),
            D("800000.00"),
            D("0.00"),
            "",
            3,
        ),
        (moved["dollars"].pk, D("40.00"), None, None, None, None, "", 1),
    ]


@pytest.mark.django_db
def test_the_documents_behind_a_number_in_the_order_they_were_made(
    finance_manager: User, moved: dict[str, Any]
) -> None:
    every = services.moved_money(finance_manager, since=days_ago(10), until=timezone.localdate())
    assert [(one.kind, one.id) for one in every] == [
        ("between", moved["earlier"].pk),
        ("deposit", moved["deposited"].pk),
        ("deposit", Transfer.objects.get(reference="إيداع 2").pk),
        ("between", moved["between"].pk),
        ("fee", moved["between"].fees.get().pk),
        ("withdrawal", moved["drawn"].pk),
    ]
    between = services.moved_money(
        finance_manager, since=days_ago(10), until=timezone.localdate(), kind="between"
    )
    assert [(one.id, one.reconciled) for one in between] == [
        (moved["earlier"].pk, True),
        (moved["between"].pk, False),
    ]
    waiting = services.moved_money(
        finance_manager, since=days_ago(10), until=timezone.localdate(), unreconciled=True
    )
    assert moved["earlier"].pk not in [one.id for one in waiting if one.kind == "between"]
    assert len(waiting) == 5
    dollars = services.moved_money(
        finance_manager, since=days_ago(10), until=timezone.localdate(), currency="USD"
    )
    assert [(one.kind, one.amount) for one in dollars] == [("deposit", D("40.00"))]


@pytest.mark.django_db
def test_a_document_is_matched_only_when_every_account_it_touched_is(
    finance_manager: User,
    keeper: User,  # noqa: F811
) -> None:
    fees = account(finance_manager, "0011223344", opening="1000000.00", name="حساب الرسوم")
    running = account(finance_manager, "0055667788", name="حساب التشغيل")
    earlier = sent_earlier(finance_manager, fees, running, left=5, entered=3)

    def matched() -> bool:
        [one] = services.moved_money(finance_manager, since=days_ago(10), until=days_ago(1))
        assert one.id == earlier.pk
        return one.reconciled

    # The sending side, through a day before the transfer left it.
    reconcile(finance_manager, fees, statement_date=days_ago(6), bank_balance=D("1000000.00"))
    assert matched() is False
    # The sending side alone.
    reconcile(
        finance_manager,
        fees,
        key="reconcile-key-0003",
        statement_date=days_ago(5),
        bank_balance=D("800000.00"),
    )
    assert matched() is False
    # The receiving side, through a day before the bank entered it.
    reconcile(
        finance_manager,
        running,
        key="reconcile-key-0004",
        statement_date=days_ago(4),
        bank_balance=D("0.00"),
    )
    assert matched() is False
    reconcile(
        finance_manager,
        running,
        key="reconcile-key-0002",
        statement_date=days_ago(3),
        bank_balance=D("200000.00"),
    )
    assert matched() is True
    # Each account stands at its latest match.
    found = services.transfers(finance_manager, since=days_ago(10), until=days_ago(1))
    assert [(row.account.pk, row.reconciled_through) for row in found.accounts] == [
        (running.pk, days_ago(3)),
        (fees.pk, days_ago(5)),
    ]
    # A deposit touches the receiving account alone.
    deposited = deposited_earlier(keeper, fees, day=2)
    [one] = services.moved_money(finance_manager, since=days_ago(2), until=days_ago(2))
    assert (one.kind, one.id, one.reconciled) == ("deposit", deposited.pk, False)
    reconcile(
        finance_manager,
        fees,
        key="reconcile-key-0005",
        statement_date=days_ago(2),
        bank_balance=D("900000.00"),
    )
    [one] = services.moved_money(finance_manager, since=days_ago(2), until=days_ago(2))
    assert (one.kind, one.id, one.reconciled) == ("deposit", deposited.pk, True)


@pytest.mark.django_db
def test_a_transfer_across_currencies_keeps_what_left_and_what_arrived(
    finance_manager: User,
    keeper: User,  # noqa: F811
) -> None:
    fees = account(finance_manager, "0011223344", opening="1000000.00", name="حساب الرسوم")
    dollars = dollar_account(finance_manager)
    treasury.set_rate(actor=finance_manager, currency="USD", rate=D("2500"))
    treasury.move_between_accounts(
        actor=keeper,
        new=treasury.NewAccountTransfer(
            from_account_id=fees.pk,
            to_account_id=dollars.pk,
            amount=D("250000.00"),
            reference="تحويل 7",
            received_amount=D("100.00"),
        ),
        attempt_key="between-key-0002",
    )

    [one] = services.moved_money(
        finance_manager, since=timezone.localdate(), until=timezone.localdate()
    )
    assert (one.currency, one.amount, one.received_currency, one.received_amount) == (
        "SDG",
        D("250000.00"),
        "USD",
        D("100.00"),
    )
    # Counted in the currency that left.
    found = services.transfers(
        finance_manager, since=timezone.localdate(), until=timezone.localdate()
    )
    assert counts(found.moved) == [("between", "SDG", 1, D("250000.00"), 1)]


@pytest.mark.django_db
def test_whoever_reads_the_cash_box_reads_it(
    finance_manager: User,
    keeper: User,  # noqa: F811
    accountant: User,
    registrar: User,
    moved: dict[str, Any],
) -> None:
    today = timezone.localdate()
    for user in (keeper, accountant):
        assert len(services.transfers(user, since=days_ago(10), until=today).accounts) == 3
    with pytest.raises(NotAllowed):
        services.transfers(registrar, since=days_ago(10), until=today)
    with pytest.raises(NotAllowed):
        services.moved_money(registrar, since=days_ago(10), until=today)


@pytest.mark.django_db
def test_the_report_and_its_documents_over_the_api(
    client_for: ClientFor,
    finance_manager: User,
    registrar: User,
    moved: dict[str, Any],
) -> None:
    client = client_for(finance_manager)
    since = days_ago(10).isoformat()
    body = client.get(REPORT, {"from": since}).json()

    today = timezone.localdate()
    assert (body["since"], body["until"]) == (since, today.isoformat())
    assert body["moved"][1] == {
        "kind": "between",
        "kind_label": "تحويل بين حسابين",
        "currency": "SDG",
        "count": 2,
        "amount": "230000.00",
        "unreconciled": 1,
    }
    running: BankAccount = moved["running"]
    assert body["accounts"][0] == {
        "account": {
            "id": running.pk,
            "bank_name": "بنك الخرطوم",
            "account_name": "حساب التشغيل",
            "currency": "SDG",
        },
        "is_active": True,
        "balance": "180000.00",
        "reconciled_through": days_ago(3).isoformat(),
        "bank_balance": "199000.00",
        "ledger_balance": "200000.00",
        "difference": "-1000.00",
        "explanation": "عمولة لم تُسجَّل",
        "unreconciled_rows": 2,
    }
    assert body["accounts"][2]["reconciled_through"] is None
    # Without days: from the first of the month to today.
    default = client.get(REPORT).json()
    assert (default["since"], default["until"]) == (
        today.replace(day=1).isoformat(),
        today.isoformat(),
    )

    drawn: BankWithdrawal = moved["drawn"]
    withdrawals = client.get(LIST, {"from": since, "kind": "withdrawal"}).json()
    assert withdrawals["count"] == 1
    assert withdrawals["results"][0] == {
        "kind": "withdrawal",
        "kind_label": "سحب من البنك إلى الخزينة",
        "id": drawn.pk,
        "business_date": today.isoformat(),
        "bank_date": None,
        "session": drawn.session_id,
        "from_account": {
            "id": running.pk,
            "bank_name": "بنك الخرطوم",
            "account_name": "حساب التشغيل",
            "currency": "SDG",
        },
        "to_account": None,
        "currency": "SDG",
        "amount": "50000.00",
        "received_amount": None,
        "received_currency": None,
        "reference": "شيك 4",
        "approval_reference": "ع/٢٠٢٦/٤١",
        "reconciled": False,
    }
    between = client.get(LIST, {"from": since, "kind": "between", "unreconciled": "1"}).json()
    assert [
        (one["id"], one["received_amount"], one["received_currency"]) for one in between["results"]
    ] == [(moved["between"].pk, "30000.00", "SDG")]
    deposits = client.get(LIST, {"kind": "deposit", "currency": "USD"}).json()
    assert deposits["count"] == 1
    deposit = deposits["results"][0]
    assert (deposit["from_account"], deposit["to_account"]["id"], deposit["received_amount"]) == (
        None,
        moved["dollars"].pk,
        None,
    )
    assert client.get(LIST, {"from": since, "kind": "loan"}).json()["count"] == 6
    assert client_for(registrar).get(REPORT).status_code == 403
    assert client_for(registrar).get(LIST).status_code == 403
