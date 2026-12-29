"""A deposit: cash out of today's box into a bank account of its currency, in one transaction."""

import threading
from dataclasses import replace
from datetime import date, timedelta
from decimal import Decimal
from typing import Any

import pytest
from django.db import OperationalError, connections, transaction
from django.utils import timezone

from apps.audit.models import AuditEvent
from apps.identity.models import User
from apps.kernel.errors import Conflict, DomainError, InvalidInput, InvalidState, NotAllowed
from apps.treasury import services
from apps.treasury.models import BankAccount, CashSession, MoneyMovement, Transfer
from apps.treasury.tests.conftest import open_today
from conftest import ClientFor

D = Decimal


def account(actor: User, currency: str = "SDG", number: str = "0011223344") -> BankAccount:
    """An account opened empty, so its balance is what was deposited into it."""
    return services.open_bank_account(
        actor=actor,
        new=services.NewBankAccount(
            bank_name="بنك الخرطوم",
            account_name="حساب رسوم الطلاب",
            account_no=number,
            currency=currency,
            opening_balance=D("0.00"),
            opening_date=date(2026, 11, 30),
        ),
        attempt_key=f"bank-account-key-{number}",
    )


@pytest.fixture
def pounds(finance_manager: User) -> BankAccount:
    return account(finance_manager)


@pytest.fixture
def stocked(keeper: User) -> CashSession:
    """Today's box, opened with a million pounds and a thousand dollars in it."""
    return open_today(
        keeper, sdg="1000000.00", usd="1000.00", why_sdg="رصيد للاختبار", why_usd="رصيد للاختبار"
    )


def slip(target: BankAccount, **changes: Any) -> services.NewDeposit:
    return replace(
        services.NewDeposit(
            bank_account_id=target.pk,
            currency="SDG",
            amount=D("400000.00"),
            reference="إشعار 7731",
        ),
        **changes,
    )


def deposit(
    actor: User, target: BankAccount, key: str = "deposit-key-0001", **changes: Any
) -> Transfer:
    return services.deposit(actor=actor, new=slip(target, **changes), attempt_key=key)


def refused(error: type[DomainError], actor: User, target: BankAccount, **changes: Any) -> str:
    with pytest.raises(error) as caught:
        deposit(actor, target, **changes)
    return caught.value.code


# The deposit.


@pytest.mark.django_db
def test_a_deposit_takes_cash_out_of_the_box_into_the_account(
    keeper: User, pounds: BankAccount, stocked: CashSession
) -> None:
    transfer = deposit(keeper, pounds, reference="  إشعار   7731 ", note=" نقد يوم الأربعاء ")

    today = timezone.localdate()
    assert (transfer.kind, transfer.session, transfer.business_date, transfer.to_account) == (
        "deposit",
        stocked,
        today,
        pounds,
    )
    assert (transfer.currency_id, transfer.amount, transfer.reference, transfer.note) == (
        "SDG",
        D("400000.00"),
        "إشعار 7731",
        "نقد يوم الأربعاء",
    )
    assert (transfer.bank_date, transfer.pending_reconciliation) == (today, False)
    rows = {
        (row.account_kind, row.direction): row
        for row in MoneyMovement.objects.filter(
            document_type="treasury.transfer", document_id=transfer.pk
        )
    }
    assert set(rows) == {("cash", "out"), ("bank", "in")}
    out, into = rows["cash", "out"], rows["bank", "in"]
    assert (out.session, out.currency_id, out.amount, out.business_date) == (
        stocked,
        "SDG",
        D("400000.00"),
        today,
    )
    assert (into.bank_account, into.session, into.amount, into.business_date) == (
        pounds,
        None,
        D("400000.00"),
        today,
    )
    assert services.cash_on_hand(stocked, "SDG") == D("600000.00")
    assert services.cash_on_hand(stocked, "USD") == D("1000.00")
    assert services.bank_balance(pounds) == D("400000.00")


@pytest.mark.django_db
def test_the_finance_manager_deposits_too(
    finance_manager: User, pounds: BankAccount, stocked: CashSession
) -> None:
    transfer = deposit(finance_manager, pounds)

    assert transfer.created_by == finance_manager


