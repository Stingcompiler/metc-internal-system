"""Admitting a student and registering them in a term from the same form."""

from datetime import date
from decimal import Decimal
from typing import Any

import pytest

from apps.access.models import Role
from apps.audit.models import AuditEvent
from apps.college.models import AcademicYear, Department, Program, Term
from apps.fees import services
from apps.fees.models import Charge
from apps.identity.models import User
from apps.kernel.errors import Conflict, DomainError, InvalidInput, NotAllowed
from apps.students.models import Enrollment, Student, TermRegistration
from apps.students.tests.conftest import certificate
from conftest import Assign, ClientFor, MakeUser


def values(program: Program, year: AcademicYear, **changes: Any) -> dict[str, Any]:
    return {
        "program_id": program.pk,
        "admission_year_id": year.pk,
        "name_ar": "سلمى الطيب عثمان",
        "name_en": "Salma Eltayeb Osman",
        "birth_date": date(2006, 3, 14),
        "nationality": "سوداني",
        "id_document_kind": "national_id",
        "id_document_no": "119-1111-2222",
        "phone": "0912 345 678",
        "guardian_name": "الطيب عثمان",
        "guardian_phone": "+249123456789",
        "prior_certificate_type_id": certificate("sudanese").pk,
        "prior_certificate_date": date(2025, 6, 30),
        **changes,
    }


def nothing_written() -> bool:
    return not (
        Student.objects.exists()
        or Enrollment.objects.exists()
        or TermRegistration.objects.exists()
        or Charge.objects.exists()
        or AuditEvent.objects.filter(action__startswith="students.").exists()
    )


@pytest.mark.django_db
def test_an_admission_with_a_term_registers_the_student_and_raises_the_year(
    registrar: User, program: Program, year: AcademicYear, first_term: Term
) -> None:
    student = services.admit_student(
        actor=registrar, term_id=first_term.pk, semester_no=1, **values(program, year)
    )

    enrollment = Enrollment.objects.get(student=student)
    registration = TermRegistration.objects.get(enrollment=enrollment)
    assert (registration.term, registration.semester_no, registration.level_no) == (
        first_term,
        1,
        1,
    )
    # The first term of a year raises both of its terms, as a registration from the file does.
    raised = Charge.objects.filter(enrollment=enrollment)
    assert {charge.term.half for charge in raised} == {1, 2}
    assert sum((charge.net for charge in raised), Decimal(0)) > 0
    actions = list(
        AuditEvent.objects.filter(actor=registrar).order_by("id").values_list("action", flat=True)
    )
    assert actions[0] == "students.student.admit"
    assert "students.registration.open" in actions[1:]


@pytest.mark.django_db
def test_an_admission_without_a_term_registers_nothing(
    registrar: User, program: Program, year: AcademicYear, first_term: Term
) -> None:
    student = services.admit_student(actor=registrar, **values(program, year))

    assert Enrollment.objects.filter(student=student).count() == 1
    assert not TermRegistration.objects.exists()
    assert not Charge.objects.exists()


@pytest.mark.django_db
@pytest.mark.parametrize("named", [{"term_id": 1}, {"semester_no": 1}])
def test_a_term_and_its_semester_come_together(
    registrar: User, program: Program, year: AcademicYear, first_term: Term, named: dict[str, int]
) -> None:
    if "term_id" in named:
        named = {"term_id": first_term.pk}

    with pytest.raises(InvalidInput) as refusal:
        services.admit_student(actor=registrar, **named, **values(program, year))

    assert refusal.value.code == "TERM_AND_SEMESTER_TOGETHER"
    assert nothing_written()


@pytest.mark.django_db
def test_a_registration_that_is_refused_leaves_no_file(
    registrar: User, program: Program, year: AcademicYear, first_term: Term
) -> None:
    # An even semester is not taught in the first term of a year.
    with pytest.raises(DomainError) as refusal:
        services.admit_student(
            actor=registrar, term_id=first_term.pk, semester_no=2, **values(program, year)
        )

    assert refusal.value.code == "SEMESTER_TERM_MISMATCH"
    assert nothing_written()
    # The number the refused file took is given to the next one.
    student = services.admit_student(
        actor=registrar, term_id=first_term.pk, semester_no=1, **values(program, year)
    )
    assert student.system_no.endswith("-00001")


@pytest.mark.django_db
def test_a_registrar_of_another_department_admits_and_registers_no_one(
    make_user: MakeUser,
    assign: Assign,
    business_department: Department,
    program: Program,
    year: AcademicYear,
    first_term: Term,
) -> None:
    ba_registrar = make_user("مسجل إدارة الأعمال")
    assign(ba_registrar, Role.REGISTRAR, business_department)

    with pytest.raises(DomainError) as refusal:
        services.admit_student(
            actor=ba_registrar, term_id=first_term.pk, semester_no=1, **values(program, year)
        )

    assert refusal.value.code == "PROGRAM_NOT_FOUND"
    assert nothing_written()


@pytest.mark.django_db
def test_whoever_writes_no_file_admits_and_registers_no_one(
    accountant: User, program: Program, year: AcademicYear, first_term: Term
) -> None:
    with pytest.raises(NotAllowed):
        services.admit_student(
            actor=accountant, term_id=first_term.pk, semester_no=1, **values(program, year)
        )

    assert nothing_written()


@pytest.mark.django_db
def test_sending_the_form_again_names_the_file_and_registers_nothing_twice(
    registrar: User, program: Program, year: AcademicYear, first_term: Term
) -> None:
    sent = {"term_id": first_term.pk, "semester_no": 1, **values(program, year)}
    student = services.admit_student(actor=registrar, **sent)
    raised = Charge.objects.count()

    with pytest.raises(Conflict) as refusal:
        services.admit_student(actor=registrar, **sent)

    assert refusal.value.state["student_id"] == student.pk
    assert (Student.objects.count(), TermRegistration.objects.count()) == (1, 1)
    assert Charge.objects.count() == raised


@pytest.mark.django_db
def test_the_admission_route_takes_the_term_and_answers_with_the_file(
    registrar: User, program: Program, year: AcademicYear, first_term: Term, client_for: ClientFor
) -> None:
    client = client_for(registrar)
    sent = {
        **values(program, year, birth_date="2006-03-14", prior_certificate_date="2025-06-30"),
        "term_id": first_term.pk,
        "semester_no": 1,
    }

    answer = client.post("/api/v1/students/", sent, format="json")

    assert answer.status_code == 201, answer.json()
    enrollment = answer.json()["enrollments"][0]
    assert TermRegistration.objects.filter(enrollment_id=enrollment["id"]).count() == 1

    # One of the two alone is a refusal the form can show, and no second file.
    alone = client.post(
        "/api/v1/students/",
        {
            **sent,
            "id_document_no": "119-3333-4444",
            "name_ar": "هبة الطيب عثمان",
            "semester_no": None,
        },
        format="json",
    )
    assert alone.status_code == 400
    assert alone.json()["code"] == "TERM_AND_SEMESTER_TOGETHER"
    assert Student.objects.count() == 1
