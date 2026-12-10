"""What a student paid on paper before the system, for charges the system raised (2026-12-10).

The registrar records the amount with the paper's reference, and the finance
manager decides it. Approved, it pays the registration and tuition the student
owes; it is no receipt, so nothing enters a box and no day's revenue grows.
"""

from collections.abc import Callable
from decimal import Decimal
from typing import Any

import pytest
from django.db import IntegrityError, transaction

from apps.access.models import Role
from apps.audit.models import AuditEvent
from apps.college.models import Department, Term
from apps.fees import services as fees
from apps.fees.models import Charge, CreditEntry, OpeningBalance
from apps.identity.models import User
from apps.kernel.errors import Conflict, DomainError, InvalidInput, InvalidState, NotAllowed
from apps.payments import services
from apps.payments.models import PriorPayment, Receipt
from apps.permits.models import Permit
from apps.permits.tests.conftest import collect_whole, issue  # noqa: F401
from apps.students.models import Enrollment, TermRegistration
from apps.treasury.models import MoneyMovement
from conftest import Assign, ClientFor, MakeUser

D = Decimal
PRIOR = "/api/v1/payments/prior-payments/"
KEY = "prior-attempt-key-0001"
OTHER_KEY = "prior-attempt-key-0002"
PAPER = "إيصال ورقي 4471"


def record(
    actor: User, enrollment: Enrollment, amount: str = "400.00", **changes: Any
) -> PriorPayment:
    given: dict[str, Any] = {
        "enrollment_id": enrollment.pk,
        "amount": D(amount),
        "reference": PAPER,
        "attempt_key": KEY,
    }
    return services.record_prior_payment(actor=actor, **{**given, **changes})


def paid(enrollment: Enrollment) -> list[tuple[int, str, Decimal]]:
    """What each of the year's shares has paid, in the order they are collected."""
    return [
        (charge.term.half, charge.fee_type, charge.paid)
        for charge in sorted(
            Charge.objects.select_related("term").filter(enrollment=enrollment),
            key=lambda c: (c.term.half, c.fee_type != "registration"),
        )
    ]


NOTHING_PAID = [
    (1, "registration", D("0.00")),
    (1, "tuition", D("0.00")),
    (2, "registration", D("0.00")),
    (2, "tuition", D("0.00")),
]


@pytest.mark.django_db
def test_recorded_it_pays_nothing_and_approved_it_pays_the_charges_and_enters_no_box(
    registrar: User, finance_manager: User, registered: Enrollment, first_term: Term
) -> None:
    prior = record(registrar, registered, reference="  إيصال   ورقي 4471 ")

    assert (prior.status, prior.amount, prior.currency_id) == ("awaiting", D("400.00"), "USD")
    assert (prior.reference, prior.recorded_by) == (PAPER, registrar)
    assert paid(registered) == NOTHING_PAID
    assert not CreditEntry.objects.exists()
    recorded = AuditEvent.objects.get(action="payments.prior.record")
    assert (recorded.actor, recorded.data["amount"]) == (registrar, "400.00")

    approved = services.approve_prior_payment(
        actor=finance_manager, prior_id=prior.pk, attempt_key=KEY
    )

    assert (approved.status, approved.decided_by) == ("approved", finance_manager)
    opening = OpeningBalance.objects.get(enrollment=registered)
    assert (approved.opening, opening.reference, opening.created_by) == (
        opening,
        PAPER,
        finance_manager,
    )
    # It pays the shares as they are collected, and leaves no credit behind.
    assert paid(registered) == [
        (1, "registration", D("50.00")),
        (1, "tuition", D("300.00")),
        (2, "registration", D("50.00")),
        (2, "tuition", D("0.00")),
    ]
    entries = sorted(CreditEntry.objects.values_list("source", "amount"))
    assert entries == [
        ("applied", D("-300.00")),
        ("applied", D("-50.00")),
        ("applied", D("-50.00")),
        ("opening", D("400.00")),
    ]
    assert fees.credit_balance(registered) == D("0.00")
    assert TermRegistration.objects.get(enrollment=registered, term=first_term).payment_status == (
        TermRegistration.Payment.FULLY_REGISTERED
    )
    # No receipt, and nothing in a box or an account: it is not revenue of a day here.
    assert not Receipt.objects.exists()
    assert not MoneyMovement.objects.exists()
    statement = fees.statement(registrar, registered.pk)
    assert (statement.paid, statement.remaining) == (D("400.00"), D("300.00"))
    event = AuditEvent.objects.get(action="payments.prior.approve")
    assert (event.actor, event.data["opening_id"]) == (finance_manager, opening.pk)


