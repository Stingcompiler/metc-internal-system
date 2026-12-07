"""Requests to pay: prepared, approved on paper, changed, cancelled, and never lost."""

from datetime import date, timedelta
from decimal import Decimal
from typing import Any

import pytest
from django.db import IntegrityError, transaction
from django.utils import timezone

from apps.audit.models import AuditEvent
from apps.expenses import services
from apps.expenses.models import ExpenseRequest, ExpenseType
from apps.identity.models import User
from apps.kernel.errors import Conflict, DomainError, InvalidInput, InvalidState, NotAllowed
from apps.treasury.models import Currency
from conftest import ClientFor

REQUESTS = "/api/v1/expenses/requests/"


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


def today() -> date:
    return timezone.localdate()


@pytest.fixture
def kind(finance_manager: User) -> ExpenseType:
    return services.add_expense_type(actor=finance_manager, name="صيانة المباني")


def new(kind: ExpenseType, **changes: Any) -> services.NewRequest:
    fields: dict[str, Any] = {
        "type_id": kind.pk,
        "payee": "شركة النيل للصيانة",
        "purpose": "صيانة مكيفات القاعات",
        "expense_date": today(),
        "currency": "SDG",
        "amount": Decimal("150000.00"),
    }
    fields.update(changes)
    return services.NewRequest(**fields)


KEYS = iter(f"expense-attempt-{n:04d}" for n in range(1, 10_000))


def submit(
    actor: User, kind: ExpenseType, key: str | None = None, **changes: Any
) -> ExpenseRequest:
    return services.submit_expense_request(
        actor=actor, new=new(kind, **changes), attempt_key=key or next(KEYS)
    )


def approve(
    actor: User, request: ExpenseRequest, key: str | None = None, **changes: Any
) -> ExpenseRequest:
    fields: dict[str, Any] = {
        "version": request.version,
        "reference": "ع/٢٠٢٦/١٤",
        "approved_on": today(),
    }
    fields.update(changes)
    return services.record_paper_approval(
        actor=actor, request_id=request.pk, attempt_key=key or next(KEYS), **fields
    )


def change(
    actor: User,
    request: ExpenseRequest,
    kind: ExpenseType,
    key: str | None = None,
    version: int | None = None,
    **changes: Any,
) -> ExpenseRequest:
    return services.change_expense_request(
        actor=actor,
        request_id=request.pk,
        version=request.version if version is None else version,
        new=new(kind, **changes),
        attempt_key=key or next(KEYS),
    )


def cancel(
    actor: User, request: ExpenseRequest, key: str | None = None, reason: str = "أُجّلت"
) -> ExpenseRequest:
    return services.cancel_expense_request(
        actor=actor, request_id=request.pk, reason=reason, attempt_key=key or next(KEYS)
    )


# Preparing a request.


@pytest.mark.django_db
@pytest.mark.parametrize("who", ["finance_manager", "keeper"])
def test_finance_prepares_a_numbered_request_waiting_for_approval(
    who: str, kind: ExpenseType, request: pytest.FixtureRequest
) -> None:
    actor: User = request.getfixturevalue(who)

    first = submit(actor, kind, payee="  شركة   النيل ", purpose=" صيانة  المكيفات ")
    second = submit(actor, kind)

    assert (first.status, first.version, first.created_by) == (
        ExpenseRequest.Status.AWAITING_APPROVAL,
        1,
        actor,
    )
    assert (first.payee, first.purpose) == ("شركة النيل", "صيانة المكيفات")
    assert (first.currency_id, first.amount, first.source) == ("SDG", Decimal("150000.00"), "cash")
    assert second.number == first.number + 1
    assert (first.approval_reference, first.approval_date) == ("", None)
    event = AuditEvent.objects.filter(action="expenses.request.submit").earliest("id")
    assert (event.actor, event.object_id) == (actor, str(first.pk))
    assert event.data == {
        "type_id": kind.pk,
        "payee": "شركة النيل",
        "purpose": "صيانة المكيفات",
        "expense_date": today().isoformat(),
        "currency": "SDG",
        "amount": "150000.00",
        "source": "cash",
    }


