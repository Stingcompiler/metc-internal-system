"""Graduation: documented on an academic reference, and the debt stays.

The plan (§4.3, «متخرج»): "Graduation is documented on an approved academic
reference. Promotion and the charges of later terms stop. The graduate leaves
the list of active students, and stays on the list of debts as a graduate as
long as they owe, so no clearance is given by mistake." Acceptance (§13):
"documenting the graduation of a student who owes, then their asking for a
certificate: their promotion and charges stop, they stay on the debts list,
and no clearance is given before payment."
"""

from collections.abc import Callable
from decimal import Decimal
from typing import Any

import pytest
from django.db import IntegrityError, transaction
from django.utils import timezone

from apps.audit.models import AuditEvent
from apps.college.models import Program, Term
from apps.fees import services as fees
from apps.fees.models import Charge
from apps.identity.models import User
from apps.kernel.errors import DomainError
from apps.payments.tests.conftest import collect
from apps.permits import services
from apps.permits.tests.conftest import issue, next_week
from apps.students import services as students
from apps.students.models import Enrollment, StatusDecision
from apps.treasury.models import CashSession
from conftest import ClientFor


def refusal(action: Callable[[], Any]) -> str:
    with pytest.raises(DomainError) as caught:
        action()
    return caught.value.code


def graduate(actor: User, enrollment: Enrollment, **changes: Any) -> StatusDecision:
    values: dict[str, Any] = {
        "enrollment_id": enrollment.pk,
        "reason": "أكمل متطلبات البرنامج",
        "reference": "قرار مجلس الشؤون العلمية ٤",
    }
    return students.graduate(actor=actor, **{**values, **changes})


@pytest.fixture
def finishing(registrar: User, registered: Enrollment, second_term: Term) -> Enrollment:
    """A student of a two-semester program, registered in its last semester."""
    Program.objects.filter(pk=registered.program_id).update(last_semester_no=2)
    fees.register_for_term(
        actor=registrar, enrollment_id=registered.pk, term_id=second_term.pk, semester_no=2
    )
    return Enrollment.objects.get(pk=registered.pk)


def owed(enrollment: Enrollment) -> list[tuple[str, int, Decimal]]:
    return [
        (charge.fee_type, charge.term.half, charge.net - charge.paid)
        for charge in Charge.objects.filter(enrollment=enrollment).order_by("term__half", "id")
    ]


@pytest.mark.django_db
def test_a_student_in_the_last_semester_graduates_on_a_reference_and_keeps_the_debt(
    registrar: User, ba_registrar: User, finishing: Enrollment, second_term: Term
) -> None:
    debt = owed(finishing)

    assert refusal(lambda: graduate(ba_registrar, finishing)) == "ENROLLMENT_NOT_FOUND"
    assert refusal(lambda: graduate(registrar, finishing, reference=" ")) == "REFERENCE_REQUIRED"
    assert refusal(lambda: graduate(registrar, finishing, reason="")) == "REASON_REQUIRED"
    decision = graduate(registrar, finishing, reference="  قرار   ٤ ")

    finishing.refresh_from_db()
    assert finishing.admin_status == "graduated"
    assert (decision.kind, decision.state, decision.reference, decision.term_id) == (
        "graduation",
        "approved",
        "قرار ٤",
        second_term.pk,
    )
    assert (decision.cause, decision.timing, decision.requested_by) == ("", "", registrar)
    event = AuditEvent.objects.get(action="students.graduate")
    assert (event.actor, event.object_id) == (registrar, str(decision.pk))
    assert event.data == {
        "enrollment_id": finishing.pk,
        "term_id": second_term.pk,
        "reason": "أكمل متطلبات البرنامج",
        "reference": "قرار ٤",
    }
    # What was owed is still owed: graduation lifts nothing.
    assert owed(finishing) == debt
    assert sum(amount for *_, amount in debt) > 0
    # Sent again, it finds the student graduated, and writes nothing.
    assert refusal(lambda: graduate(registrar, finishing)) == "ENROLLMENT_NOT_ACTIVE"
    assert StatusDecision.objects.filter(kind="graduation").count() == 1
    assert AuditEvent.objects.filter(action="students.graduate").count() == 1


@pytest.mark.django_db
def test_only_the_last_semester_of_the_program_graduates(
    registrar: User, registered: Enrollment
) -> None:
    # Registered in semester 1 of an eight-semester program.
    assert refusal(lambda: graduate(registrar, registered)) == "NOT_LAST_SEMESTER"
    registered.refresh_from_db()
    assert registered.admin_status == "active"

    # A program ending on an odd semester: the second term was charged with the
    # first, and what becomes of that waits on the college's decision.
    Program.objects.filter(pk=registered.program_id).update(last_semester_no=1)
    assert refusal(lambda: graduate(registrar, registered)) == "FIRST_TERM_GRADUATION"
    registered.refresh_from_db()
    assert registered.admin_status == "active"
    assert not StatusDecision.objects.exists()


@pytest.mark.django_db
def test_a_student_with_no_registration_does_not_graduate(
    registrar: User, dollar_enrollment: Enrollment
) -> None:
    Program.objects.filter(pk=dollar_enrollment.program_id).update(last_semester_no=1)

    assert refusal(lambda: graduate(registrar, dollar_enrollment)) == "NOT_LAST_SEMESTER"


