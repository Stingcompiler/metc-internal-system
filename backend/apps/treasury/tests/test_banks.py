"""Bank accounts: who adds one, its opening balance as a ledger row, and what never changes."""

import threading
from collections.abc import Callable
from dataclasses import replace
from datetime import date, timedelta
from decimal import Decimal
from functools import partial
from typing import Any

import pytest
from django.db import DataError, IntegrityError, connection, transaction
from django.utils import timezone

from apps.audit.models import AuditEvent
from apps.identity.models import User
from apps.kernel.errors import Conflict, DomainError, InvalidInput, NotAllowed
from apps.treasury import services
from apps.treasury.models import BankAccount, Currency, MoneyMovement
from apps.treasury.tests.conftest import open_today, stand_in, take
from conftest import ClientFor

BANKS = "/api/v1/treasury/banks/"
MOVEMENTS = "/api/v1/treasury/movements/"
DAY = date(2026, 11, 30)

FEES = services.NewBankAccount(
    bank_name="  بنك   الخرطوم ",
    account_name=" حساب   رسوم الطلاب ",
    account_no=" 0011 2233 44 ",
    currency=" sdg ",
    opening_balance=Decimal("1500000.00"),
    opening_date=DAY,
    opening_reference=" كشف 30 نوفمبر ",
)


def add(actor: User, key: str = "bank-account-key-0001", **changes: Any) -> BankAccount:
    return services.open_bank_account(actor=actor, new=replace(FEES, **changes), attempt_key=key)


# Adding an account.


@pytest.mark.django_db
def test_the_finance_manager_adds_an_account_with_its_balance_as_a_ledger_row(
    finance_manager: User,
) -> None:
    account = add(finance_manager)

    assert (account.bank_name, account.account_name, account.account_no) == (
        "بنك الخرطوم",
        "حساب رسوم الطلاب",
        "0011223344",
    )
    assert (account.currency_id, account.opening_date, account.opening_reference) == (
        "SDG",
        DAY,
        "كشف 30 نوفمبر",
    )
    row = MoneyMovement.objects.get()
    assert (row.account_kind, row.bank_account, row.session, row.direction) == (
        "bank",
        account,
        None,
        "in",
    )
    assert (row.amount, row.currency_id, row.business_date) == (Decimal("1500000.00"), "SDG", DAY)
    assert (row.document_type, row.document_id) == ("treasury.bankaccount", account.pk)
    assert services.bank_balance(account) == Decimal("1500000.00")

    event = AuditEvent.objects.get(action="treasury.bank.open")
    assert (event.actor, event.object_id) == (finance_manager, str(account.pk))
    assert event.data["opening_balance"] == "1500000.00"


@pytest.mark.django_db
def test_an_account_opened_empty_writes_no_row_and_needs_no_reference(
    finance_manager: User,
) -> None:
    account = add(finance_manager, opening_balance=Decimal("0"), opening_reference="")

    assert not MoneyMovement.objects.exists()
    assert services.bank_balance(account) == Decimal("0.00")


@pytest.mark.django_db
def test_sent_again_with_the_same_key_it_answers_with_the_same_account(
    finance_manager: User,
) -> None:
    first = add(finance_manager)

    again = add(finance_manager, account_no="0011223344")

    assert again == first
    assert (BankAccount.objects.count(), MoneyMovement.objects.count()) == (1, 1)
    assert AuditEvent.objects.filter(action="treasury.bank.open").count() == 1


@pytest.mark.parametrize(
    "changes",
    [{"account_name": "حساب آخر"}, {"opening_reference": "كشف مصحح"}],
    ids=["name", "reference"],
)
@pytest.mark.django_db
def test_the_same_key_with_a_corrected_name_or_reference_is_refused(
    finance_manager: User, changes: dict[str, str]
) -> None:
    """Review 2026-12-29, finding 09: what the account keeps is part of what was asked."""
    first = add(finance_manager)

    with pytest.raises(Conflict) as refusal:
        add(finance_manager, **changes)

    assert refusal.value.code == "ATTEMPT_KEY_REUSED"
    assert BankAccount.objects.count() == 1
    kept = (first.account_name, first.opening_reference)
    first.refresh_from_db()
    assert (first.account_name, first.opening_reference) == kept


@pytest.mark.django_db
def test_the_same_account_under_a_new_key_is_refused(finance_manager: User) -> None:
    first = add(finance_manager)

    with pytest.raises(Conflict) as refusal:
        add(finance_manager, key="bank-account-key-0002", account_name="حساب آخر")

    assert refusal.value.code == "BANK_ACCOUNT_EXISTS"
    assert refusal.value.state == {"bank_account_id": first.pk}
    assert (BankAccount.objects.count(), MoneyMovement.objects.count()) == (1, 1)


