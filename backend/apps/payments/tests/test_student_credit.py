"""Student credit: paid money moved off a charge, and spent on the next permit.

The plan's example in dollars: 50 registration and 300 tuition a term. A
student who paid a term moves to another program of the same department; the
decision that moves them (the transfer command, next) takes what they paid off
the old charges and credits the new enrollment, which spends it when its
first permit is issued.
"""

from collections.abc import Callable
from datetime import timedelta
from decimal import Decimal
from typing import Any

import pytest
from django.db import DataError, IntegrityError, connection, transaction
from django.db.models import F, Sum
from django.db.models.functions import Greatest
from django.utils import timezone

from apps.access.models import Role, RoleAssignment
from apps.audit.models import AuditEvent
from apps.college import services as college
from apps.college.models import Department, FeeType, Term
from apps.fees import services as fees
from apps.fees.models import Charge, CreditEntry
from apps.identity.models import User
from apps.kernel.errors import DomainError
from apps.payments import services
from apps.payments.models import Allocation, PaidMove, PaidMoveLine
from apps.payments.tests.conftest import collect
from apps.permits import services as permits
from apps.permits.models import Permit, PermitBatch, PermitBatchRow
from apps.permits.tests.conftest import OTHER_KEY, issue
from apps.students import services as students
from apps.students.models import Enrollment, StatusDecision, TermRegistration
from apps.students.tests.conftest import admit, certificate, priced
from conftest import Assign, ClientFor

pytestmark = pytest.mark.usefixtures("box")

D = Decimal


def checked() -> None:
    """Run the checks the database keeps for the end of the transaction, now."""
    with connection.cursor() as cursor:
        cursor.execute("SET CONSTRAINTS ALL IMMEDIATE")
        cursor.execute("SET CONSTRAINTS ALL DEFERRED")


def refused(action: Callable[[], Any]) -> bool:
    """True when the database refuses the action, its end-of-transaction checks included."""
    try:
        with transaction.atomic():
            action()
            checked()
    except (IntegrityError, DataError):
        return True
    return False


def refusal(action: Callable[[], Any]) -> str:
    with pytest.raises(DomainError) as caught:
        action()
    return caught.value.code


def traced(charge: Charge) -> Decimal:
    """What paid a charge, read from its documents: allocations − moved off + credit spent."""
    allocated = Allocation.objects.filter(charge=charge).aggregate(s=Sum("amount"))["s"] or 0
    moved = PaidMove.objects.filter(charge=charge).aggregate(s=Sum("amount"))["s"] or 0
    spent = CreditEntry.objects.filter(charge=charge).aggregate(s=Sum("amount"))["s"] or 0
    return D(allocated) - D(moved) - D(spent)


def share(enrollment: Enrollment, term: Term, fee_type: str) -> Charge:
    return Charge.objects.get(enrollment=enrollment, term=term, fee_type=fee_type)


def decided(enrollment: Enrollment, actor: User) -> StatusDecision:
    """A decision on the old enrollment, as the transfer command will write one."""
    return StatusDecision.objects.create(
        enrollment=enrollment,
        kind=StatusDecision.Kind.RETURN,
        state=StatusDecision.State.APPROVED,
        reason="تحويل اصطناعي",
        requested_by=actor,
        approved_at=timezone.now(),
    )


def move(actor: User, charge: Charge, to: Enrollment) -> PaidMove | None:
    with transaction.atomic():
        return services.move_paid(
            actor=actor,
            charge_id=charge.pk,
            to_enrollment=to,
            decision=decided(charge.enrollment, actor),
            reason=PaidMove.Reason.TRANSFER,
        )


@pytest.fixture
def paid(registrar: User, accountant: User, permit: Permit) -> Permit:
    """The first term paid in full: 50 registration and 300 tuition."""
    collect(accountant, permit)
    return permit


@pytest.fixture
def moved_to(registered: Enrollment, chief: User) -> Enrollment:
    """The same student in another program of the department, in the same currency."""
    program = priced(registered.program.department, registered.admission_year, chief, name="نظم")
    return Enrollment.objects.create(
        student=registered.student,
        program=program,
        admission_year=registered.admission_year,
        study_start_year=registered.study_start_year,
        admission_path="regular",
        currency_id=registered.currency_id,
        tuition_annual_base=registered.tuition_annual_base,
        tuition_annual_net=registered.tuition_annual_net,
        docs_status=registered.docs_status,
        created_by=chief,
    )


@pytest.fixture
def owing(registrar: User, moved_to: Enrollment, first_term: Term) -> Enrollment:
    """The new enrollment registered in the first term: it owes 50 and 300."""
    fees.register_for_term(
        actor=registrar, enrollment_id=moved_to.pk, term_id=first_term.pk, semester_no=1
    )
    return moved_to


# The paid move.


@pytest.mark.django_db
def test_a_move_takes_what_a_charge_paid_off_it_and_credits_the_new_enrollment(
    registrar: User, paid: Permit, registered: Enrollment, moved_to: Enrollment, first_term: Term
) -> None:
    tuition = share(registered, first_term, FeeType.TUITION)
    allocation = Allocation.objects.get(charge=tuition)

    done = move(registrar, tuition, moved_to)
    checked()

    assert done is not None
    assert done.amount == D("300.00")
    assert [(line.allocation_id, line.applied_id, line.amount) for line in done.lines.all()] == [
        (allocation.pk, None, D("300.00"))
    ]
    tuition.refresh_from_db()
    assert tuition.paid == 0
    assert traced(tuition) == 0
    # The allocation that paid it is never edited.
    allocation.refresh_from_db()
    assert allocation.amount == D("300.00")
    assert done.credit.enrollment == moved_to
    assert (done.credit.amount, done.credit.currency_id) == (D("300.00"), "USD")
    assert fees.credit_balance(moved_to) == D("300.00")
    assert fees.credit_balance(registered) == 0
    # The registration share stays paid; the term is paid in part now.
    registration = TermRegistration.objects.get(enrollment=registered, term=first_term)
    assert registration.payment_status == TermRegistration.Payment.REGISTERED


@pytest.mark.django_db
def test_what_is_owed_counts_every_charge_and_leaves_credit_to_its_own_command(
    registrar: User, paid: Permit, registered: Enrollment, owing: Enrollment, first_term: Term
) -> None:
    """Finance clears a certificate request on what is owed: credit pays only when spent."""
    move(registrar, share(registered, first_term, FeeType.TUITION), owing)
    checked()

    # Registering raises both terms of the year: 350 each.
    assert fees.credit_balance(owing) == D("300.00")
    assert fees.owed(owing) == D("700.00")
    # The old enrollment: 300 of the first term moved off, and the second term unpaid.
    assert fees.owed(registered) == D("650.00")


@pytest.mark.django_db
def test_a_charge_with_nothing_paid_moves_nothing(
    registrar: User, registered: Enrollment, moved_to: Enrollment, first_term: Term
) -> None:
    assert move(registrar, share(registered, first_term, FeeType.TUITION), moved_to) is None
    assert not PaidMove.objects.exists()
    assert fees.credit_balance(moved_to) == 0


@pytest.mark.django_db
def test_a_charge_moved_once_has_nothing_left_to_move(
    registrar: User, paid: Permit, registered: Enrollment, moved_to: Enrollment, first_term: Term
) -> None:
    tuition = share(registered, first_term, FeeType.TUITION)
    move(registrar, tuition, moved_to)

    assert move(registrar, tuition, moved_to) is None
    assert fees.credit_balance(moved_to) == D("300.00")


