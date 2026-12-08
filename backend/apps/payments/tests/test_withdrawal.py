"""Withdrawal: requested, paid for, then approved; or recorded on death or dropout.

The plan (§4.3): "Request, then payment, then approval. The student pays a flat
withdrawal fee, with one value before the cutoff and one after, and the
registrar records the reason and the reference. On death or dropout the
decision is recorded without payment and the debt stays. The file and the
receipts stay. Return or correction of the decision is on the original file
with a reference." Acceptance (§13): "a voluntary withdrawal is not approved
before the flat fee matching its timing is paid; a withdrawal on death is
recorded without payment and the debt stays visible."
"""

from collections.abc import Callable
from datetime import timedelta
from decimal import Decimal
from typing import Any

import pytest
from django.db import IntegrityError, connection, transaction
from django.utils import timezone

from apps.audit.models import AuditEvent
from apps.college import services as college
from apps.college.models import AcademicYear, FeeType, Term
from apps.college.tests.closing import close_directly
from apps.fees import services as fees
from apps.fees.models import Charge, ChargeRelief
from apps.identity.models import User
from apps.kernel.errors import DomainError
from apps.payments.tests.conftest import collect
from apps.payments.tests.paying import pay
from apps.permits import services
from apps.permits.models import Permit, PermitLine
from apps.permits.tests.conftest import issue, next_week
from apps.students import services as students
from apps.students.models import Enrollment, StatusDecision, TermRegistration
from apps.treasury.models import CashSession
from conftest import ClientFor

KEY = "withdrawal-attempt-key-0001"
OTHER_KEY = "withdrawal-attempt-key-0002"
BEFORE = {"SDG": Decimal("20000.00"), "USD": Decimal("20.00")}
AFTER = {"SDG": Decimal("80000.00"), "USD": Decimal("80.00")}


def refusal(action: Callable[[], Any]) -> str:
    with pytest.raises(DomainError) as caught:
        action()
    return caught.value.code


def withdraw(actor: User, enrollment: Enrollment, term: Term, **changes: Any) -> StatusDecision:
    values: dict[str, Any] = {
        "enrollment_id": enrollment.pk,
        "cause": "voluntary",
        "reason": "ظروف عائلية",
        "term_id": term.pk,
        "expires_on": next_week(),
        "attempt_key": KEY,
    }
    return services.request_withdrawal(actor=actor, **{**values, **changes})


def record_death(actor: User, enrollment: Enrollment, **changes: Any) -> StatusDecision:
    values: dict[str, Any] = {
        "enrollment_id": enrollment.pk,
        "cause": "death",
        "reason": "توفي الطالب",
        "reference": "خطاب الأسرة ١٢",
        "attempt_key": KEY,
    }
    return services.request_withdrawal(actor=actor, **{**values, **changes})


def starts(term: Term, days_from_today: int, cutoff_in: int | None = None) -> None:
    today = timezone.localdate()
    Term.objects.filter(pk=term.pk).update(
        actual_start=today + timedelta(days=days_from_today),
        cutoff_date=None if cutoff_in is None else today + timedelta(days=cutoff_in),
    )


@pytest.fixture
def priced(chief: User, year: AcademicYear, first_term: Term) -> Term:
    """The year's withdrawal fee is set, and its first term starts in ten days."""
    college.set_withdrawal_fee(
        actor=chief, year_id=year.pk, before=BEFORE, after=AFTER, effective_from=year_start(year)
    )
    starts(first_term, 10)
    return Term.objects.get(pk=first_term.pk)


def year_start(year: AcademicYear) -> Any:
    return timezone.localdate() - timedelta(days=30)


def the_permit(decision: StatusDecision) -> Permit:
    return Permit.objects.get(decision=decision, status=Permit.Status.ISSUED)


def owed(enrollment: Enrollment) -> list[tuple[str, int, Decimal, Decimal]]:
    return [
        (charge.fee_type, charge.term.half, charge.net, charge.paid)
        for charge in Charge.objects.filter(enrollment=enrollment).order_by("term__half", "id")
    ]


# Asked for, then paid, then approved.