@pytest.mark.django_db
def test_the_same_number_at_another_bank_is_another_account(finance_manager: User) -> None:
    add(finance_manager)
    add(finance_manager, key="bank-account-key-0002", bank_name="بنك فيصل الإسلامي")

    assert BankAccount.objects.count() == 2


@pytest.mark.django_db
def test_only_the_finance_manager_adds_an_account(
    keeper: User, accountant: User, registrar: User
) -> None:
    for actor in (keeper, accountant, registrar):
        with pytest.raises(NotAllowed) as refusal:
            add(actor)
        assert refusal.value.code == "ROLE_REQUIRED"

    assert not BankAccount.objects.exists()


@pytest.mark.django_db
@pytest.mark.parametrize(
    ("changes", "code"),
    [
        ({"bank_name": "  "}, "BANK_ACCOUNT_INCOMPLETE"),
        ({"account_name": ""}, "BANK_ACCOUNT_INCOMPLETE"),
        ({"account_no": " "}, "BANK_ACCOUNT_INCOMPLETE"),
        ({"opening_balance": Decimal("-1")}, "OPENING_BALANCE_INVALID"),
        ({"opening_balance": Decimal("1.005")}, "OPENING_BALANCE_INVALID"),
        ({"opening_reference": "  "}, "OPENING_REFERENCE_REQUIRED"),
        ({"currency": "EUR"}, "CURRENCY_UNKNOWN"),
    ],
    ids=lambda value: str(value),
)
def test_an_account_is_named_and_its_balance_documented(
    finance_manager: User, changes: dict[str, Any], code: str
) -> None:
    with pytest.raises(InvalidInput) as refusal:
        add(finance_manager, **changes)

    assert refusal.value.code == code
    assert not BankAccount.objects.exists()


@pytest.mark.django_db
def test_an_account_is_not_opened_in_a_retired_currency(finance_manager: User) -> None:
    Currency.objects.create(code="EUR", name="يورو", is_active=False)

    with pytest.raises(InvalidInput) as refusal:
        add(finance_manager, currency="EUR")

    assert refusal.value.code == "CURRENCY_UNKNOWN"
    assert not BankAccount.objects.exists()


@pytest.mark.django_db
def test_an_opening_balance_is_not_dated_after_today(finance_manager: User) -> None:
    with pytest.raises(InvalidInput) as refusal:
        add(finance_manager, opening_date=timezone.localdate() + timedelta(days=1))
    assert refusal.value.code == "OPENING_DATE_AHEAD"

    assert add(finance_manager, opening_date=timezone.localdate()).opening_date == (
        timezone.localdate()
    )


@pytest.mark.django_db
def test_an_account_in_dollars_holds_dollars(finance_manager: User) -> None:
    account = add(finance_manager, currency="USD", opening_balance=Decimal("2500.50"))

    assert MoneyMovement.objects.get().currency_id == "USD"
    assert services.bank_balance(account) == Decimal("2500.50")


@pytest.mark.django_db(transaction=True)
def test_two_requests_adding_the_same_account_at_once_add_it_once(
    finance_manager: User,
) -> None:
    # Two tabs open on the form, each with its own key: the database keeps one account.
    start = threading.Barrier(2)
    outcomes: list[str] = []

    def attempt(actor: User, key: str) -> None:
        try:
            start.wait(timeout=10)
            add(actor, key=key)
            outcomes.append("added")
        except DomainError as error:
            outcomes.append(error.code)
        finally:
            connection.close()

    threads = [
        threading.Thread(target=attempt, args=(finance_manager, "bank-account-key-000a")),
        threading.Thread(target=attempt, args=(finance_manager, "bank-account-key-000b")),
    ]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=20)

    assert sorted(outcomes) == ["BANK_ACCOUNT_EXISTS", "added"]
    assert (BankAccount.objects.count(), MoneyMovement.objects.count()) == (1, 1)


# Reading.


@pytest.mark.django_db
def test_each_account_shows_the_sum_of_its_rows(finance_manager: User, accountant: User) -> None:
    fees = add(finance_manager)
    dollars = add(
        finance_manager,
        key="bank-account-key-0002",
        account_no="99",
        currency="USD",
        opening_balance=Decimal("300.00"),
    )
    stand_in("test.document")
    MoneyMovement.objects.create(
        document_type="test.document",
        document_id=1,
        account_kind="bank",
        bank_account=fees,
        currency_id="SDG",
        direction="out",
        amount="200000.00",
        business_date=DAY,
        created_by=finance_manager,
    )

    balances = {a.pk: a.balance for a in services.bank_accounts_for(accountant)}  # type: ignore[attr-defined]

    assert balances == {fees.pk: Decimal("1300000.00"), dollars.pk: Decimal("300.00")}
    assert services.bank_balance(fees) == Decimal("1300000.00")


