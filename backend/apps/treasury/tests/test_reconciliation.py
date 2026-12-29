"""Reconciling a bank account with the bank's own statement.

The finance manager writes the balance the bank's statement shows at the end
of a past day. The ledger's balance up to that day is kept beside it with the
difference, which must be explained. A day once reconciled is closed, and a
transfer the bank entered on it is no longer pending reconciliation.
"""

import threading
from dataclasses import replace
from datetime import date, timedelta
from decimal import Decimal
from typing import Any

import pytest
from django.db import IntegrityError, OperationalError, connection, connections, transaction
from django.test.utils import CaptureQueriesContext
from django.utils import timezone

from apps.audit.models import AuditEvent
from apps.identity.models import User
from apps.kernel.errors import Conflict, DomainError, InvalidInput, InvalidState, NotAllowed
from apps.treasury import services
from apps.treasury.models import BankAccount, BankReconciliation, MoneyMovement, Transfer
from conftest import ClientFor

D = Decimal


def days_ago(days: int) -> date:
    return timezone.localdate() - timedelta(days=days)


def checked() -> None:
    """Run the checks the database keeps for the end of the transaction, now."""
    with connection.cursor() as cursor:
        cursor.execute("SET CONSTRAINTS ALL IMMEDIATE")
        cursor.execute("SET CONSTRAINTS ALL DEFERRED")


def account(
    actor: User, number: str, opening: str = "0.00", name: str = "حساب", opened: int = 10
) -> BankAccount:
    return services.open_bank_account(
        actor=actor,
        new=services.NewBankAccount(
            bank_name="بنك الخرطوم",
            account_name=name,
            account_no=number,
            currency="SDG",
            opening_balance=D(opening),
            opening_date=days_ago(opened),
            opening_reference="كشف الافتتاح" if D(opening) else "",
        ),
        attempt_key=f"bank-account-key-{number}",
    )


@pytest.fixture
def fees(finance_manager: User) -> BankAccount:
    """The account of the students' fees: a million pounds in it since ten days ago."""
    return account(finance_manager, "0011223344", opening="1000000.00", name="حساب الرسوم")


@pytest.fixture
def running(finance_manager: User) -> BankAccount:
    """The account the college runs on, empty since ten days ago."""
    return account(finance_manager, "0055667788", name="حساب التشغيل")


def statement(target: BankAccount, **changes: Any) -> services.NewReconciliation:
    return replace(
        services.NewReconciliation(
            bank_account_id=target.pk,
            statement_date=days_ago(1),
            bank_balance=D("1000000.00"),
            reference="كشف 1201",
        ),
        **changes,
    )


def reconcile(
    actor: User, target: BankAccount, key: str = "reconcile-key-0001", **changes: Any
) -> BankReconciliation:
    return services.reconcile(actor=actor, new=statement(target, **changes), attempt_key=key)


def refused(
    error: type[DomainError], actor: User, target: BankAccount, **changes: Any
) -> DomainError:
    with pytest.raises(error) as caught:
        reconcile(actor, target, **changes)
    return caught.value


def sent_earlier(
    actor: User,
    source: BankAccount,
    target: BankAccount,
    left: int,
    entered: int,
    reference: str = "تحويل سابق",
) -> Transfer:
    """A transfer of an earlier day, written straight to the tables with its two rows."""
    moved = Transfer.objects.create(
        kind="between",
        business_date=days_ago(left),
        from_account=source,
        to_account=target,
        currency_id="SDG",
        amount=D("200000.00"),
        received_amount=D("200000.00"),
        reference=reference,
        bank_date=days_ago(entered),
        created_by=actor,
    )
    for side, direction, day in ((source, "out", left), (target, "in", entered)):
        MoneyMovement.objects.create(
            document_type="treasury.transfer",
            document_id=moved.pk,
            account_kind="bank",
            bank_account=side,
            currency_id="SDG",
            direction=direction,
            amount=D("200000.00"),
            business_date=days_ago(day),
            created_by=actor,
        )
    checked()
    return moved


# The reconciliation.


