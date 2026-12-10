"""An internal transfer: the same student moves to another program from a term they study.

The plan's example in dollars: 50 registration and 300 tuition a term in the
old program. The new program costs 400 a year, so 200 tuition a term. What was
paid in the term and after moves to the new enrollment as credit and is spent
on its charges; what was unpaid is relieved, owed in the new program instead.
"""

from collections.abc import Callable
from datetime import timedelta
from decimal import Decimal
from typing import Any

import pytest
from django.db import DataError, IntegrityError, connection, transaction
from django.utils import timezone

from apps.access.models import Role, RoleAssignment
from apps.audit.models import AuditEvent
from apps.college.models import Department, FeeType, Program, ProgramTariff, Term
from apps.fees import services as fees
from apps.fees.models import Charge, ChargeRelief, CreditEntry
from apps.identity.models import User
from apps.kernel.errors import DomainError
from apps.payments import services
from apps.payments.models import PaidMove
from apps.payments.tests.conftest import collect
from apps.payments.tests.paying import pay
from apps.permits import services as permits
from apps.permits.models import Permit
from apps.permits.tests.conftest import OTHER_KEY, issue
from apps.students import services as students
from apps.students.models import Enrollment, StatusDecision, TermRegistration
from conftest import Assign, ClientFor

pytestmark = pytest.mark.usefixtures("box")

D = Decimal
KEY = "transfer-attempt-key-0001"


def checked() -> None:
    """Run the checks the database keeps for the end of the transaction, now."""
    with connection.cursor() as cursor:
        cursor.execute("SET CONSTRAINTS ALL IMMEDIATE")
        cursor.execute("SET CONSTRAINTS ALL DEFERRED")


def refused(action: Callable[[], Any]) -> bool:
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


def program_at(department: Department, enrollment: Enrollment, chief: User, annual: str) -> Program:
    """Another program, priced for the student's cohort in their currency only."""
    program = Program.objects.create(
        department=department,
        name=f"برنامج اصطناعي {department.code} {annual}",
        degree_level=Program.Degree.BACHELOR,
        last_semester_no=8,
    )
    ProgramTariff.objects.create(
        program=program,
        cohort_year=enrollment.admission_year,
        currency_id=enrollment.currency_id,
        annual_amount=D(annual),
        set_by=chief,
    )
    return program


@pytest.fixture
def systems(registered: Enrollment, chief: User) -> Program:
    """The new program in the same department: 400 a year, so 200 tuition a term."""
    return program_at(registered.program.department, registered, chief, "400.00")


def transfer(
    actor: User, enrollment: Enrollment, program: Program, term: Term, **changes: Any
) -> Enrollment:
    values: dict[str, Any] = {
        "enrollment_id": enrollment.pk,
        "program_id": program.pk,
        "term_id": term.pk,
        "reason": "رغبة الطالب بعد موافقة القسمين",
        "reference": "قرار تحويل اصطناعي ٧",
        "attempt_key": KEY,
    }
    return services.transfer_program(actor=actor, **{**values, **changes})


def shares(enrollment: Enrollment) -> list[tuple[int, str, Decimal, Decimal, Decimal]]:
    """Each share as (half, fee type, net, paid, relief), in the order collected."""
    return [
        (c.term.half, c.fee_type, c.net, c.paid, c.relief)
        for c in sorted(
            Charge.objects.filter(enrollment=enrollment).select_related("term"),
            key=lambda c: (c.term.half, 0 if c.fee_type == FeeType.REGISTRATION else 1),
        )
    ]


# The transfer.


