"""The dean's decision in the system (FEATURE_DEAN_APPROVAL, the developer's decision of
2026-12-12): approve, return for changes, or reject the version of a request in front of
the dean. The paper approval stays beside it."""

from datetime import timedelta
from decimal import Decimal
from typing import Any

import pytest
from django.db import connection
from django.utils import timezone

from apps.access.models import Role
from apps.audit.models import AuditEvent
from apps.expenses import services
from apps.expenses.models import DeanDecision, ExpenseRequest, ExpenseType
from apps.expenses.tests.test_expense_requests import (
    KEYS,
    approve,
    cancel,
    change,
    db_refuses,
    refused,
    submit,
)
from apps.expenses.tests.test_expense_vouchers import box, pay  # noqa: F401 - fixture shared
from apps.identity.models import User
from apps.kernel.errors import Conflict, InvalidInput, InvalidState, NotAllowed
from apps.treasury.models import CashSession
from conftest import Assign, MakeUser

Decision = DeanDecision.Decision
Status = ExpenseRequest.Status


@pytest.fixture(autouse=True)
def dean_account_on(settings: Any) -> None:
    settings.FEATURE_DEAN_APPROVAL = True


@pytest.fixture
def kind(finance_manager: User) -> ExpenseType:
    return services.add_expense_type(actor=finance_manager, name="صيانة المباني")


def decide(
    actor: User,
    request: ExpenseRequest,
    decision: str = Decision.APPROVED,
    reason: str = "",
    key: str | None = None,
    version: int | None = None,
) -> DeanDecision:
    return services.decide_as_dean(
        actor=actor,
        request_id=request.pk,
        version=request.version if version is None else version,
        decision=decision,
        reason=reason,
        attempt_key=key or next(KEYS),
    )


def fresh(request: ExpenseRequest) -> ExpenseRequest:
    return ExpenseRequest.objects.get(pk=request.pk)


# The path.


@pytest.mark.django_db
def test_the_dean_approves_the_version_in_front_of_them_and_its_number_is_the_reference(
    dean: User, keeper: User, kind: ExpenseType
) -> None:
    request = submit(keeper, kind)

    made = decide(dean, request)

    request = fresh(request)
    assert (made.decision, made.version, made.decided_by, made.reason) == (
        Decision.APPROVED,
        1,
        dean,
        "",
    )
    assert made.reference == f"DA-{made.number:05d}"
    assert (request.status, request.approval_reference, request.approval_date) == (
        Status.APPROVED,
        made.reference,
        timezone.localdate(),
    )
    assert request.approval_recorded_by == dean
    # The decision keeps what the dean was shown.
    shown = (made.type_id, made.payee, made.purpose, made.expense_date)
    assert shown == (request.type_id, request.payee, request.purpose, request.expense_date)
    assert (made.currency_id, made.amount, made.source) == ("SDG", Decimal("150000.00"), "cash")
    event = AuditEvent.objects.get(action="expenses.request.dean_decide")
    assert (event.actor, event.object_id) == (dean, str(request.pk))
    assert event.data["decision"] == "approved"
    assert event.data["decision_number"] == made.number


@pytest.mark.django_db
def test_an_approval_in_the_system_is_paid_with_its_decision_on_the_voucher(
    dean: User,
    keeper: User,
    kind: ExpenseType,
    box: CashSession,  # noqa: F811
) -> None:
    request = submit(keeper, kind)
    made = decide(dean, request)

    voucher = pay(keeper, fresh(request))

    assert voucher.approval_reference == made.reference
    assert fresh(request).status == Status.PAID