@pytest.mark.django_db
def test_a_charge_paid_again_after_a_move_moves_only_the_new_payment(
    registrar: User,
    accountant: User,
    paid: Permit,
    registered: Enrollment,
    moved_to: Enrollment,
    first_term: Term,
) -> None:
    tuition = share(registered, first_term, FeeType.TUITION)
    move(registrar, tuition, moved_to)
    again = issue(registrar, registered, first_term, attempt_key=OTHER_KEY)
    collect(accountant, again, attempt_key="receipt-attempt-key-0003")
    later = Allocation.objects.get(charge=tuition, receipt__permit=again)

    second = move(registrar, tuition, moved_to)
    checked()

    assert second is not None
    assert [(line.allocation_id, line.amount) for line in second.lines.all()] == [
        (later.pk, D("300.00"))
    ]
    assert fees.credit_balance(moved_to) == D("600.00")
    assert traced(share(registered, first_term, FeeType.TUITION)) == 0


@pytest.mark.django_db
def test_paid_that_its_documents_do_not_account_for_is_not_moved(
    registrar: User, registered: Enrollment, moved_to: Enrollment, first_term: Term
) -> None:
    tuition = share(registered, first_term, FeeType.TUITION)
    # The database refuses such a charge when the transaction ends (migration 0014); the
    # command does not wait for that, and the write is undone before it would be seen.
    with transaction.atomic():
        Charge.objects.filter(pk=tuition.pk).update(paid=D("100.00"))

        assert refusal(lambda: move(registrar, tuition, moved_to)) == "PAID_UNTRACED"
        assert fees.credit_balance(moved_to) == 0
        transaction.set_rollback(True)


# Spending credit when a permit is issued.


@pytest.mark.django_db
def test_credit_is_spent_before_the_permit_is_written_for_the_rest(
    registrar: User,
    paid: Permit,
    registered: Enrollment,
    owing: Enrollment,
    first_term: Term,
) -> None:
    move(registrar, share(registered, first_term, FeeType.REGISTRATION), owing)

    permit = issue(registrar, owing, first_term, attempt_key=OTHER_KEY)
    checked()

    # 50 of credit pays the registration share; the permit is for the 300 of tuition.
    assert permit.total == D("300.00")
    assert [(line.charge.fee_type, line.amount) for line in permit.lines.all()] == [
        (FeeType.TUITION, D("300.00"))
    ]
    registration = share(owing, first_term, FeeType.REGISTRATION)
    assert registration.paid == D("50.00")
    assert traced(registration) == D("50.00")
    assert fees.credit_balance(owing) == 0
    assert (
        TermRegistration.objects.get(enrollment=owing, term=first_term).payment_status
        == TermRegistration.Payment.REGISTERED
    )
    event = AuditEvent.objects.get(action="permits.issue", object_id=str(permit.pk))
    assert event.data["credit"] == [{"charge_id": registration.pk, "amount": "50.00"}]
    assert "بعد خصم 50.00 من رصيده" in event.summary


@pytest.mark.django_db
def test_collecting_the_rest_leaves_every_charge_traced_to_its_documents(
    registrar: User,
    accountant: User,
    paid: Permit,
    registered: Enrollment,
    owing: Enrollment,
    first_term: Term,
) -> None:
    move(registrar, share(registered, first_term, FeeType.REGISTRATION), owing)
    permit = issue(registrar, owing, first_term, attempt_key=OTHER_KEY)

    collect(accountant, permit, attempt_key="receipt-attempt-key-0003")
    checked()

    for charge in Charge.objects.filter(enrollment__in=[registered, owing]):
        assert charge.paid == traced(charge), charge
    assert (
        TermRegistration.objects.get(enrollment=owing, term=first_term).payment_status
        == TermRegistration.Payment.FULLY_REGISTERED
    )


@pytest.mark.django_db
def test_credit_that_covers_the_term_is_refused_and_nothing_is_spent(
    registrar: User,
    paid: Permit,
    registered: Enrollment,
    owing: Enrollment,
    first_term: Term,
) -> None:
    move(registrar, share(registered, first_term, FeeType.REGISTRATION), owing)
    move(registrar, share(registered, first_term, FeeType.TUITION), owing)

    with pytest.raises(DomainError) as caught:
        issue(registrar, owing, first_term, attempt_key=OTHER_KEY)

    assert caught.value.code == "CREDIT_COVERS_DUE"
    assert caught.value.state == {"credit": "350.00", "due": "350.00", "currency": "USD"}
    assert fees.credit_balance(owing) == D("350.00")
    assert not Permit.objects.filter(enrollment=owing).exists()


@pytest.mark.django_db
def test_an_amount_beyond_what_credit_leaves_is_refused_and_nothing_is_spent(
    registrar: User,
    paid: Permit,
    registered: Enrollment,
    owing: Enrollment,
    first_term: Term,
) -> None:
    move(registrar, share(registered, first_term, FeeType.REGISTRATION), owing)

    with pytest.raises(DomainError) as caught:
        issue(registrar, owing, first_term, attempt_key=OTHER_KEY, amount=D("320"))

    assert caught.value.code == "AMOUNT_OUT_OF_RANGE"
    assert caught.value.state["due"] == "300.00"
    assert fees.credit_balance(owing) == D("50.00")
    assert share(owing, first_term, FeeType.REGISTRATION).paid == 0


@pytest.mark.django_db
def test_a_smaller_amount_is_laid_over_what_credit_leaves(
    registrar: User,
    paid: Permit,
    registered: Enrollment,
    owing: Enrollment,
    first_term: Term,
) -> None:
    move(registrar, share(registered, first_term, FeeType.REGISTRATION), owing)

    permit = issue(registrar, owing, first_term, attempt_key=OTHER_KEY, amount=D("120"))

    assert permit.total == D("120.00")
    assert [(line.charge.fee_type, line.amount) for line in permit.lines.all()] == [
        (FeeType.TUITION, D("120.00"))
    ]
    assert fees.credit_balance(owing) == 0


@pytest.mark.django_db
def test_the_same_key_again_answers_with_the_permit_and_spends_nothing_more(
    registrar: User,
    paid: Permit,
    registered: Enrollment,
    owing: Enrollment,
    first_term: Term,
) -> None:
    move(registrar, share(registered, first_term, FeeType.TUITION), owing)
    first = issue(registrar, owing, first_term, attempt_key=OTHER_KEY)

    again = issue(registrar, owing, first_term, attempt_key=OTHER_KEY)

    assert again.pk == first.pk
    assert first.total == D("50.00")
    # 300 of credit paid the 50 and 250 of the 300, once.
    assert [e.amount for e in CreditEntry.objects.filter(enrollment=owing, source="applied")] == [
        D("-50.00"),
        D("-250.00"),
    ]
    assert fees.credit_balance(owing) == 0


@pytest.mark.django_db
def test_a_registrar_of_another_department_neither_issues_nor_spends(
    registrar: User,
    ba_registrar: User,
    paid: Permit,
    registered: Enrollment,
    owing: Enrollment,
    first_term: Term,
) -> None:
    move(registrar, share(registered, first_term, FeeType.REGISTRATION), owing)

    code = refusal(lambda: issue(ba_registrar, owing, first_term, attempt_key=OTHER_KEY))

    assert code == "ENROLLMENT_NOT_FOUND"
    assert fees.credit_balance(owing) == D("50.00")


