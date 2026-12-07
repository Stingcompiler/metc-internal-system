"""Issuing a permit: what it says, who may issue it, and that it is issued once."""

import threading
import time
from collections.abc import Callable
from datetime import timedelta
from decimal import Decimal
from typing import Any

import pytest
from django.db import connection, transaction
from django.utils import timezone

from apps.access.models import Role, RoleAssignment
from apps.audit.models import AuditEvent, DocumentCounter, IdempotencyKey
from apps.college.models import AcademicYear, Department, Term
from apps.college.tests.closing import close_directly
from apps.fees import services as fees
from apps.fees.models import Charge
from apps.identity.models import User
from apps.kernel.errors import Conflict, DomainError, InvalidInput, InvalidState, NotAllowed
from apps.payments.tests import paying
from apps.permits import services
from apps.permits.models import Permit, PermitLine
from apps.permits.tests.conftest import KEY, OTHER_KEY, issue, lines, next_week
from apps.students.models import Enrollment, TermRegistration
from apps.students.tests.conftest import admit
from conftest import Assign


def nothing_issued() -> bool:
    return not (
        Permit.objects.exists()
        or PermitLine.objects.exists()
        or IdempotencyKey.objects.exists()
        or DocumentCounter.objects.filter(document_type="permit").exists()
        or AuditEvent.objects.filter(action="permits.issue").exists()
    )


def pay(enrollment: Enrollment, term: Term, fee_type: str, amount: str) -> None:
    """Pay part of a charge, as a collection would."""
    charge = Charge.objects.get(enrollment=enrollment, term=term, fee_type=fee_type)
    paying.pay(charge.created_by, [charge], amount)


# What a permit says.


@pytest.mark.django_db
def test_a_permit_is_for_all_that_remains_of_the_term_in_the_students_currency(
    registrar: User, registered: Enrollment, first_term: Term
) -> None:
    permit = issue(registrar, registered, first_term)

    assert (permit.number, permit.kind, permit.status) == (1, "individual", "issued")
    assert (permit.enrollment, permit.year) == (registered, first_term.year)
    assert (permit.currency_id, permit.total) == ("USD", Decimal("350.00"))
    assert (permit.expires_on, permit.created_by) == (next_week(), registrar)
    assert lines(permit) == [("registration", Decimal("50.00")), ("tuition", Decimal("300.00"))]

    event = AuditEvent.objects.get(action="permits.issue")
    assert (event.actor, event.object_type, event.object_id) == (
        registrar,
        "permits.permit",
        str(permit.pk),
    )
    assert "IT-00001" in event.summary
    assert event.data == {
        "number": 1,
        "enrollment_id": registered.pk,
        "term_id": first_term.pk,
        "currency": "USD",
        "total": "350.00",
        "expires_on": next_week().isoformat(),
        "lines": [
            {"charge_id": line.charge_id, "amount": str(line.amount)}
            for line in permit.lines.order_by("id")
        ],
    }


@pytest.mark.django_db
def test_issuing_a_permit_pays_nothing_and_leaves_the_payment_status_alone(
    registrar: User, registered: Enrollment, first_term: Term
) -> None:
    issue(registrar, registered, first_term)

    assert not Charge.objects.filter(enrollment=registered).exclude(paid=0).exists()
    registration = TermRegistration.objects.get(enrollment=registered)
    assert registration.payment_status == "unregistered"


@pytest.mark.django_db
def test_permit_numbers_follow_one_another_across_students(
    registrar: User,
    registered: Enrollment,
    enrollment: Enrollment,
    first_term: Term,
) -> None:
    fees.register_for_term(
        actor=registrar, enrollment_id=enrollment.pk, term_id=first_term.pk, semester_no=1
    )

    first = issue(registrar, registered, first_term)
    second = issue(registrar, enrollment, first_term, attempt_key=OTHER_KEY)

    assert (first.number, second.number) == (1, 2)
    assert (second.currency_id, second.total) == ("SDG", Decimal("350000.00"))


