"""Paying an approved request out of the day's box: once, by its voucher, never unapproved."""

from datetime import timedelta
from decimal import Decimal
from typing import Any

import pytest
from django.db import IntegrityError, connection, transaction
from django.utils import timezone

from apps.audit.models import AuditEvent
from apps.expenses import services
from apps.expenses.models import ExpenseRequest, ExpenseType, ExpenseVoucher
from apps.identity.models import User
from apps.kernel.errors import Conflict, DomainError, InvalidInput, InvalidState, NotAllowed
from apps.treasury import services as treasury
from apps.treasury.models import CashSession, MoneyMovement
from apps.treasury.tests.conftest import opened_ago
from conftest import ClientFor

REQUESTS = "/api/v1/expenses/requests/"
VOUCHERS = "/api/v1/expenses/vouchers/"

KEYS = iter(f"voucher-attempt-{n:04d}" for n in range(1, 10_000))


def refused(error: type[DomainError], call: Any) -> DomainError:
    with pytest.raises(error) as caught:
        call()
    return caught.value


def db_refuses(action: Any) -> bool:
    try:
        with transaction.atomic():
            action()
    except IntegrityError:
        return True
    return False


@pytest.fixture
def kind(finance_manager: User) -> ExpenseType:
    return services.add_expense_type(actor=finance_manager, name="صيانة المباني")


@pytest.fixture
def box(keeper: User) -> CashSession:
    """Today's box, opened with pounds in it and no dollars."""
    return treasury.open_session(
        actor=keeper,
        counts=[
            treasury.Count("SDG", Decimal("200000.00"), "رصيد افتتاحي للاختبار"),
            treasury.Count("USD", Decimal("0.00")),
        ],
    )


def submitted(
    actor: User, kind: ExpenseType, amount: str = "150000.00", currency: str = "SDG"
) -> ExpenseRequest:
    return services.submit_expense_request(
        actor=actor,
        new=services.NewRequest(
            type_id=kind.pk,
            payee="شركة النيل للصيانة",
            purpose="صيانة مكيفات القاعات",
            expense_date=timezone.localdate(),
            currency=currency,
            amount=Decimal(amount),
        ),
        attempt_key=next(KEYS),
    )


def approved(manager: User, request: ExpenseRequest) -> ExpenseRequest:
    return services.record_paper_approval(
        actor=manager,
        request_id=request.pk,
        version=request.version,
        reference="ع/٢٠٢٦/١٤",
        approved_on=timezone.localdate(),
        attempt_key=next(KEYS),
    )


@pytest.fixture
def ready(finance_manager: User, keeper: User, kind: ExpenseType) -> ExpenseRequest:
    """A request approved on paper, waiting to be paid."""
    return approved(finance_manager, submitted(keeper, kind))


def pay(
    actor: User, request: ExpenseRequest, key: str | None = None, **changes: Any
) -> ExpenseVoucher:
    fields: dict[str, Any] = {"version": request.version, "note": ""}
    fields.update(changes)
    return services.pay_expense_request(
        actor=actor, request_id=request.pk, attempt_key=key or next(KEYS), **fields
    )


def cash(session: CashSession, currency: str = "SDG") -> Decimal:
    return treasury.cash_on_hand(CashSession.objects.get(pk=session.pk), currency)


# Paying.