@pytest.mark.django_db
def test_a_returned_request_is_changed_and_goes_back_to_the_dean_as_a_new_version(
    dean: User, keeper: User, kind: ExpenseType
) -> None:
    request = submit(keeper, kind)
    returned = decide(dean, request, Decision.RETURNED, "  أرفقوا  عرض سعر ثانٍ ")
    assert (returned.reason, fresh(request).status) == ("أرفقوا عرض سعر ثانٍ", Status.RETURNED)

    changed = change(keeper, fresh(request), kind, amount=Decimal("120000.00"))

    assert (changed.status, changed.version) == (Status.AWAITING_APPROVAL, 2)
    event = AuditEvent.objects.filter(action="expenses.request.change").latest("id")
    assert "أعاده العميد" in event.summary
    approved = decide(dean, changed)
    assert (approved.version, approved.amount) == (2, Decimal("120000.00"))
    assert list(fresh(request).decisions.values_list("decision", "version")) == [
        ("approved", 2),
        ("returned", 1),
    ]


@pytest.mark.django_db
def test_a_returned_request_may_be_cancelled_instead(
    dean: User, finance_manager: User, keeper: User, kind: ExpenseType
) -> None:
    request = submit(keeper, kind)
    decide(dean, request, Decision.RETURNED, "لا حاجة إليه هذا الفصل")

    assert cancel(finance_manager, fresh(request)).status == Status.CANCELLED


@pytest.mark.django_db
def test_a_rejection_is_final(
    dean: User,
    finance_manager: User,
    keeper: User,
    kind: ExpenseType,
    box: CashSession,  # noqa: F811
) -> None:
    request = submit(keeper, kind)
    made = decide(dean, request, Decision.REJECTED, "خارج الميزانية")
    request = fresh(request)
    assert (made.reason, request.status) == ("خارج الميزانية", Status.REJECTED)

    calls = {
        "change": lambda: change(keeper, request, kind, payee="مستفيد آخر"),
        "cancel": lambda: cancel(finance_manager, request),
        "paper": lambda: approve(finance_manager, request),
        "pay": lambda: pay(keeper, request),
        "decide": lambda: decide(dean, request),
    }
    codes = {name: refused(InvalidState, call).code for name, call in calls.items()}

    assert codes == {
        "change": "EXPENSE_REQUEST_CLOSED",
        "cancel": "EXPENSE_REQUEST_CLOSED",
        "paper": "EXPENSE_REQUEST_NOT_AWAITING",
        "pay": "EXPENSE_REQUEST_CLOSED",
        "decide": "EXPENSE_REQUEST_NOT_AWAITING",
    }
    assert fresh(request).status == Status.REJECTED


@pytest.mark.django_db
def test_a_change_after_the_deans_approval_voids_it_and_keeps_the_decision(
    dean: User, keeper: User, kind: ExpenseType
) -> None:
    request = submit(keeper, kind)
    made = decide(dean, request)

    changed = change(keeper, fresh(request), kind, payee="مستفيد آخر")

    assert (changed.status, changed.version, changed.approval_reference) == (
        Status.AWAITING_APPROVAL,
        2,
        "",
    )
    assert DeanDecision.objects.get(pk=made.pk).payee == "شركة النيل للصيانة"


@pytest.mark.django_db
def test_the_paper_approval_stays_beside_the_dean_account(
    finance_manager: User, keeper: User, kind: ExpenseType
) -> None:
    request = submit(keeper, kind)

    assert approve(finance_manager, request).status == Status.APPROVED
    assert not DeanDecision.objects.exists()


# What is asked of a decision.


@pytest.mark.django_db
@pytest.mark.parametrize("decision", [Decision.RETURNED, Decision.REJECTED])
def test_a_return_or_a_rejection_says_why(
    dean: User, keeper: User, kind: ExpenseType, decision: str
) -> None:
    request = submit(keeper, kind)

    error = refused(InvalidInput, lambda: decide(dean, request, decision, "   "))

    assert error.code == "DECISION_REASON_REQUIRED"
    assert (fresh(request).status, DeanDecision.objects.count()) == (Status.AWAITING_APPROVAL, 0)


@pytest.mark.django_db
def test_an_approval_takes_no_reason(dean: User, keeper: User, kind: ExpenseType) -> None:
    request = submit(keeper, kind)

    error = refused(InvalidInput, lambda: decide(dean, request, Decision.APPROVED, "موافق"))

    assert error.code == "DECISION_REASON_NOT_ASKED"