@pytest.mark.django_db
def test_a_matching_statement_is_written_beside_the_ledger_with_no_difference(
    finance_manager: User, fees: BankAccount
) -> None:
    done = reconcile(finance_manager, fees, reference="  كشف   1201 ")

    assert (done.bank_account, done.statement_date, done.reference) == (
        fees,
        days_ago(1),
        "كشف 1201",
    )
    assert (done.bank_balance, done.ledger_balance, done.difference, done.explanation) == (
        D("1000000.00"),
        D("1000000.00"),
        D("0.00"),
        "",
    )
    assert done.created_by == finance_manager
    # Nothing moves: a reconciliation writes no row in the ledger.
    assert MoneyMovement.objects.filter(bank_account=fees).count() == 1
    assert services.bank_balance(fees) == D("1000000.00")


@pytest.mark.django_db
def test_a_difference_is_kept_with_its_explanation(
    finance_manager: User, fees: BankAccount
) -> None:
    done = reconcile(
        finance_manager,
        fees,
        bank_balance=D("880000.00"),
        explanation="  رواتب نوفمبر صُرفت خارج النظام ",
    )

    assert (done.bank_balance, done.ledger_balance, done.difference) == (
        D("880000.00"),
        D("1000000.00"),
        D("-120000.00"),
    )
    assert done.explanation == "رواتب نوفمبر صُرفت خارج النظام"


@pytest.mark.django_db
def test_a_difference_without_an_explanation_is_refused_with_the_figures(
    finance_manager: User, fees: BankAccount
) -> None:
    error = refused(
        InvalidInput, finance_manager, fees, bank_balance=D("1000500.00"), explanation="  "
    )

    assert error.code == "EXPLANATION_REQUIRED"
    assert error.state == {"ledger_balance": "1000000.00", "difference": "500.00"}
    assert not BankReconciliation.objects.exists()


@pytest.mark.django_db
def test_an_explanation_of_no_difference_is_not_kept(
    finance_manager: User, fees: BankAccount
) -> None:
    assert reconcile(finance_manager, fees, explanation="لا شيء").explanation == ""


@pytest.mark.django_db
def test_the_ledger_balance_counts_the_rows_up_to_the_statements_day_only(
    finance_manager: User, keeper: User, fees: BankAccount, running: BankAccount
) -> None:
    sent_earlier(finance_manager, fees, running, left=5, entered=3)
    services.move_between_accounts(
        actor=keeper,
        new=services.NewAccountTransfer(
            from_account_id=fees.pk,
            to_account_id=running.pk,
            amount=D("100000.00"),
            reference="اليوم",
        ),
        attempt_key="between-key-0001",
    )

    on_fourth = reconcile(
        finance_manager, running, statement_date=days_ago(4), bank_balance=D("0.00")
    )
    on_third = reconcile(
        finance_manager,
        running,
        key="reconcile-key-0002",
        statement_date=days_ago(3),
        bank_balance=D("200000.00"),
    )

    assert (on_fourth.ledger_balance, on_third.ledger_balance) == (D("0.00"), D("200000.00"))
    sender = reconcile(finance_manager, fees, key="reconcile-key-0003", bank_balance=D("800000.00"))
    assert sender.ledger_balance == D("800000.00")


@pytest.mark.django_db
def test_reconciling_is_audited_with_its_figures(finance_manager: User, fees: BankAccount) -> None:
    done = reconcile(finance_manager, fees, bank_balance=D("999000.00"), explanation="عمولة البنك")

    event = AuditEvent.objects.get(action="treasury.bank.reconcile")
    assert event.actor == finance_manager
    assert (event.object_type, event.object_id) == ("treasury.bankreconciliation", str(done.pk))
    assert event.data == {
        "bank_account_id": fees.pk,
        "statement_date": days_ago(1).isoformat(),
        "bank_balance": "999000.00",
        "ledger_balance": "1000000.00",
        "difference": "-1000.00",
        "currency": "SDG",
        "reference": "كشف 1201",
        "explanation": "عمولة البنك",
    }


# Which day.


@pytest.mark.django_db
def test_the_day_is_from_the_accounts_opening_to_yesterday(
    finance_manager: User, fees: BankAccount
) -> None:
    for day in (days_ago(0), days_ago(-1), days_ago(11)):
        error = refused(InvalidInput, finance_manager, fees, statement_date=day)
        assert error.code == "STATEMENT_DATE_INVALID"
        assert error.state == {
            "earliest": days_ago(10).isoformat(),
            "latest": days_ago(1).isoformat(),
        }

    opening_day = reconcile(finance_manager, fees, statement_date=days_ago(10))
    assert opening_day.ledger_balance == D("1000000.00")