@pytest.mark.django_db
@pytest.mark.parametrize(
    ("amount", "expected"),
    [
        ("30.00", [("registration", Decimal("30.00"))]),
        ("50.00", [("registration", Decimal("50.00"))]),
        ("120.00", [("registration", Decimal("50.00")), ("tuition", Decimal("70.00"))]),
        ("350.00", [("registration", Decimal("50.00")), ("tuition", Decimal("300.00"))]),
    ],
)
def test_a_smaller_amount_is_laid_over_registration_first_then_tuition(
    registrar: User,
    registered: Enrollment,
    first_term: Term,
    amount: str,
    expected: list[tuple[str, Decimal]],
) -> None:
    permit = issue(registrar, registered, first_term, amount=Decimal(amount))

    assert permit.total == Decimal(amount)
    assert lines(permit) == expected


@pytest.mark.django_db
def test_what_is_already_paid_is_left_out_of_the_permit(
    registrar: User, registered: Enrollment, first_term: Term
) -> None:
    pay(registered, first_term, "registration", "50.00")
    pay(registered, first_term, "tuition", "100.00")

    permit = issue(registrar, registered, first_term)

    assert permit.total == Decimal("200.00")
    assert lines(permit) == [("tuition", Decimal("200.00"))]


@pytest.mark.django_db
def test_a_permit_bills_the_term_asked_for_and_no_other(
    registrar: User, registered: Enrollment, first_term: Term, second_term: Term
) -> None:
    fees.register_for_term(
        actor=registrar, enrollment_id=registered.pk, term_id=second_term.pk, semester_no=2
    )

    permit = issue(registrar, registered, second_term)

    assert permit.total == Decimal("350.00")
    assert {line.charge.term_id for line in permit.lines.all()} == {second_term.pk}


# What is refused.


@pytest.mark.django_db
@pytest.mark.parametrize("amount", ["0.00", "350.01", "1000.00"])
def test_an_amount_outside_what_remains_is_refused_with_what_remains(
    registrar: User, registered: Enrollment, first_term: Term, amount: str
) -> None:
    with pytest.raises(InvalidInput) as refusal:
        issue(registrar, registered, first_term, amount=Decimal(amount))

    assert refusal.value.code == "AMOUNT_OUT_OF_RANGE"
    assert refusal.value.state == {"due": "350.00", "currency": "USD"}
    assert nothing_issued()


@pytest.mark.django_db
def test_an_amount_finer_than_a_cent_is_refused(
    registrar: User, registered: Enrollment, first_term: Term
) -> None:
    with pytest.raises(InvalidInput) as refusal:
        issue(registrar, registered, first_term, amount=Decimal("10.005"))

    assert refusal.value.code == "AMOUNT_NOT_IN_CENTS"
    assert nothing_issued()


@pytest.mark.django_db
def test_no_permit_is_issued_when_nothing_remains(
    registrar: User, registered: Enrollment, first_term: Term
) -> None:
    pay(registered, first_term, "registration", "50.00")
    pay(registered, first_term, "tuition", "300.00")

    with pytest.raises(InvalidState) as refusal:
        issue(registrar, registered, first_term)

    assert refusal.value.code == "NOTHING_DUE"
    # The permits here are the two that paid the term. None was issued for it.
    assert not Permit.objects.filter(status="issued").exists()
    assert not IdempotencyKey.objects.exists()
    assert not AuditEvent.objects.filter(action="permits.issue").exists()


@pytest.mark.django_db
def test_no_permit_for_a_term_the_student_is_not_registered_in(
    registrar: User, registered: Enrollment, second_term: Term
) -> None:
    """The second term is charged with the first, but the student is not registered in it yet."""
    assert Charge.objects.filter(enrollment=registered, term=second_term).count() == 2

    with pytest.raises(InvalidState) as refusal:
        issue(registrar, registered, second_term)

    assert refusal.value.code == "NOT_REGISTERED_IN_TERM"
    assert nothing_issued()