@pytest.mark.django_db
def test_an_accountant_prepares_no_request(accountant: User, kind: ExpenseType) -> None:
    error = refused(NotAllowed, lambda: submit(accountant, kind))

    assert error.code == "ROLE_REQUIRED"
    assert not ExpenseRequest.objects.exists()


@pytest.mark.django_db
def test_a_request_sent_again_with_its_key_is_written_once(keeper: User, kind: ExpenseType) -> None:
    first = submit(keeper, kind, key="expense-attempt-same")
    again = submit(keeper, kind, key="expense-attempt-same", payee=" شركة النيل للصيانة ")

    assert again == first
    assert ExpenseRequest.objects.count() == 1
    assert AuditEvent.objects.filter(action="expenses.request.submit").count() == 1


@pytest.mark.django_db
def test_a_key_used_for_another_request_is_refused(keeper: User, kind: ExpenseType) -> None:
    submit(keeper, kind, key="expense-attempt-same")

    error = refused(
        Conflict, lambda: submit(keeper, kind, key="expense-attempt-same", amount=Decimal("1"))
    )

    assert error.code == "ATTEMPT_KEY_REUSED"
    assert ExpenseRequest.objects.count() == 1


@pytest.mark.django_db
@pytest.mark.parametrize(
    ("changes", "code"),
    [
        ({"payee": "   "}, "PAYEE_REQUIRED"),
        ({"payee": "س" * 161}, "PAYEE_TOO_LONG"),
        ({"purpose": ""}, "PURPOSE_REQUIRED"),
        ({"purpose": "س" * 501}, "PURPOSE_TOO_LONG"),
        ({"amount": Decimal("0")}, "AMOUNT_INVALID"),
        ({"amount": Decimal("-5")}, "AMOUNT_INVALID"),
        ({"amount": Decimal("1.005")}, "AMOUNT_INVALID"),
        ({"expense_date": date.today() + timedelta(days=400)}, "EXPENSE_DATE_INVALID"),
        ({"source": "bank"}, "SOURCE_UNKNOWN"),
        ({"currency": "EUR"}, "CURRENCY_UNKNOWN"),
    ],
)
def test_a_request_says_what_it_pays_to_whom_and_when(
    keeper: User, kind: ExpenseType, changes: dict[str, Any], code: str
) -> None:
    error = refused(InvalidInput, lambda: submit(keeper, kind, **changes))

    assert error.code == code
    assert not ExpenseRequest.objects.exists()


@pytest.mark.django_db
def test_the_limits_themselves_are_taken(keeper: User, kind: ExpenseType) -> None:
    written = submit(
        keeper,
        kind,
        payee="س" * 160,
        purpose="ب" * 500,
        amount=Decimal("0.01"),
        currency=" usd ",
        expense_date=today(),
    )

    assert (len(written.payee), len(written.purpose), written.currency_id) == (160, 500, "USD")


@pytest.mark.django_db
def test_a_request_is_not_written_in_a_currency_out_of_use(keeper: User, kind: ExpenseType) -> None:
    Currency.objects.filter(code="USD").update(is_active=False)

    error = refused(InvalidInput, lambda: submit(keeper, kind, currency="USD"))

    assert error.code == "CURRENCY_UNKNOWN"
    assert not ExpenseRequest.objects.exists()


@pytest.mark.django_db
def test_a_request_is_not_written_under_a_stopped_or_missing_kind(
    finance_manager: User, keeper: User, kind: ExpenseType
) -> None:
    services.change_expense_type(actor=finance_manager, type_id=kind.pk, is_active=False)

    stopped = refused(InvalidState, lambda: submit(keeper, kind))
    missing = refused(InvalidState, lambda: submit(keeper, kind, type_id=kind.pk + 99))

    assert (stopped.code, missing.code) == ("EXPENSE_TYPE_INACTIVE", "EXPENSE_TYPE_NOT_FOUND")
    assert not ExpenseRequest.objects.exists()


# The dean's approval on paper.