@pytest.mark.django_db
def test_a_permit_for_both_terms_spends_credit_on_the_first_term_first(
    registrar: User,
    paid: Permit,
    registered: Enrollment,
    owing: Enrollment,
    first_term: Term,
    second_term: Term,
) -> None:
    move(registrar, share(registered, first_term, FeeType.TUITION), owing)

    permit = issue(registrar, owing, first_term, attempt_key=OTHER_KEY, advance=True)

    # 300 of credit pays the first term's 50 and 250 of its 300; the permit is for the rest.
    assert permit.total == D("400.00")
    assert [
        (line.charge.term_id, line.charge.fee_type, line.amount) for line in permit.lines.all()
    ] == [
        (first_term.pk, FeeType.TUITION, D("50.00")),
        (second_term.pk, FeeType.REGISTRATION, D("50.00")),
        (second_term.pk, FeeType.TUITION, D("300.00")),
    ]


@pytest.mark.django_db
def test_cancelling_the_permit_leaves_the_credit_spent(
    registrar: User,
    paid: Permit,
    registered: Enrollment,
    owing: Enrollment,
    first_term: Term,
) -> None:
    move(registrar, share(registered, first_term, FeeType.REGISTRATION), owing)
    permit = issue(registrar, owing, first_term, attempt_key=OTHER_KEY)

    permits.cancel_permit(actor=registrar, permit_id=permit.pk, reason="خطأ في التاريخ")

    assert share(owing, first_term, FeeType.REGISTRATION).paid == D("50.00")
    assert fees.credit_balance(owing) == 0


@pytest.mark.django_db
def test_a_charge_paid_by_credit_moves_back_to_credit(
    registrar: User,
    paid: Permit,
    registered: Enrollment,
    owing: Enrollment,
    first_term: Term,
) -> None:
    move(registrar, share(registered, first_term, FeeType.REGISTRATION), owing)
    issue(registrar, owing, first_term, attempt_key=OTHER_KEY)
    registration = share(owing, first_term, FeeType.REGISTRATION)
    spent = CreditEntry.objects.get(charge=registration)

    again = move(registrar, registration, owing)
    checked()

    assert again is not None
    assert [(line.allocation_id, line.applied_id, line.amount) for line in again.lines.all()] == [
        (None, spent.pk, D("50.00"))
    ]
    assert share(owing, first_term, FeeType.REGISTRATION).paid == 0
    assert fees.credit_balance(owing) == D("50.00")


@pytest.mark.django_db
def test_credit_spent_again_after_a_move_moves_only_what_was_spent_last(
    registrar: User,
    paid: Permit,
    registered: Enrollment,
    owing: Enrollment,
    first_term: Term,
) -> None:
    move(registrar, share(registered, first_term, FeeType.REGISTRATION), owing)
    first = issue(registrar, owing, first_term, attempt_key=OTHER_KEY)
    registration = share(owing, first_term, FeeType.REGISTRATION)
    move(registrar, registration, owing)
    permits.cancel_permit(actor=registrar, permit_id=first.pk, reason="يُعاد إصداره")
    issue(registrar, owing, first_term, attempt_key="permit-attempt-key-0003")
    last = CreditEntry.objects.filter(charge=registration).latest("pk")

    again = move(registrar, registration, owing)
    checked()

    assert again is not None
    assert [(line.applied_id, line.amount) for line in again.lines.all()] == [(last.pk, D("50.00"))]
    assert fees.credit_balance(owing) == D("50.00")


# Spending credit in a batch and in a replacement.

BATCH_KEY = "credit-batch-attempt-key-0001"
REPLACE_KEY = "credit-replace-attempt-key-0001"


def start_batch(chief: User, term: Term) -> PermitBatch:
    return permits.start_batch(
        actor=chief,
        year_id=term.year_id,
        semester_no=1,
        expires_on=timezone.localdate() + timedelta(days=7),
        attempt_key=BATCH_KEY,
    )


def run(chief: User, term: Term) -> PermitBatch:
    return permits.run_batch(actor=chief, batch_id=start_batch(chief, term).pk)


def row_of(batch: PermitBatch, enrollment: Enrollment) -> PermitBatchRow:
    return PermitBatchRow.objects.get(batch=batch, registration__enrollment=enrollment)


def candidate(chief: User, term: Term, enrollment: Enrollment) -> permits.BatchCandidate:
    preview = permits.batch_preview(chief, term.year_id, 1)
    return next(
        c
        for c in [*preview.to_issue, *preview.excluded]
        if c.registration.enrollment_id == enrollment.pk
    )


def replace(actor: User, permit: Permit) -> Permit:
    return permits.replace_permit(
        actor=actor,
        permit_id=permit.pk,
        reason="طرأ للطالب رصيد بعد الإصدار",
        expires_on=timezone.localdate() + timedelta(days=14),
        attempt_key=REPLACE_KEY,
    )


@pytest.mark.django_db
def test_the_batch_spends_credit_before_the_permit_and_its_preview_says_so(
    chief: User,
    registrar: User,
    paid: Permit,
    registered: Enrollment,
    owing: Enrollment,
    first_term: Term,
    client_for: ClientFor,
) -> None:
    move(registrar, share(registered, first_term, FeeType.REGISTRATION), owing)
    held = fees.credits_available([owing.pk, registered.pk])

    ahead = candidate(chief, first_term, owing)
    shown = client_for(chief).get(
        "/api/v1/permits/batches/preview/", {"year": first_term.year_id, "semester_no": 1}
    )
    batch = run(chief, first_term)
    checked()

    # Read at once for the preview: an enrollment holding none, or none any more, is left out.
    assert held == {owing.pk: D("50.00")}
    assert fees.credits_available([owing.pk, registered.pk]) == {}

    assert (ahead.reason, ahead.due, ahead.credit) == ("", D("300.00"), D("50.00"))
    rows = {row["registration"]["enrollment_id"]: row for row in shown.json()["to_issue"]}
    assert (rows[owing.pk]["due"], rows[owing.pk]["credit"]) == ("300.00", "50.00")
    row = row_of(batch, owing)
    assert row.outcome == PermitBatchRow.Outcome.ISSUED
    assert row.permit is not None
    assert [(line.charge.fee_type, line.amount) for line in row.permit.lines.all()] == [
        (FeeType.TUITION, D("300.00"))
    ]
    registration = share(owing, first_term, FeeType.REGISTRATION)
    assert (registration.paid, traced(registration)) == (D("50.00"), D("50.00"))
    assert fees.credit_balance(owing) == 0
    event = AuditEvent.objects.get(action="permits.issue", object_id=str(row.permit.pk))
    assert event.data["credit"] == [{"charge_id": registration.pk, "amount": "50.00"}]
    assert "بعد خصم 50.00 من رصيده" in event.summary


@pytest.mark.django_db
def test_the_batch_leaves_out_a_student_whose_credit_covers_the_term(
    chief: User,
    registrar: User,
    paid: Permit,
    registered: Enrollment,
    owing: Enrollment,
    first_term: Term,
) -> None:
    move(registrar, share(registered, first_term, FeeType.REGISTRATION), owing)
    move(registrar, share(registered, first_term, FeeType.TUITION), owing)

    ahead = candidate(chief, first_term, owing)
    batch = run(chief, first_term)

    assert (ahead.reason, ahead.due, ahead.credit) == ("CREDIT_COVERS_DUE", D("350.00"), D("0.00"))
    row = row_of(batch, owing)
    assert (row.outcome, row.reason, row.permit) == (
        PermitBatchRow.Outcome.EXCLUDED,
        "CREDIT_COVERS_DUE",
        None,
    )
    assert row.note == ahead.note
    assert "يغطي المتبقي 350.00" in row.note
    assert fees.credit_balance(owing) == D("350.00")
    assert not CreditEntry.objects.filter(enrollment=owing, source="applied").exists()