@pytest.mark.django_db
def test_a_request_before_the_cutoff_issues_a_permit_for_the_fee_before_it(
    registrar: User, registered: Enrollment, priced: Term
) -> None:
    decision = withdraw(registrar, registered, priced)

    assert (decision.kind, decision.cause, decision.state, decision.timing) == (
        "withdrawal",
        "voluntary",
        "awaiting_payment",
        "before",
    )
    permit = the_permit(decision)
    assert (permit.kind, permit.currency_id, permit.total) == ("withdrawal", "USD", Decimal("20"))
    assert [(line.charge.fee_type, line.amount) for line in permit.lines.all()] == [
        ("withdrawal", Decimal("20.00"))
    ]
    registered.refresh_from_db()
    assert registered.admin_status == "active"
    event = AuditEvent.objects.get(action="permits.withdrawal.request")
    assert (event.actor, event.object_id) == (registrar, str(decision.pk))
    assert event.data["timing"] == "before"
    assert event.data["total"] == "20.00"


@pytest.mark.django_db
@pytest.mark.parametrize(
    ("start_in", "cutoff_in", "timing", "total"),
    [
        (0, None, "after", "80.00"),
        (-5, None, "after", "80.00"),
        (1, None, "before", "20.00"),
        (-5, 3, "before", "20.00"),
        (10, 0, "after", "80.00"),
    ],
    ids=[
        "the start day is after",
        "started",
        "the day before the start",
        "a later cutoff the registrar chose",
        "the chosen cutoff day is after",
    ],
)
def test_the_fee_follows_the_cutoff_the_term_has_today(
    registrar: User,
    registered: Enrollment,
    priced: Term,
    start_in: int,
    cutoff_in: int | None,
    timing: str,
    total: str,
) -> None:
    starts(priced, start_in, cutoff_in)

    decision = withdraw(registrar, registered, priced)

    assert decision.timing == timing
    assert the_permit(decision).total == Decimal(total)


@pytest.mark.django_db
def test_collecting_the_fee_approves_the_withdrawal_and_the_debt_stays(
    registrar: User, accountant: User, registered: Enrollment, priced: Term, box: CashSession
) -> None:
    decision = withdraw(registrar, registered, priced)
    before = owed(registered)

    collect(accountant, the_permit(decision))

    decision.refresh_from_db()
    registered.refresh_from_db()
    assert decision.state == "approved"
    assert decision.approved_at is not None
    assert registered.admin_status == "withdrawn"
    # The fee is paid; the term's registration and tuition are owed as they were.
    assert owed(registered) == [
        (fee_type, half, net, Decimal("20.00") if fee_type == "withdrawal" else paid)
        for fee_type, half, net, paid in before
    ]
    # Paying the withdrawal fee is not paying for the term.
    registration = TermRegistration.objects.get(enrollment=registered, term=priced)
    assert registration.payment_status == "unregistered"


@pytest.mark.django_db
def test_sending_the_request_again_with_its_key_answers_with_the_same_decision(
    registrar: User, registered: Enrollment, priced: Term
) -> None:
    first = withdraw(registrar, registered, priced)
    again = withdraw(registrar, registered, priced)

    assert again.pk == first.pk
    assert StatusDecision.objects.count() == 1
    assert Permit.objects.count() == 1
    assert Charge.objects.filter(fee_type=FeeType.WITHDRAWAL).count() == 1
    assert refusal(lambda: withdraw(registrar, registered, priced, attempt_key=OTHER_KEY)) == (
        "DECISION_PENDING"
    )


@pytest.mark.django_db
def test_a_registrar_outside_the_department_or_outside_the_registry_cannot_ask(
    ba_registrar: User, accountant: User, registered: Enrollment, priced: Term
) -> None:
    assert refusal(lambda: withdraw(ba_registrar, registered, priced)) == "ENROLLMENT_NOT_FOUND"
    assert refusal(lambda: withdraw(accountant, registered, priced, attempt_key=OTHER_KEY)) == (
        "ROLE_REQUIRED"
    )
    assert not StatusDecision.objects.exists()
    assert not Permit.objects.exists()


@pytest.mark.django_db
def test_a_student_still_owing_admission_documents_may_withdraw(
    registrar: User, registered: Enrollment, priced: Term
) -> None:
    Enrollment.objects.filter(pk=registered.pk).update(docs_status="pending", docs_note="الشهادة")

    decision = withdraw(registrar, registered, priced)

    assert the_permit(decision).total == Decimal("20.00")


