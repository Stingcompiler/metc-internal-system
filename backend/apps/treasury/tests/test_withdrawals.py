"""Cash drawn from the bank into today's box: once, by the bank's reference, never unapproved."""

from dataclasses import replace
from datetime import date
from decimal import Decimal
from typing import Any

import pytest
from django.db import IntegrityError, connection, transaction
from django.utils import timezone

from apps.audit.models import AuditEvent
from apps.identity.models import User
from apps.kernel.errors import Conflict, DomainError, InvalidInput, InvalidState, NotAllowed
from apps.treasury import services
from apps.treasury.models import BankAccount, BankWithdrawal, CashSession, MoneyMovement
from apps.treasury.tests.conftest import open_today
from conftest import ClientFor

D = Decimal
WITHDRAWALS = "/api/v1/treasury/withdrawals/"


def account(actor: User, currency: str, number: str, opening: str) -> BankAccount:
    return services.open_bank_account(
        actor=actor,
        new=services.NewBankAccount(
            bank_name="بنك الخرطوم",
            account_name=f"حساب {currency}",
            account_no=number,
            currency=currency,
            opening_balance=D(opening),
            opening_date=date(2026, 11, 30),
            opening_reference="كشف البنك في ٣٠ نوفمبر",
        ),
        attempt_key=f"bank-account-key-{number}",
    )


@pytest.fixture
def pounds(finance_manager: User) -> BankAccount:
    """Half a million pounds in the bank."""
    return account(finance_manager, "SDG", "0011223344", "500000.00")


@pytest.fixture
def dollars(finance_manager: User) -> BankAccount:
    return account(finance_manager, "USD", "0099887766", "2000.00")


@pytest.fixture
def box(keeper: User) -> CashSession:
    """Today's box, opened with a thousand pounds and no dollars."""
    return open_today(keeper, sdg="1000.00", why_sdg="رصيد للاختبار")


def slip(source: BankAccount, **changes: Any) -> services.NewWithdrawal:
    return replace(
        services.NewWithdrawal(
            bank_account_id=source.pk,
            amount=D("200000.00"),
            reference="شيك 5501",
            approval_reference="ع/٢٠٢٦/٤٠",
        ),
        **changes,
    )


KEYS = iter(f"withdraw-attempt-{n:04d}" for n in range(1, 10_000))


def withdraw(actor: User, source: BankAccount, key: str | None = None, **changes: Any) -> Any:
    return services.withdraw(
        actor=actor, new=slip(source, **changes), attempt_key=key or next(KEYS)
    )


def refused(
    error: type[DomainError], actor: User, source: BankAccount, **changes: Any
) -> DomainError:
    with pytest.raises(error) as caught:
        withdraw(actor, source, **changes)
    return caught.value


def cash(session: CashSession, currency: str = "SDG") -> Decimal:
    return services.cash_on_hand(CashSession.objects.get(pk=session.pk), currency)


def nothing_written() -> bool:
    return (
        not BankWithdrawal.objects.exists()
        and not MoneyMovement.objects.filter(document_type="treasury.bankwithdrawal").exists()
    )


# Drawing cash.


@pytest.mark.django_db
@pytest.mark.parametrize("who", ["finance_manager", "keeper"])
def test_cash_drawn_from_the_bank_enters_the_box_and_leaves_the_account(
    who: str, pounds: BankAccount, box: CashSession, request: pytest.FixtureRequest
) -> None:
    actor: User = request.getfixturevalue(who)

    drawn = withdraw(
        actor,
        pounds,
        reference="  شيك   5501 ",
        approval_reference=" ع/٢٠٢٦/٤٠   ملحق ",
        note="  لصرف   طلبات اليوم ",
    )

    today = timezone.localdate()
    assert (drawn.from_account, drawn.session, drawn.business_date) == (pounds, box, today)
    assert (drawn.currency_id, drawn.amount) == ("SDG", D("200000.00"))
    assert (drawn.reference, drawn.approval_reference, drawn.note) == (
        "شيك 5501",
        "ع/٢٠٢٦/٤٠ ملحق",
        "لصرف طلبات اليوم",
    )
    assert drawn.created_by == actor
    rows = {
        (row.account_kind, row.direction): row
        for row in MoneyMovement.objects.filter(
            document_type="treasury.bankwithdrawal", document_id=drawn.pk
        )
    }
    assert set(rows) == {("bank", "out"), ("cash", "in")}
    out, into = rows["bank", "out"], rows["cash", "in"]
    assert (out.bank_account, out.amount, out.business_date) == (pounds, D("200000.00"), today)
    assert (into.session, into.currency_id, into.amount, into.business_date) == (
        box,
        "SDG",
        D("200000.00"),
        today,
    )
    assert cash(box) == D("201000.00")
    assert services.bank_balance(pounds) == D("300000.00")
    event = AuditEvent.objects.get(action="treasury.withdraw")
    assert event.data == {
        "bank_account_id": pounds.pk,
        "currency": "SDG",
        "amount": "200000.00",
        "reference": "شيك 5501",
        "approval_reference": "ع/٢٠٢٦/٤٠ ملحق",
        "business_date": today.isoformat(),
        "note": "لصرف طلبات اليوم",
    }