@pytest.mark.django_db
def test_a_decision_is_one_of_three(dean: User, keeper: User, kind: ExpenseType) -> None:
    request = submit(keeper, kind)

    error = refused(InvalidInput, lambda: decide(dean, request, "postponed", "بعد شهر"))

    assert error.code == "DECISION_UNKNOWN"


@pytest.mark.django_db
def test_a_reason_has_a_length(dean: User, keeper: User, kind: ExpenseType) -> None:
    request = submit(keeper, kind)

    error = refused(InvalidInput, lambda: decide(dean, request, Decision.RETURNED, "س" * 501))

    assert error.code == "DECISION_REASON_TOO_LONG"


@pytest.mark.django_db
def test_a_decision_on_a_version_the_dean_did_not_see_is_refused(
    dean: User, keeper: User, kind: ExpenseType
) -> None:
    request = submit(keeper, kind)
    shown = request.version
    change(keeper, request, kind, amount=Decimal("99000.00"))

    error = refused(Conflict, lambda: decide(dean, request, version=shown))

    assert (error.code, error.state["version"]) == ("EXPENSE_REQUEST_CHANGED", 2)
    assert fresh(request).status == Status.AWAITING_APPROVAL


@pytest.mark.django_db
def test_a_paper_reference_does_not_take_the_shape_of_a_deans_decision(
    finance_manager: User, keeper: User, kind: ExpenseType
) -> None:
    request = submit(keeper, kind)

    error = refused(InvalidInput, lambda: approve(finance_manager, request, reference="da-00001"))

    assert error.code == "APPROVAL_REFERENCE_RESERVED"


# Who decides.


@pytest.mark.django_db
def test_nobody_decides_in_the_system_while_the_add_on_is_off(
    dean: User, keeper: User, kind: ExpenseType, settings: Any
) -> None:
    settings.FEATURE_DEAN_APPROVAL = False
    request = submit(keeper, kind)

    error = refused(NotAllowed, lambda: decide(dean, request))

    assert error.code == "DEAN_APPROVAL_OFF"
    assert fresh(request).status == Status.AWAITING_APPROVAL


@pytest.mark.django_db
@pytest.mark.parametrize("who", ["finance_manager", "keeper", "accountant"])
def test_only_the_dean_decides(
    who: str, keeper: User, kind: ExpenseType, request: pytest.FixtureRequest
) -> None:
    actor: User = request.getfixturevalue(who)
    asked = submit(keeper, kind)

    error = refused(NotAllowed, lambda: decide(actor, asked))

    assert (error.code, error.state["required_roles"]) == ("ROLE_REQUIRED", ["dean"])
    assert not DeanDecision.objects.exists()


@pytest.mark.django_db
def test_a_stand_in_decides_while_their_dated_grant_lasts(
    keeper: User, kind: ExpenseType, make_user: MakeUser, assign: Assign
) -> None:
    now = timezone.now()
    stand_in = make_user("نائب العميد")
    grant = assign(
        stand_in, Role.DEAN, starts_at=now - timedelta(days=1), ends_at=now + timedelta(days=6)
    )
    request = submit(keeper, kind)

    assert decide(stand_in, request).decided_by == stand_in

    grant.ends_at = now - timedelta(minutes=1)
    grant.save()
    later = submit(keeper, kind)
    error = refused(NotAllowed, lambda: decide(stand_in, later))
    assert error.code == "ROLE_REQUIRED"


@pytest.mark.django_db
def test_the_dean_does_not_decide_on_a_request_they_prepared(
    dean: User, kind: ExpenseType, assign: Assign
) -> None:
    assign(dean, Role.TREASURY_OPERATOR)
    request = submit(dean, kind)

    error = refused(NotAllowed, lambda: decide(dean, request))

    assert error.code == "DEAN_OWN_REQUEST"
    assert fresh(request).status == Status.AWAITING_APPROVAL