@pytest.mark.django_db
def test_the_finance_manager_records_the_paper_approval(
    finance_manager: User, keeper: User, kind: ExpenseType
) -> None:
    written = submit(keeper, kind)
    before = timezone.now()

    approved = approve(finance_manager, written, reference="  ع/٢٠٢٦/١٤ ")

    assert approved.status == ExpenseRequest.Status.APPROVED
    assert (approved.approval_reference, approved.approval_date) == ("ع/٢٠٢٦/١٤", today())
    assert approved.approval_recorded_by == finance_manager
    assert approved.approval_recorded_at is not None
    assert before <= approved.approval_recorded_at <= timezone.now()
    event = AuditEvent.objects.get(action="expenses.request.record_approval")
    assert event.data == {
        "version": 1,
        "reference": "ع/٢٠٢٦/١٤",
        "approved_on": today().isoformat(),
    }


@pytest.mark.django_db
def test_only_the_finance_manager_records_an_approval(keeper: User, kind: ExpenseType) -> None:
    written = submit(keeper, kind)

    error = refused(NotAllowed, lambda: approve(keeper, written))

    assert error.code == "ROLE_REQUIRED"
    written.refresh_from_db()
    assert written.status == ExpenseRequest.Status.AWAITING_APPROVAL


@pytest.mark.django_db
def test_an_approval_sent_again_with_its_key_is_recorded_once(
    finance_manager: User, keeper: User, kind: ExpenseType
) -> None:
    written = submit(keeper, kind)
    first = approve(finance_manager, written, key="approval-attempt-same")

    again = approve(finance_manager, written, key="approval-attempt-same")

    assert again == first
    assert AuditEvent.objects.filter(action="expenses.request.record_approval").count() == 1


@pytest.mark.django_db
def test_an_approval_is_not_recorded_twice(
    finance_manager: User, keeper: User, kind: ExpenseType
) -> None:
    written = approve(finance_manager, submit(keeper, kind))

    error = refused(InvalidState, lambda: approve(finance_manager, written, reference="آخر"))

    assert error.code == "EXPENSE_REQUEST_NOT_AWAITING"
    assert error.state == {"status": "approved", "approval_reference": "ع/٢٠٢٦/١٤"}


@pytest.mark.django_db
def test_an_approval_names_the_version_it_was_given_to(
    finance_manager: User, keeper: User, kind: ExpenseType
) -> None:
    written = submit(keeper, kind)
    change(keeper, written, kind, amount=Decimal("160000.00"))

    error = refused(Conflict, lambda: approve(finance_manager, written, version=1))

    assert error.code == "EXPENSE_REQUEST_CHANGED"
    assert error.state == {"version": 2, "status": "awaiting_approval"}
    written.refresh_from_db()
    assert written.status == ExpenseRequest.Status.AWAITING_APPROVAL


@pytest.mark.django_db
@pytest.mark.parametrize(
    ("changes", "code"),
    [
        ({"reference": "  "}, "APPROVAL_REFERENCE_REQUIRED"),
        ({"reference": "م" * 121}, "APPROVAL_REFERENCE_TOO_LONG"),
        ({"approved_on": date.today() + timedelta(days=400)}, "APPROVAL_DATE_INVALID"),
        ({"approved_on": date.today() - timedelta(days=1)}, "APPROVAL_BEFORE_REQUEST"),
    ],
)
def test_an_approval_says_its_reference_and_its_day(
    finance_manager: User, keeper: User, kind: ExpenseType, changes: dict[str, Any], code: str
) -> None:
    written = submit(keeper, kind)
    if "approved_on" in changes and changes["approved_on"] < today():
        changes["approved_on"] = today() - timedelta(days=1)

    error = refused(InvalidInput, lambda: approve(finance_manager, written, **changes))

    assert error.code == code
    written.refresh_from_db()
    assert written.status == ExpenseRequest.Status.AWAITING_APPROVAL


@pytest.mark.django_db
def test_an_approval_of_the_longest_reference_on_the_day_is_taken(
    finance_manager: User, keeper: User, kind: ExpenseType
) -> None:
    approved = approve(finance_manager, submit(keeper, kind), reference="م" * 120)

    assert len(approved.approval_reference) == 120


# Changing a request.