@pytest.mark.django_db
@pytest.mark.parametrize("who", ["finance_manager", "keeper"])
def test_an_approved_request_is_paid_from_the_box_with_a_numbered_voucher(
    who: str, ready: ExpenseRequest, box: CashSession, request: pytest.FixtureRequest
) -> None:
    actor: User = request.getfixturevalue(who)

    voucher = pay(actor, ready, note="  سُلّم   للمندوب ")

    assert voucher.number >= 1
    assert (voucher.request, voucher.version, voucher.payee) == (ready, 1, "شركة النيل للصيانة")
    assert (voucher.currency_id, voucher.amount) == ("SDG", Decimal("150000.00"))
    assert voucher.approval_reference == "ع/٢٠٢٦/١٤"
    assert (voucher.session, voucher.business_date) == (box, box.business_date)
    assert (voucher.note, voucher.paid_by) == ("سُلّم للمندوب", actor)
    ready.refresh_from_db()
    assert ready.status == ExpenseRequest.Status.PAID
    movement = MoneyMovement.objects.get(document_type="expenses.expensevoucher")
    assert (movement.document_id, movement.account_kind, movement.direction) == (
        voucher.pk,
        "cash",
        "out",
    )
    assert (movement.session, movement.currency_id, movement.amount) == (
        box,
        "SDG",
        Decimal("150000.00"),
    )
    assert cash(box) == Decimal("50000.00")
    event = AuditEvent.objects.get(action="expenses.request.pay")
    assert (event.actor, event.object_id) == (actor, str(voucher.pk))
    assert event.data == {
        "request_id": ready.pk,
        "version": 1,
        "currency": "SDG",
        "amount": "150000.00",
        "approval_reference": "ع/٢٠٢٦/١٤",
        "business_date": box.business_date.isoformat(),
        "note": "سُلّم للمندوب",
    }


@pytest.mark.django_db
def test_nothing_is_paid_without_its_approval_reference(
    keeper: User, kind: ExpenseType, box: CashSession
) -> None:
    waiting = submitted(keeper, kind)

    error = refused(InvalidState, lambda: pay(keeper, waiting))

    assert error.code == "APPROVAL_REQUIRED"
    assert error.state == {"status": "awaiting_approval"}
    assert not ExpenseVoucher.objects.exists()
    assert not MoneyMovement.objects.filter(document_type="expenses.expensevoucher").exists()
    assert cash(box) == Decimal("200000.00")


@pytest.mark.django_db
def test_an_approval_voided_by_a_change_is_not_paid(
    keeper: User, kind: ExpenseType, ready: ExpenseRequest, box: CashSession
) -> None:
    changed = services.change_expense_request(
        actor=keeper,
        request_id=ready.pk,
        version=1,
        new=services.NewRequest(
            type_id=kind.pk,
            payee="شركة النيل للصيانة",
            purpose="صيانة مكيفات القاعات",
            expense_date=timezone.localdate(),
            currency="SDG",
            amount=Decimal("160000.00"),
        ),
        attempt_key=next(KEYS),
    )

    error = refused(InvalidState, lambda: pay(keeper, changed))

    assert error.code == "APPROVAL_REQUIRED"
    assert not ExpenseVoucher.objects.exists()


@pytest.mark.django_db
def test_an_accountant_pays_nothing(
    accountant: User, ready: ExpenseRequest, box: CashSession
) -> None:
    error = refused(NotAllowed, lambda: pay(accountant, ready))

    assert error.code == "ROLE_REQUIRED"
    assert not ExpenseVoucher.objects.exists()


@pytest.mark.django_db
def test_a_payment_sent_again_with_its_key_pays_once(
    keeper: User, ready: ExpenseRequest, box: CashSession
) -> None:
    first = pay(keeper, ready, key="voucher-attempt-same")

    again = pay(keeper, ready, key="voucher-attempt-same")

    assert again == first
    assert ExpenseVoucher.objects.count() == 1
    assert MoneyMovement.objects.filter(document_type="expenses.expensevoucher").count() == 1
    assert cash(box) == Decimal("50000.00")
    assert AuditEvent.objects.filter(action="expenses.request.pay").count() == 1


@pytest.mark.django_db
def test_a_paid_request_is_not_paid_again(
    keeper: User, ready: ExpenseRequest, box: CashSession
) -> None:
    voucher = pay(keeper, ready)

    error = refused(InvalidState, lambda: pay(keeper, ready))

    assert error.code == "EXPENSE_REQUEST_PAID"
    assert error.state == {
        "status": "paid",
        "voucher_id": voucher.pk,
        "voucher_number": voucher.number,
    }
    assert cash(box) == Decimal("50000.00")