@pytest.mark.django_db
def test_dollars_go_into_an_account_in_dollars(
    keeper: User, finance_manager: User, stocked: CashSession
) -> None:
    dollars = account(finance_manager, "USD", "0099887766")

    transfer = deposit(keeper, dollars, currency="usd", amount=D("1000.00"))

    assert (transfer.currency_id, transfer.amount) == ("USD", D("1000.00"))
    assert services.cash_on_hand(stocked, "USD") == D("0.00")
    assert services.bank_balance(dollars) == D("1000.00")


@pytest.mark.django_db
def test_a_deposit_the_bank_enters_later_is_pending_reconciliation(
    keeper: User, pounds: BankAccount, stocked: CashSession
) -> None:
    tomorrow = timezone.localdate() + timedelta(days=1)

    transfer = deposit(keeper, pounds, bank_date=tomorrow)

    assert (transfer.bank_date, transfer.pending_reconciliation) == (tomorrow, True)
    into = MoneyMovement.objects.get(document_id=transfer.pk, account_kind="bank")
    out = MoneyMovement.objects.get(document_id=transfer.pk, account_kind="cash")
    assert (out.business_date, into.business_date) == (timezone.localdate(), tomorrow)


@pytest.mark.django_db
def test_the_bank_enters_it_two_weeks_after_the_deposit_at_the_latest(
    keeper: User, pounds: BankAccount, stocked: CashSession
) -> None:
    latest = timezone.localdate() + timedelta(days=14)

    assert deposit(keeper, pounds, bank_date=latest).bank_date == latest


@pytest.mark.django_db
@pytest.mark.parametrize("days", [-1, 15])
def test_the_bank_does_not_enter_it_before_the_deposit_or_long_after(
    keeper: User, pounds: BankAccount, stocked: CashSession, days: int
) -> None:
    when = timezone.localdate() + timedelta(days=days)

    with pytest.raises(InvalidInput) as caught:
        deposit(keeper, pounds, bank_date=when)

    assert caught.value.code == "BANK_DATE_INVALID"
    assert caught.value.state == {
        "earliest": timezone.localdate().isoformat(),
        "latest": (timezone.localdate() + timedelta(days=14)).isoformat(),
    }
    assert not Transfer.objects.exists()


# What is refused, with nothing written.


@pytest.mark.django_db
def test_no_more_than_is_in_the_box_is_deposited(
    keeper: User, pounds: BankAccount, stocked: CashSession
) -> None:
    code = refused(InvalidState, keeper, pounds, amount=D("1000000.01"))

    assert code == "CASH_SHORT"
    assert not Transfer.objects.exists()
    assert not MoneyMovement.objects.filter(document_type="treasury.transfer").exists()
    assert services.cash_on_hand(stocked, "SDG") == D("1000000.00")


@pytest.mark.django_db
def test_all_the_box_holds_in_a_currency_can_be_deposited(
    keeper: User, pounds: BankAccount, stocked: CashSession
) -> None:
    deposit(keeper, pounds, amount=D("1000000.00"))

    assert services.cash_on_hand(stocked, "SDG") == D("0.00")


@pytest.mark.django_db
def test_cash_goes_only_into_an_account_of_its_currency(
    keeper: User, pounds: BankAccount, stocked: CashSession
) -> None:
    assert refused(InvalidInput, keeper, pounds, currency="USD", amount=D("10.00")) == (
        "BANK_ACCOUNT_CURRENCY"
    )
    assert not Transfer.objects.exists()


@pytest.mark.django_db
def test_nothing_goes_into_a_retired_or_unknown_account(
    keeper: User, pounds: BankAccount, stocked: CashSession
) -> None:
    BankAccount.objects.filter(pk=pounds.pk).update(is_active=False)

    assert refused(InvalidState, keeper, pounds) == "BANK_ACCOUNT_INACTIVE"
    assert refused(InvalidInput, keeper, pounds, bank_account_id=pounds.pk + 99) == (
        "BANK_ACCOUNT_UNKNOWN"
    )