@pytest.mark.django_db
def test_a_change_counts_a_new_version(keeper: User, kind: ExpenseType) -> None:
    written = submit(keeper, kind)

    changed = change(keeper, written, kind, amount=Decimal("160000.00"), payee=" شركة أخرى ")

    assert (changed.version, changed.status) == (2, ExpenseRequest.Status.AWAITING_APPROVAL)
    assert (changed.amount, changed.payee) == (Decimal("160000.00"), "شركة أخرى")
    event = AuditEvent.objects.get(action="expenses.request.change")
    assert event.data["before"]["amount"] == "150000.00"
    assert event.data["after"]["amount"] == "160000.00"
    assert (event.data["version"], event.data["voided_approval"]) == (2, None)


@pytest.mark.django_db
def test_a_change_after_approval_voids_it(
    finance_manager: User, keeper: User, kind: ExpenseType
) -> None:
    approved = approve(finance_manager, submit(keeper, kind))

    changed = change(keeper, approved, kind, purpose="صيانة المولد")

    assert (changed.status, changed.version) == (ExpenseRequest.Status.AWAITING_APPROVAL, 2)
    assert (changed.approval_reference, changed.approval_date) == ("", None)
    assert (changed.approval_recorded_by, changed.approval_recorded_at) == (None, None)
    event = AuditEvent.objects.get(action="expenses.request.change")
    assert event.data["voided_approval"] == "ع/٢٠٢٦/١٤"

    again = approve(finance_manager, changed, reference="ع/٢٠٢٦/١٥")
    assert (again.status, again.approval_reference) == ("approved", "ع/٢٠٢٦/١٥")


@pytest.mark.django_db
def test_a_change_names_the_version_it_changes(keeper: User, kind: ExpenseType) -> None:
    written = submit(keeper, kind)
    change(keeper, written, kind, amount=Decimal("1.00"))

    error = refused(Conflict, lambda: change(keeper, written, kind, version=1, payee="غيره"))

    assert error.code == "EXPENSE_REQUEST_CHANGED"
    written.refresh_from_db()
    assert (written.version, written.payee) == (2, "شركة النيل للصيانة")


@pytest.mark.django_db
def test_a_change_that_changes_nothing_is_refused(keeper: User, kind: ExpenseType) -> None:
    written = submit(keeper, kind)

    error = refused(
        InvalidInput, lambda: change(keeper, written, kind, payee=" شركة النيل للصيانة")
    )

    assert error.code == "NOTHING_TO_CHANGE"
    written.refresh_from_db()
    assert written.version == 1


@pytest.mark.django_db
def test_a_change_sent_again_with_its_key_is_written_once(keeper: User, kind: ExpenseType) -> None:
    written = submit(keeper, kind)
    first = change(keeper, written, kind, key="change-attempt-same", version=1, payee="غيره")

    again = change(keeper, written, kind, key="change-attempt-same", version=1, payee="غيره")

    assert (again, again.version) == (first, 2)
    assert AuditEvent.objects.filter(action="expenses.request.change").count() == 1


@pytest.mark.django_db
def test_a_request_keeps_its_stopped_kind_but_takes_no_new_stopped_one(
    finance_manager: User, keeper: User, kind: ExpenseType
) -> None:
    written = submit(keeper, kind)
    other = services.add_expense_type(actor=finance_manager, name="وقود")
    for stopped in (kind, other):
        services.change_expense_type(actor=finance_manager, type_id=stopped.pk, is_active=False)

    kept = change(keeper, written, kind, payee="غيره")
    error = refused(InvalidState, lambda: change(keeper, kept, other))

    assert kept.type == kind
    assert error.code == "EXPENSE_TYPE_INACTIVE"


@pytest.mark.django_db
def test_an_accountant_changes_no_request(
    accountant: User, keeper: User, kind: ExpenseType
) -> None:
    written = submit(keeper, kind)

    error = refused(NotAllowed, lambda: change(accountant, written, kind, payee="غيره"))

    assert error.code == "ROLE_REQUIRED"


# Cancelling a request.


