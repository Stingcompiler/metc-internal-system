"""The registrar types each student's annual tuition at admission (2026-12-10).

The program's tariff for the admission year is only a starting value: the form
offers it, and the command takes it when a caller sends none.
"""

from decimal import Decimal

import pytest

from apps.audit.models import AuditEvent
from apps.college.models import AcademicYear, Department, Program
from apps.identity.models import User
from apps.kernel.errors import Conflict, InvalidInput, InvalidState
from apps.students.models import Enrollment
from apps.students.tests.conftest import admit
from apps.students.tests.test_students_api import STUDENTS, payload
from conftest import ClientFor


@pytest.fixture
def unpriced(it_department: Department) -> Program:
    return Program.objects.create(
        department=it_department, name="نظم المعلومات", degree_level="diploma", last_semester_no=6
    )


@pytest.mark.django_db
def test_the_typed_tuition_is_fixed_even_where_a_tariff_says_otherwise(
    registrar: User, program: Program, year: AcademicYear
) -> None:
    student = admit(registrar, program, year, tuition_annual=Decimal("450000.50"))

    enrollment = Enrollment.objects.get(student=student)
    assert (enrollment.tuition_annual_base, enrollment.tuition_annual_net) == (
        Decimal("450000.50"),
        Decimal("450000.50"),
    )
    event = AuditEvent.objects.get(action="students.student.admit")
    assert (event.data["tuition_annual"], event.data["tariff_annual"]) == (
        "450000.50",
        "600000.00",
    )


@pytest.mark.django_db
def test_a_program_with_no_tariff_admits_at_the_typed_tuition(
    registrar: User, unpriced: Program, year: AcademicYear
) -> None:
    student = admit(registrar, unpriced, year, tuition_annual=Decimal("300000"))

    assert Enrollment.objects.get(student=student).tuition_annual_base == Decimal("300000.00")
    assert AuditEvent.objects.get(action="students.student.admit").data["tariff_annual"] is None


@pytest.mark.django_db
def test_with_nothing_typed_the_tariff_stands_in(
    registrar: User, program: Program, year: AcademicYear
) -> None:
    student = admit(registrar, program, year)

    assert Enrollment.objects.get(student=student).tuition_annual_base == Decimal("600000.00")


@pytest.mark.django_db
@pytest.mark.parametrize(
    ("amount", "code"),
    [
        ("0", "TUITION_NOT_POSITIVE"),
        ("-100", "TUITION_NOT_POSITIVE"),
        ("NaN", "TUITION_NOT_POSITIVE"),
        ("100.005", "TUITION_PLACES"),
    ],
)
def test_a_tuition_that_is_not_an_amount_is_refused_and_nothing_is_written(
    registrar: User, program: Program, year: AcademicYear, amount: str, code: str
) -> None:
    with pytest.raises(InvalidInput) as refusal:
        admit(registrar, program, year, tuition_annual=Decimal(amount))

    assert refusal.value.code == code
    assert not Enrollment.objects.exists()


@pytest.mark.django_db
def test_a_registrar_cannot_price_a_student_into_a_program_outside_their_departments(
    registrar: User, ba_program: Program, year: AcademicYear
) -> None:
    with pytest.raises(InvalidState) as refusal:
        admit(registrar, ba_program, year, tuition_annual=Decimal("1.00"))

    assert refusal.value.code == "PROGRAM_NOT_FOUND"
    assert not Enrollment.objects.exists()


@pytest.mark.django_db
def test_sending_the_admission_again_is_refused_and_keeps_the_first_tuition(
    registrar: User, program: Program, year: AcademicYear
) -> None:
    admit(registrar, program, year, tuition_annual=Decimal("450000.00"))

    with pytest.raises(Conflict) as refusal:
        admit(registrar, program, year, tuition_annual=Decimal("1.00"))

    assert refusal.value.code == "STUDENT_EXISTS"
    assert list(Enrollment.objects.values_list("tuition_annual_base", flat=True)) == [
        Decimal("450000.00")
    ]


@pytest.mark.django_db
def test_the_api_takes_the_tuition_as_text_and_refuses_a_number(
    client_for: ClientFor, registrar: User, unpriced: Program, year: AcademicYear
) -> None:
    client = client_for(registrar)

    as_number = client.post(STUDENTS, payload(unpriced, year, tuition_annual=450.5), format="json")
    untyped = client.post(STUDENTS, payload(unpriced, year), format="json")
    typed = client.post(
        STUDENTS, payload(unpriced, year, tuition_annual="450000.50"), format="json"
    )

    assert as_number.status_code == 400
    assert "tuition_annual" in as_number.json()["field_errors"]
    assert (untyped.status_code, untyped.json()["code"]) == (400, "TUITION_REQUIRED")
    assert typed.status_code == 201, typed.content
    assert Enrollment.objects.get().tuition_annual_base == Decimal("450000.50")