@pytest.mark.django_db
def test_what_cannot_be_asked_is_refused_and_writes_nothing(
    registrar: User,
    chief: User,
    registered: Enrollment,
    priced: Term,
    second_term: Term,
    year: AcademicYear,
) -> None:
    def ask(**changes: Any) -> str:
        return refusal(lambda: withdraw(registrar, registered, priced, **changes))

    assert ask(cause="moved") == "UNKNOWN_CAUSE"
    assert ask(reason="  ") == "REASON_REQUIRED"
    assert ask(term_id=None) == "TERM_AND_EXPIRY_REQUIRED"
    assert ask(expires_on=None) == "TERM_AND_EXPIRY_REQUIRED"
    assert ask(cause="dropout") == "REFERENCE_REQUIRED"
    assert ask(expires_on=timezone.localdate() - timedelta(days=1)) == "EXPIRY_IN_PAST"
    assert ask(term_id=second_term.pk) == "NOT_REGISTERED_IN_TERM"
    assert ask(term_id=987654) == "TERM_NOT_FOUND"
    Term.objects.filter(pk=priced.pk).update(actual_start=None, cutoff_date=None)
    assert ask() == "CUTOFF_NOT_SET"
    starts(priced, 10)
    issue(registrar, registered, priced, attempt_key="permit-attempt-key-0009")
    assert ask() == "PERMIT_OPEN"
    assert not StatusDecision.objects.exists()
    assert not Charge.objects.filter(fee_type=FeeType.WITHDRAWAL).exists()


@pytest.mark.django_db
def test_a_year_without_a_withdrawal_fee_or_a_closed_year_refuses_it(
    registrar: User, registered: Enrollment, first_term: Term, year: AcademicYear
) -> None:
    starts(first_term, 10)
    assert refusal(lambda: withdraw(registrar, registered, first_term)) == (
        "WITHDRAWAL_FEE_NOT_SET"
    )
    close_directly(year.pk)
    assert refusal(lambda: withdraw(registrar, registered, first_term)) == "YEAR_CLOSED"


@pytest.mark.django_db
def test_a_student_who_is_not_active_cannot_ask_to_withdraw(
    registrar: User, registered: Enrollment, priced: Term
) -> None:
    Enrollment.objects.filter(pk=registered.pk).update(admin_status="frozen")

    assert refusal(lambda: withdraw(registrar, registered, priced)) == "ENROLLMENT_NOT_ACTIVE"


@pytest.mark.django_db
def test_the_request_holds_back_other_permits_while_it_waits(
    chief: User, registrar: User, registered: Enrollment, priced: Term, year: AcademicYear
) -> None:
    withdraw(registrar, registered, priced)

    assert refusal(lambda: issue(registrar, registered, priced)) == "PERMIT_OPEN"
    batch = services.start_batch(
        actor=chief,
        year_id=year.pk,
        semester_no=1,
        expires_on=next_week(),
        attempt_key="batch-attempt-key-0009",
    )
    report = services.run_batch(actor=chief, batch_id=batch.pk)
    assert [row.reason for row in report.rows.all()] == ["PERMIT_OPEN"]


# Cancelled before it is paid.


@pytest.mark.django_db
def test_cancelling_the_request_cancels_its_permit_and_lifts_its_fee(
    registrar: User, registered: Enrollment, priced: Term
) -> None:
    decision = withdraw(registrar, registered, priced)
    permit = the_permit(decision)

    services.cancel_request(actor=registrar, decision_id=decision.pk, reason="عدل عن الانسحاب")

    decision.refresh_from_db()
    permit.refresh_from_db()
    assert (decision.state, decision.cancelled_by, decision.cancel_reason) == (
        "cancelled",
        registrar,
        "عدل عن الانسحاب",
    )
    assert (permit.status, permit.cancel_reason) == ("cancelled", "عدل عن الانسحاب")
    charge = Charge.objects.get(fee_type=FeeType.WITHDRAWAL)
    assert (charge.original, charge.relief, charge.net, charge.remaining) == (
        Decimal("20.00"),
        Decimal("20.00"),
        Decimal("0.00"),
        Decimal("0.00"),
    )
    relief = ChargeRelief.objects.get()
    assert (relief.charge, relief.decision, relief.reason) == (
        charge,
        decision,
        "request_cancelled",
    )
    registered.refresh_from_db()
    assert registered.admin_status == "active"
    event = AuditEvent.objects.get(action="permits.request.cancel")
    assert event.data["permits_cancelled"] == [permit.number]
    assert event.data["relieved"] == [{"charge_id": charge.pk, "amount": "20.00"}]

    # The term is asked for again by its own shares, without the fee that was lifted.
    term_permit = issue(registrar, registered, priced)
    assert sorted(line.charge.fee_type for line in term_permit.lines.all()) == [
        "registration",
        "tuition",
    ]
    assert term_permit.total == Decimal("350.00")