@pytest.mark.django_db
@pytest.mark.parametrize("approved", [False, True])
def test_the_finance_manager_cancels_a_request_not_paid(
    finance_manager: User, keeper: User, kind: ExpenseType, approved: bool
) -> None:
    written = submit(keeper, kind)
    if approved:
        written = approve(finance_manager, written)

    cancelled = cancel(finance_manager, written, reason="  أُلغيت   الصيانة ")

    assert cancelled.status == ExpenseRequest.Status.CANCELLED
    assert (cancelled.cancel_reason, cancelled.cancelled_by) == ("أُلغيت الصيانة", finance_manager)
    cancelled.refresh_from_db()
    assert cancelled.approval_reference == ("ع/٢٠٢٦/١٤" if approved else "")
    event = AuditEvent.objects.get(action="expenses.request.cancel")
    assert event.data == {
        "was": "approved" if approved else "awaiting_approval",
        "reason": "أُلغيت الصيانة",
        "version": 1,
    }


@pytest.mark.django_db
def test_only_the_finance_manager_cancels(keeper: User, kind: ExpenseType) -> None:
    written = submit(keeper, kind)

    error = refused(NotAllowed, lambda: cancel(keeper, written))

    assert error.code == "ROLE_REQUIRED"


@pytest.mark.django_db
def test_a_cancel_needs_its_reason(finance_manager: User, keeper: User, kind: ExpenseType) -> None:
    written = submit(keeper, kind)

    empty = refused(InvalidInput, lambda: cancel(finance_manager, written, reason=" "))
    long = refused(InvalidInput, lambda: cancel(finance_manager, written, reason="س" * 501))

    assert (empty.code, long.code) == ("CANCEL_REASON_REQUIRED", "CANCEL_REASON_TOO_LONG")


@pytest.mark.django_db
def test_a_cancel_sent_again_with_its_key_is_recorded_once(
    finance_manager: User, keeper: User, kind: ExpenseType
) -> None:
    written = submit(keeper, kind)
    first = cancel(finance_manager, written, key="cancel-attempt-same")

    again = cancel(finance_manager, written, key="cancel-attempt-same")

    assert again == first
    assert AuditEvent.objects.filter(action="expenses.request.cancel").count() == 1


@pytest.mark.django_db
def test_a_cancelled_request_is_not_changed_approved_or_cancelled_again(
    finance_manager: User, keeper: User, kind: ExpenseType
) -> None:
    cancelled = cancel(finance_manager, submit(keeper, kind))

    changed = refused(InvalidState, lambda: change(keeper, cancelled, kind, payee="غيره"))
    approved = refused(InvalidState, lambda: approve(finance_manager, cancelled))
    again = refused(InvalidState, lambda: cancel(finance_manager, cancelled))

    assert (changed.code, approved.code, again.code) == (
        "EXPENSE_REQUEST_CLOSED",
        "EXPENSE_REQUEST_NOT_AWAITING",
        "EXPENSE_REQUEST_CLOSED",
    )
    assert changed.state == {"status": "cancelled"}


@pytest.mark.django_db
def test_a_missing_request_is_named(finance_manager: User) -> None:
    error = refused(
        InvalidState,
        lambda: services.cancel_expense_request(
            actor=finance_manager, request_id=1, reason="س", attempt_key="cancel-attempt-none"
        ),
    )

    assert error.code == "EXPENSE_REQUEST_NOT_FOUND"


# Reading.


@pytest.mark.django_db
def test_those_who_spend_read_the_requests_latest_first(
    keeper: User, accountant: User, kind: ExpenseType
) -> None:
    first = submit(keeper, kind)
    second = submit(keeper, kind)

    assert list(services.expense_requests_for(keeper)) == [second, first]
    assert refused(NotAllowed, lambda: services.expense_requests_for(accountant)).code == (
        "ROLE_REQUIRED"
    )


# What the database holds on its own.


def _row(kind: ExpenseType, by: User, **fields: Any) -> ExpenseRequest:
    values: dict[str, Any] = {
        "number": 900 + ExpenseRequest.objects.count(),
        "type": kind,
        "payee": "مستفيد",
        "purpose": "بيان",
        "expense_date": today(),
        "currency_id": "SDG",
        "amount": Decimal("10.00"),
        "source": "cash",
        "status": "awaiting_approval",
        "created_by": by,
    }
    values.update(fields)
    return ExpenseRequest.objects.create(**values)