@pytest.mark.django_db
def test_a_cancelled_request_is_not_paid(
    finance_manager: User, keeper: User, ready: ExpenseRequest, box: CashSession
) -> None:
    services.cancel_expense_request(
        actor=finance_manager, request_id=ready.pk, reason="أُجّلت", attempt_key=next(KEYS)
    )

    error = refused(InvalidState, lambda: pay(keeper, ready))

    assert error.code == "EXPENSE_REQUEST_CLOSED"
    assert not ExpenseVoucher.objects.exists()


@pytest.mark.django_db
def test_a_payment_names_the_version_it_pays(
    keeper: User, ready: ExpenseRequest, box: CashSession
) -> None:
    error = refused(Conflict, lambda: pay(keeper, ready, version=2))

    assert error.code == "EXPENSE_REQUEST_CHANGED"
    assert not ExpenseVoucher.objects.exists()


@pytest.mark.django_db
def test_a_voucher_is_paid_out_of_a_box_opened_the_day_before_and_dated_the_day_it_is_paid(
    keeper: User, ready: ExpenseRequest
) -> None:
    held = opened_ago(keeper, {"SDG": "200000.00", "USD": "0.00"}, hours=23)

    voucher = pay(keeper, ready)

    assert (voucher.session, voucher.business_date) == (held, timezone.localdate())
    assert cash(held) == Decimal("50000.00")


@pytest.mark.django_db
def test_nothing_is_paid_out_of_a_box_past_its_24_hours(
    keeper: User, ready: ExpenseRequest
) -> None:
    opened_ago(keeper, {"SDG": "200000.00", "USD": "0.00"}, hours=24, minutes=1)

    error = refused(InvalidState, lambda: pay(keeper, ready))

    assert (error.code, error.state["ran_out"]) == ("NO_OPEN_SESSION", True)
    assert not ExpenseVoucher.objects.exists()
    assert not MoneyMovement.objects.exists()


@pytest.mark.django_db
def test_nothing_is_paid_while_the_box_is_closed(keeper: User, ready: ExpenseRequest) -> None:
    error = refused(InvalidState, lambda: pay(keeper, ready))

    assert error.code == "NO_OPEN_SESSION"
    ready.refresh_from_db()
    assert ready.status == ExpenseRequest.Status.APPROVED
    assert not ExpenseVoucher.objects.exists()


@pytest.mark.django_db
def test_the_box_pays_only_what_it_holds_in_that_currency(
    finance_manager: User, keeper: User, kind: ExpenseType, box: CashSession
) -> None:
    dollars = approved(finance_manager, submitted(keeper, kind, amount="10.00", currency="USD"))
    too_much = approved(finance_manager, submitted(keeper, kind, amount="200000.01"))
    all_of_it = approved(finance_manager, submitted(keeper, kind, amount="200000.00"))

    short_in_dollars = refused(InvalidState, lambda: pay(keeper, dollars))
    short_by_a_cent = refused(InvalidState, lambda: pay(keeper, too_much))
    paid = pay(keeper, all_of_it)

    assert (short_in_dollars.code, short_by_a_cent.code) == ("CASH_SHORT", "CASH_SHORT")
    assert short_in_dollars.state == {"currency": "USD", "available": "0.00"}
    assert short_by_a_cent.state == {"currency": "SDG", "available": "200000.00"}
    assert list(ExpenseVoucher.objects.all()) == [paid]
    assert ExpenseRequest.objects.get(pk=too_much.pk).status == ExpenseRequest.Status.APPROVED
    assert cash(box) == Decimal("0.00")


@pytest.mark.django_db
def test_a_note_is_one_line_and_short(
    keeper: User, ready: ExpenseRequest, box: CashSession
) -> None:
    error = refused(InvalidInput, lambda: pay(keeper, ready, note="س" * 501))
    voucher = pay(keeper, ready, note="س" * 500)

    assert error.code == "NOTE_TOO_LONG"
    assert len(voucher.note) == 500