@pytest.mark.django_db
def test_the_batch_started_again_with_its_key_spends_nothing_more(
    chief: User,
    registrar: User,
    paid: Permit,
    registered: Enrollment,
    owing: Enrollment,
    first_term: Term,
) -> None:
    move(registrar, share(registered, first_term, FeeType.REGISTRATION), owing)
    batch = run(chief, first_term)

    again = start_batch(chief, first_term)

    assert again.pk == batch.pk
    assert refusal(lambda: permits.run_batch(actor=chief, batch_id=batch.pk)) == "BATCH_DONE"
    applied = CreditEntry.objects.filter(enrollment=owing, source="applied")
    assert [entry.amount for entry in applied] == [D("-50.00")]


@pytest.mark.django_db
def test_only_the_chief_registrar_runs_the_batch_and_its_credit(
    chief: User,
    registrar: User,
    paid: Permit,
    registered: Enrollment,
    owing: Enrollment,
    first_term: Term,
) -> None:
    move(registrar, share(registered, first_term, FeeType.REGISTRATION), owing)
    batch = start_batch(chief, first_term)

    refusal(lambda: permits.run_batch(actor=registrar, batch_id=batch.pk))

    assert fees.credit_balance(owing) == D("50.00")
    assert not Permit.objects.filter(enrollment=owing).exists()


@pytest.mark.django_db
def test_a_replacement_spends_credit_that_came_after_the_permit(
    registrar: User,
    paid: Permit,
    registered: Enrollment,
    owing: Enrollment,
    first_term: Term,
) -> None:
    original = issue(registrar, owing, first_term, attempt_key=OTHER_KEY)
    move(registrar, share(registered, first_term, FeeType.REGISTRATION), owing)

    replacement = replace(registrar, original)
    checked()

    assert (original.total, replacement.total) == (D("350.00"), D("300.00"))
    assert [(line.charge.fee_type, line.amount) for line in replacement.lines.all()] == [
        (FeeType.TUITION, D("300.00"))
    ]
    registration = share(owing, first_term, FeeType.REGISTRATION)
    assert (registration.paid, traced(registration)) == (D("50.00"), D("50.00"))
    assert fees.credit_balance(owing) == 0
    event = AuditEvent.objects.get(action="permits.replace", object_id=str(replacement.pk))
    assert event.data["credit"] == [{"charge_id": registration.pk, "amount": "50.00"}]
    assert "بعد خصم 50.00 من رصيده" in event.summary


@pytest.mark.django_db
def test_credit_that_covers_the_rest_refuses_the_replacement_and_keeps_the_permit(
    registrar: User,
    paid: Permit,
    registered: Enrollment,
    owing: Enrollment,
    first_term: Term,
) -> None:
    original = issue(registrar, owing, first_term, attempt_key=OTHER_KEY)
    move(registrar, share(registered, first_term, FeeType.REGISTRATION), owing)
    move(registrar, share(registered, first_term, FeeType.TUITION), owing)

    with pytest.raises(DomainError) as caught, transaction.atomic():
        replace(registrar, original)

    assert caught.value.code == "CREDIT_COVERS_DUE"
    original.refresh_from_db()
    assert original.status == Permit.Status.ISSUED
    assert not Permit.objects.filter(replaces=original).exists()
    assert fees.credit_balance(owing) == D("350.00")


@pytest.mark.django_db
def test_the_same_key_again_answers_with_the_replacement_and_spends_nothing_more(
    registrar: User,
    paid: Permit,
    registered: Enrollment,
    owing: Enrollment,
    first_term: Term,
) -> None:
    original = issue(registrar, owing, first_term, attempt_key=OTHER_KEY)
    move(registrar, share(registered, first_term, FeeType.REGISTRATION), owing)
    first = replace(registrar, original)

    again = replace(registrar, original)

    assert again.pk == first.pk
    applied = CreditEntry.objects.filter(enrollment=owing, source="applied")
    assert [entry.amount for entry in applied] == [D("-50.00")]


@pytest.mark.django_db
def test_a_registrar_of_another_department_neither_replaces_nor_spends(
    registrar: User,
    ba_registrar: User,
    paid: Permit,
    registered: Enrollment,
    owing: Enrollment,
    first_term: Term,
) -> None:
    original = issue(registrar, owing, first_term, attempt_key=OTHER_KEY)
    move(registrar, share(registered, first_term, FeeType.REGISTRATION), owing)

    assert refusal(lambda: replace(ba_registrar, original)) == "PERMIT_NOT_FOUND"

    original.refresh_from_db()
    assert original.status == Permit.Status.ISSUED
    assert fees.credit_balance(owing) == D("50.00")


# Spending credit on what a freeze demands. The plan (§3): "on a freeze or a
# withdrawal credit is spent first on the fees due", and the freeze "takes
# effect once paid in full, or at once when that was paid before".

FREEZE_KEY = "credit-freeze-attempt-key-0001"


@pytest.fixture
def ahead(first_term: Term) -> Term:
    """The first term starts in ten days: a freeze asked today is before its cutoff."""
    Term.objects.filter(pk=first_term.pk).update(
        actual_start=timezone.localdate() + timedelta(days=10)
    )
    return Term.objects.get(pk=first_term.pk)


def freeze(actor: User, enrollment: Enrollment, term: Term) -> StatusDecision:
    return permits.request_freeze(
        actor=actor,
        enrollment_id=enrollment.pk,
        term_id=term.pk,
        expires_on=timezone.localdate() + timedelta(days=7),
        reason="ظروف صحية",
        attempt_key=FREEZE_KEY,
    )


@pytest.mark.django_db
def test_a_freeze_spends_credit_first_and_asks_for_the_rest(
    registrar: User, paid: Permit, registered: Enrollment, owing: Enrollment, ahead: Term
) -> None:
    move(registrar, share(registered, ahead, FeeType.REGISTRATION), owing)

    decision = freeze(registrar, owing, ahead)
    checked()

    # Before the cutoff it demands the year's registration, 50 and 50: credit pays the first.
    assert decision.state == StatusDecision.State.AWAITING_PAYMENT
    permit = Permit.objects.get(decision=decision)
    assert permit.total == D("50.00")
    assert [(line.charge.term.half, line.charge.fee_type) for line in permit.lines.all()] == [
        (2, FeeType.REGISTRATION)
    ]
    registration = share(owing, ahead, FeeType.REGISTRATION)
    assert (registration.paid, traced(registration)) == (D("50.00"), D("50.00"))
    assert fees.credit_balance(owing) == 0
    event = AuditEvent.objects.get(action="permits.freeze.request")
    assert event.data["credit"] == [{"charge_id": registration.pk, "amount": "50.00"}]
    assert "بعد خصم 50.00 من رصيده" in event.summary


@pytest.mark.django_db
def test_credit_that_pays_all_a_freeze_demands_approves_it_at_once(
    registrar: User, paid: Permit, registered: Enrollment, owing: Enrollment, ahead: Term
) -> None:
    move(registrar, share(registered, ahead, FeeType.REGISTRATION), owing)
    move(registrar, share(registered, ahead, FeeType.TUITION), owing)

    decision = freeze(registrar, owing, ahead)
    checked()

    assert decision.state == StatusDecision.State.APPROVED
    owing.refresh_from_db()
    assert owing.admin_status == Enrollment.Admin.FROZEN
    assert not Permit.objects.filter(enrollment=owing).exists()
    # 100 of the 350 pays the year's registration; the rest stays credit.
    second = Term.objects.get(year_id=ahead.year_id, half=Term.Half.SECOND)
    for term in (ahead, second):
        charge = share(owing, term, FeeType.REGISTRATION)
        assert (charge.paid, traced(charge)) == (D("50.00"), D("50.00"))
        # Tuition the freeze does not demand is lifted, not paid by credit.
        tuition = share(owing, term, FeeType.TUITION)
        assert (tuition.paid, tuition.remaining) == (D("0.00"), D("0.00"))
    assert fees.credit_balance(owing) == D("250.00")
    event = AuditEvent.objects.get(action="permits.freeze.approve")
    assert [row["amount"] for row in event.data["credit"]] == ["50.00", "50.00"]
    assert "ولا متبقٍّ عليه، بعد خصم 100.00 من رصيده" in event.summary