APPROVAL = {
    "approval_reference": "ع/١",
    "approval_date": date(2026, 12, 1),
    "approval_recorded_at": timezone.now(),
}


@pytest.mark.django_db
@pytest.mark.parametrize(
    "fields",
    [
        {"amount": Decimal("0")},
        {"payee": ""},
        {"payee": " مستفيد"},
        {"purpose": ""},
        {"purpose": "بيان "},
        {"status": "lost"},
        {"source": "bank"},
        {"version": 0},
        {"status": "approved"},
        {"status": "paid"},
        {"status": "approved", **APPROVAL, "approval_reference": ""},
        {"status": "approved", **APPROVAL, "approval_reference": " ع/١"},
        {"status": "approved", **APPROVAL, "approval_date": None},
        {"status": "approved", **APPROVAL, "approval_recorded_at": None},
        {"status": "awaiting_approval", "approval_reference": "ع/١"},
        {"status": "awaiting_approval", "approval_date": date(2026, 12, 1)},
        {"status": "cancelled"},
        {"status": "awaiting_approval", "cancel_reason": "سبب"},
    ],
)
def test_the_database_refuses_a_request_that_does_not_add_up(
    finance_manager: User, kind: ExpenseType, fields: dict[str, Any]
) -> None:
    assert db_refuses(lambda: _row(kind, finance_manager, **fields))


@pytest.mark.django_db
def test_the_database_takes_an_approved_request_with_its_approval(
    finance_manager: User, kind: ExpenseType
) -> None:
    approved = _row(
        kind, finance_manager, status="approved", approval_recorded_by=finance_manager, **APPROVAL
    )
    closing = {
        "status": "cancelled",
        "cancel_reason": "سبب",
        "cancelled_by": finance_manager,
        "cancelled_at": timezone.now(),
    }
    cancelled = _row(kind, finance_manager, **closing)
    cancelled_after_approval = _row(
        kind, finance_manager, approval_recorded_by=finance_manager, **APPROVAL, **closing
    )

    assert approved.pk
    assert cancelled.pk
    assert cancelled_after_approval.approval_reference == "ع/١"
    assert db_refuses(lambda: _row(kind, finance_manager, approval_reference="ع/١", **closing))
    assert db_refuses(
        lambda: _row(
            kind,
            finance_manager,
            approval_recorded_by=finance_manager,
            **{**APPROVAL, "approval_date": None},
            **closing,
        )
    )
    for missing in ("approval_recorded_by", "approval_recorded_at"):
        assert db_refuses(
            lambda missing=missing: ExpenseRequest.objects.filter(pk=approved.pk).update(
                **{missing: None}
            )
        )
    assert db_refuses(
        lambda: ExpenseRequest.objects.filter(pk=cancelled.pk).update(cancelled_by=None)
    )


@pytest.mark.django_db
def test_the_database_keeps_one_request_per_number(
    finance_manager: User, kind: ExpenseType
) -> None:
    _row(kind, finance_manager, number=5)

    assert db_refuses(lambda: _row(kind, finance_manager, number=5))


@pytest.mark.django_db
def test_a_request_is_never_removed_and_its_number_never_changes(
    finance_manager: User, keeper: User, kind: ExpenseType
) -> None:
    row = _row(kind, finance_manager)
    rows = ExpenseRequest.objects.filter(pk=row.pk)

    assert db_refuses(rows.delete)
    assert db_refuses(lambda: rows.update(number=row.number + 1))
    assert db_refuses(lambda: rows.update(created_by=keeper))
    assert db_refuses(lambda: rows.update(created_at=timezone.now()))
    assert db_refuses(lambda: rows.update(version=0))


@pytest.mark.django_db
def test_a_request_moves_forward_through_its_versions(
    finance_manager: User, kind: ExpenseType
) -> None:
    row = _row(kind, finance_manager, version=3)
    rows = ExpenseRequest.objects.filter(pk=row.pk)

    assert db_refuses(lambda: rows.update(version=2))
    assert not db_refuses(lambda: rows.update(version=4, payee="غيره"))


def refused_as(message: str, action: Any) -> None:
    """The database refuses the write, and for this reason and no other."""
    with pytest.raises(IntegrityError, match=message), transaction.atomic():
        action()