# Sent again.


@pytest.mark.django_db
def test_a_decision_sent_again_with_its_key_is_given_once(
    dean: User, keeper: User, kind: ExpenseType
) -> None:
    request = submit(keeper, kind)

    first = decide(dean, request, key="dean-decision-0001")
    again = decide(dean, request, key="dean-decision-0001")

    assert again.pk == first.pk
    assert DeanDecision.objects.count() == 1
    assert AuditEvent.objects.filter(action="expenses.request.dean_decide").count() == 1


@pytest.mark.django_db
def test_a_key_sent_again_with_another_decision_is_refused(
    dean: User, keeper: User, kind: ExpenseType
) -> None:
    request = submit(keeper, kind)
    decide(dean, request, key="dean-decision-0002")

    error = refused(
        Conflict, lambda: decide(dean, request, Decision.REJECTED, "لا", key="dean-decision-0002")
    )

    assert error.code == "ATTEMPT_KEY_REUSED"
    assert fresh(request).status == Status.APPROVED


# What the database holds on its own.


def run(sql: str, *params: Any) -> None:
    with connection.cursor() as cursor:
        cursor.execute(sql, params)


@pytest.mark.django_db
def test_a_decision_is_never_changed_or_removed(
    dean: User, keeper: User, kind: ExpenseType
) -> None:
    made = decide(dean, submit(keeper, kind))

    assert db_refuses(
        lambda: run("UPDATE expenses_deandecision SET amount = 1 WHERE id = %s", made.pk)
    )
    assert db_refuses(lambda: run("DELETE FROM expenses_deandecision WHERE id = %s", made.pk))


@pytest.mark.django_db
def test_the_database_takes_a_decision_only_on_a_request_waiting_as_it_stands(
    dean: User, finance_manager: User, keeper: User, kind: ExpenseType
) -> None:
    waiting = submit(keeper, kind)
    approved = approve(finance_manager, submit(keeper, kind))

    def write(request: ExpenseRequest, **changes: Any) -> None:
        fields: dict[str, Any] = {
            "number": 990_000 + request.pk,
            "request": request,
            "version": request.version,
            "decision": "returned",
            "reason": "سبب",
            "type": request.type,
            "payee": request.payee,
            "purpose": request.purpose,
            "expense_date": request.expense_date,
            "currency": request.currency,
            "amount": request.amount,
            "source": request.source,
            "decided_by": dean,
        }
        fields.update(changes)
        DeanDecision.objects.create(**fields)

    assert db_refuses(lambda: write(approved))
    assert db_refuses(lambda: write(waiting, amount=Decimal("1.00")))
    assert db_refuses(lambda: write(waiting, version=2))
    assert db_refuses(lambda: write(waiting, decision="approved"))  # an approval has no reason
    assert db_refuses(lambda: write(waiting, reason=""))  # a return says why
    assert db_refuses(lambda: write(waiting, decided_by=waiting.created_by))  # not their own


@pytest.mark.django_db
def test_the_database_returns_rejects_or_approves_in_the_deans_name_only_by_a_decision(
    dean: User, keeper: User, kind: ExpenseType
) -> None:
    request = submit(keeper, kind)
    other = submit(keeper, kind)
    made = decide(dean, other)

    for status in ("returned", "rejected"):
        assert db_refuses(
            lambda status=status: run(
                "UPDATE expenses_expenserequest SET status = %s WHERE id = %s", status, request.pk
            )
        )
    # An approval naming another request's decision.
    assert db_refuses(
        lambda: run(
            "UPDATE expenses_expenserequest SET status = 'approved', approval_reference = %s,"
            " approval_date = current_date, approval_recorded_by_id = %s,"
            " approval_recorded_at = now() WHERE id = %s",
            made.reference,
            dean.pk,
            request.pk,
        )
    )
    assert fresh(request).status == Status.AWAITING_APPROVAL


