"""Opening an old student's file and registering their present term from the same form."""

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
from apps.students.models import Enrollment, PriorCertificateType, Student, TermRegistration
from apps.students.tests.test_old_student import past, values  # noqa: F401
from conftest import Assign, ClientFor, MakeUser

D = Decimal
OLD = "/api/v1/students/old/"
Past = dict[int, AcademicYear]


def nothing_written() -> bool:
    return not (
        Student.objects.exists()
        or Enrollment.objects.exists()
        or TermRegistration.objects.exists()
        or Charge.objects.exists()
        or AuditEvent.objects.filter(action__startswith="students.").exists()
    )


@pytest.mark.django_db
def test_an_old_file_with_a_term_registers_the_present_term_after_the_past_ones(
    registrar: User,
    program: Program,
    past: Past,  # noqa: F811
    first_term: Term,
) -> None:
    student = services.open_old_file(
        actor=registrar, term_id=first_term.pk, semester_no=5, **values(program, past)
    )

    enrollment = Enrollment.objects.get(student=student)
    rows = TermRegistration.objects.filter(enrollment=enrollment).order_by("semester_no")
    assert [(row.semester_no, row.kind) for row in rows] == [
        (1, "historical"),
        (2, "historical"),
        (3, "historical"),
        (4, "historical"),
        (5, TermRegistration.objects.get(enrollment=enrollment, term=first_term).kind),
    ]
    assert rows[4].kind != "historical"
    # The past terms owe nothing; the present year is due at the tuition the registrar typed.
    raised = Charge.objects.filter(enrollment=enrollment)
    assert {charge.term.year_id for charge in raised} == {first_term.year_id}
    tuition = sorted(
        (charge.term.half, charge.original) for charge in raised if charge.fee_type == "tuition"
    )
    assert tuition == [(1, D("225000.00")), (2, D("225000.00"))]
    actions = list(
        AuditEvent.objects.filter(actor=registrar).order_by("id").values_list("action", flat=True)
    )
    assert actions[0] == "students.student.open_old"
    assert "students.registration.open" in actions[1:]


@pytest.mark.django_db
def test_an_old_file_without_a_term_holds_its_past_terms_only(
    registrar: User,
    program: Program,
    past: Past,  # noqa: F811
    first_term: Term,
) -> None:
    student = services.open_old_file(actor=registrar, **values(program, past))

    rows = TermRegistration.objects.filter(enrollment__student=student)
    assert {row.kind for row in rows} == {"historical"}
    assert rows.count() == 4
    assert not Charge.objects.exists()


@pytest.mark.django_db
@pytest.mark.parametrize("named", ["term_id", "semester_no"])
def test_the_present_term_and_its_semester_come_together(
    registrar: User,
    program: Program,
    past: Past,  # noqa: F811
    first_term: Term,
    named: str,
) -> None:
    given = {"term_id": first_term.pk} if named == "term_id" else {"semester_no": 5}

    with pytest.raises(InvalidInput) as refusal:
        services.open_old_file(actor=registrar, **given, **values(program, past))

    assert refusal.value.code == "TERM_AND_SEMESTER_TOGETHER"
    assert nothing_written()


@pytest.mark.django_db
def test_a_present_term_that_is_refused_leaves_no_file(
    registrar: User,
    program: Program,
    past: Past,  # noqa: F811
    first_term: Term,
) -> None:
    # An even semester is not taught in the first term of a year.
    with pytest.raises(DomainError) as refusal:
        services.open_old_file(
            actor=registrar, term_id=first_term.pk, semester_no=6, **values(program, past)
        )

    assert refusal.value.code == "SEMESTER_TERM_MISMATCH"
    assert nothing_written()
    # The number the refused file took is given to the next one.
    student = services.open_old_file(
        actor=registrar, term_id=first_term.pk, semester_no=5, **values(program, past)
    )
    assert student.system_no.endswith("-00001")


@pytest.mark.django_db
def test_a_registrar_of_another_department_opens_and_registers_no_one(
    make_user: MakeUser,
    assign: Assign,
    business_department: Department,
    program: Program,
    past: Past,  # noqa: F811
    first_term: Term,
) -> None:
    ba_registrar = make_user("مسجل إدارة الأعمال")
    assign(ba_registrar, Role.REGISTRAR, business_department)

    with pytest.raises(DomainError) as refusal:
        services.open_old_file(
            actor=ba_registrar, term_id=first_term.pk, semester_no=5, **values(program, past)
        )

    assert refusal.value.code == "PROGRAM_NOT_FOUND"
    assert nothing_written()


@pytest.mark.django_db
def test_whoever_writes_no_file_opens_and_registers_no_one(
    accountant: User,
    program: Program,
    past: Past,  # noqa: F811
    first_term: Term,
) -> None:
    with pytest.raises(NotAllowed):
        services.open_old_file(
            actor=accountant, term_id=first_term.pk, semester_no=5, **values(program, past)
        )

    assert nothing_written()