NEW_VERSION = "asks for changes only in a new version"
WAITS = "waits for its approval"
VOIDED = "is voided only by a new version"
AS_RECORDED = "is kept as it was recorded"
UNAPPROVED = {
    "status": "awaiting_approval",
    "approval_reference": "",
    "approval_date": None,
    "approval_recorded_by": None,
    "approval_recorded_at": None,
}
ASKED = [
    {"amount": Decimal("1500000.00")},
    {"currency_id": "USD"},
    {"payee": "غيره"},
    {"purpose": "غيره"},
    {"expense_date": date(2026, 1, 1)},
]


@pytest.mark.django_db
@pytest.mark.parametrize("asked", ASKED)
def test_the_database_changes_what_an_approved_request_asks_for_only_with_its_approval_voided(
    finance_manager: User, keeper: User, kind: ExpenseType, asked: dict[str, Any]
) -> None:
    request = approve(finance_manager, submit(keeper, kind))
    rows = ExpenseRequest.objects.filter(pk=request.pk)

    # As it stands, approved: ten times the amount under the approval of a tenth of it.
    refused_as(NEW_VERSION, lambda: rows.update(**asked))
    # Counted a new version, and the approval of the old one still on it.
    refused_as(WAITS, lambda: rows.update(version=2, **asked))

    assert rows.update(version=2, **asked, **UNAPPROVED) == 1
    assert rows.get().status == "awaiting_approval"


@pytest.mark.django_db
def test_the_database_keeps_the_kind_an_approved_request_was_approved_under(
    finance_manager: User, keeper: User, kind: ExpenseType
) -> None:
    other = services.add_expense_type(actor=finance_manager, name="ضيافة")
    request = approve(finance_manager, submit(keeper, kind))

    refused_as(NEW_VERSION, lambda: ExpenseRequest.objects.filter(pk=request.pk).update(type=other))


@pytest.mark.django_db
def test_the_database_changes_what_a_waiting_request_asks_for_only_in_a_new_version(
    keeper: User, kind: ExpenseType
) -> None:
    # An approval names the version it was given to, so a version says one thing.
    request = submit(keeper, kind)
    rows = ExpenseRequest.objects.filter(pk=request.pk)

    refused_as(NEW_VERSION, lambda: rows.update(amount=Decimal("1500000.00")))

    assert rows.update(amount=Decimal("1500000.00"), version=2) == 1


@pytest.mark.django_db
@pytest.mark.parametrize(
    "recorded",
    [
        {"approval_reference": "ع/٢٠٢٦/٩٩"},
        {"approval_date": date(2026, 1, 1)},
        {"approval_recorded_at": timezone.now()},
    ],
)
def test_the_database_keeps_an_approval_as_it_was_recorded(
    finance_manager: User, keeper: User, kind: ExpenseType, recorded: dict[str, Any]
) -> None:
    request = approve(finance_manager, submit(keeper, kind))
    rows = ExpenseRequest.objects.filter(pk=request.pk)

    refused_as(AS_RECORDED, lambda: rows.update(**recorded))
    refused_as(AS_RECORDED, lambda: rows.update(approval_recorded_by=keeper))
    # Voided, and nothing said to have changed.
    refused_as(VOIDED, lambda: rows.update(**UNAPPROVED))


@pytest.mark.django_db
def test_the_database_approves_a_request_as_it_stands(
    finance_manager: User, keeper: User, kind: ExpenseType
) -> None:
    request = submit(keeper, kind)
    rows = ExpenseRequest.objects.filter(pk=request.pk)
    approval = {"status": "approved", "approval_recorded_by": finance_manager, **APPROVAL}

    # Approved and rewritten in one write: the approval would be of what nobody saw.
    refused_as(WAITS, lambda: rows.update(version=2, amount=Decimal("1500000.00"), **approval))

    assert rows.update(**approval) == 1