@pytest.mark.django_db
def test_relief_lifts_only_what_remains_and_leaves_a_paid_charge_alone(
    registrar: User, registered: Enrollment, priced: Term
) -> None:
    decision = withdraw(registrar, registered, priced)
    fee = Charge.objects.get(fee_type=FeeType.WITHDRAWAL)
    pay(registrar, [fee], "8.00")

    relief = fees.relieve(
        actor=registrar, charge_id=fee.pk, decision=decision, reason="request_cancelled"
    )

    fee.refresh_from_db()
    assert relief is not None
    assert relief.amount == Decimal("12.00")
    assert (fee.relief, fee.net, fee.paid) == (Decimal("12.00"), Decimal("8.00"), Decimal("8.00"))
    tuition = Charge.objects.get(fee_type=FeeType.TUITION, term=priced)
    pay(registrar, [tuition])
    assert (
        fees.relieve(
            actor=registrar,
            charge_id=tuition.pk,
            decision=decision,
            reason="request_cancelled",
        )
        is None
    )
    assert ChargeRelief.objects.count() == 1


@pytest.mark.django_db
def test_a_request_is_cancelled_once_and_never_after_it_is_paid(
    registrar: User,
    ba_registrar: User,
    accountant: User,
    registered: Enrollment,
    priced: Term,
    box: CashSession,
) -> None:
    decision = withdraw(registrar, registered, priced)

    def cancel(actor: User = registrar) -> str:
        return refusal(
            lambda: services.cancel_request(actor=actor, decision_id=decision.pk, reason="سبب")
        )

    assert cancel(ba_registrar) == "DECISION_NOT_FOUND"
    assert refusal(
        lambda: services.cancel_request(actor=registrar, decision_id=decision.pk, reason=" ")
    ) == ("REASON_REQUIRED")
    collect(accountant, the_permit(decision))
    assert cancel() == "DECISION_NOT_PENDING"
    assert not ChargeRelief.objects.exists()


@pytest.mark.django_db
def test_sending_a_cancellation_twice_finds_it_cancelled(
    registrar: User, registered: Enrollment, priced: Term
) -> None:
    decision = withdraw(registrar, registered, priced)
    services.cancel_request(actor=registrar, decision_id=decision.pk, reason="سبب")

    assert (
        refusal(
            lambda: services.cancel_request(actor=registrar, decision_id=decision.pk, reason="سبب")
        )
        == "DECISION_NOT_PENDING"
    )
    assert ChargeRelief.objects.count() == 1


@pytest.mark.django_db
def test_the_permit_of_a_request_is_cancelled_with_the_request_not_alone(
    registrar: User, registered: Enrollment, priced: Term
) -> None:
    permit = the_permit(withdraw(registrar, registered, priced))

    assert (
        refusal(lambda: services.cancel_permit(actor=registrar, permit_id=permit.pk, reason="س"))
        == "PERMIT_OF_A_REQUEST"
    )


@pytest.mark.django_db
def test_the_permit_of_a_request_is_replaced_for_the_same_fee_and_still_approves(
    registrar: User, accountant: User, registered: Enrollment, priced: Term, box: CashSession
) -> None:
    decision = withdraw(registrar, registered, priced)
    original = the_permit(decision)

    replacement = services.replace_permit(
        actor=registrar,
        permit_id=original.pk,
        reason="مهلة أطول",
        expires_on=next_week(),
        attempt_key="replace-attempt-key-0001",
    )

    assert (replacement.kind, replacement.decision, replacement.total) == (
        "withdrawal",
        decision,
        Decimal("20.00"),
    )
    assert [line.charge.fee_type for line in replacement.lines.all()] == ["withdrawal"]
    collect(accountant, replacement)
    decision.refresh_from_db()
    assert decision.state == "approved"