@pytest.mark.django_db
def test_each_reconciliation_follows_the_accounts_last(
    finance_manager: User, fees: BankAccount
) -> None:
    reconcile(finance_manager, fees, statement_date=days_ago(3))

    for day in (days_ago(3), days_ago(5)):
        error = refused(
            InvalidState, finance_manager, fees, key="reconcile-key-0009", statement_date=day
        )
        assert error.code == "RECONCILED_ALREADY"
        assert error.state == {"reconciled_through": days_ago(3).isoformat()}

    later = reconcile(finance_manager, fees, key="reconcile-key-0002", statement_date=days_ago(1))
    assert later.statement_date == days_ago(1)
    # Between the two, the last one is what holds it back.
    error = refused(
        InvalidState, finance_manager, fees, key="reconcile-key-0010", statement_date=days_ago(2)
    )
    assert error.state == {"reconciled_through": days_ago(1).isoformat()}


@pytest.mark.django_db
def test_another_accounts_reconciliation_does_not_hold_this_one_back(
    finance_manager: User, fees: BankAccount, running: BankAccount
) -> None:
    reconcile(finance_manager, running, statement_date=days_ago(1), bank_balance=D("0.00"))

    assert reconcile(finance_manager, fees, key="reconcile-key-0002", statement_date=days_ago(3))


# What is written.


@pytest.mark.django_db
def test_the_banks_balance_is_zero_or_more_in_plain_cents(
    finance_manager: User, fees: BankAccount, running: BankAccount
) -> None:
    for balance in ("-1.00", "10.005"):
        error = refused(InvalidInput, finance_manager, fees, bank_balance=D(balance))
        assert error.code == "BANK_BALANCE_INVALID"

    assert reconcile(finance_manager, running, bank_balance=D("0")).bank_balance == D("0.00")


@pytest.mark.django_db
def test_the_statement_is_named(finance_manager: User, fees: BankAccount) -> None:
    assert (
        refused(InvalidInput, finance_manager, fees, reference="   ").code == "REFERENCE_REQUIRED"
    )


@pytest.mark.django_db
def test_an_unknown_account_is_refused(finance_manager: User, fees: BankAccount) -> None:
    error = refused(InvalidInput, finance_manager, fees, bank_account_id=fees.pk + 1000)

    assert error.code == "BANK_ACCOUNT_UNKNOWN"


@pytest.mark.django_db
def test_only_the_finance_manager_reconciles(
    keeper: User, accountant: User, fees: BankAccount
) -> None:
    for actor in (keeper, accountant):
        assert refused(NotAllowed, actor, fees).code == "ROLE_REQUIRED"
    assert not BankReconciliation.objects.exists()


# Sent again.


@pytest.mark.django_db
def test_sent_again_with_the_same_key_it_answers_with_the_same_reconciliation(
    finance_manager: User, fees: BankAccount
) -> None:
    first = reconcile(finance_manager, fees)
    again = reconcile(finance_manager, fees)

    assert again.pk == first.pk
    assert BankReconciliation.objects.count() == 1
    assert AuditEvent.objects.filter(action="treasury.bank.reconcile").count() == 1


@pytest.mark.parametrize(
    "changes",
    [
        {"statement_date": "earlier"},
        {"bank_balance": D("999999.00")},
        {"reference": "كشف 1202"},
        {"bank_account_id": "running"},
    ],
)
@pytest.mark.django_db
def test_the_same_key_for_another_statement_is_refused(
    finance_manager: User, fees: BankAccount, running: BankAccount, changes: dict[str, Any]
) -> None:
    reconcile(finance_manager, fees)
    if changes.get("statement_date") == "earlier":
        changes = {"statement_date": days_ago(2)}
    if changes.get("bank_account_id") == "running":
        changes = {"bank_account_id": running.pk}

    assert refused(Conflict, finance_manager, fees, **changes).code == "ATTEMPT_KEY_REUSED"