@pytest.mark.django_db
def test_a_paid_term_moves_to_the_new_program_as_credit_spent_on_its_charges(
    registrar: User,
    accountant: User,
    permit: Permit,
    registered: Enrollment,
    systems: Program,
    first_term: Term,
    second_term: Term,
) -> None:
    collect(accountant, permit)

    moved = transfer(registrar, registered, systems, first_term)
    checked()

    registered.refresh_from_db()
    assert registered.admin_status == Enrollment.Admin.TRANSFERRED
    decision = StatusDecision.objects.get(enrollment=registered, kind="transfer")
    assert (decision.state, decision.reference, decision.term_id) == (
        "approved",
        "قرار تحويل اصطناعي ٧",
        first_term.pk,
    )
    assert moved.transferred_from == registered
    assert (moved.program, moved.admission_path, moved.entry_level_no) == (systems, "transfer", 1)
    assert (moved.admission_year, moved.currency_id) == (registered.admission_year, "USD")
    assert moved.tuition_annual_net == D("400.00")
    # The old shares from the term on: the paid moved off, the rest relieved.
    assert shares(registered) == [
        (1, "registration", D("0.00"), D("0.00"), D("50.00")),
        (1, "tuition", D("0.00"), D("0.00"), D("300.00")),
        (2, "registration", D("0.00"), D("0.00"), D("50.00")),
        (2, "tuition", D("0.00"), D("0.00"), D("300.00")),
    ]
    assert [m.amount for m in PaidMove.objects.order_by("pk")] == [D("50.00"), D("300.00")]
    assert set(ChargeRelief.objects.values_list("reason", flat=True)) == {"transfer"}
    # 350 of credit pays the new first term's 250 and 100 of the second term's.
    assert shares(moved) == [
        (1, "registration", D("50.00"), D("50.00"), D("0.00")),
        (1, "tuition", D("200.00"), D("200.00"), D("0.00")),
        (2, "registration", D("50.00"), D("50.00"), D("0.00")),
        (2, "tuition", D("200.00"), D("50.00"), D("0.00")),
    ]
    assert fees.credit_balance(moved) == 0
    new_registration = TermRegistration.objects.get(enrollment=moved, term=first_term)
    assert (new_registration.semester_no, new_registration.payment_status) == (
        1,
        TermRegistration.Payment.FULLY_REGISTERED,
    )


@pytest.mark.django_db
def test_credit_beyond_the_new_charges_stays_credit_for_permits_to_come(
    registrar: User,
    accountant: User,
    chief: User,
    registered: Enrollment,
    first_term: Term,
    second_term: Term,
) -> None:
    paid = issue(registrar, registered, first_term, advance=True)
    collect(accountant, paid)
    cheap = program_at(registered.program.department, registered, chief, "100.00")

    moved = transfer(registrar, registered, cheap, first_term)

    # 700 paid for the year; the new year owes 2 × (50 + 50) = 200, and 500 is left.
    assert [row[3] for row in shares(moved)] == [D("50.00")] * 4
    assert fees.credit_balance(moved) == D("500.00")


@pytest.mark.django_db
def test_an_unpaid_term_moves_nothing_and_is_owed_in_the_new_program(
    registrar: User, registered: Enrollment, systems: Program, first_term: Term
) -> None:
    moved = transfer(registrar, registered, systems, first_term)

    assert not PaidMove.objects.exists()
    assert [row[4] for row in shares(registered)] == [D("50.00"), D("300.00")] * 2
    assert [row[3] for row in shares(moved)] == [D("0.00")] * 4
    assert fees.credit_balance(moved) == 0


@pytest.mark.django_db
def test_from_the_second_term_the_first_stays_with_the_old_program(
    registrar: User,
    accountant: User,
    permit: Permit,
    registered: Enrollment,
    systems: Program,
    first_term: Term,
    second_term: Term,
) -> None:
    collect(accountant, permit)
    students_register = fees.register_for_term
    students_register(
        actor=registrar, enrollment_id=registered.pk, term_id=second_term.pk, semester_no=2
    )

    moved = transfer(registrar, registered, systems, second_term)

    # The first term was studied and paid in the old program, and stays there.
    assert shares(registered)[:2] == [
        (1, "registration", D("50.00"), D("50.00"), D("0.00")),
        (1, "tuition", D("300.00"), D("300.00"), D("0.00")),
    ]
    assert [row[4] for row in shares(registered)[2:]] == [D("50.00"), D("300.00")]
    assert TermRegistration.objects.get(enrollment=moved, term=second_term).semester_no == 2
    assert [row[:2] for row in shares(moved)] == [(2, "registration"), (2, "tuition")]


@pytest.mark.django_db
def test_the_same_key_again_answers_with_the_new_enrollment_and_moves_nothing_more(
    registrar: User,
    accountant: User,
    permit: Permit,
    registered: Enrollment,
    systems: Program,
    first_term: Term,
) -> None:
    collect(accountant, permit)
    first = transfer(registrar, registered, systems, first_term)

    again = transfer(registrar, registered, systems, first_term)

    assert again.pk == first.pk
    assert PaidMove.objects.count() == 2
    assert Enrollment.objects.filter(student=registered.student).count() == 2