@pytest.mark.django_db
def test_the_permit_of_a_withdrawal_is_not_replaced_by_a_smaller_one(
    registrar: User, accountant: User, registered: Enrollment, priced: Term, box: CashSession
) -> None:
    """A smaller replacement, once collected, approved the withdrawal with its fee part paid
    (review finding F-021)."""
    decision = withdraw(registrar, registered, priced)
    original = the_permit(decision)

    def smaller() -> Permit:
        return services.replace_permit(
            actor=registrar,
            permit_id=original.pk,
            reason="قسط",
            expires_on=next_week(),
            attempt_key="replace-attempt-key-0002",
            amount=Decimal("5.00"),
        )

    assert refusal(smaller) == "REQUEST_PERMIT_IN_FULL"
    assert (the_permit(decision), the_permit(decision).total) == (original, Decimal("20.00"))
    decision.refresh_from_db()
    registered.refresh_from_db()
    assert (decision.state, registered.admin_status) == ("awaiting_payment", "active")


# Recorded on death or dropout, without payment.


@pytest.mark.django_db
@pytest.mark.parametrize("cause", ["death", "dropout"])
def test_death_or_dropout_is_recorded_at_once_and_the_debt_stays(
    registrar: User, registered: Enrollment, cause: str
) -> None:
    before = owed(registered)

    decision = record_death(registrar, registered, cause=cause)

    registered.refresh_from_db()
    assert (decision.kind, decision.cause, decision.state, decision.reference) == (
        "withdrawal",
        cause,
        "approved",
        "خطاب الأسرة ١٢",
    )
    assert registered.admin_status == "withdrawn"
    assert not Permit.objects.exists()
    assert owed(registered) == before
    assert before
    assert all(paid == 0 for *_, paid in before)
    assert AuditEvent.objects.get(action="permits.withdrawal.record").data["cause"] == cause


@pytest.mark.django_db
def test_death_is_not_recorded_twice_nor_beside_an_open_permit_or_request(
    registrar: User, registered: Enrollment, priced: Term
) -> None:
    withdraw(registrar, registered, priced)
    assert refusal(lambda: record_death(registrar, registered, attempt_key=OTHER_KEY)) == (
        "DECISION_PENDING"
    )
    services.cancel_request(
        actor=registrar, decision_id=StatusDecision.objects.get().pk, reason="سبب"
    )
    issue(registrar, registered, priced)
    assert refusal(lambda: record_death(registrar, registered, attempt_key=OTHER_KEY)) == (
        "PERMIT_OPEN"
    )
    services.cancel_permit(
        actor=registrar, permit_id=Permit.objects.get(status="issued").pk, reason="س"
    )
    record_death(registrar, registered, attempt_key=OTHER_KEY)
    assert refusal(
        lambda: record_death(registrar, registered, attempt_key="withdrawal-attempt-key-0003")
    ) == ("ALREADY_WITHDRAWN")


@pytest.mark.django_db
@pytest.mark.parametrize("status", ["graduated", "transferred"])
def test_death_is_not_recorded_on_a_file_that_is_closed(
    registrar: User, registered: Enrollment, status: str
) -> None:
    """A graduate stays a graduate, and a transferred file stays closed beside its new one.

    Withdrawn by a death, either could then be brought back active by a return.
    """
    Enrollment.objects.filter(pk=registered.pk).update(admin_status=status)

    assert refusal(lambda: record_death(registrar, registered, cause="death")) == (
        "ENROLLMENT_NOT_ACTIVE"
    )
    assert refusal(lambda: record_death(registrar, registered, cause="dropout")) == (
        "ENROLLMENT_NOT_ACTIVE"
    )

    registered.refresh_from_db()
    assert registered.admin_status == status
    assert not StatusDecision.objects.exists()