@pytest.mark.django_db
def test_nothing_is_deposited_while_the_box_is_not_open_today(
    keeper: User, pounds: BankAccount
) -> None:
    assert refused(InvalidState, keeper, pounds) == "NO_OPEN_SESSION"


@pytest.mark.django_db
@pytest.mark.parametrize("amount", ["0.00", "-5.00", "10.001"])
def test_the_amount_is_above_zero_in_plain_cents(
    keeper: User, pounds: BankAccount, stocked: CashSession, amount: str
) -> None:
    assert refused(InvalidInput, keeper, pounds, amount=D(amount)) == "AMOUNT_INVALID"


@pytest.mark.django_db
def test_a_deposit_names_the_banks_slip(
    keeper: User, pounds: BankAccount, stocked: CashSession
) -> None:
    assert refused(InvalidInput, keeper, pounds, reference="   ") == "REFERENCE_REQUIRED"


@pytest.mark.django_db
def test_a_slip_is_entered_once_in_an_account(
    keeper: User, finance_manager: User, pounds: BankAccount, stocked: CashSession
) -> None:
    first = deposit(keeper, pounds, amount=D("100.00"))

    with pytest.raises(Conflict) as caught:
        deposit(keeper, pounds, key="deposit-key-0002", amount=D("200.00"))

    assert caught.value.code == "DEPOSIT_REFERENCE_TAKEN"
    assert caught.value.state == {"transfer_id": first.pk}
    other = account(finance_manager, number="5566778899")
    assert deposit(keeper, other, key="deposit-key-0003").reference == first.reference


@pytest.mark.django_db
def test_only_who_keeps_the_box_deposits(
    accountant: User, registrar: User, pounds: BankAccount, stocked: CashSession
) -> None:
    for actor in (accountant, registrar):
        with pytest.raises(NotAllowed) as caught:
            deposit(actor, pounds)
        assert caught.value.code == "ROLE_REQUIRED"
        assert caught.value.state == {"required_roles": ["finance_manager", "treasury_operator"]}
    assert not Transfer.objects.exists()


# Sent again.


@pytest.mark.django_db
def test_sent_again_with_the_same_key_it_answers_with_the_same_deposit(
    keeper: User, pounds: BankAccount, stocked: CashSession
) -> None:
    first = deposit(keeper, pounds)

    again = deposit(keeper, pounds)

    assert again.pk == first.pk
    assert MoneyMovement.objects.filter(document_type="treasury.transfer").count() == 2
    assert services.cash_on_hand(stocked, "SDG") == D("600000.00")


@pytest.mark.django_db
def test_the_same_key_for_another_deposit_is_refused(
    keeper: User, pounds: BankAccount, stocked: CashSession
) -> None:
    deposit(keeper, pounds)

    assert refused(Conflict, keeper, pounds, amount=D("1.00")) == "ATTEMPT_KEY_REUSED"


@pytest.mark.django_db
def test_the_same_key_with_a_corrected_note_is_refused_and_the_same_note_is_not(
    keeper: User, pounds: BankAccount, stocked: CashSession
) -> None:
    """Review 2026-12-29, finding 09: the note is part of what was asked."""
    first = deposit(keeper, pounds, note="إيداع اليوم")

    assert refused(Conflict, keeper, pounds, note="إيداع أمس، لا اليوم") == "ATTEMPT_KEY_REUSED"
    assert deposit(keeper, pounds, note=" إيداع  اليوم ").pk == first.pk
    first.refresh_from_db()
    assert first.note == "إيداع اليوم"


@pytest.mark.django_db
def test_the_same_key_with_another_bank_date_is_refused(
    keeper: User, pounds: BankAccount, stocked: CashSession
) -> None:
    deposit(keeper, pounds)

    later = timezone.localdate() + timedelta(days=1)
    assert refused(Conflict, keeper, pounds, bank_date=later) == "ATTEMPT_KEY_REUSED"