@pytest.mark.django_db
def test_only_a_registrar_of_the_department_records_and_only_the_finance_manager_decides(
    registrar: User,
    ba_registrar: User,
    accountant: User,
    finance_manager: User,
    registered: Enrollment,
) -> None:
    with pytest.raises(InvalidState) as outside:
        record(ba_registrar, registered)
    assert outside.value.code == "ENROLLMENT_NOT_FOUND"
    for reader in (accountant, finance_manager):
        with pytest.raises(NotAllowed) as refused:
            record(reader, registered)
        assert refused.value.code == "ROLE_REQUIRED"
    assert not PriorPayment.objects.exists()

    prior = record(registrar, registered)
    for other in (registrar, accountant):
        with pytest.raises(NotAllowed):
            services.approve_prior_payment(actor=other, prior_id=prior.pk, attempt_key=KEY)
        with pytest.raises(NotAllowed):
            services.reject_prior_payment(actor=other, prior_id=prior.pk, reason="لا أصل له")
    prior.refresh_from_db()
    assert prior.status == "awaiting"
    assert paid(registered) == NOTHING_PAID
    # Each reads it where they read the file.
    assert services.prior_payments_for(accountant).count() == 1
    assert services.prior_payments_for(ba_registrar).count() == 0


@pytest.mark.django_db
def test_sent_again_with_its_key_each_step_is_done_once(
    registrar: User, finance_manager: User, registered: Enrollment
) -> None:
    prior = record(registrar, registered)
    assert record(registrar, registered).pk == prior.pk
    with pytest.raises(Conflict) as reused:
        record(registrar, registered, amount="300.00")
    assert reused.value.code == "ATTEMPT_KEY_REUSED"
    with pytest.raises(Conflict) as second:
        record(registrar, registered, attempt_key=OTHER_KEY)
    assert second.value.code == "PRIOR_PAYMENT_STANDING"
    assert second.value.state["prior_payment_id"] == prior.pk
    assert PriorPayment.objects.count() == 1
    assert AuditEvent.objects.filter(action="payments.prior.record").count() == 1

    for _ in range(2):
        approved = services.approve_prior_payment(
            actor=finance_manager, prior_id=prior.pk, attempt_key=KEY
        )
        assert approved.status == "approved"
    assert CreditEntry.objects.filter(source="opening").count() == 1
    assert fees.statement(registrar, registered.pk).paid == D("400.00")
    assert AuditEvent.objects.filter(action="payments.prior.approve").count() == 1
    with pytest.raises(InvalidState) as decided:
        services.approve_prior_payment(
            actor=finance_manager, prior_id=prior.pk, attempt_key=OTHER_KEY
        )
    assert decided.value.code == "PRIOR_PAYMENT_DECIDED"
    # Approved, it stands: no second one for the enrollment.
    with pytest.raises(Conflict):
        record(registrar, registered, attempt_key="prior-attempt-key-0003")


@pytest.mark.django_db
@pytest.mark.parametrize(
    ("changes", "code"),
    [
        ({"amount": D("0")}, "AMOUNT_INVALID"),
        ({"amount": D("-5")}, "AMOUNT_INVALID"),
        ({"amount": D("10.005")}, "AMOUNT_INVALID"),
        ({"amount": D("NaN")}, "AMOUNT_INVALID"),
        ({"amount": D("700.01")}, "PRIOR_OVER_DUE"),
        ({"reference": "   "}, "REFERENCE_REQUIRED"),
        ({"reference": "م" * 121}, "REFERENCE_TOO_LONG"),
    ],
)
def test_what_is_recorded_is_an_amount_within_what_is_owed_with_its_paper(
    registrar: User, registered: Enrollment, changes: dict[str, Any], code: str
) -> None:
    with pytest.raises(InvalidInput) as refused:
        record(registrar, registered, **changes)

    assert refused.value.code == code
    assert not PriorPayment.objects.exists()
    assert not AuditEvent.objects.filter(action="payments.prior.record").exists()