@pytest.mark.django_db
def test_the_database_keeps_a_rejected_request_as_it_was(
    dean: User, keeper: User, kind: ExpenseType
) -> None:
    request = submit(keeper, kind)
    decide(dean, request, Decision.REJECTED, "خارج الميزانية")

    assert db_refuses(
        lambda: run(
            "UPDATE expenses_expenserequest SET status = 'awaiting_approval', version = 2"
            " WHERE id = %s",
            request.pk,
        )
    )
    assert db_refuses(
        lambda: run("UPDATE expenses_expenserequest SET payee = 'آخر' WHERE id = %s", request.pk)
    )


def at_commit(action: Any) -> bool:
    """True when the database refuses what `action` wrote, with its checks run as at commit."""

    def written_and_checked() -> None:
        action()
        run("SET CONSTRAINTS ALL IMMEDIATE")

    try:
        return db_refuses(written_and_checked)
    finally:
        run("SET CONSTRAINTS ALL DEFERRED")


def decision_row(request: ExpenseRequest, dean: User, decision: str, number: int) -> Any:
    def write() -> None:
        DeanDecision.objects.create(
            number=number,
            request=request,
            version=request.version,
            decision=decision,
            reason="" if decision == "approved" else "سبب",
            type=request.type,
            payee=request.payee,
            purpose=request.purpose,
            expense_date=request.expense_date,
            currency=request.currency,
            amount=request.amount,
            source=request.source,
            decided_by=dean,
        )

    return write


@pytest.mark.django_db
@pytest.mark.parametrize("decision", ["approved", "returned", "rejected"])
def test_the_database_refuses_a_decision_its_request_does_not_carry(
    dean: User, keeper: User, kind: ExpenseType, decision: str
) -> None:
    request = submit(keeper, kind)

    assert at_commit(decision_row(request, dean, decision, 980_001))
    assert fresh(request).status == Status.AWAITING_APPROVAL


@pytest.mark.django_db
def test_the_database_takes_a_decision_its_request_carries(
    dean: User, keeper: User, kind: ExpenseType
) -> None:
    request = submit(keeper, kind)

    def returned() -> None:
        decision_row(request, dean, "returned", 980_002)()
        run("UPDATE expenses_expenserequest SET status = 'returned' WHERE id = %s", request.pk)

    assert not at_commit(returned)


@pytest.mark.django_db
def test_the_database_keeps_a_returned_request_on_its_version_until_changed_or_cancelled(
    dean: User, keeper: User, kind: ExpenseType
) -> None:
    request = submit(keeper, kind)
    decide(dean, request, Decision.RETURNED, "ناقص")

    assert db_refuses(
        lambda: run(
            "UPDATE expenses_expenserequest SET status = 'awaiting_approval' WHERE id = %s",
            request.pk,
        )
    )
    assert db_refuses(
        lambda: run(
            "UPDATE expenses_expenserequest SET status = 'approved', approval_reference = 'ورقي/1',"
            " approval_date = current_date, approval_recorded_by_id = %s,"
            " approval_recorded_at = now() WHERE id = %s",
            keeper.pk,
            request.pk,
        )
    )


@pytest.mark.django_db
@pytest.mark.parametrize(
    ("status", "reference"),
    [("returned", ""), ("rejected", ""), ("approved", "DA-00001")],
)
def test_the_database_does_not_take_a_request_written_as_decided_by_the_dean(
    keeper: User, kind: ExpenseType, status: str, reference: str
) -> None:
    model = submit(keeper, kind)

    def write() -> None:
        approved = status == "approved"
        ExpenseRequest.objects.create(
            number=970_000,
            type=kind,
            payee=model.payee,
            purpose=model.purpose,
            expense_date=model.expense_date,
            currency=model.currency,
            amount=model.amount,
            source=model.source,
            status=status,
            approval_reference=reference,
            approval_date=timezone.localdate() if approved else None,
            approval_recorded_by=keeper if approved else None,
            approval_recorded_at=timezone.now() if approved else None,
            created_by=keeper,
        )

    assert db_refuses(write)