@pytest.mark.django_db
def test_cash_in_the_box_is_not_counted_in_any_bank(finance_manager: User, keeper: User) -> None:
    account = add(finance_manager, opening_balance=Decimal("0"), opening_reference="")
    take(keeper, open_today(keeper), "SDG", "5000.00")

    (shown,) = services.bank_accounts_for(keeper)
    assert shown.balance == Decimal("0.00")  # type: ignore[attr-defined]
    assert services.bank_balance(account) == Decimal("0.00")


@pytest.mark.django_db
def test_whoever_has_no_part_in_the_box_does_not_read_the_accounts(registrar: User) -> None:
    with pytest.raises(NotAllowed):
        services.bank_accounts_for(registrar)


# What the database refuses on its own.


def refused(action: Callable[[], Any]) -> bool:
    try:
        with transaction.atomic():
            action()
    except (IntegrityError, DataError):
        return True
    return False


@pytest.mark.django_db
def test_a_bank_row_names_its_account_in_its_currency_and_has_no_session(
    finance_manager: User, keeper: User
) -> None:
    account = add(finance_manager, opening_balance=Decimal("0"), opening_reference="")
    session = open_today(keeper)

    stand_in("test.document")

    def row(**changes: Any) -> MoneyMovement:
        values: dict[str, Any] = {
            "document_type": "test.document",
            "document_id": 1,
            "account_kind": "bank",
            "bank_account": account,
            "currency_id": "SDG",
            "direction": "in",
            "amount": "10.00",
            "business_date": DAY,
            "created_by": finance_manager,
            **changes,
        }
        return MoneyMovement.objects.create(**values)

    assert refused(lambda: row(bank_account=None))
    assert refused(lambda: row(currency_id="USD"))
    assert refused(lambda: row(session=session, business_date=session.business_date))
    assert refused(
        lambda: row(account_kind="cash", session=session, business_date=session.business_date)
    )
    row()
    assert MoneyMovement.objects.count() == 1


def opening_again(account: BankAccount, **changes: Any) -> MoneyMovement:
    """What the account opened with, written a second time, with any of it changed."""
    first = MoneyMovement.objects.filter(document_type="treasury.bankaccount").first()
    assert first is not None
    values = {
        field.attname: getattr(first, field.attname)
        for field in MoneyMovement._meta.concrete_fields
        if not field.primary_key
    }
    return MoneyMovement.objects.create(**{**values, "document_id": account.pk, **changes})


@pytest.mark.django_db
def test_what_an_account_opened_with_is_one_row_into_it_on_its_opening_day(
    finance_manager: User,
) -> None:
    # Review finding F-010: the opening row could be written a second time, and the
    # balance of the account, which is the sum of its rows, doubled.
    account = add(finance_manager)
    empty = add(
        finance_manager,
        key="bank-account-key-0002",
        account_no="99",
        opening_balance=Decimal("0.00"),
    )

    with pytest.raises(IntegrityError, match="treasury_movement_one_opening_per_account"):
        refused_by_name(lambda: opening_again(account))
    wrongs: list[dict[str, Any]] = [{"direction": "out"}, {"bank_account_id": account.pk}]
    for wrong in wrongs:
        with pytest.raises(IntegrityError, match="treasury_movement_opening_into_its_account"):
            refused_by_name(partial(opening_again, empty, **wrong))
    with pytest.raises(IntegrityError, match="names bank account 999999, which does not exist"):
        refused_by_name(lambda: opening_again(empty, document_id=999999))
    with pytest.raises(IntegrityError, match="is dated its opening day"):
        refused_by_name(
            lambda: opening_again(
                empty, bank_account_id=empty.pk, business_date=DAY + timedelta(days=1)
            )
        )

    assert MoneyMovement.objects.count() == 1
    assert services.bank_balance(account) == Decimal("1500000.00")
    # An account opened empty takes its one row, as it would have on its opening day.
    opening_again(empty, bank_account_id=empty.pk)
    assert services.bank_balance(empty) == Decimal("1500000.00")


def refused_by_name(action: Callable[[], Any]) -> None:
    """Run the write in its own savepoint, and let the database's refusal through."""
    with transaction.atomic():
        action()