@pytest.mark.django_db
def test_a_student_suspended_for_not_paying_who_drops_out_is_recorded_withdrawn(
    registrar: User, registered: Enrollment
) -> None:
    Enrollment.objects.filter(pk=registered.pk).update(admin_status="financially_suspended")

    record_death(registrar, registered, cause="dropout")

    registered.refresh_from_db()
    assert registered.admin_status == "withdrawn"


@pytest.mark.django_db
def test_a_frozen_student_who_dies_is_recorded_withdrawn(
    registrar: User, registered: Enrollment
) -> None:
    Enrollment.objects.filter(pk=registered.pk).update(admin_status="frozen")

    record_death(registrar, registered)

    registered.refresh_from_db()
    assert registered.admin_status == "withdrawn"


# Back on the same file.


@pytest.mark.django_db
def test_a_withdrawn_student_returns_on_a_reference_and_is_active_again(
    registrar: User, ba_registrar: User, registered: Enrollment, priced: Term
) -> None:
    record_death(registrar, registered, cause="dropout")

    def back(actor: User = registrar, **changes: Any) -> StatusDecision:
        values: dict[str, Any] = {"reason": "عاد للدراسة", "reference": "قرار ٧"}
        return students.return_from_withdrawal(
            actor=actor, enrollment_id=registered.pk, **{**values, **changes}
        )

    assert refusal(lambda: back(ba_registrar)) == "ENROLLMENT_NOT_FOUND"
    assert refusal(lambda: back(reference=" ")) == "REFERENCE_REQUIRED"
    assert refusal(lambda: back(reason="")) == "REASON_REQUIRED"
    decision = back()

    registered.refresh_from_db()
    assert (decision.kind, decision.state, decision.reference) == ("return", "approved", "قرار ٧")
    assert registered.admin_status == "active"
    assert AuditEvent.objects.get(action="students.return").data["reference"] == "قرار ٧"
    # Sent again, it finds the student active.
    assert refusal(back) == "NOT_WITHDRAWN"
    # Back on the same file, the term is asked for as before.
    assert issue(registrar, registered, priced).total == Decimal("350.00")


# The tables refuse these even when a command is bypassed.


def decision_row(enrollment: Enrollment, in_term: Term, **changes: Any) -> StatusDecision:
    values: dict[str, Any] = {
        "enrollment": enrollment,
        "kind": "withdrawal",
        "cause": "voluntary",
        "state": "awaiting_payment",
        "term": in_term,
        "timing": "before",
        "reason": "سبب",
        "requested_by": enrollment.created_by,
    }
    created = StatusDecision.objects.create(**{**values, **changes})
    connection.check_constraints()
    return created


@pytest.mark.django_db
@pytest.mark.parametrize(
    "changes",
    [
        {"reason": ""},
        {"cause": ""},
        {"kind": "return", "state": "approved", "approved_at": timezone.now(), "timing": ""},
        {"cause": "death", "state": "approved", "approved_at": timezone.now(), "timing": ""},
        {"cause": "death", "reference": "ر", "timing": ""},
        {"timing": ""},
        {"term": None},
        {"approved_at": timezone.now()},
        {"state": "approved"},
        {"state": "cancelled", "cancel_reason": "س", "cancelled_at": timezone.now()},
        {"kind": "unfreeze", "cause": "", "timing": "", "term": None},
    ],
    ids=[
        "no reason",
        "a withdrawal without a cause",
        "a cause on a return",
        "death without a reference",
        "death waiting for payment",
        "paid for without a timing",
        "paid for without a term",
        "waiting yet approved",
        "approved without when",
        "cancelled without by whom",
        "unfreeze waiting for payment",
    ],
)
def test_the_decision_table_refuses_what_cannot_stand(
    registered: Enrollment, first_term: Term, changes: dict[str, Any]
) -> None:
    if changes.get("kind") == "return":
        changes = {**changes, "cause": "voluntary"}
    with pytest.raises(IntegrityError), transaction.atomic():
        decision_row(registered, first_term, **changes)


