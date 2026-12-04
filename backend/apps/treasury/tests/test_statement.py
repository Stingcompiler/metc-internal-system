"""The statement of a bank account: what the ledger says moved in it over a period.

It opens with what the account held the day before, gives each row the balance
after it, and names the document behind the row with the bank's reference and
the college's other account at the far end of a transfer.
"""

from datetime import date, timedelta
from decimal import Decimal

import pytest
from django.utils import timezone

from apps.identity.models import User
from apps.kernel.errors import InvalidInput, NotAllowed
from apps.treasury import services
from apps.treasury.models import BankAccount
from apps.treasury.tests.conftest import open_today
from apps.treasury.tests.test_between_accounts import account, move
from conftest import ClientFor

D = Decimal
OPENED = date(2026, 11, 30)


def today() -> date:
    return timezone.localdate()


def later(days: int) -> date:
    return today() + timedelta(days=days)


@pytest.fixture
def fees(finance_manager: User) -> BankAccount:
    """The account of the students' fees: a million pounds in it since the thirtieth of November."""
    return account(finance_manager, "0011223344", opening="1000000.00", name="حساب الرسوم")


@pytest.fixture
def running(finance_manager: User) -> BankAccount:
    """The account the college runs on, in pounds, empty."""
    return account(finance_manager, "0055667788", name="حساب التشغيل")


def statement(
    user: User, target: BankAccount, start: date | None = None, end: date | None = None
) -> services.Statement:
    found = services.bank_statement(user, account_id=target.pk, start=start, end=end)
    assert found is not None
    return found


def lines(found: services.Statement) -> list[tuple[object, ...]]:
    return [
        (
            line.movement.business_date,
            line.movement.document_type,
            line.movement.direction,
            line.movement.amount,
            line.balance,
            line.described.reference,
            line.described.counterpart,
            line.described.pending,
        )
        for line in found.lines
    ]


# What it shows.


@pytest.mark.django_db
def test_a_statement_opens_with_the_day_before_and_runs_the_balance_row_by_row(
    keeper: User, fees: BankAccount, running: BankAccount
) -> None:
    move(keeper, fees, running, reference="تحويل 5521", fee_amount=D("1500.00"), fee_side="from")
    move(keeper, fees, running, key="between-key-0002", reference="تحويل 5522", amount=D("100.00"))

    found = statement(keeper, fees, today(), today())

    assert (found.account, found.start, found.end) == (fees, today(), today())
    assert found.opening == D("1000000.00")
    assert lines(found) == [
        (
            today(),
            "treasury.transfer",
            "out",
            D("300000.00"),
            D("700000.00"),
            "تحويل 5521",
            running.label,
            False,
        ),
        (
            today(),
            "treasury.bankfee",
            "out",
            D("1500.00"),
            D("698500.00"),
            "تحويل 5521",
            "",
            False,
        ),
        (
            today(),
            "treasury.transfer",
            "out",
            D("100.00"),
            D("698400.00"),
            "تحويل 5522",
            running.label,
            False,
        ),
    ]
    assert (found.total_in, found.total_out, found.closing) == (
        D("0.00"),
        D("301600.00"),
        D("698400.00"),
    )
    assert found.lines[0].described.counterpart_id == running.pk


@pytest.mark.django_db
def test_the_opening_balance_is_a_row_of_its_own_with_the_statement_it_was_taken_from(
    keeper: User, fees: BankAccount
) -> None:
    found = statement(keeper, fees, OPENED, today())

    assert found.opening == D("0.00")
    assert lines(found) == [
        (
            OPENED,
            "treasury.bankaccount",
            "in",
            D("1000000.00"),
            D("1000000.00"),
            "كشف ٣٠ نوفمبر",
            "",
            False,
        )
    ]
    assert found.closing == D("1000000.00")


@pytest.mark.django_db
def test_what_the_bank_enters_later_is_in_the_statement_of_that_day_pending_reconciliation(
    keeper: User, fees: BankAccount, running: BankAccount
) -> None:
    move(keeper, fees, running, bank_date=later(3))

    assert lines(statement(keeper, running, today(), later(2))) == []
    assert statement(keeper, running, today(), later(2)).closing == D("0.00")
    found = statement(keeper, running, today(), later(3))
    assert lines(found) == [
        (
            later(3),
            "treasury.transfer",
            "in",
            D("300000.00"),
            D("300000.00"),
            "تحويل 5521",
            fees.label,
            True,
        )
    ]
    assert found.lines[0].described.counterpart_id == fees.pk
    # The sending side left on its own day: nothing waits to be matched there.
    assert [line.described.pending for line in statement(keeper, fees, today(), today()).lines] == [
        False
    ]