@pytest.mark.django_db
def test_the_same_key_with_a_corrected_explanation_is_refused_not_answered_with_the_first(
    finance_manager: User, fees: BankAccount
) -> None:
    """Review 2026-12-29, finding 09: the explanation is part of what was asked. Sent again
    with another one, the first reconciliation must not come back as if the new text held."""
    first = reconcile(finance_manager, fees, bank_balance=D("999900.00"), explanation="عمولات")

    error = refused(
        Conflict,
        finance_manager,
        fees,
        bank_balance=D("999900.00"),
        explanation="عمولة التحويل 5521، لا عمولات عامة",
    )

    assert error.code == "ATTEMPT_KEY_REUSED"
    first.refresh_from_db()
    assert first.explanation == "عمولات"
    assert BankReconciliation.objects.count() == 1


@pytest.mark.django_db
def test_the_same_explanation_spaced_differently_is_the_same_request(
    finance_manager: User, fees: BankAccount
) -> None:
    first = reconcile(finance_manager, fees, bank_balance=D("999900.00"), explanation="عمولات")
    again = reconcile(finance_manager, fees, bank_balance=D("999900.00"), explanation=" عمولات ")

    assert again.pk == first.pk


@pytest.mark.django_db
def test_after_a_refusal_the_same_key_carries_the_corrected_statement(
    finance_manager: User, fees: BankAccount
) -> None:
    refused(InvalidInput, finance_manager, fees, bank_balance=D("990000.00"))

    done = reconcile(finance_manager, fees, bank_balance=D("990000.00"), explanation="عمولات")
    assert done.difference == D("-10000.00")


# Pending reconciliation.


@pytest.mark.django_db
def test_a_transfer_entered_on_a_reconciled_day_is_no_longer_pending(
    finance_manager: User, fees: BankAccount, running: BankAccount
) -> None:
    moved = sent_earlier(finance_manager, fees, running, left=5, entered=3)

    def pending() -> tuple[bool, bool, bool]:
        listed = services.transfers_for(finance_manager).get(pk=moved.pk)
        alone = Transfer.objects.get(pk=moved.pk)
        found = services.bank_statement(
            finance_manager, account_id=running.pk, start=days_ago(3), end=days_ago(3)
        )
        assert found is not None
        return (
            listed.pending_reconciliation,
            alone.pending_reconciliation,
            found.lines[0].described.pending,
        )

    assert pending() == (True, True, True)
    # The sender's side is matched on its own day, which says nothing of the receiver's.
    reconcile(finance_manager, fees, statement_date=days_ago(4), bank_balance=D("800000.00"))
    assert pending() == (True, True, True)
    reconcile(
        finance_manager,
        running,
        key="reconcile-key-0002",
        statement_date=days_ago(4),
        bank_balance=D("0.00"),
    )
    assert pending() == (True, True, True)

    reconcile(
        finance_manager,
        running,
        key="reconcile-key-0003",
        statement_date=days_ago(3),
        bank_balance=D("200000.00"),
    )

    assert pending() == (False, False, False)


@pytest.mark.django_db
def test_the_accounts_list_names_the_last_reconciled_day(
    finance_manager: User, fees: BankAccount, running: BankAccount
) -> None:
    reconcile(finance_manager, fees, statement_date=days_ago(4))
    reconcile(finance_manager, fees, key="reconcile-key-0002", statement_date=days_ago(2))

    listed = {
        found.pk: (found.reconciled_through, found.balance)  # type: ignore[attr-defined]
        for found in services.bank_accounts_for(finance_manager)
    }
    # Read beside the sums, it leaves them as they were.
    assert listed == {
        fees.pk: (days_ago(2), D("1000000.00")),
        running.pk: (None, D("0.00")),
    }


# What the database keeps.


@pytest.mark.django_db
def test_a_reconciled_day_is_closed_to_new_rows_of_that_account(
    finance_manager: User, keeper: User, fees: BankAccount, running: BankAccount
) -> None:
    reconcile(finance_manager, fees)

    for day in (days_ago(1), days_ago(4)):
        with pytest.raises(IntegrityError), transaction.atomic():
            MoneyMovement.objects.create(
                document_type="treasury.bankaccount",
                document_id=fees.pk,
                account_kind="bank",
                bank_account=fees,
                currency_id="SDG",
                direction="in",
                amount=D("1.00"),
                business_date=day,
                created_by=finance_manager,
            )
    # Today is open, and so is a day of another account.
    services.move_between_accounts(
        actor=keeper,
        new=services.NewAccountTransfer(
            from_account_id=fees.pk, to_account_id=running.pk, amount=D("5.00"), reference="اليوم"
        ),
        attempt_key="between-key-0001",
    )
    checked()
    sent_earlier(finance_manager, running, account(finance_manager, "77", opened=20), 3, 2)