@pytest.mark.django_db
def test_a_freeze_asked_again_with_its_key_spends_nothing_more(
    registrar: User, paid: Permit, registered: Enrollment, owing: Enrollment, ahead: Term
) -> None:
    move(registrar, share(registered, ahead, FeeType.REGISTRATION), owing)
    first = freeze(registrar, owing, ahead)

    again = freeze(registrar, owing, ahead)

    assert again.pk == first.pk
    applied = CreditEntry.objects.filter(enrollment=owing, source="applied")
    assert [entry.amount for entry in applied] == [D("-50.00")]


@pytest.mark.django_db
def test_a_registrar_of_another_department_neither_freezes_nor_spends(
    registrar: User,
    ba_registrar: User,
    paid: Permit,
    registered: Enrollment,
    owing: Enrollment,
    ahead: Term,
) -> None:
    move(registrar, share(registered, ahead, FeeType.REGISTRATION), owing)

    assert refusal(lambda: freeze(ba_registrar, owing, ahead)) == "ENROLLMENT_NOT_FOUND"

    assert fees.credit_balance(owing) == D("50.00")
    assert not StatusDecision.objects.filter(enrollment=owing, kind="freeze").exists()


@pytest.mark.django_db
def test_a_freeze_permit_replaced_spends_credit_that_came_after_it(
    registrar: User, paid: Permit, registered: Enrollment, owing: Enrollment, ahead: Term
) -> None:
    original = Permit.objects.get(decision=freeze(registrar, owing, ahead))
    move(registrar, share(registered, ahead, FeeType.REGISTRATION), owing)

    replacement = replace(registrar, original)
    checked()

    assert (original.total, replacement.total) == (D("100.00"), D("50.00"))
    assert replacement.decision_id == original.decision_id
    assert [(line.charge.term.half, line.amount) for line in replacement.lines.all()] == [
        (2, D("50.00"))
    ]
    assert fees.credit_balance(owing) == 0
    event = AuditEvent.objects.get(action="permits.replace", object_id=str(replacement.pk))
    assert "بعد خصم 50.00 من رصيده" in event.summary


@pytest.mark.django_db
def test_credit_that_covers_a_freeze_permit_refuses_its_replacement_and_says_what_to_do(
    registrar: User, paid: Permit, registered: Enrollment, owing: Enrollment, ahead: Term
) -> None:
    original = Permit.objects.get(decision=freeze(registrar, owing, ahead))
    move(registrar, share(registered, ahead, FeeType.REGISTRATION), owing)
    move(registrar, share(registered, ahead, FeeType.TUITION), owing)

    with pytest.raises(DomainError) as caught, transaction.atomic():
        replace(registrar, original)

    assert caught.value.code == "CREDIT_COVERS_DUE"
    assert caught.value.state == {"credit": "350.00", "due": "100.00", "currency": "USD"}
    assert "يُلغى طلب التجميد ويُطلب ثانية" in caught.value.message
    original.refresh_from_db()
    assert original.status == Permit.Status.ISSUED
    assert fees.credit_balance(owing) == D("350.00")


# Spending credit on the withdrawal fee: only when it pays the whole fee, since
# cancelling a request lifts what remains of its fee and gives nothing paid back.

WITHDRAW_KEY = "credit-withdraw-attempt-key-0001"


def withdrawal_fee(chief: User, term: Term, dollars: str) -> None:
    fee = {"SDG": D(dollars) * 1000, "USD": D(dollars)}
    college.set_withdrawal_fee(
        actor=chief,
        year_id=term.year_id,
        before=fee,
        after=fee,
        effective_from=timezone.localdate() - timedelta(days=30),
    )


def withdraw(actor: User, enrollment: Enrollment, term: Term) -> StatusDecision:
    return permits.request_withdrawal(
        actor=actor,
        enrollment_id=enrollment.pk,
        cause=StatusDecision.Cause.VOLUNTARY,
        reason="ظروف أسرية",
        attempt_key=WITHDRAW_KEY,
        term_id=term.pk,
        expires_on=timezone.localdate() + timedelta(days=7),
    )


@pytest.mark.django_db
@pytest.mark.parametrize(("dollars", "left"), [("40", "10.00"), ("50", "0.00")])
def test_credit_that_pays_the_withdrawal_fee_approves_it_at_once(
    chief: User,
    registrar: User,
    paid: Permit,
    registered: Enrollment,
    owing: Enrollment,
    ahead: Term,
    dollars: str,
    left: str,
) -> None:
    withdrawal_fee(chief, ahead, dollars)
    fee_due = f"{dollars}.00"
    move(registrar, share(registered, ahead, FeeType.REGISTRATION), owing)

    decision = withdraw(registrar, owing, ahead)
    checked()

    assert (decision.state, decision.cause, decision.timing, decision.term_id) == (
        StatusDecision.State.APPROVED,
        StatusDecision.Cause.VOLUNTARY,
        StatusDecision.Timing.BEFORE,
        ahead.pk,
    )
    owing.refresh_from_db()
    assert owing.admin_status == Enrollment.Admin.WITHDRAWN
    assert not Permit.objects.filter(enrollment=owing).exists()
    fee = share(owing, ahead, FeeType.WITHDRAWAL)
    assert (fee.net, fee.paid, traced(fee)) == (D(fee_due), D(fee_due), D(fee_due))
    assert fees.credit_balance(owing) == D(left)
    event = AuditEvent.objects.get(action="permits.withdrawal.approve")
    assert event.object_id == str(decision.pk)
    assert event.data["credit"] == [{"charge_id": fee.pk, "amount": fee_due}]
    assert (event.data["total"], event.data["currency"]) == (fee_due, "USD")
    assert f"برسومه {fee_due} USD مخصوماً من رصيده" in event.summary


@pytest.mark.django_db
def test_credit_short_of_the_withdrawal_fee_is_left_alone_and_the_fee_asked_in_full(
    chief: User,
    registrar: User,
    paid: Permit,
    registered: Enrollment,
    owing: Enrollment,
    ahead: Term,
) -> None:
    withdrawal_fee(chief, ahead, "60")
    move(registrar, share(registered, ahead, FeeType.REGISTRATION), owing)

    decision = withdraw(registrar, owing, ahead)

    assert decision.state == StatusDecision.State.AWAITING_PAYMENT
    assert Permit.objects.get(decision=decision).total == D("60.00")
    assert fees.credit_balance(owing) == D("50.00")
    assert not CreditEntry.objects.filter(enrollment=owing, source="applied").exists()
    # Cancelled, it takes nothing of the credit with it.
    permits.cancel_request(actor=registrar, decision_id=decision.pk, reason="عدل عن الانسحاب")
    assert fees.credit_balance(owing) == D("50.00")


@pytest.mark.django_db
def test_a_withdrawal_asked_again_with_its_key_spends_nothing_more(
    chief: User,
    registrar: User,
    paid: Permit,
    registered: Enrollment,
    owing: Enrollment,
    ahead: Term,
) -> None:
    withdrawal_fee(chief, ahead, "40")
    move(registrar, share(registered, ahead, FeeType.REGISTRATION), owing)
    first = withdraw(registrar, owing, ahead)

    again = withdraw(registrar, owing, ahead)

    assert again.pk == first.pk
    applied = CreditEntry.objects.filter(enrollment=owing, source="applied")
    assert [entry.amount for entry in applied] == [D("-40.00")]