@pytest.mark.django_db
def test_an_account_is_never_removed_and_keeps_what_names_it(finance_manager: User) -> None:
    account = add(finance_manager, opening_balance=Decimal("0"), opening_reference="")
    same = BankAccount.objects.filter(pk=account.pk)

    assert refused(lambda: same.delete())
    assert refused(lambda: same.update(currency_id="USD"))
    assert refused(lambda: same.update(account_no="1"))
    assert refused(lambda: same.update(bank_name="بنك آخر"))
    assert refused(lambda: same.update(opening_date=DAY - timedelta(days=1)))
    # Review finding F-015: the paper its opening stands on, and when it was written.
    assert refused(lambda: same.update(opening_reference="كشف آخر"))
    assert refused(lambda: same.update(opened_at=timezone.now()))
    # Its name and whether it is in use may change.
    same.update(account_name="حساب الرسوم الدراسية", is_active=False)
    account.refresh_from_db()
    assert (account.account_name, account.is_active) == ("حساب الرسوم الدراسية", False)


@pytest.mark.django_db
def test_the_database_keeps_one_account_per_number_at_a_bank(finance_manager: User) -> None:
    add(finance_manager, opening_balance=Decimal("0"), opening_reference="")
    sdg = Currency.objects.get(code="SDG")

    assert refused(
        lambda: BankAccount.objects.create(
            bank_name="بنك الخرطوم",
            account_name="تكرار",
            account_no="0011223344",
            currency=sdg,
            opening_date=DAY,
            opened_by=finance_manager,
        )
    )
    assert refused(
        lambda: BankAccount.objects.create(
            bank_name="",
            account_name="بلا بنك",
            account_no="1",
            currency=sdg,
            opening_date=DAY,
            opened_by=finance_manager,
        )
    )


# Over HTTP.


def posted(**changes: Any) -> dict[str, Any]:
    return {
        "bank_name": "بنك الخرطوم",
        "account_name": "حساب رسوم الطلاب",
        "account_no": "0011223344",
        "currency": "SDG",
        "opening_balance": "1500000.00",
        "opening_date": DAY.isoformat(),
        "opening_reference": "كشف 30 نوفمبر",
        "attempt_key": "bank-account-key-http1",
        **changes,
    }


@pytest.mark.django_db
def test_accounts_over_http_carry_their_balance_as_text(
    client_for: ClientFor, finance_manager: User, accountant: User
) -> None:
    created = client_for(finance_manager).post(BANKS, posted(), format="json")

    assert created.status_code == 201, created.content
    body = created.json()
    assert (body["account_no"], body["currency"], body["balance"], body["opened_by"]) == (
        "0011223344",
        "SDG",
        "1500000.00",
        finance_manager.full_name,
    )

    listed = client_for(accountant).get(BANKS)
    assert listed.status_code == 200, listed.content
    assert [row["id"] for row in listed.json()] == [body["id"]]
    assert listed.json()[0]["balance"] == "1500000.00"

    other = client_for(finance_manager).post(
        BANKS,
        posted(
            account_no="99",
            currency="USD",
            opening_balance="300.00",
            attempt_key="bank-account-key-http2",
        ),
        format="json",
    )
    assert other.status_code == 201, other.content
    ledger = client_for(accountant).get(MOVEMENTS, {"bank_account": body["id"]})
    (row,) = ledger.json()["results"]
    assert (row["account_kind"], row["bank_account_id"], row["session_id"]) == (
        "bank",
        body["id"],
        None,
    )
    assert row["bank_account"] == "بنك الخرطوم · حساب رسوم الطلاب (SDG)"


@pytest.mark.django_db
def test_over_http_a_resend_gets_the_first_account_and_another_role_is_refused(
    client_for: ClientFor, finance_manager: User, accountant: User
) -> None:
    assert client_for(accountant).post(BANKS, posted(), format="json").status_code == 403

    client = client_for(finance_manager)
    first = client.post(BANKS, posted(), format="json")
    again = client.post(BANKS, posted(), format="json")

    assert (first.status_code, again.status_code) == (201, 201)
    assert again.json()["id"] == first.json()["id"]
    assert BankAccount.objects.count() == 1


@pytest.mark.django_db
def test_over_http_the_balance_is_plain_text(client_for: ClientFor, finance_manager: User) -> None:
    response = client_for(finance_manager).post(
        BANKS, posted(opening_balance=1500000), format="json"
    )

    assert response.status_code == 400, response.content
    assert "opening_balance" in response.json()["field_errors"]