@pytest.mark.django_db
def test_no_permit_while_an_admission_document_is_missing(
    registrar: User, registered: Enrollment, first_term: Term
) -> None:
    Enrollment.objects.filter(pk=registered.pk).update(
        docs_status="pending", docs_note="أصل الشهادة"
    )

    with pytest.raises(InvalidState) as refusal:
        issue(registrar, registered, first_term)

    assert refusal.value.code == "DOCS_PENDING"
    assert "أصل الشهادة" in refusal.value.message
    assert nothing_issued()


@pytest.mark.django_db
# A graduate is issued one for what they still owe: see payments/tests/test_graduation.py.
@pytest.mark.parametrize("admin_status", ["frozen", "withdrawn", "financially_suspended"])
def test_no_permit_for_a_student_who_is_not_active(
    registrar: User, registered: Enrollment, first_term: Term, admin_status: str
) -> None:
    Enrollment.objects.filter(pk=registered.pk).update(admin_status=admin_status)

    with pytest.raises(InvalidState) as refusal:
        issue(registrar, registered, first_term)

    assert refusal.value.code == "ENROLLMENT_NOT_ACTIVE"
    assert refusal.value.state == {"admin_status": admin_status}
    assert nothing_issued()


@pytest.mark.django_db
def test_no_permit_in_a_closed_year(
    registrar: User, registered: Enrollment, first_term: Term
) -> None:
    close_directly(first_term.year_id)

    with pytest.raises(InvalidState) as refusal:
        issue(registrar, registered, first_term)

    assert refusal.value.code == "YEAR_CLOSED"
    assert nothing_issued()


@pytest.mark.django_db
def test_a_permit_cannot_expire_before_today_but_may_expire_today(
    registrar: User, registered: Enrollment, first_term: Term
) -> None:
    today = timezone.localdate()

    with pytest.raises(InvalidInput) as refusal:
        issue(registrar, registered, first_term, expires_on=today - timedelta(days=1))
    assert refusal.value.code == "EXPIRY_IN_PAST"
    assert nothing_issued()

    assert issue(registrar, registered, first_term, expires_on=today).expires_on == today


@pytest.mark.django_db
def test_an_unknown_term_is_refused(registrar: User, registered: Enrollment) -> None:
    with pytest.raises(InvalidState) as refusal:
        services.issue_permit(
            actor=registrar,
            enrollment_id=registered.pk,
            term_id=987654,
            expires_on=next_week(),
            attempt_key=KEY,
        )

    assert refusal.value.code == "TERM_NOT_FOUND"
    assert nothing_issued()


# One live permit at a time.


@pytest.mark.django_db
def test_a_student_with_a_live_permit_gets_no_second_one(
    registrar: User, registered: Enrollment, first_term: Term
) -> None:
    held = issue(registrar, registered, first_term, amount=Decimal("100.00"))

    with pytest.raises(Conflict) as refusal:
        issue(registrar, registered, first_term, attempt_key=OTHER_KEY)

    assert refusal.value.code == "PERMIT_OPEN"
    assert refusal.value.state == {"permit_id": held.pk, "number": 1, "state": "issued"}
    assert Permit.objects.count() == 1
    assert DocumentCounter.objects.get(document_type="permit").last_number == 1


@pytest.mark.django_db
def test_an_expired_permit_stays_in_the_way_until_it_is_cancelled(
    registrar: User, registered: Enrollment, first_term: Term, monkeypatch: pytest.MonkeyPatch
) -> None:
    held = issue(registrar, registered, first_term, expires_on=timezone.localdate())
    later = timezone.localdate() + timedelta(days=3)
    monkeypatch.setattr(timezone, "localdate", lambda: later)

    with pytest.raises(Conflict) as refusal:
        issue(registrar, registered, first_term, attempt_key=OTHER_KEY)

    assert refusal.value.code == "PERMIT_OPEN"
    assert refusal.value.state["state"] == "expired"
    assert "منتهي الصلاحية" in refusal.value.message

    services.cancel_permit(actor=registrar, permit_id=held.pk, reason="انتهت صلاحيته")
    replacement = issue(registrar, registered, first_term, attempt_key=OTHER_KEY)
    assert (replacement.number, replacement.total) == (2, Decimal("350.00"))