@pytest.mark.django_db
def test_a_student_back_from_a_freeze_that_lifted_part_of_a_share_is_transferred(
    registrar: User, registered: Enrollment, systems: Program, first_term: Term
) -> None:
    """Review finding F-046. The freeze lifted what nobody had paid of a share.

    Back from it, the student transfers: what was paid of that share moves with
    them, and the rest is lifted by the transfer. The share then carries two
    reliefs, one by each decision, and the database once took only one.
    """
    charges = {
        (c.term.half, c.fee_type): c
        for c in Charge.objects.filter(enrollment=registered).select_related("term")
    }
    late_tuition = charges[(2, FeeType.TUITION)]
    pay(registrar, [c for c in charges.values() if c.pk != late_tuition.pk])
    pay(registrar, [late_tuition], "50.00")
    Term.objects.filter(pk=first_term.pk).update(
        actual_start=timezone.localdate() + timedelta(days=10)
    )
    frozen = permits.request_freeze(
        actor=registrar,
        enrollment_id=registered.pk,
        term_id=first_term.pk,
        expires_on=timezone.localdate() + timedelta(days=7),
        reason="ظرف صحي",
        attempt_key="transfer-attempt-key-0002",
    )
    assert frozen.state == "approved"
    late_tuition.refresh_from_db()
    assert (late_tuition.relief, late_tuition.net, late_tuition.paid) == (
        D("250.00"),
        D("50.00"),
        D("50.00"),
    )
    students.unfreeze(
        actor=registrar, enrollment_id=registered.pk, reason="عاد للدراسة", reference="قرار ٩"
    )

    moved = transfer(registrar, registered, systems, first_term)
    checked()

    late_tuition.refresh_from_db()
    assert (late_tuition.relief, late_tuition.net, late_tuition.paid) == (
        D("300.00"),
        D("0.00"),
        D("0.00"),
    )
    assert sorted(
        ChargeRelief.objects.filter(charge=late_tuition).values_list("reason", "amount")
    ) == [("freeze", D("250.00")), ("transfer", D("50.00"))]
    registered.refresh_from_db()
    assert (registered.admin_status, moved.admin_status) == ("transferred", "active")
    assert fees.credit_balance(moved) + sum(
        c.paid for c in Charge.objects.filter(enrollment=moved)
    ) == D("450.00")


@pytest.mark.django_db
def test_the_transfer_is_audited_with_what_it_moved(
    registrar: User,
    accountant: User,
    permit: Permit,
    registered: Enrollment,
    systems: Program,
    first_term: Term,
) -> None:
    collect(accountant, permit)

    moved = transfer(registrar, registered, systems, first_term)

    event = AuditEvent.objects.get(action="payments.transfer")
    assert event.object_id == str(moved.pk)
    assert event.data["from_enrollment_id"] == registered.pk
    assert [row["amount"] for row in event.data["moved"]] == ["50.00", "300.00"]
    # Every share is relieved whole: what the first term paid was moved off it first.
    assert [row["amount"] for row in event.data["relieved"]] == ["50.00", "300.00"] * 2
    assert event.data["credit_left"] == "0.00"
    assert "نقل 350.00 USD" in event.summary


@pytest.mark.django_db
def test_the_chief_registrar_transfers_across_departments(
    chief: User, registered: Enrollment, ba_program: Program, first_term: Term
) -> None:
    ProgramTariff.objects.filter(program=ba_program).delete()
    business = program_at(ba_program.department, registered, chief, "500.00")

    moved = transfer(chief, registered, business, first_term)

    assert moved.program == business


@pytest.mark.django_db
def test_the_new_enrollment_enters_at_the_level_the_student_studies(
    registrar: User, registered: Enrollment, systems: Program, first_term: Term
) -> None:
    # A student in the third semester, the first of the second level.
    TermRegistration.objects.filter(enrollment=registered, term=first_term).update(
        semester_no=3, level_no=2
    )

    moved = transfer(registrar, registered, systems, first_term)

    assert moved.entry_level_no == 2
    registration = TermRegistration.objects.get(enrollment=moved, term=first_term)
    assert (registration.semester_no, registration.level_no) == (3, 2)


# What the transfer refuses.


@pytest.mark.django_db
def test_a_registrar_transfers_neither_another_departments_student_nor_into_its_program(
    registrar: User,
    ba_registrar: User,
    chief: User,
    registered: Enrollment,
    systems: Program,
    ba_program: Program,
    first_term: Term,
) -> None:
    business = program_at(ba_program.department, registered, chief, "500.00")

    assert refusal(lambda: transfer(ba_registrar, registered, systems, first_term)) == (
        "ENROLLMENT_NOT_FOUND"
    )
    assert refusal(lambda: transfer(registrar, registered, business, first_term)) == (
        "PROGRAM_NOT_FOUND"
    )
    registered.refresh_from_db()
    assert registered.admin_status == Enrollment.Admin.ACTIVE