@pytest.mark.django_db
def test_dollars_drawn_enter_the_box_in_dollars(
    keeper: User, dollars: BankAccount, box: CashSession
) -> None:
    drawn = withdraw(keeper, dollars, amount=D("2000.00"))

    assert (drawn.currency_id, drawn.amount) == ("USD", D("2000.00"))
    assert (cash(box, "USD"), cash(box, "SDG")) == (D("2000.00"), D("1000.00"))
    assert services.bank_balance(dollars) == D("0.00")


@pytest.mark.django_db
def test_an_accountant_draws_nothing(
    accountant: User, pounds: BankAccount, box: CashSession
) -> None:
    assert refused(NotAllowed, accountant, pounds).code == "ROLE_REQUIRED"
    assert nothing_written()


@pytest.mark.django_db
@pytest.mark.parametrize("approval", ["", "   "])
def test_nothing_is_drawn_without_an_approval_reference(
    keeper: User, pounds: BankAccount, box: CashSession, approval: str
) -> None:
    assert refused(InvalidInput, keeper, pounds, approval_reference=approval).code == (
        "APPROVAL_REQUIRED"
    )
    assert nothing_written()


@pytest.mark.django_db
@pytest.mark.parametrize(
    ("changes", "code"),
    [
        ({"reference": " "}, "REFERENCE_REQUIRED"),
        ({"reference": "ش" * 61}, "REFERENCE_TOO_LONG"),
        ({"approval_reference": "ع" * 121}, "APPROVAL_REFERENCE_TOO_LONG"),
        ({"note": "م" * 501}, "NOTE_TOO_LONG"),
        ({"amount": D("0.00")}, "AMOUNT_INVALID"),
        ({"amount": D("-5.00")}, "AMOUNT_INVALID"),
        ({"amount": D("10.005")}, "AMOUNT_INVALID"),
    ],
)
def test_a_withdrawal_that_does_not_add_up_is_refused(
    keeper: User, pounds: BankAccount, box: CashSession, changes: dict[str, Any], code: str
) -> None:
    assert refused(InvalidInput, keeper, pounds, **changes).code == code
    assert nothing_written()


@pytest.mark.django_db
def test_the_longest_words_are_taken(keeper: User, pounds: BankAccount, box: CashSession) -> None:
    drawn = withdraw(
        keeper, pounds, reference="ش" * 60, approval_reference="ع" * 120, note="م" * 500
    )

    assert (len(drawn.reference), len(drawn.approval_reference), len(drawn.note)) == (60, 120, 500)


@pytest.mark.django_db
def test_no_more_is_drawn_than_the_account_holds_today(
    keeper: User, pounds: BankAccount, box: CashSession
) -> None:
    short = refused(InvalidState, keeper, pounds, amount=D("500000.01"))

    assert short.code == "BANK_BALANCE_SHORT"
    assert short.state == {"currency": "SDG", "available": "500000.00"}
    assert nothing_written()
    withdraw(keeper, pounds, amount=D("500000.00"))
    assert services.bank_balance(pounds) == D("0.00")


@pytest.mark.django_db
def test_nothing_is_drawn_into_a_box_not_open_today(keeper: User, pounds: BankAccount) -> None:
    assert refused(InvalidState, keeper, pounds).code == "NO_OPEN_SESSION"
    assert nothing_written()


@pytest.mark.django_db
def test_the_banks_reference_is_taken_once_in_an_account(
    finance_manager: User, keeper: User, pounds: BankAccount, box: CashSession
) -> None:
    first = withdraw(keeper, pounds, amount=D("1000.00"))
    other = account(finance_manager, "SDG", "5566778899", "1000.00")

    taken = refused(Conflict, keeper, pounds, amount=D("1000.00"), reference=" شيك  5501")
    assert (taken.code, taken.state) == ("WITHDRAWAL_REFERENCE_TAKEN", {"withdrawal_id": first.pk})
    assert BankWithdrawal.objects.count() == 1
    # Another account's cheque may bear the same number.
    withdraw(keeper, other, amount=D("1000.00"))
    assert BankWithdrawal.objects.count() == 2


@pytest.mark.django_db
def test_a_withdrawal_sent_again_with_its_key_is_written_once(
    keeper: User, pounds: BankAccount, box: CashSession
) -> None:
    first = withdraw(keeper, pounds, key="withdraw-same-key-0001")
    again = withdraw(keeper, pounds, key="withdraw-same-key-0001")

    assert again.pk == first.pk
    assert cash(box) == D("201000.00")
    assert MoneyMovement.objects.filter(document_type="treasury.bankwithdrawal").count() == 2