@pytest.mark.django_db
def test_the_decision_table_keeps_one_request_waiting_and_fixes_what_was_decided(
    registered: Enrollment, first_term: Term, registrar: User
) -> None:
    waiting = decision_row(registered, first_term)
    with pytest.raises(IntegrityError), transaction.atomic():
        decision_row(registered, first_term)
    for change in ({"reason": "آخر"}, {"timing": "after"}, {"reference": "ر"}):
        with pytest.raises(IntegrityError), transaction.atomic():
            StatusDecision.objects.filter(pk=waiting.pk).update(**change)
    with pytest.raises(IntegrityError, match="never removed"), transaction.atomic():
        StatusDecision.objects.filter(pk=waiting.pk).delete()

    StatusDecision.objects.filter(pk=waiting.pk).update(
        state="approved", approved_at=timezone.now()
    )
    with pytest.raises(IntegrityError), transaction.atomic():
        StatusDecision.objects.filter(pk=waiting.pk).update(
            state="cancelled",
            approved_at=None,
            cancelled_by=registrar,
            cancelled_at=timezone.now(),
            cancel_reason="س",
        )


@pytest.mark.django_db
def test_the_charge_table_keeps_relief_to_its_record_and_off_the_registration_share(
    registrar: User, registered: Enrollment, enrollment: Enrollment, priced: Term
) -> None:
    decision = withdraw(registrar, registered, priced)
    fee = Charge.objects.get(fee_type=FeeType.WITHDRAWAL)
    registration = Charge.objects.get(fee_type=FeeType.REGISTRATION, term=priced)

    # A charge lightened with no relief to say so: refused when the check comes due.
    def lightened() -> None:
        Charge.objects.filter(pk=fee.pk).update(relief=5, net=15)
        with connection.cursor() as cursor:
            cursor.execute("SET CONSTRAINTS ALL IMMEDIATE")

    with pytest.raises(IntegrityError), transaction.atomic():
        lightened()
    # Net that does not follow from the relief.
    with pytest.raises(IntegrityError), transaction.atomic():
        Charge.objects.filter(pk=fee.pk).update(relief=5, net=20)

    # The registration share is lifted on an internal transfer alone (fees migration 0010):
    # not with no relief to say so, nor by a relief for a cancelled request.
    def lifted(reason: str | None) -> None:
        if reason is not None:
            ChargeRelief.objects.create(
                charge=registration,
                amount=registration.net,
                reason=reason,
                decision=decision,
                decided_by=registrar,
            )
        Charge.objects.filter(pk=registration.pk).update(relief=registration.net, net=0)
        with connection.cursor() as cursor:
            cursor.execute("SET CONSTRAINTS ALL IMMEDIATE")

    for reason in (None, "request_cancelled"):
        with pytest.raises(IntegrityError), transaction.atomic():
            lifted(reason)
    # A relief on another enrollment's decision.
    foreign = decision_row(enrollment, priced)
    with pytest.raises(IntegrityError), transaction.atomic():
        ChargeRelief.objects.create(
            charge=fee,
            amount=20,
            reason="request_cancelled",
            decision=foreign,
            decided_by=registrar,
        )
    services.cancel_request(actor=registrar, decision_id=decision.pk, reason="سبب")
    relief = ChargeRelief.objects.get()
    with pytest.raises(IntegrityError), transaction.atomic():
        ChargeRelief.objects.filter(pk=relief.pk).update(amount=1)
    with pytest.raises(IntegrityError), transaction.atomic():
        ChargeRelief.objects.filter(pk=relief.pk).delete()


