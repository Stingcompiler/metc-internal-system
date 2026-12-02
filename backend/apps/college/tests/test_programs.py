"""Adding a program: the chief registrar's command, and what the table itself refuses."""

from typing import Any

import pytest
from django.db import IntegrityError, transaction

from apps.audit.models import AuditEvent
from apps.college import services
from apps.college.models import Department, Program
from apps.identity.models import User
from apps.kernel.errors import Conflict, InvalidInput, InvalidState, NotAllowed
from conftest import ClientFor

PROGRAMS = "/api/v1/college/programs/"


def add(actor: User, department: Department, **changes: Any) -> Program:
    values: dict[str, Any] = {
        "department_id": department.pk,
        "name": "علوم الحاسوب",
        "degree_level": "bachelor",
        "last_semester_no": 8,
    }
    return services.create_program(actor=actor, **{**values, **changes})


@pytest.mark.django_db
def test_the_chief_registrar_adds_a_program_and_the_audit_says_so(
    chief: User, it_department: Department
) -> None:
    program = add(chief, it_department, name="  علوم   الحاسوب ")

    assert (program.department, program.name) == (it_department, "علوم الحاسوب")
    assert (program.degree_level, program.last_semester_no, program.is_active) == (
        "bachelor",
        8,
        True,
    )
    event = AuditEvent.objects.get(action="college.program.create")
    assert (event.actor, event.object_id) == (chief, str(program.pk))


@pytest.mark.django_db
def test_a_department_registrar_cannot_add_a_program(
    registrar: User, it_department: Department
) -> None:
    with pytest.raises(NotAllowed) as refusal:
        add(registrar, it_department)

    assert refusal.value.code == "ROLE_REQUIRED"
    assert not Program.objects.exists()
    assert not AuditEvent.objects.filter(action="college.program.create").exists()


@pytest.mark.django_db
def test_sending_the_same_program_twice_is_refused_and_adds_nothing(
    chief: User, it_department: Department
) -> None:
    first = add(chief, it_department)

    with pytest.raises(Conflict) as refusal:
        add(chief, it_department)

    assert refusal.value.code == "PROGRAM_EXISTS"
    assert refusal.value.state == {"program_id": first.pk}
    assert Program.objects.count() == 1
    assert AuditEvent.objects.filter(action="college.program.create").count() == 1


@pytest.mark.django_db
def test_the_same_name_is_a_different_program_in_another_department_or_degree(
    chief: User, it_department: Department, business_department: Department
) -> None:
    add(chief, it_department)

    add(chief, business_department)
    add(chief, it_department, degree_level="diploma", last_semester_no=6)

    assert Program.objects.count() == 3


@pytest.mark.django_db
@pytest.mark.parametrize(
    ("changes", "code"),
    [
        ({"name": "   "}, "NAME_REQUIRED"),
        ({"degree_level": "doctorate"}, "UNKNOWN_DEGREE"),
        ({"last_semester_no": 0}, "LAST_SEMESTER_OUT_OF_RANGE"),
        ({"last_semester_no": 11}, "LAST_SEMESTER_OUT_OF_RANGE"),
    ],
)
def test_a_program_needs_a_name_a_known_degree_and_a_last_semester_in_range(
    chief: User, it_department: Department, changes: dict[str, Any], code: str
) -> None:
    with pytest.raises(InvalidInput) as refusal:
        add(chief, it_department, **changes)

    assert refusal.value.code == code
    assert not Program.objects.exists()


@pytest.mark.django_db
def test_a_program_cannot_join_a_missing_or_inactive_department(
    chief: User, it_department: Department
) -> None:
    Department.objects.filter(pk=it_department.pk).update(is_active=False)

    with pytest.raises(InvalidState) as inactive:
        add(chief, it_department)
    with pytest.raises(InvalidState) as missing:
        add(chief, it_department, department_id=it_department.pk + 1000)

    assert (inactive.value.code, missing.value.code) == (
        "DEPARTMENT_INACTIVE",
        "DEPARTMENT_NOT_FOUND",
    )


# The table refuses these even when a command is bypassed.


@pytest.mark.django_db
@pytest.mark.parametrize(
    "changes",
    [{"last_semester_no": 0}, {"last_semester_no": 11}, {"name": ""}],
    ids=["below the first semester", "beyond the tenth semester", "blank name"],
)
def test_the_table_refuses_a_program_outside_its_limits(
    it_department: Department, changes: dict[str, Any]
) -> None:
    values: dict[str, Any] = {"name": "علوم الحاسوب", "last_semester_no": 8, **changes}

    with pytest.raises(IntegrityError), transaction.atomic():
        Program.objects.create(department=it_department, degree_level="bachelor", **values)


@pytest.mark.django_db
def test_the_table_refuses_a_second_program_of_the_same_name_and_degree(
    program: Program,
) -> None:
    with pytest.raises(IntegrityError), transaction.atomic():
        Program.objects.create(
            department=program.department,
            name=program.name,
            degree_level=program.degree_level,
            last_semester_no=4,
        )


# Over HTTP.


@pytest.mark.django_db
def test_the_api_adds_a_program_and_lists_it_with_its_department(
    client_for: ClientFor, chief: User, it_department: Department
) -> None:
    client = client_for(chief)

    created = client.post(
        PROGRAMS,
        {
            "department_id": it_department.pk,
            "name": "علوم الحاسوب",
            "degree_level": "bachelor",
            "last_semester_no": 8,
        },
        format="json",
    )
    listed = client.get(PROGRAMS).json()

    assert created.status_code == 201, created.content
    assert created.json() == {
        "id": created.json()["id"],
        "department": {"id": it_department.pk, "code": "IT", "name": "تقانة المعلومات"},
        "name": "علوم الحاسوب",
        "degree_level": "bachelor",
        "degree_label": "بكالوريوس",
        "last_semester_no": 8,
        "is_active": True,
    }
    assert listed["count"] == 1
    assert listed["results"] == [created.json()]


@pytest.mark.django_db
def test_the_api_answers_a_repeated_program_with_a_conflict_that_names_the_first(
    client_for: ClientFor, chief: User, program: Program
) -> None:
    response = client_for(chief).post(
        PROGRAMS,
        {
            "department_id": program.department_id,
            "name": program.name,
            "degree_level": program.degree_level,
            "last_semester_no": 8,
        },
        format="json",
    )

    assert response.status_code == 409
    assert response.json()["code"] == "PROGRAM_EXISTS"
    assert response.json()["current_state"] == {"program_id": program.pk}


@pytest.mark.django_db
def test_the_list_can_be_narrowed_to_one_department(
    client_for: ClientFor,
    chief: User,
    program: Program,
    business_department: Department,
) -> None:
    other = Program.objects.create(
        department=business_department, name="المحاسبة", degree_level="diploma", last_semester_no=6
    )

    narrowed = client_for(chief).get(f"{PROGRAMS}?department={business_department.pk}").json()

    assert [row["id"] for row in narrowed["results"]] == [other.pk]