@pytest.mark.django_db
def test_a_registrar_who_left_the_department_is_not_answered_again(
    registrar: User,
    registered: Enrollment,
    systems: Program,
    first_term: Term,
    assign: Assign,
    business_department: Department,
) -> None:
    transfer(registrar, registered, systems, first_term)
    RoleAssignment.objects.filter(user=registrar).update(
        revoked_at=timezone.now(), revoke_reason="نُقل إلى قسم آخر"
    )
    assign(registrar, Role.REGISTRAR, business_department)

    assert refusal(lambda: transfer(registrar, registered, systems, first_term)) == (
        "ENROLLMENT_NOT_FOUND"
    )


@pytest.mark.django_db
def test_what_a_transfer_refuses_leaves_everything_as_it_was(
    registrar: User,
    chief: User,
    registered: Enrollment,
    systems: Program,
    first_term: Term,
    second_term: Term,
) -> None:
    unpriced = Program.objects.create(
        department=systems.department,
        name="برنامج بلا تعرفة",
        degree_level=Program.Degree.BACHELOR,
        last_semester_no=8,
    )
    inactive = program_at(systems.department, registered, chief, "450.00")
    Program.objects.filter(pk=inactive.pk).update(is_active=False)

    def code(**changes: Any) -> str:
        program = changes.pop("program", systems)
        term = changes.pop("term", first_term)
        return refusal(lambda: transfer(registrar, registered, program, term, **changes))

    assert code(program=registered.program) == "SAME_PROGRAM"
    assert code(program=unpriced) == "TUITION_REQUIRED"
    assert code(program=inactive) == "PROGRAM_INACTIVE"
    assert code(term=second_term) == "NOT_REGISTERED_IN_TERM"
    assert code(reason=" ") == "REASON_REQUIRED"
    assert code(reference="") == "REFERENCE_REQUIRED"
    assert code(reference="م" * 81) == "REFERENCE_TOO_LONG"
    issue(registrar, registered, first_term, attempt_key=OTHER_KEY)
    assert code(attempt_key="transfer-attempt-key-0002") == "PERMIT_OPEN"

    assert Enrollment.objects.filter(student=registered.student).count() == 1
    assert not ChargeRelief.objects.exists()
    assert not CreditEntry.objects.exists()


@pytest.mark.django_db
def test_a_transferred_enrollment_is_not_transferred_again(
    registrar: User, chief: User, registered: Enrollment, systems: Program, first_term: Term
) -> None:
    transfer(registrar, registered, systems, first_term)
    other = program_at(systems.department, registered, chief, "450.00")

    code = refusal(
        lambda: transfer(
            registrar, registered, other, first_term, attempt_key="transfer-attempt-key-0003"
        )
    )

    assert code == "ENROLLMENT_NOT_ACTIVE"


# The API.


@pytest.mark.django_db
def test_the_api_transfers_and_answers_with_the_student_file(
    client_for: ClientFor,
    registrar: User,
    accountant: User,
    registered: Enrollment,
    systems: Program,
    first_term: Term,
) -> None:
    body = {
        "enrollment_id": registered.pk,
        "program_id": systems.pk,
        "term_id": first_term.pk,
        "reason": "رغبة الطالب",
        "reference": "قرار اصطناعي ٩",
        "attempt_key": KEY,
    }

    answer = client_for(registrar).post("/api/v1/payments/transfers/", body, format="json")
    again = client_for(registrar).post("/api/v1/payments/transfers/", body, format="json")
    forbidden = client_for(accountant).post("/api/v1/payments/transfers/", body, format="json")

    assert answer.status_code == 201
    statuses = {row["program"]["id"]: row["admin_status"] for row in answer.json()["enrollments"]}
    assert statuses == {registered.program_id: "transferred", systems.pk: "active"}
    assert again.status_code == 201
    assert again.json() == answer.json()
    assert forbidden.status_code == 403