@pytest.mark.django_db
def test_a_collected_permit_does_not_stand_in_the_way_of_the_next(
    registrar: User,
    registered: Enrollment,
    first_term: Term,
    collect_whole: Callable[[Permit], Permit],
) -> None:
    collect_whole(issue(registrar, registered, first_term, amount=Decimal("50.00")))

    second = issue(registrar, registered, first_term, attempt_key=OTHER_KEY)

    assert (second.number, second.total) == (2, Decimal("300.00"))
    assert lines(second) == [("tuition", Decimal("300.00"))]


# Who may issue.


@pytest.mark.django_db
def test_the_chief_registrar_issues_in_any_department(
    chief: User, registered: Enrollment, first_term: Term
) -> None:
    assert issue(chief, registered, first_term).created_by == chief


@pytest.mark.django_db
def test_a_registrar_of_another_department_is_told_the_enrollment_is_not_there(
    ba_registrar: User, registered: Enrollment, first_term: Term
) -> None:
    with pytest.raises(InvalidState) as refusal:
        issue(ba_registrar, registered, first_term)

    assert refusal.value.code == "ENROLLMENT_NOT_FOUND"
    assert nothing_issued()


@pytest.mark.django_db
def test_finance_reads_permits_but_does_not_issue_them(
    accountant: User, finance_manager: User, registered: Enrollment, first_term: Term
) -> None:
    for actor in (accountant, finance_manager):
        with pytest.raises(NotAllowed) as refusal:
            issue(actor, registered, first_term)
        assert refusal.value.code == "ROLE_REQUIRED"

    assert nothing_issued()


# Sent again.


@pytest.mark.django_db
def test_the_same_request_with_the_same_key_answers_with_the_first_permit(
    registrar: User, registered: Enrollment, first_term: Term
) -> None:
    first = issue(registrar, registered, first_term, amount=Decimal("120.00"))

    # Written another way, it is still the same request.
    again = issue(registrar, registered, first_term, amount=Decimal("120"))

    assert again == first
    assert (Permit.objects.count(), PermitLine.objects.count()) == (1, 2)
    assert AuditEvent.objects.filter(action="permits.issue").count() == 1
    assert DocumentCounter.objects.get(document_type="permit").last_number == 1


@pytest.mark.django_db
def test_the_same_key_for_a_different_request_is_refused(
    registrar: User, registered: Enrollment, first_term: Term
) -> None:
    issue(registrar, registered, first_term, amount=Decimal("120.00"))

    with pytest.raises(Conflict) as refusal:
        issue(registrar, registered, first_term, amount=Decimal("130.00"))

    assert refusal.value.code == "ATTEMPT_KEY_REUSED"
    assert Permit.objects.count() == 1


@pytest.mark.django_db
def test_a_refused_attempt_leaves_its_key_free_to_try_again(
    registrar: User, registered: Enrollment, first_term: Term
) -> None:
    Enrollment.objects.filter(pk=registered.pk).update(docs_status="pending", docs_note="الشهادة")
    with pytest.raises(InvalidState), transaction.atomic():
        issue(registrar, registered, first_term)
    assert nothing_issued()

    Enrollment.objects.filter(pk=registered.pk).update(docs_status="complete", docs_note="")

    assert issue(registrar, registered, first_term).number == 1