@pytest.mark.django_db
def test_an_unknown_account_is_named(keeper: User, box: CashSession) -> None:
    unknown = BankAccount(pk=999_999)

    assert refused(InvalidInput, keeper, unknown).code == "BANK_ACCOUNT_UNKNOWN"


@pytest.mark.django_db
def test_cash_may_still_be_drawn_from_an_account_no_longer_in_use(
    keeper: User, pounds: BankAccount, box: CashSession
) -> None:
    BankAccount.objects.filter(pk=pounds.pk).update(is_active=False)

    withdraw(keeper, pounds, amount=D("500000.00"))

    assert services.bank_balance(pounds) == D("0.00")


# Where it shows.


@pytest.mark.django_db
def test_it_shows_in_the_days_box_and_on_the_accounts_statement(
    keeper: User, pounds: BankAccount, box: CashSession
) -> None:
    drawn = withdraw(keeper, pounds)

    session = CashSession.objects.get(pk=box.pk)
    services.attach_figures([session])
    pounds_row = next(row for row in session.figures if row.currency == "SDG")  # type: ignore[attr-defined]
    flows = {(flow.document_type, flow.direction): flow for flow in pounds_row.flows}
    assert flows["treasury.bankwithdrawal", "in"].total == D("200000.00")
    statement = services.bank_statement(keeper, account_id=pounds.pk)
    assert statement is not None
    line = next(
        line for line in statement.lines if line.movement.document_type == "treasury.bankwithdrawal"
    )
    assert (line.movement.document_id, line.described.reference, line.balance) == (
        drawn.pk,
        "شيك 5501",
        D("300000.00"),
    )


# What the database keeps, whatever wrote it.


def checked() -> None:
    """Run the checks the database keeps for the end of the transaction, now."""
    with connection.cursor() as cursor:
        cursor.execute("SET CONSTRAINTS ALL IMMEDIATE")
        cursor.execute("SET CONSTRAINTS ALL DEFERRED")


def db_refuses(write: Any) -> bool:
    try:
        with transaction.atomic():
            write()
            checked()
    except IntegrityError:
        return True
    return False


def written(keeper: User, pounds: BankAccount, box: CashSession, **fields: Any) -> BankWithdrawal:
    values: dict[str, Any] = {
        "from_account": pounds,
        "session": box,
        "business_date": box.business_date,
        "currency_id": "SDG",
        "amount": D("100.00"),
        "reference": f"شيك {BankWithdrawal.objects.count() + 900}",
        "approval_reference": "ع/١",
        "created_by": keeper,
    }
    values.update(fields)
    return BankWithdrawal.objects.create(**values)


def row(keeper: User, drawn: BankWithdrawal, kind: str, **fields: Any) -> MoneyMovement:
    values: dict[str, Any] = {
        "document_type": "treasury.bankwithdrawal",
        "document_id": drawn.pk,
        "account_kind": kind,
        "currency_id": drawn.currency_id,
        "direction": "out" if kind == "bank" else "in",
        "amount": drawn.amount,
        "business_date": drawn.business_date,
        "session": drawn.session if kind == "cash" else None,
        "bank_account": drawn.from_account if kind == "bank" else None,
        "created_by": keeper,
    }
    values.update(fields)
    return MoneyMovement.objects.create(**values)


def whole(keeper: User, pounds: BankAccount, box: CashSession, **fields: Any) -> BankWithdrawal:
    """A withdrawal with both its rows, as the command writes it."""
    drawn = written(keeper, pounds, box, **fields)
    row(keeper, drawn, "bank")
    row(keeper, drawn, "cash")
    return drawn


@pytest.mark.django_db
def test_the_database_keeps_a_withdrawal_with_its_two_rows(
    keeper: User, pounds: BankAccount, box: CashSession
) -> None:
    def with_rows(**rows: dict[str, Any]) -> None:
        drawn = written(keeper, pounds, box)
        row(keeper, drawn, "bank", **rows.get("bank", {}))
        row(keeper, drawn, "cash", **rows.get("cash", {}))

    assert not db_refuses(with_rows)
    assert db_refuses(lambda: written(keeper, pounds, box))
    assert db_refuses(lambda: row(keeper, written(keeper, pounds, box), "bank"))
    assert db_refuses(lambda: with_rows(cash={"amount": D("99.00")}))
    assert db_refuses(lambda: with_rows(bank={"direction": "in"}))
    assert db_refuses(lambda: with_rows(cash={"direction": "out"}))