@pytest.mark.django_db
def test_a_paid_request_is_neither_changed_nor_cancelled(
    finance_manager: User, keeper: User, kind: ExpenseType, ready: ExpenseRequest, box: CashSession
) -> None:
    pay(keeper, ready)

    cancelled = refused(
        InvalidState,
        lambda: services.cancel_expense_request(
            actor=finance_manager, request_id=ready.pk, reason="س", attempt_key=next(KEYS)
        ),
    )

    assert cancelled.code == "EXPENSE_REQUEST_CLOSED"


@pytest.mark.django_db
def test_the_day_tells_what_vouchers_took_out(
    keeper: User, ready: ExpenseRequest, box: CashSession
) -> None:
    pay(keeper, ready)

    session = CashSession.objects.get(pk=box.pk)
    treasury.attach_figures([session])
    pounds = next(row for row in session.figures if row.currency == "SDG")  # type: ignore[attr-defined]

    assert [
        (flow.document_type, flow.direction, flow.documents, flow.total) for flow in pounds.flows
    ] == [
        ("expenses.expensevoucher", "out", 1, Decimal("150000.00")),
    ]
    assert (pounds.cash_out, pounds.expected) == (Decimal("150000.00"), Decimal("50000.00"))


@pytest.mark.django_db
def test_those_who_spend_read_the_vouchers_latest_first(
    finance_manager: User, keeper: User, accountant: User, kind: ExpenseType, box: CashSession
) -> None:
    first = pay(keeper, approved(finance_manager, submitted(keeper, kind, amount="10.00")))
    second = pay(keeper, approved(finance_manager, submitted(keeper, kind, amount="20.00")))

    assert list(services.expense_vouchers_for(keeper)) == [second, first]
    assert refused(NotAllowed, lambda: services.expense_vouchers_for(accountant)).code == (
        "ROLE_REQUIRED"
    )


# What the database holds on its own.


def _voucher(request: ExpenseRequest, session: CashSession, by: User, **fields: Any) -> Any:
    values: dict[str, Any] = {
        "number": 900 + ExpenseVoucher.objects.count(),
        "request": request,
        "version": request.version,
        "payee": request.payee,
        "currency_id": request.currency_id,
        "amount": request.amount,
        "approval_reference": request.approval_reference,
        "session": session,
        "business_date": session.business_date,
        "paid_by": by,
    }
    values.update(fields)
    return lambda: ExpenseVoucher.objects.create(**values)


def _with_its_cash(request: ExpenseRequest, session: CashSession, by: User) -> Any:
    """The voucher and its cash out of the box, as the command writes the two."""

    def write() -> None:
        voucher = _voucher(request, session, by)()
        treasury.take_cash(
            actor=by,
            session=session,
            document=voucher,
            currency=voucher.currency_id,
            amount=voucher.amount,
            direction=MoneyMovement.Direction.OUT,
        )

    return write


@pytest.mark.django_db
def test_the_database_pays_only_an_approved_request_as_it_was_approved(
    keeper: User, kind: ExpenseType, ready: ExpenseRequest, box: CashSession
) -> None:
    waiting = submitted(keeper, kind)

    assert db_refuses(_voucher(waiting, box, keeper, approval_reference="ع/١"))
    for wrong in (
        {"amount": Decimal("1.00")},
        {"currency_id": "USD"},
        {"payee": "غيره"},
        {"version": 2},
        {"approval_reference": "ع/آخر"},
        # A box holds the day it opened and the one after, and no other.
        {"business_date": box.business_date - timedelta(days=1)},
        {"business_date": box.business_date + timedelta(days=2)},
    ):
        assert db_refuses(_voucher(ready, box, keeper, **wrong)), wrong
    assert not db_refuses(_with_its_cash(ready, box, keeper))