@pytest.mark.django_db
def test_rows_follow_their_day_before_the_order_they_were_written_in(
    keeper: User, fees: BankAccount, running: BankAccount
) -> None:
    move(keeper, fees, running, reference="بعد ثلاثة أيام", bank_date=later(3))
    move(keeper, fees, running, key="between-key-0002", reference="اليوم", amount=D("1000.00"))

    found = statement(keeper, running, today(), later(3))

    assert [(line.described.reference, line.balance) for line in found.lines] == [
        ("اليوم", D("1000.00")),
        ("بعد ثلاثة أيام", D("301000.00")),
    ]


@pytest.mark.django_db
def test_across_currencies_each_side_shows_its_own_amount(
    keeper: User, finance_manager: User, fees: BankAccount
) -> None:
    dollars = account(finance_manager, "0099887766", "USD", name="حساب الدولار")
    services.set_rate(actor=finance_manager, currency="USD", rate=D("2500"))
    move(keeper, fees, dollars, amount=D("250000.00"), received_amount=D("99.00"))

    sent = statement(keeper, fees, today(), today()).lines
    received = statement(keeper, dollars, today(), today()).lines

    assert [(line.movement.currency_id, line.movement.amount) for line in sent] == [
        ("SDG", D("250000.00"))
    ]
    assert [
        (line.movement.currency_id, line.movement.amount, line.balance) for line in received
    ] == [("USD", D("99.00"), D("99.00"))]
    assert received[0].described.counterpart == fees.label


@pytest.mark.django_db
def test_a_deposit_from_the_box_names_no_account_at_the_far_end(
    keeper: User, fees: BankAccount
) -> None:
    open_today(keeper, sdg="500000.00", why_sdg="رصيد للاختبار")
    services.deposit(
        actor=keeper,
        new=services.NewDeposit(
            bank_account_id=fees.pk,
            currency="SDG",
            amount=D("200000.00"),
            reference="إشعار 7731",
            bank_date=later(1),
        ),
        attempt_key="deposit-key-0001",
    )

    found = statement(keeper, fees, today(), later(1))

    assert lines(found) == [
        (
            later(1),
            "treasury.transfer",
            "in",
            D("200000.00"),
            D("1200000.00"),
            "إشعار 7731",
            "",
            True,
        )
    ]
    assert found.lines[0].described.counterpart_id is None


@pytest.mark.django_db
def test_another_accounts_rows_stay_out_of_the_statement(
    keeper: User, finance_manager: User, fees: BankAccount, running: BankAccount
) -> None:
    other = account(finance_manager, "0033445566", opening="5000.00", name="حساب آخر")
    move(keeper, other, running, amount=D("5000.00"), reference="من الآخر")

    assert lines(statement(keeper, fees, today(), today())) == []
    assert statement(keeper, fees, today(), today()).closing == D("1000000.00")
    assert [line.described.reference for line in statement(keeper, running).lines] == ["من الآخر"]


# The period.


@pytest.mark.django_db
def test_by_default_it_runs_from_the_first_of_the_month_to_today(
    keeper: User, fees: BankAccount
) -> None:
    found = statement(keeper, fees)

    assert (found.start, found.end) == (today().replace(day=1), today())


@pytest.mark.django_db
def test_given_its_last_day_it_starts_on_the_first_of_that_month(
    keeper: User, fees: BankAccount
) -> None:
    found = statement(keeper, fees, end=date(2026, 11, 30))

    assert (found.start, found.end) == (date(2026, 11, 1), date(2026, 11, 30))
    assert found.opening == D("0.00")
    assert found.closing == D("1000000.00")


@pytest.mark.django_db
def test_given_its_first_day_it_runs_to_today_or_to_that_day_if_later(
    keeper: User, fees: BankAccount
) -> None:
    assert (
        statement(keeper, fees, start=OPENED).start,
        statement(keeper, fees, start=OPENED).end,
    ) == (
        OPENED,
        today(),
    )
    ahead = statement(keeper, fees, start=later(5))
    assert (ahead.start, ahead.end) == (later(5), later(5))


@pytest.mark.django_db
def test_a_period_that_ends_before_it_starts_is_refused(keeper: User, fees: BankAccount) -> None:
    with pytest.raises(InvalidInput) as caught:
        statement(keeper, fees, today(), today() - timedelta(days=1))

    assert caught.value.code == "STATEMENT_PERIOD_INVALID"