@pytest.mark.django_db
def test_all_that_is_owed_may_be_recorded_and_nothing_where_nothing_is_raised(
    registrar: User,
    finance_manager: User,
    registered: Enrollment,
    enrollment: Enrollment,
) -> None:
    # Not registered in a term yet: nothing is raised for the payment to cover.
    with pytest.raises(InvalidState) as early:
        record(registrar, enrollment)
    assert early.value.code == "NOTHING_DUE"

    whole = record(registrar, registered, amount="700.00")
    services.approve_prior_payment(actor=finance_manager, prior_id=whole.pk, attempt_key=KEY)
    assert fees.statement(registrar, registered.pk).remaining == D("0.00")
    assert fees.credit_balance(registered) == D("0.00")


@pytest.mark.django_db
def test_an_enrollment_with_an_opening_balance_takes_no_prior_payment(
    registrar: User, chief: User, registered: Enrollment
) -> None:
    fees.open_balance(
        actor=chief, enrollment=registered, reference="قالب بدء التشغيل", lines=[], credit=D("10")
    )

    with pytest.raises(Conflict) as refused:
        record(registrar, registered)

    assert refused.value.code == "OPENING_EXISTS"


@pytest.mark.django_db
def test_approval_waits_while_a_permit_stands_and_is_refused_when_less_is_owed(
    registrar: User,
    finance_manager: User,
    registered: Enrollment,
    first_term: Term,
    collect_whole: Callable[[Permit], Permit],  # noqa: F811
) -> None:
    prior = record(registrar, registered, amount="700.00")
    permit = issue(registrar, registered, first_term)

    with pytest.raises(Conflict) as held:
        services.approve_prior_payment(actor=finance_manager, prior_id=prior.pk, attempt_key=KEY)
    assert held.value.code == "PERMIT_OPEN"
    assert held.value.state["number"] == permit.number

    collect_whole(permit)
    with pytest.raises(InvalidState) as over:
        services.approve_prior_payment(
            actor=finance_manager, prior_id=prior.pk, attempt_key=OTHER_KEY
        )
    assert over.value.code == "PRIOR_OVER_DUE"
    assert over.value.state["due"] == "350.00"
    prior.refresh_from_db()
    assert prior.status == "awaiting"
    assert not OpeningBalance.objects.exists()


@pytest.mark.django_db
def test_rejected_for_a_reason_it_pays_nothing_and_another_may_be_recorded(
    registrar: User, finance_manager: User, registered: Enrollment
) -> None:
    prior = record(registrar, registered)
    with pytest.raises(InvalidInput) as blank:
        services.reject_prior_payment(actor=finance_manager, prior_id=prior.pk, reason="  ")
    assert blank.value.code == "REASON_REQUIRED"

    rejected = services.reject_prior_payment(
        actor=finance_manager, prior_id=prior.pk, reason="الإيصال لطالب آخر"
    )

    assert (rejected.status, rejected.decision_note) == ("rejected", "الإيصال لطالب آخر")
    assert (rejected.decided_by, rejected.opening) == (finance_manager, None)
    assert paid(registered) == NOTHING_PAID
    assert not CreditEntry.objects.exists()
    event = AuditEvent.objects.get(action="payments.prior.reject")
    assert event.data["reason"] == "الإيصال لطالب آخر"
    decisions: list[Callable[[], PriorPayment]] = [
        lambda: services.reject_prior_payment(
            actor=finance_manager, prior_id=prior.pk, reason="مرة أخرى"
        ),
        lambda: services.approve_prior_payment(
            actor=finance_manager, prior_id=prior.pk, attempt_key=KEY
        ),
    ]
    for decide in decisions:
        with pytest.raises(InvalidState) as decided:
            decide()
        assert decided.value.code == "PRIOR_PAYMENT_DECIDED"

    again = record(registrar, registered, amount="350.00", attempt_key=OTHER_KEY)
    assert (again.status, PriorPayment.objects.count()) == ("awaiting", 2)


@pytest.mark.django_db
def test_whoever_recorded_it_does_not_decide_it(
    make_user: MakeUser, assign: Assign, it_department: Department, registered: Enrollment
) -> None:
    # The college has one finance manager; here that person is also a registrar.
    both = make_user("مسجل ومدير مالي")
    assign(both, Role.REGISTRAR, it_department)
    assign(both, Role.FINANCE_MANAGER)
    prior = record(both, registered)

    refusals: list[DomainError] = []
    decisions: list[Callable[[], PriorPayment]] = [
        lambda: services.approve_prior_payment(actor=both, prior_id=prior.pk, attempt_key=KEY),
        lambda: services.reject_prior_payment(actor=both, prior_id=prior.pk, reason="لا أصل له"),
    ]
    for decide in decisions:
        with pytest.raises(NotAllowed) as own:
            decide()
        refusals.append(own.value)
    assert [refusal.code for refusal in refusals] == ["OWN_RECORD", "OWN_RECORD"]
    # The database holds the same rule, whatever the application does.
    with pytest.raises(IntegrityError), transaction.atomic():
        PriorPayment.objects.filter(pk=prior.pk).update(
            status="rejected", decided_by=both, decided_at=prior.recorded_at, decision_note="سبب"
        )
    prior.refresh_from_db()
    assert prior.status == "awaiting"
    assert paid(registered) == NOTHING_PAID