@pytest.mark.django_db
def test_the_database_pays_no_cancelled_request_though_it_keeps_its_approval(
    finance_manager: User, keeper: User, kind: ExpenseType, box: CashSession
) -> None:
    # A request cancelled after its approval still carries the dean's reference, so
    # matching it is not enough: only the request's state keeps it from being paid.
    request = approved(finance_manager, submitted(keeper, kind))
    cancelled = services.cancel_expense_request(
        actor=finance_manager,
        request_id=request.pk,
        reason="أُلغي بعد التصديق",
        attempt_key=next(KEYS),
    )
    assert cancelled.approval_reference == "ع/٢٠٢٦/١٤"

    assert db_refuses(_voucher(cancelled, box, keeper))


@pytest.mark.django_db
def test_the_database_pays_nothing_out_of_a_closed_box(
    keeper: User, ready: ExpenseRequest, box: CashSession
) -> None:
    treasury.close_session(
        actor=keeper,
        session_id=box.pk,
        counts=[
            treasury.Count("SDG", Decimal("200000.00")),
            treasury.Count("USD", Decimal("0.00")),
        ],
    )

    assert db_refuses(_voucher(ready, box, keeper))


@pytest.mark.django_db
def test_the_database_keeps_one_voucher_per_request_and_never_changes_it(
    keeper: User, ready: ExpenseRequest, box: CashSession
) -> None:
    voucher = pay(keeper, ready)
    rows = ExpenseVoucher.objects.filter(pk=voucher.pk)

    assert db_refuses(rows.delete)
    assert db_refuses(lambda: rows.update(note="غيره"))
    assert db_refuses(lambda: rows.update(amount=Decimal("1.00")))
    assert db_refuses(_voucher(ready, box, keeper, number=voucher.number + 1))


@pytest.mark.django_db
def test_the_database_marks_a_request_paid_only_through_its_voucher(
    ready: ExpenseRequest,
) -> None:
    assert db_refuses(lambda: ExpenseRequest.objects.filter(pk=ready.pk).update(status="paid"))


@pytest.mark.django_db
@pytest.mark.parametrize(
    "fields",
    [{"approval_reference": ""}, {"payee": " شركة"}, {"note": "ملاحظة "}, {"amount": Decimal("0")}],
)
def test_the_database_refuses_a_voucher_that_does_not_add_up(
    keeper: User, ready: ExpenseRequest, box: CashSession, fields: dict[str, Any]
) -> None:
    assert db_refuses(_voucher(ready, box, keeper, **fields))


def at_the_end() -> None:
    """Run the checks the database keeps for the end of the transaction, now."""
    with connection.cursor() as cursor:
        cursor.execute("SET CONSTRAINTS ALL IMMEDIATE")
        cursor.execute("SET CONSTRAINTS ALL DEFERRED")


def refused_at_the_end(match: str, action: Any) -> None:
    """The database takes the write and refuses it when the transaction ends."""
    with transaction.atomic():
        action()
        with pytest.raises(IntegrityError, match=match):
            at_the_end()
        transaction.set_rollback(True)


def again(row: MoneyMovement, **changes: Any) -> MoneyMovement:
    """The same ledger row a second time, under a new id, with any of it changed."""
    values = {
        field.attname: getattr(row, field.attname)
        for field in MoneyMovement._meta.concrete_fields
        if not field.primary_key
    }
    return MoneyMovement.objects.create(**{**values, **changes})


NOT_ONCE = "is not out of the box once as it was paid"


@pytest.mark.django_db
def test_the_database_writes_no_voucher_whose_cash_did_not_leave_the_box(
    keeper: User, ready: ExpenseRequest, box: CashSession
) -> None:
    # Review finding F-010: nothing tied a voucher to its row in the ledger, either way.
    refused_at_the_end(NOT_ONCE, _voucher(ready, box, keeper))

    assert not ExpenseVoucher.objects.exists()
    assert not MoneyMovement.objects.exists()