@pytest.mark.django_db
def test_a_statement_covers_a_year_at_most(keeper: User, fees: BankAccount) -> None:
    longest = statement(keeper, fees, today() - timedelta(days=365), today())
    assert longest.closing == D("1000000.00")

    with pytest.raises(InvalidInput) as caught:
        statement(keeper, fees, today() - timedelta(days=366), today())

    assert caught.value.code == "STATEMENT_PERIOD_TOO_LONG"
    assert caught.value.state == {"days": 366}


# Who reads it.


@pytest.mark.django_db
def test_whoever_reads_the_cash_box_reads_a_statement(
    accountant: User, finance_manager: User, fees: BankAccount
) -> None:
    assert statement(accountant, fees).account == fees
    assert statement(finance_manager, fees).account == fees


@pytest.mark.django_db
def test_a_registrar_reads_no_statement(registrar: User, fees: BankAccount) -> None:
    with pytest.raises(NotAllowed) as caught:
        services.bank_statement(registrar, account_id=fees.pk)

    assert caught.value.code == "ROLE_REQUIRED"


@pytest.mark.django_db
def test_a_registrar_is_refused_before_the_period_is_read(
    registrar: User, fees: BankAccount
) -> None:
    with pytest.raises(NotAllowed):
        services.bank_statement(
            registrar, account_id=fees.pk, start=today(), end=today() - timedelta(days=1)
        )


@pytest.mark.django_db
def test_an_unknown_account_has_no_statement(keeper: User, fees: BankAccount) -> None:
    assert services.bank_statement(keeper, account_id=fees.pk + 1000) is None


# Over HTTP.


@pytest.mark.django_db
def test_the_statement_over_http_carries_amounts_as_text(
    client_for: ClientFor, keeper: User, fees: BankAccount, running: BankAccount
) -> None:
    move(keeper, fees, running, bank_date=later(2))
    move(keeper, fees, running, key="between-key-0002", reference="اليوم", amount=D("1000.00"))

    response = client_for(keeper).get(
        f"/api/v1/treasury/banks/{running.pk}/statement/",
        {"start": today().isoformat(), "end": later(2).isoformat()},
    )

    assert response.status_code == 200
    body = response.json()
    assert body["account"]["id"] == running.pk
    assert (body["start"], body["end"]) == (today().isoformat(), later(2).isoformat())
    assert (body["opening"], body["closing"], body["total_in"], body["total_out"]) == (
        "0.00",
        "301000.00",
        "301000.00",
        "0.00",
    )
    assert [line["balance"] for line in body["lines"]] == ["1000.00", "301000.00"]
    row = body["lines"][1]
    assert row == {
        "id": row["id"],
        "business_date": later(2).isoformat(),
        "document_type": "treasury.transfer",
        "document_id": running.transfers_in.get(reference="تحويل 5521").pk,
        "number": None,
        "reference": "تحويل 5521",
        "counterpart_id": fees.pk,
        "counterpart": fees.label,
        "direction": "in",
        "amount": "300000.00",
        "balance": "301000.00",
        "pending_reconciliation": True,
    }


@pytest.mark.django_db
def test_a_period_out_of_order_over_http_is_refused_with_its_code(
    client_for: ClientFor, keeper: User, fees: BankAccount
) -> None:
    response = client_for(keeper).get(
        f"/api/v1/treasury/banks/{fees.pk}/statement/",
        {"start": later(1).isoformat(), "end": today().isoformat()},
    )

    assert response.status_code == 400
    assert response.json()["code"] == "STATEMENT_PERIOD_INVALID"


@pytest.mark.django_db
def test_a_day_that_is_not_a_date_over_http_is_refused_by_its_field(
    client_for: ClientFor, keeper: User, fees: BankAccount
) -> None:
    response = client_for(keeper).get(
        f"/api/v1/treasury/banks/{fees.pk}/statement/", {"start": "أمس"}
    )

    assert response.status_code == 400
    assert list(response.json()["field_errors"]) == ["start"]


@pytest.mark.django_db
def test_an_unknown_account_over_http_is_not_found(
    client_for: ClientFor, keeper: User, fees: BankAccount
) -> None:
    response = client_for(keeper).get(f"/api/v1/treasury/banks/{fees.pk + 1000}/statement/")

    assert response.status_code == 404