@pytest.mark.django_db
def test_the_database_keeps_a_prior_payment_as_recorded_and_as_decided(
    registrar: User, finance_manager: User, registered: Enrollment
) -> None:
    prior = record(registrar, registered)
    rows = PriorPayment.objects.filter(pk=prior.pk)

    for change in (
        lambda: rows.delete(),
        lambda: rows.update(amount=D("600.00")),
        lambda: rows.update(reference="ورقة أخرى"),
        # A decision says who made it and, approved, which document brought the money in.
        lambda: rows.update(status="approved"),
        lambda: PriorPayment.objects.create(
            enrollment=registered,
            currency_id="USD",
            amount=D("10.00"),
            reference="ورقة ثانية",
            recorded_by=registrar,
        ),
    ):
        with pytest.raises(IntegrityError), transaction.atomic():
            change()

    services.approve_prior_payment(actor=finance_manager, prior_id=prior.pk, attempt_key=KEY)
    for change in (lambda: rows.update(decision_note="تعديل"), lambda: rows.delete()):
        with pytest.raises(IntegrityError), transaction.atomic():
            change()
    prior.refresh_from_db()
    assert (prior.status, prior.amount, prior.reference) == ("approved", D("400.00"), PAPER)


@pytest.mark.django_db
def test_over_http_the_registrar_records_and_the_finance_manager_decides(
    client_for: ClientFor,
    registrar: User,
    accountant: User,
    finance_manager: User,
    registered: Enrollment,
) -> None:
    body = {
        "enrollment_id": registered.pk,
        "amount": "400.00",
        "reference": PAPER,
        "attempt_key": KEY,
    }
    desk, finance = client_for(registrar), client_for(finance_manager)

    assert client_for(accountant).post(PRIOR, body, format="json").status_code == 403
    malformed = desk.post(PRIOR, {**body, "amount": "كثير", "reference": ""}, format="json")
    assert malformed.status_code == 400
    assert set(malformed.json()["field_errors"]) == {"amount", "reference"}
    over = desk.post(PRIOR, {**body, "amount": "900.00"}, format="json")
    assert (over.status_code, over.json()["code"]) == (400, "PRIOR_OVER_DUE")

    recorded = desk.post(PRIOR, body, format="json")
    assert recorded.status_code == 201, recorded.content
    prior = recorded.json()
    assert (prior["status"], prior["amount"], prior["currency"]) == ("awaiting", "400.00", "USD")
    assert (prior["due_now"], prior["student"]["name_ar"]) == ("700.00", "منى خالد عبد الله")
    assert desk.post(PRIOR, body, format="json").json()["id"] == prior["id"]

    waiting = finance.get(PRIOR, {"status": "awaiting"}).json()
    assert [row["id"] for row in waiting["results"]] == [prior["id"]]
    assert desk.get(PRIOR, {"enrollment": registered.pk}).json()["count"] == 1
    assert finance.get(PRIOR, {"status": "approved"}).json()["count"] == 0

    approval = f"{PRIOR}{prior['id']}/approval/"
    rejection = f"{PRIOR}{prior['id']}/rejection/"
    assert desk.post(approval, {"attempt_key": KEY}, format="json").status_code == 403
    assert finance.post(rejection, {"reason": ""}, format="json").status_code == 400
    approved = finance.post(approval, {"attempt_key": KEY}, format="json")
    assert approved.status_code == 200, approved.content
    assert (approved.json()["status"], approved.json()["due_now"]) == ("approved", None)
    assert approved.json()["decided_by"] == finance_manager.full_name
    late = finance.post(rejection, {"reason": "بعد الاعتماد"}, format="json")
    assert (late.status_code, late.json()["code"]) == (409, "PRIOR_PAYMENT_DECIDED")
    assert (
        finance.post(
            f"{PRIOR}999999/approval/", {"attempt_key": OTHER_KEY}, format="json"
        ).status_code
        == 409
    )