@pytest.mark.django_db
def test_the_database_takes_a_vouchers_cash_out_of_the_box_once_as_it_was_paid(
    finance_manager: User, keeper: User, kind: ExpenseType, box: CashSession
) -> None:
    # 50,000 of the box's 200,000: a second row of it is within what the box holds, so
    # what refuses it is that the voucher has its row already.
    voucher = pay(keeper, approved(finance_manager, submitted(keeper, kind, "50000.00")))
    at_the_end()
    out = MoneyMovement.objects.get(document_type="expenses.expensevoucher")

    refused_at_the_end(NOT_ONCE, lambda: again(out))
    refused_at_the_end(NOT_ONCE, lambda: again(out, amount=Decimal("1.00")))
    refused_at_the_end(NOT_ONCE, lambda: again(out, direction="in"))
    refused_at_the_end(
        "names expense voucher 999999, which does not exist",
        lambda: again(out, document_id=999999),
    )

    assert MoneyMovement.objects.count() == 1
    assert cash(box) == Decimal("200000.00") - voucher.amount


# Over HTTP.


@pytest.mark.django_db
def test_a_payment_over_http(
    client_for: ClientFor, keeper: User, accountant: User, ready: ExpenseRequest, box: CashSession
) -> None:
    clerk = client_for(keeper)

    paid = clerk.post(
        f"{REQUESTS}{ready.pk}/pay/",
        {"version": 1, "note": "سُلّم للمندوب", "attempt_key": "http-pay-attempt-0001"},
        format="json",
    )

    assert paid.status_code == 201, paid.content
    shown = paid.json()
    assert (shown["request"], shown["request_number"], shown["type_name"]) == (
        ready.pk,
        ready.number,
        "صيانة المباني",
    )
    assert (shown["amount"], shown["currency"], shown["paid_by"]) == (
        "150000.00",
        "SDG",
        "أمين الخزينة",
    )
    assert (shown["approval_reference"], shown["session_id"], shown["purpose"]) == (
        "ع/٢٠٢٦/١٤",
        box.pk,
        "صيانة مكيفات القاعات",
    )
    request = clerk.get(f"{REQUESTS}{ready.pk}/").json()
    assert (request["status"], request["voucher_id"], request["voucher_number"]) == (
        "paid",
        shown["id"],
        shown["number"],
    )
    assert clerk.get(f"{REQUESTS}?status=approved").json()["count"] == 0
    assert [row["id"] for row in clerk.get(VOUCHERS).json()["results"]] == [shown["id"]]
    assert clerk.get(f"{VOUCHERS}{shown['id']}/").json()["note"] == "سُلّم للمندوب"
    assert clerk.get(f"{VOUCHERS}{shown['id'] + 1}/").status_code == 404
    assert clerk.post(f"{REQUESTS}{ready.pk + 99}/pay/", {}, format="json").status_code == 404
    assert client_for(accountant).get(VOUCHERS).status_code == 403

    again = clerk.post(
        f"{REQUESTS}{ready.pk}/pay/",
        {"version": 1, "attempt_key": "http-pay-attempt-0002"},
        format="json",
    )
    assert (again.status_code, again.json()["code"]) == (409, "EXPENSE_REQUEST_PAID")


@pytest.mark.django_db
def test_a_request_not_yet_approved_is_refused_over_http(
    client_for: ClientFor, keeper: User, kind: ExpenseType, box: CashSession
) -> None:
    waiting = submitted(keeper, kind)

    refused_ = client_for(keeper).post(
        f"{REQUESTS}{waiting.pk}/pay/",
        {"version": 1, "attempt_key": "http-pay-attempt-0003"},
        format="json",
    )

    assert (refused_.status_code, refused_.json()["code"]) == (409, "APPROVAL_REQUIRED")
    assert client_for(keeper).get(f"{REQUESTS}{waiting.pk}/").json()["voucher_id"] is None