def write(target: BankAccount, actor: User, **changes: Any) -> BankReconciliation:
    values: dict[str, Any] = {
        "bank_account": target,
        "statement_date": days_ago(1),
        "bank_balance": D("1000000.00"),
        "ledger_balance": D("1000000.00"),
        "difference": D("0.00"),
        "reference": "كشف",
        "explanation": "",
        "created_by": actor,
    }
    return BankReconciliation.objects.create(**{**values, **changes})


@pytest.mark.parametrize(
    "changes",
    [
        {"ledger_balance": D("999999.00"), "difference": D("1.00"), "explanation": "فرق"},
        {"difference": D("5.00"), "explanation": "فرق"},
        {"bank_balance": D("999000.00"), "difference": D("-1000.00")},
        {"bank_balance": D("-1.00"), "difference": D("-1000001.00"), "explanation": "سحب"},
        {"reference": ""},
        {
            "statement_date": days_ago(11),
            "bank_balance": D("0.00"),
            "ledger_balance": D("0.00"),
        },
    ],
    ids=[
        "ledger-not-the-ledger",
        "difference-not-adding-up",
        "difference-unexplained",
        "negative-bank",
        "no-reference",
        "before-opening",
    ],
)
@pytest.mark.django_db
def test_the_database_refuses_a_reconciliation_that_does_not_hold(
    finance_manager: User, fees: BankAccount, changes: dict[str, Any]
) -> None:
    with pytest.raises(IntegrityError), transaction.atomic():
        write(fees, finance_manager, **changes)


@pytest.mark.django_db
def test_the_database_refuses_a_day_on_or_before_the_last_one(
    finance_manager: User, fees: BankAccount
) -> None:
    write(fees, finance_manager, statement_date=days_ago(3))

    for day in (days_ago(3), days_ago(4)):
        with pytest.raises(IntegrityError), transaction.atomic():
            write(fees, finance_manager, statement_date=day)
    write(fees, finance_manager, statement_date=days_ago(2))


@pytest.mark.django_db
def test_a_reconciliation_is_never_changed_or_removed(
    finance_manager: User, fees: BankAccount
) -> None:
    done = reconcile(finance_manager, fees)

    with pytest.raises(IntegrityError), transaction.atomic():
        BankReconciliation.objects.filter(pk=done.pk).update(reference="آخر")
    with pytest.raises(IntegrityError), transaction.atomic():
        BankReconciliation.objects.filter(pk=done.pk).delete()


# Over HTTP.


@pytest.mark.django_db
def test_the_finance_manager_reconciles_over_http_and_reads_the_list(
    client_for: ClientFor,
    finance_manager: User,
    accountant: User,
    fees: BankAccount,
    running: BankAccount,
) -> None:
    url = f"/api/v1/treasury/banks/{fees.pk}/reconciliations/"
    response = client_for(finance_manager).post(
        url,
        {
            "statement_date": days_ago(1).isoformat(),
            "bank_balance": "995000.00",
            "reference": "كشف 1201",
            "explanation": "عمولات الشهر",
            "attempt_key": "reconcile-key-0001",
        },
        format="json",
    )

    assert response.status_code == 201
    body = response.json()
    assert body == {
        "id": body["id"],
        "bank_account_id": fees.pk,
        "statement_date": days_ago(1).isoformat(),
        "currency": "SDG",
        "bank_balance": "995000.00",
        "ledger_balance": "1000000.00",
        "difference": "-5000.00",
        "reference": "كشف 1201",
        "explanation": "عمولات الشهر",
        "created_by": finance_manager.full_name,
        "created_at": body["created_at"],
    }
    reconcile(finance_manager, running, key="reconcile-key-0002", bank_balance=D("0.00"))
    listed = client_for(accountant).get(url).json()
    assert [row["id"] for row in listed["results"]] == [body["id"]]
    accounts = client_for(accountant).get("/api/v1/treasury/banks/").json()
    assert {row["id"]: row["reconciled_through"] for row in accounts} == {
        fees.pk: days_ago(1).isoformat(),
        running.pk: days_ago(1).isoformat(),
    }