@pytest.mark.django_db
@pytest.mark.parametrize("status", ["frozen", "withdrawn", "financially_suspended"])
def test_only_an_active_student_graduates(
    registrar: User, finishing: Enrollment, status: str
) -> None:
    Enrollment.objects.filter(pk=finishing.pk).update(admin_status=status)

    assert refusal(lambda: graduate(registrar, finishing)) == "ENROLLMENT_NOT_ACTIVE"
    assert not StatusDecision.objects.filter(kind="graduation").exists()


@pytest.mark.django_db
def test_a_request_waiting_for_payment_is_settled_before_graduation(
    registrar: User, finishing: Enrollment, second_term: Term
) -> None:
    StatusDecision.objects.create(
        enrollment=finishing,
        kind="withdrawal",
        cause="voluntary",
        state="awaiting_payment",
        term=second_term,
        timing="after",
        reason="ظروف",
        requested_by=registrar,
    )

    assert refusal(lambda: graduate(registrar, finishing)) == "DECISION_PENDING"
    finishing.refresh_from_db()
    assert finishing.admin_status == "active"


@pytest.mark.django_db
def test_a_graduate_who_owes_is_issued_a_permit_and_pays_it_and_stays_graduated(
    registrar: User,
    accountant: User,
    box: CashSession,
    finishing: Enrollment,
    first_term: Term,
    second_term: Term,
) -> None:
    held = issue(registrar, finishing, first_term)
    graduate(registrar, finishing)

    # A permit issued before graduation is replaced and collected after it.
    replaced = services.replace_permit(
        actor=registrar,
        permit_id=held.pk,
        reason="انتهت صلاحيته",
        expires_on=next_week(),
        attempt_key="graduation-replace-key-0001",
    )
    collect(accountant, replaced)
    # The last term's debt gets a permit of its own.
    last = issue(registrar, finishing, second_term, attempt_key="graduation-issue-key-0002")
    collect(accountant, last, attempt_key="graduation-receipt-key-0002")

    finishing.refresh_from_db()
    assert finishing.admin_status == "graduated"
    assert [amount for *_, amount in owed(finishing)] == [Decimal("0.00")] * len(owed(finishing))


@pytest.mark.django_db
def test_a_graduate_is_not_registered_again_nor_in_a_batch(
    registrar: User, chief: User, finishing: Enrollment, second_term: Term
) -> None:
    graduate(registrar, finishing)

    assert (
        refusal(
            lambda: fees.register_for_term(
                actor=registrar, enrollment_id=finishing.pk, term_id=second_term.pk, semester_no=2
            )
        )
        == "ENROLLMENT_NOT_ACTIVE"
    )
    # Nothing is asked for a graduate: no freeze, no withdrawal.
    asked: dict[str, Any] = {
        "enrollment_id": finishing.pk,
        "term_id": second_term.pk,
        "expires_on": next_week(),
        "reason": "ظروف",
        "attempt_key": "graduation-request-key-0001",
    }
    assert refusal(lambda: services.request_freeze(actor=registrar, **asked)) == (
        "ENROLLMENT_NOT_ACTIVE"
    )
    assert refusal(
        lambda: services.request_withdrawal(actor=registrar, cause="voluntary", **asked)
    ) == ("ENROLLMENT_NOT_ACTIVE")
    # The batch of the last semester leaves the graduate to an individual permit.
    preview = services.batch_preview(chief, second_term.year_id, 2)
    assert preview.to_issue == []
    assert [(row.registration.enrollment_id, row.reason) for row in preview.excluded] == [
        (finishing.pk, "GRADUATED")
    ]


# The table refuses these even when a command is bypassed.


@pytest.mark.django_db
@pytest.mark.parametrize(
    "changes",
    [
        {},
        {"reference": ""},
        {"term": None},
        {"state": "awaiting_payment", "approved_at": None},
        {"cause": "voluntary"},
        {"timing": "after"},
    ],
)
def test_a_graduation_row_has_a_reference_and_a_term_and_is_approved(
    registrar: User, finishing: Enrollment, second_term: Term, changes: dict[str, Any]
) -> None:
    values: dict[str, Any] = {
        "enrollment": finishing,
        "kind": "graduation",
        "state": "approved",
        "approved_at": timezone.now(),
        "term": second_term,
        "reason": "أكمل",
        "reference": "قرار",
        "requested_by": registrar,
    }
    if not changes:
        # The row as the command writes it is accepted: what is refused is the change.
        StatusDecision.objects.create(**values)
        return
    with pytest.raises(IntegrityError), transaction.atomic():
        StatusDecision.objects.create(**{**values, **changes})


@pytest.mark.django_db
def test_the_api_graduates_a_student_in_scope_only(
    client_for: ClientFor, registrar: User, ba_registrar: User, finishing: Enrollment
) -> None:
    path = f"/api/v1/students/enrollments/{finishing.pk}/graduate/"
    body = {"reason": "أكمل متطلبات البرنامج", "reference": "قرار ٤"}

    outside = client_for(ba_registrar).post(path, body, format="json")
    done = client_for(registrar).post(path, body, format="json")
    again = client_for(registrar).post(path, body, format="json")
    missing = client_for(registrar).post(path, {"reason": "أكمل"}, format="json")

    assert outside.status_code == 409, outside.content
    assert outside.json()["code"] == "ENROLLMENT_NOT_FOUND"
    assert done.status_code == 201, done.content
    assert (done.json()["kind"], done.json()["kind_label"], done.json()["state"]) == (
        "graduation",
        "تخرج",
        "approved",
    )
    assert done.json()["permits"] == []
    assert again.status_code == 409, again.content
    assert again.json()["code"] == "ENROLLMENT_NOT_ACTIVE"
    assert missing.status_code == 400, missing.content