@pytest.mark.django_db
def test_a_registrar_of_another_department_neither_withdraws_nor_spends(
    chief: User,
    registrar: User,
    ba_registrar: User,
    paid: Permit,
    registered: Enrollment,
    owing: Enrollment,
    ahead: Term,
) -> None:
    withdrawal_fee(chief, ahead, "40")
    move(registrar, share(registered, ahead, FeeType.REGISTRATION), owing)

    assert refusal(lambda: withdraw(ba_registrar, owing, ahead)) == "ENROLLMENT_NOT_FOUND"

    owing.refresh_from_db()
    assert owing.admin_status == Enrollment.Admin.ACTIVE
    assert fees.credit_balance(owing) == D("50.00")


@pytest.mark.django_db
def test_a_withdrawal_permit_replaced_leaves_the_credit_alone(
    chief: User,
    registrar: User,
    paid: Permit,
    registered: Enrollment,
    owing: Enrollment,
    ahead: Term,
) -> None:
    withdrawal_fee(chief, ahead, "40")
    original = Permit.objects.get(decision=withdraw(registrar, owing, ahead))
    move(registrar, share(registered, ahead, FeeType.REGISTRATION), owing)

    replacement = replace(registrar, original)

    # Credit spent on the fee would not come back if the request were cancelled.
    assert (original.total, replacement.total) == (D("40.00"), D("40.00"))
    assert fees.credit_balance(owing) == D("50.00")


# Spending credit on an external examinee's exam fee.

EXAM_KEY = "credit-exam-attempt-key-0001"


@pytest.fixture
def examinee(chief: User, registrar: User, moved_to: Enrollment, first_term: Term) -> Enrollment:
    """The new enrollment sits the year's exams from outside: 30 a term in dollars."""
    college.set_exam_fee(
        actor=chief, year_id=first_term.year_id, amounts={"SDG": D("30000"), "USD": D("30")}
    )
    students.mark_external_examinee(
        actor=registrar,
        enrollment_id=moved_to.pk,
        year_id=first_term.year_id,
        reason="يجلس لامتحان مادتين",
        reference="طلب ١٤",
    )
    return moved_to


def sit(actor: User, enrollment: Enrollment, term: Term) -> Permit:
    return permits.issue_exam_permit(
        actor=actor,
        enrollment_id=enrollment.pk,
        term_id=term.pk,
        expires_on=timezone.localdate() + timedelta(days=7),
        attempt_key=EXAM_KEY,
    )


@pytest.fixture
def twenty(registrar: User, accountant: User, registered: Enrollment, first_term: Term) -> Charge:
    """The old enrollment paid 20 of its registration share, ready to move."""
    collect(accountant, issue(registrar, registered, first_term, amount=D("20")))
    return share(registered, first_term, FeeType.REGISTRATION)


@pytest.mark.django_db
def test_an_exam_permit_spends_credit_first_and_asks_for_the_rest(
    registrar: User, twenty: Charge, examinee: Enrollment, first_term: Term
) -> None:
    move(registrar, twenty, examinee)

    permit = sit(registrar, examinee, first_term)
    checked()

    charge = Charge.objects.get(enrollment=examinee, fee_type=FeeType.EXAM)
    assert (charge.net, charge.paid, traced(charge)) == (D("30.00"), D("20.00"), D("20.00"))
    assert permit.total == D("10.00")
    assert [(line.charge_id, line.amount) for line in permit.lines.all()] == [
        (charge.pk, D("10.00"))
    ]
    assert fees.credit_balance(examinee) == 0
    event = AuditEvent.objects.get(action="permits.issue_exam")
    assert event.data["credit"] == [{"charge_id": charge.pk, "amount": "20.00"}]
    assert "بعد خصم 20.00 من رصيده" in event.summary


@pytest.mark.django_db
def test_credit_that_covers_the_exam_fee_is_refused_and_raises_nothing(
    registrar: User, paid: Permit, registered: Enrollment, examinee: Enrollment, first_term: Term
) -> None:
    move(registrar, share(registered, first_term, FeeType.REGISTRATION), examinee)

    with pytest.raises(DomainError) as caught:
        sit(registrar, examinee, first_term)

    assert caught.value.code == "CREDIT_COVERS_DUE"
    assert caught.value.state == {"credit": "50.00", "due": "30.00", "currency": "USD"}
    assert not Charge.objects.filter(enrollment=examinee, fee_type=FeeType.EXAM).exists()
    assert fees.credit_balance(examinee) == D("50.00")


@pytest.mark.django_db
def test_an_exam_permit_asked_again_with_its_key_spends_nothing_more(
    registrar: User, twenty: Charge, examinee: Enrollment, first_term: Term
) -> None:
    move(registrar, twenty, examinee)
    first = sit(registrar, examinee, first_term)

    again = sit(registrar, examinee, first_term)

    assert again.pk == first.pk
    applied = CreditEntry.objects.filter(enrollment=examinee, source="applied")
    assert [entry.amount for entry in applied] == [D("-20.00")]


@pytest.mark.django_db
def test_a_registrar_of_another_department_issues_no_exam_permit_and_spends_nothing(
    registrar: User, ba_registrar: User, twenty: Charge, examinee: Enrollment, first_term: Term
) -> None:
    move(registrar, twenty, examinee)

    assert refusal(lambda: sit(ba_registrar, examinee, first_term)) == "ENROLLMENT_NOT_FOUND"

    assert fees.credit_balance(examinee) == D("20.00")
    assert not Charge.objects.filter(enrollment=examinee, fee_type=FeeType.EXAM).exists()


@pytest.mark.django_db
def test_an_exam_permit_replaced_spends_credit_that_came_after_it(
    registrar: User, twenty: Charge, examinee: Enrollment, first_term: Term
) -> None:
    original = sit(registrar, examinee, first_term)
    move(registrar, twenty, examinee)

    replacement = replace(registrar, original)
    checked()

    assert (original.total, replacement.total) == (D("30.00"), D("10.00"))
    assert replacement.kind == Permit.Kind.EXAM
    assert fees.credit_balance(examinee) == 0
    event = AuditEvent.objects.get(action="permits.replace", object_id=str(replacement.pk))
    assert "بعد خصم 20.00 من رصيده" in event.summary


# Spending credit with no permit, when it covers what the term owes.

SPEND_KEY = "credit-spend-attempt-key-0001"


def spend(actor: User, enrollment: Enrollment, term: Term) -> Enrollment:
    return permits.spend_credit(
        actor=actor, enrollment_id=enrollment.pk, term_id=term.pk, attempt_key=SPEND_KEY
    )