@pytest.mark.django_db
def test_after_a_refusal_the_same_key_carries_the_corrected_deposit(
    keeper: User, pounds: BankAccount, stocked: CashSession
) -> None:
    refused(InvalidState, keeper, pounds, amount=D("2000000.00"))

    assert deposit(keeper, pounds).amount == D("400000.00")


# What it leaves behind.


@pytest.mark.django_db
def test_the_deposit_is_audited(keeper: User, pounds: BankAccount, stocked: CashSession) -> None:
    transfer = deposit(keeper, pounds, bank_date=timezone.localdate() + timedelta(days=2))

    event = AuditEvent.objects.get(action="treasury.deposit")
    assert (event.actor, event.object_id) == (keeper, str(transfer.pk))
    assert event.data == {
        "bank_account_id": pounds.pk,
        "currency": "SDG",
        "amount": "400000.00",
        "reference": "إشعار 7731",
        "business_date": timezone.localdate().isoformat(),
        "bank_date": (timezone.localdate() + timedelta(days=2)).isoformat(),
    }


@pytest.mark.django_db
def test_the_box_closes_on_what_is_left_after_the_deposit(
    keeper: User, pounds: BankAccount, stocked: CashSession
) -> None:
    deposit(keeper, pounds)

    closed = services.close_session(
        actor=keeper,
        session_id=stocked.pk,
        counts=[
            services.Count("SDG", D("600000.00")),
            services.Count("USD", D("1000.00")),
        ],
    )

    closing = closed.counts.get(kind="closing", currency_id="SDG")
    assert (closing.expected, closing.difference) == (D("600000.00"), D("0.00"))


@pytest.mark.django_db
def test_whoever_reads_the_box_reads_the_transfers(
    keeper: User, accountant: User, registrar: User, pounds: BankAccount, stocked: CashSession
) -> None:
    transfer = deposit(keeper, pounds)

    assert list(services.transfers_for(accountant)) == [transfer]
    with pytest.raises(NotAllowed):
        services.transfers_for(registrar)


@pytest.mark.django_db(transaction=True)
def test_the_box_is_held_while_a_deposit_takes_from_it(
    keeper: User, pounds: BankAccount, stocked: CashSession
) -> None:
    # The box and the account are committed, so only the deposit can be holding anything.
    outcome: list[str] = []

    def close() -> None:
        # What `close_session` and every collection do first: hold the session.
        other = connections.create_connection("default")
        try:
            with other.cursor() as cursor:
                cursor.execute("SET lock_timeout = '300ms'")
                cursor.execute(
                    "SELECT 1 FROM treasury_cashsession WHERE id = %s FOR UPDATE", [stocked.pk]
                )
            outcome.append("held")
        except OperationalError as error:
            outcome.append(type(error.__cause__).__name__)
        finally:
            other.close()

    with transaction.atomic():
        deposit(keeper, pounds)
        thread = threading.Thread(target=close)
        thread.start()
        thread.join(timeout=10)

    assert outcome == ["LockNotAvailable"]
    close()
    assert outcome == ["LockNotAvailable", "held"]


# Over HTTP.

DEPOSITS = "/api/v1/treasury/deposits/"
TRANSFERS = "/api/v1/treasury/transfers/"


def posted(target: BankAccount, **changes: Any) -> dict[str, Any]:
    return {
        "bank_account_id": target.pk,
        "currency": "SDG",
        "amount": "400000.00",
        "reference": "إشعار 7731",
        "attempt_key": "deposit-key-http-0001",
        **changes,
    }