@pytest.mark.django_db
def test_sending_the_old_form_again_names_the_file_and_registers_nothing_twice(
    registrar: User,
    program: Program,
    past: Past,  # noqa: F811
    first_term: Term,
) -> None:
    sent: dict[str, Any] = {"term_id": first_term.pk, "semester_no": 5, **values(program, past)}
    student = services.open_old_file(actor=registrar, **sent)
    raised = Charge.objects.count()

    with pytest.raises(Conflict) as refusal:
        services.open_old_file(actor=registrar, **sent)

    assert refusal.value.state["student_id"] == student.pk
    assert (Student.objects.count(), TermRegistration.objects.count()) == (1, 5)
    assert Charge.objects.count() == raised


@pytest.mark.django_db
def test_the_old_student_route_takes_the_present_term_and_answers_with_the_file(
    registrar: User,
    program: Program,
    past: Past,  # noqa: F811
    first_term: Term,
    client_for: ClientFor,
) -> None:
    client = client_for(registrar)
    given = values(
        program,
        past,
        birth_date="2005-01-20",
        prior_certificate_date="2024-06-30",
        tuition_annual="450000.00",
    )
    sent = {
        **given,
        "registrations": [
            {"term_id": term, "semester_no": semester} for term, semester in given["registrations"]
        ],
        "term_id": first_term.pk,
        "semester_no": 5,
    }

    answer = client.post(OLD, sent, format="json")

    assert answer.status_code == 201, answer.json()
    enrollment = answer.json()["enrollments"][0]
    assert TermRegistration.objects.filter(enrollment_id=enrollment["id"]).count() == 5
    assert Charge.objects.filter(enrollment_id=enrollment["id"]).exists()

    # One of the two alone is a refusal the form can show, and no second file.
    alone = client.post(
        OLD,
        {**sent, "id_document_no": "120-5566-7788", "name_ar": "هبة عمر الأمين", "term_id": None},
        format="json",
    )
    assert alone.status_code == 400
    assert alone.json()["code"] == "TERM_AND_SEMESTER_TOGETHER"
    assert Student.objects.count() == 1


# A line of a list: the file and the registration together.


def listed(program: Program, year: AcademicYear, **changes: Any) -> dict[str, Any]:
    base: dict[str, Any] = {
        "program_id": program.pk,
        "admission_year_id": year.pk,
        "name_ar": "منى الطيب إدريس",
        "university_no": "U-2026-0041",
        "prior_certificate_type_id": PriorCertificateType.objects.get(code="sudanese").pk,
        "tuition_annual": D("450000.00"),
    }
    return {**base, **changes}


@pytest.mark.django_db
def test_a_listed_student_is_registered_in_the_term_with_what_it_makes_due(
    registrar: User, program: Program, year: AcademicYear, first_term: Term
) -> None:
    student = services.admit_listed_student(
        actor=registrar, term_id=first_term.pk, **listed(program, year)
    )

    enrollment = Enrollment.objects.get(student=student)
    registration = TermRegistration.objects.get(enrollment=enrollment)
    assert student.incomplete is True
    assert (registration.term, registration.semester_no) == (first_term, 1)
    owed = Charge.objects.filter(enrollment=enrollment, term=first_term)
    assert {charge.fee_type: (charge.net, charge.paid) for charge in owed} == {
        "tuition": (D("225000.00"), D("0.00")),
        "registration": (D("50000.00"), D("0.00")),
    }


@pytest.mark.django_db
def test_a_listed_student_whose_registration_is_refused_leaves_no_file(
    registrar: User, program: Program, year: AcademicYear
) -> None:
    # No registration fee is set for the year.
    term = year.terms.get(half=1)

    with pytest.raises(DomainError) as caught:
        services.admit_listed_student(actor=registrar, term_id=term.pk, **listed(program, year))

    assert caught.value.code == "REGISTRATION_FEE_NOT_SET"
    assert nothing_written()


@pytest.mark.django_db
def test_a_registrar_of_another_department_opens_no_listed_file(
    registrar: User, ba_program: Program, year: AcademicYear, first_term: Term
) -> None:
    with pytest.raises(DomainError) as caught:
        services.admit_listed_student(
            actor=registrar, term_id=first_term.pk, **listed(ba_program, year)
        )

    assert caught.value.code == "PROGRAM_NOT_FOUND"
    assert nothing_written()


@pytest.mark.django_db
def test_the_same_line_sent_again_opens_and_registers_nothing_twice(
    registrar: User, program: Program, year: AcademicYear, first_term: Term
) -> None:
    first = services.admit_listed_student(
        actor=registrar, term_id=first_term.pk, **listed(program, year)
    )

    with pytest.raises(DomainError) as caught:
        services.admit_listed_student(
            actor=registrar, term_id=first_term.pk, **listed(program, year)
        )

    assert (caught.value.code, caught.value.state["student_id"]) == (
        "UNIVERSITY_NO_TAKEN",
        first.pk,
    )
    assert (Student.objects.count(), TermRegistration.objects.count()) == (1, 1)