@pytest.mark.django_db
def test_credit_that_covers_the_term_pays_it_with_no_permit(
    registrar: User,
    paid: Permit,
    registered: Enrollment,
    owing: Enrollment,
    first_term: Term,
    client_for: ClientFor,
) -> None:
    move(registrar, share(registered, first_term, FeeType.REGISTRATION), owing)
    move(registrar, share(registered, first_term, FeeType.TUITION), owing)

    answer = client_for(registrar).post(
        "/api/v1/permits/credit/",
        {"enrollment_id": owing.pk, "term_id": first_term.pk, "attempt_key": SPEND_KEY},
        format="json",
    )
    checked()

    assert answer.status_code == 201, answer.json()
    assert (answer.json()["credit"], answer.json()["remaining"]) == ("0.00", "350.00")
    for fee_type, amount in ((FeeType.REGISTRATION, "50.00"), (FeeType.TUITION, "300.00")):
        charge = share(owing, first_term, fee_type)
        assert (charge.paid, traced(charge)) == (D(amount), D(amount))
    assert not Permit.objects.filter(enrollment=owing).exists()
    assert (
        TermRegistration.objects.get(enrollment=owing, term=first_term).payment_status
        == TermRegistration.Payment.FULLY_REGISTERED
    )
    event = AuditEvent.objects.get(action="permits.credit")
    assert (event.actor, event.object_id) == (registrar, str(owing.pk))
    assert event.data == {
        "enrollment_id": owing.pk,
        "term_id": first_term.pk,
        "currency": "USD",
        "total": "350.00",
        "credit": [
            {"charge_id": share(owing, first_term, FeeType.REGISTRATION).pk, "amount": "50.00"},
            {"charge_id": share(owing, first_term, FeeType.TUITION).pk, "amount": "300.00"},
        ],
    }
    assert "بلا إذن" in event.summary
    # Nothing is left for a permit to ask.
    assert refusal(lambda: issue(registrar, owing, first_term, attempt_key=OTHER_KEY)) == (
        "NOTHING_DUE"
    )


@pytest.mark.django_db
def test_a_permit_refused_for_covering_credit_says_to_spend_it_instead(
    registrar: User, paid: Permit, registered: Enrollment, owing: Enrollment, first_term: Term
) -> None:
    move(registrar, share(registered, first_term, FeeType.REGISTRATION), owing)
    move(registrar, share(registered, first_term, FeeType.TUITION), owing)

    with pytest.raises(DomainError) as caught:
        issue(registrar, owing, first_term, attempt_key=OTHER_KEY)

    assert caught.value.code == "CREDIT_COVERS_DUE"
    assert "يُخصم الرصيد من مستحق الفصل بلا إذن" in caught.value.message


@pytest.mark.django_db
def test_credit_short_of_the_term_is_left_for_the_next_permit(
    registrar: User, paid: Permit, registered: Enrollment, owing: Enrollment, first_term: Term
) -> None:
    move(registrar, share(registered, first_term, FeeType.REGISTRATION), owing)

    with pytest.raises(DomainError) as caught:
        spend(registrar, owing, first_term)

    assert caught.value.code == "CREDIT_SHORT"
    assert caught.value.state == {"credit": "50.00", "due": "350.00", "currency": "USD"}
    assert fees.credit_balance(owing) == D("50.00")
    assert not CreditEntry.objects.filter(enrollment=owing, source="applied").exists()


@pytest.mark.django_db
def test_spending_again_with_the_same_key_answers_and_spends_nothing_more(
    registrar: User, paid: Permit, registered: Enrollment, owing: Enrollment, first_term: Term
) -> None:
    move(registrar, share(registered, first_term, FeeType.REGISTRATION), owing)
    move(registrar, share(registered, first_term, FeeType.TUITION), owing)
    first = spend(registrar, owing, first_term)

    again = spend(registrar, owing, first_term)

    assert again.pk == first.pk == owing.pk
    applied = CreditEntry.objects.filter(enrollment=owing, source="applied")
    assert [entry.amount for entry in applied] == [D("-50.00"), D("-300.00")]
    assert AuditEvent.objects.filter(action="permits.credit").count() == 1


@pytest.mark.django_db
def test_the_answer_is_not_repeated_to_a_registrar_moved_to_another_department(
    registrar: User,
    paid: Permit,
    registered: Enrollment,
    owing: Enrollment,
    first_term: Term,
    assign: Assign,
    business_department: Department,
) -> None:
    move(registrar, share(registered, first_term, FeeType.REGISTRATION), owing)
    move(registrar, share(registered, first_term, FeeType.TUITION), owing)
    spend(registrar, owing, first_term)
    RoleAssignment.objects.filter(user=registrar).update(
        revoked_at=timezone.now(), revoke_reason="نُقل إلى قسم آخر"
    )
    assign(registrar, Role.REGISTRAR, business_department)

    assert refusal(lambda: spend(registrar, owing, first_term)) == "ENROLLMENT_NOT_FOUND"


@pytest.mark.django_db
def test_a_paid_term_owes_nothing_to_spend_on(
    registrar: User, paid: Permit, registered: Enrollment, first_term: Term
) -> None:
    assert refusal(lambda: spend(registrar, registered, first_term)) == "NOTHING_DUE"


@pytest.mark.django_db
def test_a_registrar_of_another_department_spends_none_of_the_credit(
    registrar: User,
    ba_registrar: User,
    paid: Permit,
    registered: Enrollment,
    owing: Enrollment,
    first_term: Term,
) -> None:
    move(registrar, share(registered, first_term, FeeType.REGISTRATION), owing)
    move(registrar, share(registered, first_term, FeeType.TUITION), owing)

    assert refusal(lambda: spend(ba_registrar, owing, first_term)) == "ENROLLMENT_NOT_FOUND"

    assert fees.credit_balance(owing) == D("350.00")


@pytest.mark.django_db
def test_credit_is_not_spent_beside_an_open_permit(
    registrar: User, paid: Permit, registered: Enrollment, owing: Enrollment, first_term: Term
) -> None:
    held = issue(registrar, owing, first_term, attempt_key=OTHER_KEY)
    move(registrar, share(registered, first_term, FeeType.REGISTRATION), owing)
    move(registrar, share(registered, first_term, FeeType.TUITION), owing)

    with pytest.raises(DomainError) as caught:
        spend(registrar, owing, first_term)

    # Collecting the permit after would pay the term twice.
    assert (caught.value.code, caught.value.state["number"]) == ("PERMIT_OPEN", held.number)
    assert fees.credit_balance(owing) == D("350.00")


@pytest.mark.django_db
def test_credit_pays_an_examinees_exam_fee_with_no_permit(
    chief: User,
    registrar: User,
    paid: Permit,
    registered: Enrollment,
    moved_to: Enrollment,
    first_term: Term,
) -> None:
    college.set_exam_fee(
        actor=chief, year_id=first_term.year_id, amounts={"SDG": D("30000"), "USD": D("30")}
    )
    students.mark_external_examinee(
        actor=registrar,
        enrollment_id=moved_to.pk,
        year_id=first_term.year_id,
        reason="يجلس لامتحان مادتين",
        reference="طلب ١٤",
    )
    move(registrar, share(registered, first_term, FeeType.REGISTRATION), moved_to)

    spend(registrar, moved_to, first_term)
    checked()

    charge = Charge.objects.get(enrollment=moved_to, fee_type=FeeType.EXAM)
    assert (charge.term, charge.net, charge.paid, traced(charge)) == (
        first_term,
        D("30.00"),
        D("30.00"),
        D("30.00"),
    )
    assert fees.credit_balance(moved_to) == D("20.00")
    assert not Permit.objects.filter(enrollment=moved_to).exists()


@pytest.mark.django_db
def test_a_term_the_student_neither_studies_nor_sits_owes_nothing_to_spend_on(
    registrar: User, paid: Permit, registered: Enrollment, moved_to: Enrollment, first_term: Term
) -> None:
    move(registrar, share(registered, first_term, FeeType.REGISTRATION), moved_to)

    assert refusal(lambda: spend(registrar, moved_to, first_term)) == "NOT_REGISTERED_IN_TERM"
    assert fees.credit_balance(moved_to) == D("50.00")


# What the database refuses on its own.