@pytest.mark.django_db
def test_the_permit_table_ties_a_withdrawal_permit_to_its_own_request(
    registrar: User,
    registered: Enrollment,
    dollar_enrollment: Enrollment,
    enrollment: Enrollment,
    priced: Term,
) -> None:
    decision = withdraw(registrar, registered, priced)
    permit = the_permit(decision)
    elsewhere = decision_row(enrollment, priced)

    def written(**changes: Any) -> None:
        values: dict[str, Any] = {
            "number": 990001,
            "enrollment": permit.enrollment,
            "year": permit.year,
            "currency_id": permit.currency_id,
            "total": permit.total,
            "kind": "withdrawal",
            "expires_on": next_week(),
            "status": "cancelled",
            "cancel_reason": "س",
            "cancelled_by": registrar,
            "cancelled_at": timezone.now(),
            "decision": decision,
            "created_by": registrar,
        }
        Permit.objects.create(**{**values, **changes})
        connection.check_constraints()

    with pytest.raises(IntegrityError), transaction.atomic():
        written(decision=None)
    with pytest.raises(IntegrityError), transaction.atomic():
        written(kind="individual")
    with (
        pytest.raises(IntegrityError, match="decision on another enrollment"),
        transaction.atomic(),
    ):
        written(decision=elsewhere)
    with pytest.raises(IntegrityError), transaction.atomic():
        Permit.objects.filter(pk=permit.pk).update(decision=elsewhere)
    # A replacement pays for what its original paid for.
    other_request = decision_row(
        registered,
        priced,
        state="cancelled",
        cancelled_by=registrar,
        cancelled_at=timezone.now(),
        cancel_reason="س",
    )

    def replaced_for_another() -> None:
        Permit.objects.filter(pk=permit.pk).update(
            status="replaced",
            cancel_reason="س",
            cancelled_by=registrar,
            cancelled_at=timezone.now(),
        )
        written(
            replaces=permit,
            decision=other_request,
            status="issued",
            cancel_reason="",
            cancelled_by=None,
            cancelled_at=None,
        )

    with (
        pytest.raises(IntegrityError, match="paid for another decision"),
        transaction.atomic(),
    ):
        replaced_for_another()
    assert PermitLine.objects.filter(permit=permit).count() == 1


# Over HTTP.


@pytest.mark.django_db
def test_the_api_asks_lists_and_cancels_a_withdrawal(
    client_for: ClientFor, registrar: User, ba_registrar: User, registered: Enrollment, priced: Term
) -> None:
    client = client_for(registrar)
    base = f"/api/v1/students/enrollments/{registered.pk}"

    asked = client.post(
        f"{base}/withdrawal/",
        {
            "cause": "voluntary",
            "reason": "ظروف عائلية",
            "term_id": priced.pk,
            "expires_on": next_week().isoformat(),
            "attempt_key": KEY,
        },
        format="json",
    )
    listed = client.get(f"{base}/decisions/")
    hidden = client_for(ba_registrar).get(f"{base}/decisions/")

    assert asked.status_code == 201, asked.content
    body = asked.json()
    assert (body["kind"], body["state"], body["timing"], body["timing_label"]) == (
        "withdrawal",
        "awaiting_payment",
        "before",
        "قبل الحد الفاصل",
    )
    assert [(p["total"], p["currency"], p["state"]) for p in body["permits"]] == [
        ("20.00", "USD", "issued")
    ]
    assert listed.json() == [body]
    assert hidden.status_code == 404

    cancelled = client.post(
        f"/api/v1/students/decisions/{body['id']}/cancel/", {"reason": "عدل"}, format="json"
    )
    assert cancelled.status_code == 200, cancelled.content
    assert (cancelled.json()["state"], cancelled.json()["permits"][0]["state"]) == (
        "cancelled",
        "cancelled",
    )
    # The statement shows the fee lifted, not gone.
    statement = client.get(f"/api/v1/fees/enrollments/{registered.pk}/statement/").json()
    lines = [c for t in statement["terms"] for c in t["charges"] if c["fee_type"] == "withdrawal"]
    assert [(c["original"], c["relief"], c["net"], c["remaining"]) for c in lines] == [
        ("20.00", "20.00", "0.00", "0.00")
    ]


@pytest.mark.django_db
def test_the_api_records_a_death_and_a_return(
    client_for: ClientFor, registrar: User, registered: Enrollment
) -> None:
    client = client_for(registrar)
    base = f"/api/v1/students/enrollments/{registered.pk}"

    death = client.post(
        f"{base}/withdrawal/",
        {"cause": "death", "reason": "توفي", "reference": "خطاب ١", "attempt_key": KEY},
        format="json",
    )
    back = client.post(f"{base}/return/", {"reason": "تصحيح", "reference": "قرار ٢"}, format="json")
    again = client.post(
        f"{base}/return/", {"reason": "تصحيح", "reference": "قرار ٢"}, format="json"
    )

    assert death.status_code == 201, death.content
    assert (death.json()["state"], death.json()["cause_label"], death.json()["permits"]) == (
        "approved",
        "وفاة",
        [],
    )
    assert back.status_code == 201, back.content
    assert back.json()["kind"] == "return"
    assert again.status_code == 409
    assert again.json()["code"] == "NOT_WITHDRAWN"