@pytest.mark.django_db
def test_a_reconciliation_refused_over_http_carries_its_code(
    client_for: ClientFor, finance_manager: User, fees: BankAccount
) -> None:
    url = f"/api/v1/treasury/banks/{fees.pk}/reconciliations/"
    body = {
        "statement_date": days_ago(1).isoformat(),
        "bank_balance": "1000000.00",
        "reference": "كشف 1201",
        "attempt_key": "reconcile-key-0001",
    }
    assert client_for(finance_manager).post(url, body, format="json").status_code == 201

    again = client_for(finance_manager).post(
        url, {**body, "attempt_key": "reconcile-key-0002"}, format="json"
    )
    assert (again.status_code, again.json()["code"]) == (409, "RECONCILED_ALREADY")
    unexplained = client_for(finance_manager).post(
        f"/api/v1/treasury/banks/{fees.pk}/reconciliations/",
        {**body, "statement_date": days_ago(0).isoformat(), "attempt_key": "reconcile-key-0003"},
        format="json",
    )
    assert (unexplained.status_code, unexplained.json()["code"]) == (400, "STATEMENT_DATE_INVALID")


@pytest.mark.django_db
def test_a_registrar_reads_no_reconciliation(
    client_for: ClientFor, registrar: User, fees: BankAccount
) -> None:
    response = client_for(registrar).get(f"/api/v1/treasury/banks/{fees.pk}/reconciliations/")

    assert (response.status_code, response.json()["code"]) == (403, "ROLE_REQUIRED")


@pytest.mark.django_db
def test_a_statement_reads_whether_transfers_are_reconciled_in_one_query_whatever_their_count(
    finance_manager: User, fees: BankAccount, running: BankAccount
) -> None:
    def queries() -> int:
        with CaptureQueriesContext(connection) as captured:
            services.bank_statement(
                finance_manager, account_id=running.pk, start=days_ago(5), end=days_ago(0)
            )
        return len(captured.captured_queries)

    sent_earlier(finance_manager, fees, running, left=5, entered=3)
    one = queries()
    for number in range(3):
        sent_earlier(finance_manager, fees, running, left=5, entered=3, reference=f"آخر {number}")

    assert queries() == one


@pytest.mark.django_db(transaction=True)
def test_the_account_is_held_while_it_is_reconciled(
    finance_manager: User, fees: BankAccount
) -> None:
    # The account is committed, so only the reconciliation can be holding it.
    outcome: list[str] = []

    def hold() -> None:
        other = connections.create_connection("default")
        try:
            with other.cursor() as cursor:
                cursor.execute("SET lock_timeout = '300ms'")
                cursor.execute(
                    "SELECT 1 FROM treasury_bankaccount WHERE id = %s FOR UPDATE", [fees.pk]
                )
            outcome.append("held")
        except OperationalError as error:
            outcome.append(type(error.__cause__).__name__)
        finally:
            other.close()

    with transaction.atomic():
        reconcile(finance_manager, fees)
        thread = threading.Thread(target=hold)
        thread.start()
        thread.join(timeout=10)

    assert outcome == ["LockNotAvailable"]


@pytest.mark.django_db(transaction=True)
def test_one_day_is_reconciled_once_even_by_two_writers_at_once(
    finance_manager: User, fees: BankAccount
) -> None:
    # Neither writer sees the other's row before it commits: only the unique index does.
    outcome: list[str] = []

    def write_beside() -> None:
        other = connections.create_connection("default")
        try:
            with other.cursor() as cursor:
                cursor.execute("SET lock_timeout = '300ms'")
                cursor.execute(
                    "INSERT INTO treasury_bankreconciliation (bank_account_id, statement_date, "
                    "bank_balance, ledger_balance, difference, reference, explanation, "
                    "created_by_id, created_at) VALUES (%s, %s, 1000000, 1000000, 0, 'كشف', '', "
                    "%s, now())",
                    [fees.pk, days_ago(1), finance_manager.pk],
                )
            outcome.append("written")
        except OperationalError as error:
            outcome.append(type(error.__cause__).__name__)
        finally:
            other.close()

    with transaction.atomic():
        write(fees, finance_manager)
        thread = threading.Thread(target=write_beside)
        thread.start()
        thread.join(timeout=10)

    assert outcome == ["LockNotAvailable"]
    assert BankReconciliation.objects.count() == 1