def entry(enrollment: Enrollment, actor: User, amount: str, **changes: Any) -> CreditEntry:
    values: dict[str, Any] = {
        "enrollment": enrollment,
        "currency_id": enrollment.currency_id,
        "amount": D(amount),
        "source": CreditEntry.Source.APPLIED,
        "created_by": actor,
    }
    written = CreditEntry.objects.create(**{**values, **changes})
    if written.charge_id is not None:
        # Credit spent on a charge is what the charge has paid, as the command writes it.
        Charge.objects.filter(pk=written.charge_id).update(paid=F("paid") - written.amount)
    return written


@pytest.mark.django_db
def test_the_database_keeps_credit_from_going_below_zero(
    registrar: User, owing: Enrollment, first_term: Term
) -> None:
    registration = share(owing, first_term, FeeType.REGISTRATION)

    assert refused(lambda: entry(owing, registrar, "-10", charge=registration))


@pytest.mark.django_db
def test_the_database_keeps_credit_in_and_out_to_their_sources(
    registrar: User, paid: Permit, registered: Enrollment, owing: Enrollment, first_term: Term
) -> None:
    move(registrar, share(registered, first_term, FeeType.TUITION), owing)
    registration = share(owing, first_term, FeeType.REGISTRATION)

    # Spent without a charge, or coming in negative.
    assert refused(lambda: entry(owing, registrar, "-10"))
    assert refused(lambda: entry(owing, registrar, "-10", source="paid_move"))
    # Coming in with no paid move that names it.
    assert refused(lambda: entry(owing, registrar, "10", source="paid_move"))
    # In another currency than the enrollment's.
    assert refused(lambda: entry(owing, registrar, "-10", charge=registration, currency_id="SDG"))
    # Spent on a charge of another enrollment.
    other = share(registered, first_term, FeeType.REGISTRATION)
    assert refused(lambda: entry(owing, registrar, "-10", charge=other))
    # The right row is accepted.
    assert not refused(lambda: entry(owing, registrar, "-10", charge=registration))


@pytest.mark.django_db
def test_the_table_refuses_credit_of_the_wrong_shape_at_once(
    registrar: User, owing: Enrollment, first_term: Term
) -> None:
    """Refused on insert, before any check kept for the end of the transaction."""
    registration = share(owing, first_term, FeeType.REGISTRATION)
    wrong: list[dict[str, Any]] = [
        {"amount": "-10"},  # spent on no charge
        {"amount": "10", "charge": registration},  # spent, but coming in
        {"amount": "-10", "source": "paid_move"},  # coming in negative
        {"amount": "10", "source": "paid_move", "charge": registration},  # in, naming a charge
        {"amount": "0", "source": "paid_move"},
    ]
    for changes in wrong:
        amount = changes.pop("amount")
        with pytest.raises(IntegrityError), transaction.atomic():
            entry(owing, registrar, amount, **changes)


@pytest.mark.django_db
def test_the_database_never_changes_or_removes_credit_or_a_move(
    registrar: User, paid: Permit, registered: Enrollment, moved_to: Enrollment, first_term: Term
) -> None:
    done = move(registrar, share(registered, first_term, FeeType.TUITION), moved_to)
    assert done is not None
    line = done.lines.get()
    # Something to delete that nothing points at: credit spent on a charge.
    fees.register_for_term(
        actor=registrar, enrollment_id=moved_to.pk, term_id=first_term.pk, semester_no=1
    )
    spent = entry(moved_to, registrar, "-10", charge=share(moved_to, first_term, "registration"))
    checked()
    now = timezone.now()

    credit = CreditEntry.objects.filter(pk=done.credit_id)
    assert refused(lambda: credit.update(created_at=now))
    assert refused(lambda: CreditEntry.objects.filter(pk=spent.pk).delete())
    assert refused(lambda: PaidMove.objects.filter(pk=done.pk).update(created_at=now))
    assert refused(lambda: PaidMove.objects.filter(pk=done.pk).delete())
    assert refused(lambda: PaidMoveLine.objects.filter(pk=line.pk).update(amount=1))
    assert refused(lambda: PaidMoveLine.objects.filter(pk=line.pk).delete())


def written(
    actor: User,
    charge: Charge,
    to: Enrollment,
    *,
    amount: str,
    lines: list[tuple[Allocation | CreditEntry, str]],
    credit: str | None = None,
    decision_on: Enrollment | None = None,
) -> PaidMove:
    """A paid move written straight to the tables, as a faulty command would."""
    brought = fees.add_credit(actor=actor, enrollment=to, amount=D(credit or amount))
    done = PaidMove.objects.create(
        charge=charge,
        amount=D(amount),
        reason=PaidMove.Reason.TRANSFER,
        decision=decided(decision_on or charge.enrollment, actor),
        credit=brought,
        created_by=actor,
    )
    for source, part in lines:
        PaidMoveLine.objects.create(
            move=done,
            allocation=source if isinstance(source, Allocation) else None,
            applied=source if isinstance(source, CreditEntry) else None,
            amount=D(part),
        )
    # What is moved off a charge is no longer paid on it, as the command writes it. Never
    # below nothing: a faulty move is then refused for what it is, not for the column.
    Charge.objects.filter(pk=charge.pk).update(paid=Greatest(F("paid") - D(amount), D("0")))
    return done


@pytest.mark.django_db
def test_the_database_keeps_a_move_to_the_credit_spent_on_its_charge(
    registrar: User, paid: Permit, registered: Enrollment, owing: Enrollment, first_term: Term
) -> None:
    move(registrar, share(registered, first_term, FeeType.REGISTRATION), owing)
    issue(registrar, owing, first_term, attempt_key=OTHER_KEY)
    registration = share(owing, first_term, FeeType.REGISTRATION)
    spent = CreditEntry.objects.get(charge=registration)
    checked()

    def faulty(amount: str) -> Callable[[], Any]:
        return lambda: written(
            registrar, registration, owing, amount=amount, lines=[(spent, amount)]
        )

    # More off the credit spent than was spent.
    assert refused(faulty("60"))
    assert not refused(faulty("50"))


@pytest.mark.django_db
def test_the_database_keeps_a_move_to_what_paid_its_charge(
    registrar: User,
    chief: User,
    paid: Permit,
    registered: Enrollment,
    moved_to: Enrollment,
    first_term: Term,
) -> None:
    stranger = admit(
        registrar,
        registered.program,
        registered.admission_year,
        id_document_no="P7700002",
        name_ar="هبة صالح النور",
        name_en="Hiba Salih Elnour",
        prior_certificate_type_id=certificate("foreign").pk,
    ).enrollments.get()
    tuition = share(registered, first_term, FeeType.TUITION)
    registration = share(registered, first_term, FeeType.REGISTRATION)
    on_tuition = Allocation.objects.get(charge=tuition)
    on_registration = Allocation.objects.get(charge=registration)

    def faulty(**changes: Any) -> Callable[[], Any]:
        values: dict[str, Any] = {"amount": "300", "lines": [(on_tuition, "300")]}
        return lambda: written(registrar, tuition, moved_to, **{**values, **changes})

    # Lines that do not add up to the move.
    assert refused(faulty(lines=[(on_tuition, "200")]))
    # More off an allocation than it settled.
    assert refused(faulty(amount="301", lines=[(on_tuition, "301")], credit="301"))
    # An allocation of another charge.
    assert refused(faulty(amount="50", lines=[(on_registration, "50")]))
    # Credit other than the amount moved.
    assert refused(faulty(credit="200"))
    # Credit to another student, though in the same currency.
    assert refused(
        lambda: written(registrar, tuition, stranger, amount="300", lines=[(on_tuition, "300")])
    )
    # A decision on another enrollment.
    assert refused(faulty(decision_on=moved_to))
    # The right move is accepted, and a second one off the same allocation is not.
    assert not refused(faulty())
    assert refused(faulty())