@pytest.mark.django_db
def test_an_answer_is_not_repeated_to_someone_moved_to_another_department(
    registrar: User,
    registered: Enrollment,
    first_term: Term,
    assign: Assign,
    business_department: Department,
) -> None:
    issue(registrar, registered, first_term)
    RoleAssignment.objects.filter(user=registrar).update(
        revoked_at=timezone.now(), revoke_reason="نُقل إلى قسم آخر"
    )
    assign(registrar, Role.REGISTRAR, business_department)

    with pytest.raises(InvalidState) as refusal:
        issue(registrar, registered, first_term)

    assert refusal.value.code == "ENROLLMENT_NOT_FOUND"
    assert Permit.objects.count() == 1


@pytest.mark.django_db(transaction=True)
def test_one_key_arriving_twice_at_the_same_moment_issues_one_permit(
    registrar: User, registered: Enrollment, first_term: Term
) -> None:
    start = threading.Barrier(2)
    outcomes: list[Any] = []

    def attempt() -> None:
        try:
            start.wait(timeout=10)
            outcomes.append(issue(registrar, registered, first_term).number)
        except DomainError as error:
            outcomes.append(error.code)
        finally:
            connection.close()

    threads = [threading.Thread(target=attempt) for _ in range(2)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=20)

    assert outcomes == [1, 1]
    assert (Permit.objects.count(), PermitLine.objects.count()) == (1, 2)
    assert AuditEvent.objects.filter(action="permits.issue").count() == 1


@pytest.mark.django_db(transaction=True)
def test_two_registrars_issuing_for_one_student_at_once_leave_one_permit(
    registrar: User, chief: User, registered: Enrollment, first_term: Term
) -> None:
    start = threading.Barrier(2)
    outcomes: list[str] = []

    def attempt(actor: User, key: str) -> None:
        try:
            start.wait(timeout=10)
            issue(actor, registered, first_term, attempt_key=key)
            outcomes.append("issued")
        except DomainError as error:
            outcomes.append(error.code)
        finally:
            connection.close()

    threads = [
        threading.Thread(target=attempt, args=pair)
        for pair in ((registrar, KEY), (chief, OTHER_KEY))
    ]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=20)

    assert sorted(outcomes) == ["PERMIT_OPEN", "issued"]
    assert Permit.objects.count() == 1
    assert DocumentCounter.objects.get(document_type="permit").last_number == 1


@pytest.mark.django_db(transaction=True)
def test_issuing_waits_for_a_change_to_the_enrollment_and_then_sees_it(
    registrar: User, registered: Enrollment, first_term: Term
) -> None:
    """Whoever freezes a student holds the enrollment; a permit must not slip out beside it."""
    holding = threading.Event()
    outcomes: list[str] = []

    def freeze() -> None:
        try:
            with transaction.atomic():
                held = Enrollment.objects.select_for_update().get(pk=registered.pk)
                held.admin_status = Enrollment.Admin.FROZEN
                held.save(update_fields=["admin_status"])
                holding.set()
                time.sleep(0.5)
        finally:
            connection.close()

    def attempt() -> None:
        try:
            holding.wait(timeout=10)
            issue(registrar, registered, first_term)
            outcomes.append("issued")
        except DomainError as error:
            outcomes.append(error.code)
        finally:
            connection.close()

    threads = [threading.Thread(target=freeze), threading.Thread(target=attempt)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=20)

    assert outcomes == ["ENROLLMENT_NOT_ACTIVE"]
    assert nothing_issued()


@pytest.mark.django_db
def test_a_second_student_of_the_department_is_not_blocked_by_the_first(
    registrar: User, registered: Enrollment, program: Any, year: AcademicYear, first_term: Term
) -> None:
    other = admit(
        registrar, program, year, id_document_no="119-0000-0002", name_en="Omer Ali Hassan"
    ).enrollments.get()
    fees.register_for_term(
        actor=registrar, enrollment_id=other.pk, term_id=first_term.pk, semester_no=1
    )
    issue(registrar, registered, first_term)

    assert issue(registrar, other, first_term, attempt_key=OTHER_KEY).number == 2