@pytest.mark.django_db
@pytest.mark.parametrize("closed", ["paid", "cancelled"])
def test_a_paid_or_cancelled_request_is_not_touched_again(
    finance_manager: User, kind: ExpenseType, closed: str
) -> None:
    extra: dict[str, Any] = (
        {**APPROVAL, "approval_recorded_by": finance_manager}
        if closed == "paid"
        else {
            "cancel_reason": "سبب",
            "cancelled_by": finance_manager,
            "cancelled_at": timezone.now(),
        }
    )
    row = _row(kind, finance_manager, status=closed, **extra)

    assert db_refuses(lambda: ExpenseRequest.objects.filter(pk=row.pk).update(payee="غيره"))


@pytest.mark.django_db
def test_a_kind_of_expense_is_never_removed(kind: ExpenseType) -> None:
    assert db_refuses(ExpenseType.objects.filter(pk=kind.pk).delete)


@pytest.mark.django_db
def test_a_kind_of_expense_keeps_who_added_it_and_when(kind: ExpenseType, keeper: User) -> None:
    rows = ExpenseType.objects.filter(pk=kind.pk)

    assert db_refuses(lambda: rows.update(created_by=keeper))
    assert db_refuses(lambda: rows.update(created_at=timezone.now()))
    # Its name and whether it is in use are changed by their command.
    assert not db_refuses(lambda: rows.update(name="صيانة", is_active=False))


# Over HTTP.


@pytest.mark.django_db
def test_a_request_over_http(
    client_for: ClientFor, finance_manager: User, keeper: User, kind: ExpenseType
) -> None:
    clerk = client_for(keeper)
    manager = client_for(finance_manager)
    body = {
        "type": kind.pk,
        "payee": "شركة النيل",
        "purpose": "صيانة",
        "expense_date": today().isoformat(),
        "currency": "SDG",
        "amount": "150000.00",
        "attempt_key": "http-expense-0001",
    }

    written = clerk.post(REQUESTS, body, format="json")
    assert written.status_code == 201, written.content
    shown = written.json()
    url = f"{REQUESTS}{shown['id']}/"
    assert (shown["status"], shown["status_label"], shown["type_name"]) == (
        "awaiting_approval",
        "بانتظار التصديق",
        "صيانة المباني",
    )
    assert (shown["amount"], shown["currency"], shown["created_by"]) == (
        "150000.00",
        "SDG",
        "أمين الخزينة",
    )

    changed = clerk.patch(
        url,
        {**body, "version": 1, "amount": "160000.00", "attempt_key": "http-change-attempt-01"},
        format="json",
    )
    assert changed.status_code == 200, changed.content.decode()
    assert changed.json()["version"] == 2

    approved = manager.post(
        f"{url}approval/",
        {
            "version": 2,
            "reference": "ع/١٤",
            "approved_on": today().isoformat(),
            "attempt_key": "http-approval-attempt-01",
        },
        format="json",
    )
    assert approved.status_code == 200, approved.content
    assert (approved.json()["status"], approved.json()["approval_recorded_by"]) == (
        "approved",
        "المدير المالي",
    )

    waiting = clerk.get(REQUESTS, {"status": "approved"})
    assert [row["id"] for row in waiting.json()["results"]] == [shown["id"]]
    assert clerk.get(REQUESTS, {"status": "paid"}).json()["count"] == 0

    cancelled = manager.post(
        f"{url}cancel/", {"reason": "أُجّلت", "attempt_key": "http-cancel-attempt-01"}, format="json"
    )
    assert (cancelled.status_code, cancelled.json()["cancelled_by"]) == (200, "المدير المالي")
    assert clerk.get(url).json()["cancel_reason"] == "أُجّلت"

    for path in ("", "approval/", "cancel/"):
        missing = manager.post(f"{REQUESTS}{shown['id'] + 1}/{path}", {}, format="json")
        assert missing.status_code in (404, 405)
    assert manager.get(f"{REQUESTS}{shown['id'] + 1}/").status_code == 404
    assert (
        manager.post(f"{REQUESTS}{shown['id'] + 1}/approval/", {}, format="json").status_code == 404
    )
    assert (
        manager.post(f"{REQUESTS}{shown['id'] + 1}/cancel/", {}, format="json").status_code == 404
    )
    assert manager.patch(f"{REQUESTS}{shown['id'] + 1}/", {}, format="json").status_code == 404