@pytest.mark.django_db
@pytest.mark.parametrize(
    ("kind", "direction"),
    [("cash", "in"), ("bank", "out"), ("bank", "in"), ("cash", "out")],
    ids=["cash-in", "bank-out", "bank-back", "cash-back"],
)
def test_the_database_adds_no_row_to_a_withdrawal_later(
    keeper: User, pounds: BankAccount, box: CashSession, kind: str, direction: str
) -> None:
    drawn = withdraw(keeper, pounds)
    # The withdrawal's own check runs now, so what follows meets the ledger's alone.
    checked()

    assert db_refuses(lambda: row(keeper, drawn, kind, direction=direction))


@pytest.mark.django_db
def test_the_database_names_only_a_withdrawal_that_exists(
    keeper: User, pounds: BankAccount, box: CashSession
) -> None:
    drawn = whole(keeper, pounds, box)
    checked()

    assert db_refuses(lambda: row(keeper, drawn, "cash", document_id=drawn.pk + 1))


@pytest.mark.django_db
def test_the_database_never_changes_a_withdrawal(
    keeper: User, pounds: BankAccount, box: CashSession
) -> None:
    drawn = withdraw(keeper, pounds)
    rows = BankWithdrawal.objects.filter(pk=drawn.pk)

    assert db_refuses(rows.delete)
    assert db_refuses(lambda: rows.update(note="غيره"))
    assert db_refuses(lambda: rows.update(approval_reference="ع/آخر"))


@pytest.mark.django_db
@pytest.mark.parametrize(
    "fields",
    [
        {"approval_reference": ""},
        {"approval_reference": " ع/١"},
        {"reference": ""},
        {"reference": "شيك 1 "},
        {"note": "ملاحظة "},
    ],
)
def test_the_database_refuses_a_withdrawal_that_does_not_add_up(
    keeper: User, pounds: BankAccount, box: CashSession, fields: dict[str, Any]
) -> None:
    # Whole, with both its rows: only the withdrawal's own fields are wrong.
    assert db_refuses(lambda: whole(keeper, pounds, box, **fields))


@pytest.mark.django_db
def test_the_database_takes_a_cheque_once_in_an_account(
    finance_manager: User, keeper: User, pounds: BankAccount, box: CashSession
) -> None:
    whole(keeper, pounds, box, reference="شيك 5501")
    other = account(finance_manager, "SDG", "5566778899", "1000.00")

    assert db_refuses(lambda: whole(keeper, pounds, box, reference="شيك 5501"))
    assert not db_refuses(lambda: whole(keeper, other, box, reference="شيك 5501"))


# Over HTTP.


@pytest.mark.django_db
def test_a_withdrawal_over_http(
    client_for: ClientFor, keeper: User, accountant: User, pounds: BankAccount, box: CashSession
) -> None:
    clerk = client_for(keeper)

    made = clerk.post(
        WITHDRAWALS,
        {
            "bank_account_id": pounds.pk,
            "amount": "200000.00",
            "reference": "شيك 5501",
            "approval_reference": "ع/٢٠٢٦/٤٠",
            "note": "لصرف طلبات اليوم",
            "attempt_key": "http-withdraw-attempt-0001",
        },
        format="json",
    )

    assert made.status_code == 201, made.content
    shown = made.json()
    assert (shown["bank_account_id"], shown["bank_account"], shown["session_id"]) == (
        pounds.pk,
        pounds.label,
        box.pk,
    )
    assert (shown["currency"], shown["amount"], shown["created_by"]) == (
        "SDG",
        "200000.00",
        "أمين الخزينة",
    )
    assert (shown["reference"], shown["approval_reference"]) == ("شيك 5501", "ع/٢٠٢٦/٤٠")
    reader = client_for(accountant)
    assert [
        one["id"] for one in reader.get(f"{WITHDRAWALS}?session={box.pk}").json()["results"]
    ] == [shown["id"]]
    assert reader.get(f"{WITHDRAWALS}?session={box.pk + 1}").json()["count"] == 0
    assert reader.get(f"{WITHDRAWALS}?bank_account={pounds.pk}").json()["count"] == 1
    assert reader.get(f"{WITHDRAWALS}?bank_account={pounds.pk + 1}").json()["count"] == 0
    assert reader.get(f"{WITHDRAWALS}{shown['id']}/").json()["amount"] == "200000.00"
    assert reader.get(f"{WITHDRAWALS}{shown['id'] + 1}/").status_code == 404

    unapproved = clerk.post(
        WITHDRAWALS,
        {
            "bank_account_id": pounds.pk,
            "amount": "1000.00",
            "reference": "شيك 5502",
            "approval_reference": "",
            "attempt_key": "http-withdraw-attempt-0002",
        },
        format="json",
    )
    assert (unapproved.status_code, unapproved.json()["code"]) == (400, "APPROVAL_REQUIRED")