@pytest.mark.django_db
def test_over_http_a_deposit_is_returned_with_money_as_text(
    client_for: ClientFor, keeper: User, pounds: BankAccount, stocked: CashSession
) -> None:
    tomorrow = timezone.localdate() + timedelta(days=1)

    response = client_for(keeper).post(
        DEPOSITS, posted(pounds, bank_date=tomorrow.isoformat()), format="json"
    )

    assert response.status_code == 201, response.content
    body = response.json()
    assert body == {
        "id": body["id"],
        "kind": "deposit",
        "kind_label": "إيداع في البنك",
        "session_id": stocked.pk,
        "business_date": timezone.localdate().isoformat(),
        # Out of the box, not out of an account: what arrives is what left, at no rate.
        "from_account_id": None,
        "from_account": None,
        "bank_account_id": pounds.pk,
        "bank_account": "بنك الخرطوم · حساب رسوم الطلاب (SDG)",
        "currency": "SDG",
        "amount": "400000.00",
        "received_currency": "SDG",
        "received_amount": "400000.00",
        "rate": None,
        "fees": [],
        "reference": "إشعار 7731",
        "bank_date": tomorrow.isoformat(),
        "pending_reconciliation": True,
        "note": "",
        "created_by": keeper.full_name,
        "created_at": body["created_at"],
    }


@pytest.mark.django_db
def test_over_http_the_bank_date_is_today_unless_given(
    client_for: ClientFor, keeper: User, pounds: BankAccount, stocked: CashSession
) -> None:
    body = client_for(keeper).post(DEPOSITS, posted(pounds), format="json").json()

    assert (body["bank_date"], body["pending_reconciliation"]) == (
        timezone.localdate().isoformat(),
        False,
    )


@pytest.mark.django_db
def test_over_http_a_resend_gets_the_first_deposit_and_a_reader_is_refused(
    client_for: ClientFor,
    keeper: User,
    accountant: User,
    pounds: BankAccount,
    stocked: CashSession,
) -> None:
    refused_reader = client_for(accountant).post(DEPOSITS, posted(pounds), format="json")
    assert (refused_reader.status_code, refused_reader.json()["code"]) == (403, "ROLE_REQUIRED")

    client = client_for(keeper)
    first = client.post(DEPOSITS, posted(pounds), format="json")
    again = client.post(DEPOSITS, posted(pounds), format="json")

    assert (first.status_code, again.status_code) == (201, 201)
    assert again.json()["id"] == first.json()["id"]
    assert Transfer.objects.count() == 1


@pytest.mark.django_db
def test_over_http_too_much_is_a_conflict_with_what_is_on_hand(
    client_for: ClientFor, keeper: User, pounds: BankAccount, stocked: CashSession
) -> None:
    response = client_for(keeper).post(DEPOSITS, posted(pounds, amount="1000000.01"), format="json")

    assert response.status_code == 409, response.content
    body = response.json()
    assert (body["code"], body["current_state"]) == (
        "CASH_SHORT",
        {"currency": "SDG", "available": "1000000.00"},
    )


@pytest.mark.django_db
def test_over_http_the_amount_is_plain_text(
    client_for: ClientFor, keeper: User, pounds: BankAccount, stocked: CashSession
) -> None:
    response = client_for(keeper).post(DEPOSITS, posted(pounds, amount=400000), format="json")

    assert response.status_code == 400, response.content
    assert "amount" in response.json()["field_errors"]


@pytest.mark.django_db
def test_over_http_transfers_are_listed_by_session_and_account_and_read_one_by_one(
    client_for: ClientFor,
    keeper: User,
    accountant: User,
    registrar: User,
    finance_manager: User,
    pounds: BankAccount,
    stocked: CashSession,
) -> None:
    dollars = account(finance_manager, "USD", "0099887766")
    first = deposit(keeper, pounds)
    second = deposit(keeper, dollars, key="deposit-key-0002", currency="USD", amount=D("10.00"))
    reader = client_for(accountant)

    listed = reader.get(TRANSFERS)
    by_account = reader.get(TRANSFERS, {"bank_account": dollars.pk})
    by_session = reader.get(TRANSFERS, {"session": stocked.pk + 1})
    one = reader.get(f"{TRANSFERS}{first.pk}/")

    assert [row["id"] for row in listed.json()["results"]] == [second.pk, first.pk]
    assert [row["id"] for row in by_account.json()["results"]] == [second.pk]
    assert by_session.json()["results"] == []
    assert (one.status_code, one.json()["amount"]) == (200, "400000.00")
    assert reader.get(f"{TRANSFERS}{second.pk + 1}/").status_code == 404
    assert client_for(registrar).get(TRANSFERS).status_code == 403
