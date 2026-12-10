"""The registrar types the new program's tuition when a student is transferred (2026-12-10).

The new program's tariff for the student's cohort is only the starting value: the
command takes it when none is sent, and refuses when there is neither.
"""

from decimal import Decimal

import pytest

from apps.audit.models import AuditEvent
from apps.college.models import Department, Program, Term
from apps.fees import services as fees
from apps.identity.models import User
from apps.kernel.errors import InvalidInput, InvalidState
from apps.payments.tests.conftest import collect
from apps.payments.tests.test_transfer import KEY, checked, program_at, shares, transfer
from apps.permits.models import Permit
from apps.students.models import Enrollment
from conftest import Assign, MakeUser

pytestmark = pytest.mark.usefixtures("box")

D = Decimal


@pytest.fixture
def unpriced(registered: Enrollment) -> Program:
    return Program.objects.create(
        department=registered.program.department,
        name="برنامج بلا تعرفة",
        degree_level=Program.Degree.BACHELOR,
        last_semester_no=8,
    )


@pytest.mark.django_db
def test_the_typed_tuition_prices_the_new_program_and_its_charges(
    registrar: User,
    accountant: User,
    chief: User,
    permit: Permit,
    registered: Enrollment,
    first_term: Term,
) -> None:
    collect(accountant, permit)
    priced = program_at(registered.program.department, registered, chief, "400.00")

    moved = transfer(registrar, registered, priced, first_term, tuition_annual=D("500.00"))
    checked()

    assert (moved.tuition_annual_base, moved.tuition_annual_net) == (D("500.00"), D("500.00"))
    # 350 of credit pays the new first term's 50 + 250, and 50 of the second's registration.
    assert shares(moved) == [
        (1, "registration", D("50.00"), D("50.00"), D("0.00")),
        (1, "tuition", D("250.00"), D("250.00"), D("0.00")),
        (2, "registration", D("50.00"), D("50.00"), D("0.00")),
        (2, "tuition", D("250.00"), D("0.00"), D("0.00")),
    ]
    assert fees.credit_balance(moved) == 0
    event = AuditEvent.objects.get(action="payments.transfer")
    assert (event.data["tuition_annual"], event.data["tuition_typed"]) == ("500.00", True)


@pytest.mark.django_db
def test_a_program_with_no_tariff_takes_the_typed_tuition(
    registrar: User, registered: Enrollment, unpriced: Program, first_term: Term
) -> None:
    moved = transfer(registrar, registered, unpriced, first_term, tuition_annual=D("450.00"))

    assert (moved.program, moved.tuition_annual_net) == (unpriced, D("450.00"))
    assert AuditEvent.objects.get(action="payments.transfer").data["tuition_typed"] is True


@pytest.mark.django_db
def test_with_nothing_typed_the_tariff_stands_in_and_with_neither_it_is_refused(
    registrar: User, chief: User, registered: Enrollment, unpriced: Program, first_term: Term
) -> None:
    with pytest.raises(InvalidInput) as refusal:
        transfer(registrar, registered, unpriced, first_term)
    priced = program_at(registered.program.department, registered, chief, "400.00")
    moved = transfer(registrar, registered, priced, first_term, attempt_key=f"{KEY}-b")

    assert refusal.value.code == "TUITION_REQUIRED"
    assert moved.tuition_annual_net == D("400.00")


@pytest.mark.django_db
@pytest.mark.parametrize(
    ("amount", "code"), [("0", "TUITION_NOT_POSITIVE"), ("1.234", "TUITION_PLACES")]
)
def test_a_tuition_that_is_not_an_amount_is_refused_and_nothing_moves(
    registrar: User,
    registered: Enrollment,
    unpriced: Program,
    first_term: Term,
    amount: str,
    code: str,
) -> None:
    with pytest.raises(InvalidInput) as refusal:
        transfer(registrar, registered, unpriced, first_term, tuition_annual=D(amount))

    assert refusal.value.code == code
    registered.refresh_from_db()
    assert registered.admin_status == Enrollment.Admin.ACTIVE
    assert Enrollment.objects.filter(student=registered.student).count() == 1


@pytest.mark.django_db
def test_a_registrar_of_another_department_cannot_transfer_at_a_typed_tuition(
    make_user: MakeUser,
    assign: Assign,
    business_department: Department,
    registered: Enrollment,
    unpriced: Program,
    first_term: Term,
) -> None:
    outsider = make_user("مسجل قسم آخر")
    assign(outsider, "registrar", business_department)

    with pytest.raises(InvalidState) as refusal:
        transfer(outsider, registered, unpriced, first_term, tuition_annual=D("450.00"))

    assert refusal.value.code == "ENROLLMENT_NOT_FOUND"
    assert Enrollment.objects.filter(student=registered.student).count() == 1


@pytest.mark.django_db
def test_sent_again_with_its_key_the_transfer_answers_once_at_the_typed_tuition(
    registrar: User, registered: Enrollment, unpriced: Program, first_term: Term
) -> None:
    first = transfer(registrar, registered, unpriced, first_term, tuition_annual=D("450.00"))
    again = transfer(registrar, registered, unpriced, first_term, tuition_annual=D("450.00"))

    assert again.pk == first.pk
    assert Enrollment.objects.filter(student=registered.student).count() == 2
    assert AuditEvent.objects.filter(action="payments.transfer").count() == 1