@pytest.mark.django_db
def test_the_file_links_both_enrollments_and_the_statement_shows_the_credit_left(
    client_for: ClientFor,
    registrar: User,
    accountant: User,
    chief: User,
    registered: Enrollment,
    first_term: Term,
    second_term: Term,
) -> None:
    paid = issue(registrar, registered, first_term, advance=True)
    collect(accountant, paid)
    cheap = program_at(registered.program.department, registered, chief, "100.00")
    moved = transfer(registrar, registered, cheap, first_term)

    reader = client_for(registrar)
    file = reader.get(f"/api/v1/students/{registered.student_id}/").json()
    old_statement = reader.get(f"/api/v1/fees/enrollments/{registered.pk}/statement/").json()
    new_statement = reader.get(f"/api/v1/fees/enrollments/{moved.pk}/statement/").json()

    links = {
        row["id"]: (row["transferred_from"], row["transferred_to"]) for row in file["enrollments"]
    }
    assert links == {registered.pk: (None, moved.pk), moved.pk: (registered.pk, None)}
    # Money is text in its currency: what the old enrollment paid now waits in the new one.
    assert (old_statement["credit"], old_statement["currency"]) == ("0.00", "USD")
    assert (new_statement["credit"], new_statement["currency"]) == ("500.00", "USD")


# What the database refuses on its own.


@pytest.mark.django_db
def test_the_database_relieves_a_registration_share_on_a_transfer_alone(
    registrar: User, registered: Enrollment, first_term: Term
) -> None:
    charge = Charge.objects.get(enrollment=registered, term=first_term, fee_type="registration")
    decision = StatusDecision.objects.create(
        enrollment=registered,
        kind="transfer",
        state="approved",
        term=first_term,
        reason="تجربة",
        reference="مرجع",
        requested_by=registrar,
        approved_at=timezone.now(),
    )

    def relieved(reason: str) -> Callable[[], Any]:
        def action() -> None:
            ChargeRelief.objects.create(
                charge=charge,
                amount=D("50"),
                reason=reason,
                decision=decision,
                decided_by=registrar,
            )
            Charge.objects.filter(pk=charge.pk).update(relief=D("50"), net=D("0"))

        return action

    assert refused(relieved("freeze"))
    assert not refused(relieved("transfer"))


@pytest.mark.django_db
def test_the_database_keeps_a_transfer_to_the_same_student_from_a_transferred_enrollment(
    registrar: User,
    chief: User,
    registered: Enrollment,
    enrollment: Enrollment,
    systems: Program,
    first_term: Term,
) -> None:
    def opened(source: Enrollment, **changes: Any) -> Callable[[], Any]:
        values: dict[str, Any] = {
            "student": source.student,
            "program": systems,
            "admission_year": source.admission_year,
            "study_start_year": source.study_start_year,
            "admission_path": "transfer",
            "prior_qualification": "تحويل داخلي",
            "entry_decision_reference": "مرجع",
            "currency_id": source.currency_id,
            "tuition_annual_base": D("400"),
            "tuition_annual_net": D("400"),
            "transferred_from": source,
            "created_by": chief,
        }
        return lambda: Enrollment.objects.create(**{**values, **changes})

    # From an enrollment still active.
    assert refused(opened(registered))
    Enrollment.objects.filter(pk=registered.pk).update(admin_status="transferred")
    # To another student.
    assert refused(opened(registered, student=enrollment.student, currency_id="SDG"))
    # On a path other than the transfer.
    assert refused(opened(registered, admission_path="regular", entry_decision_reference=""))
    assert not refused(opened(registered))
    moved = Enrollment.objects.get(transferred_from=registered)
    # Where it came from never changes.
    assert refused(lambda: Enrollment.objects.filter(pk=moved.pk).update(transferred_from=None))


@pytest.mark.django_db
def test_the_table_keeps_a_transfer_decision_on_a_reference_and_a_term(
    registrar: User, registered: Enrollment, first_term: Term
) -> None:
    def decided(**changes: Any) -> Callable[[], Any]:
        values: dict[str, Any] = {
            "enrollment": registered,
            "kind": "transfer",
            "state": "approved",
            "term": first_term,
            "reason": "تجربة",
            "reference": "مرجع",
            "requested_by": registrar,
            "approved_at": timezone.now(),
        }
        return lambda: StatusDecision.objects.create(**{**values, **changes})

    assert refused(decided(reference=""))
    assert refused(decided(term=None))
    assert refused(
        decided(
            state="cancelled",
            approved_at=None,
            cancelled_by=registrar,
            cancelled_at=timezone.now(),
            cancel_reason="تجربة",
        )
    )
    assert not refused(decided())
