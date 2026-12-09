"""Departments kept by the chief registrar (2026-12-10).

Until then only the demo seed made departments, so production had none and no program
could be added. The code begins every student's system number, so it keeps its shape and
does not change once a program is in the department.
"""

from typing import Any

import pytest
from django.db import IntegrityError, connection, transaction

from apps.access import policy
from apps.audit.models import AuditEvent
from apps.college import services
from apps.college.models import Department, Program
from apps.identity.models import User
from apps.kernel.errors import Conflict, DomainError, InvalidInput, InvalidState, NotAllowed
from conftest import ClientFor

DEPARTMENTS = "/api/v1/college/departments/"
DIRECTORY = "/api/v1/college/departments/directory/"


def refused(error: type[DomainError], call: Any) -> DomainError:
    with pytest.raises(error) as caught:
        call()
    return caught.value


def db_refuses(action: Any) -> bool:
    try:
        with transaction.atomic():
            action()
            connection.check_constraints()
    except IntegrityError:
        return True
    return False


def add_program(actor: User, department: Department) -> Program:
    return services.create_program(
        actor=actor,
        department_id=department.pk,
        name="علوم الحاسوب",
        degree_level=Program.Degree.BACHELOR,
        last_semester_no=8,
    )


# Adding.


@pytest.mark.django_db
def test_the_chief_registrar_adds_a_department(chief: User) -> None:
    department = services.add_department(actor=chief, code=" it ", name="  تقانة   المعلومات ")

    assert (department.code, department.name, department.is_active) == (
        "IT",
        "تقانة المعلومات",
        True,
    )
    event = AuditEvent.objects.get(action="college.department.add")
    assert (event.actor, event.data) == (chief, {"code": "IT", "name": "تقانة المعلومات"})


@pytest.mark.django_db
def test_a_new_department_takes_programs_at_once(chief: User) -> None:
    department = services.add_department(actor=chief, code="NUR", name="التمريض")

    program = add_program(chief, department)

    assert program.department == department


@pytest.mark.django_db
def test_no_one_but_the_chief_registrar_adds_or_changes_a_department(
    registrar: User, it_department: Department
) -> None:
    refused(
        NotAllowed, lambda: services.add_department(actor=registrar, code="NUR", name="التمريض")
    )
    refused(
        NotAllowed,
        lambda: services.change_department(
            actor=registrar, department_id=it_department.pk, name="اسم آخر"
        ),
    )
    refused(NotAllowed, lambda: list(services.department_directory(registrar)))

    assert Department.objects.count() == 1
    assert Department.objects.get().name == "تقانة المعلومات"


@pytest.mark.django_db
def test_sending_the_same_department_twice_is_refused_by_naming_the_first(chief: User) -> None:
    first = services.add_department(actor=chief, code="NUR", name="التمريض")

    error = refused(
        Conflict, lambda: services.add_department(actor=chief, code="nur", name="التمريض")
    )

    assert (error.code, error.state["department_id"]) == ("DEPARTMENT_CODE_EXISTS", first.pk)
    assert Department.objects.count() == 1


@pytest.mark.django_db
def test_a_twin_name_is_refused_whatever_its_spacing(
    chief: User, it_department: Department
) -> None:
    error = refused(
        Conflict, lambda: services.add_department(actor=chief, code="ICT", name="تقانة  المعلومات")
    )

    assert (error.code, error.state["department_id"]) == ("DEPARTMENT_EXISTS", it_department.pk)


@pytest.mark.django_db
@pytest.mark.parametrize("code", ["I", "1T", "ABCDEFGHI", "I-T", "تق", "I T"])
def test_a_code_out_of_shape_is_refused(chief: User, code: str) -> None:
    error = refused(
        InvalidInput, lambda: services.add_department(actor=chief, code=code, name="قسم")
    )

    assert error.code == "CODE_SHAPE"
    assert not Department.objects.exists()


@pytest.mark.django_db
def test_a_blank_code_or_name_is_refused(chief: User) -> None:
    blank_code = refused(
        InvalidInput, lambda: services.add_department(actor=chief, code="  ", name="قسم")
    )
    blank_name = refused(
        InvalidInput, lambda: services.add_department(actor=chief, code="NUR", name="  ")
    )

    assert (blank_code.code, blank_name.code) == ("CODE_REQUIRED", "NAME_REQUIRED")


@pytest.mark.django_db
def test_the_database_refuses_a_code_out_of_shape_even_past_the_command() -> None:
    assert db_refuses(lambda: Department.objects.bulk_create([Department(code="1T", name="قسم")]))
    assert db_refuses(lambda: Department.objects.bulk_create([Department(code="I", name="قسم")]))
    assert not db_refuses(
        lambda: Department.objects.bulk_create([Department(code="IT2", name="قسم")])
    )


# Changing.


@pytest.mark.django_db
def test_the_chief_registrar_renames_a_department_and_the_audit_keeps_both_names(
    chief: User, it_department: Department
) -> None:
    renamed = services.change_department(
        actor=chief, department_id=it_department.pk, name="تقانة المعلومات والاتصالات"
    )

    assert renamed.name == "تقانة المعلومات والاتصالات"
    event = AuditEvent.objects.get(action="college.department.change")
    assert (event.data["before"]["name"], event.data["after"]["name"]) == (
        "تقانة المعلومات",
        "تقانة المعلومات والاتصالات",
    )


@pytest.mark.django_db
def test_a_code_is_corrected_while_no_program_uses_it(
    chief: User, it_department: Department
) -> None:
    corrected = services.change_department(actor=chief, department_id=it_department.pk, code="ICT")

    assert corrected.code == "ICT"


@pytest.mark.django_db
def test_the_code_does_not_change_once_a_program_is_in_the_department(
    chief: User, it_department: Department
) -> None:
    add_program(chief, it_department)

    error = refused(
        InvalidState,
        lambda: services.change_department(actor=chief, department_id=it_department.pk, code="ICT"),
    )
    renamed = services.change_department(
        actor=chief, department_id=it_department.pk, code="it", name="تقانة المعلومات والاتصالات"
    )

    assert error.code == "DEPARTMENT_CODE_IN_USE"
    assert (renamed.code, renamed.name) == ("IT", "تقانة المعلومات والاتصالات")


@pytest.mark.django_db
def test_the_database_keeps_a_used_code_even_past_the_command(
    chief: User, it_department: Department, business_department: Department
) -> None:
    add_program(chief, it_department)

    assert db_refuses(lambda: Department.objects.filter(pk=it_department.pk).update(code="ICT"))
    assert not db_refuses(
        lambda: Department.objects.filter(pk=business_department.pk).update(code="BUS")
    )
    assert not db_refuses(
        lambda: Department.objects.filter(pk=it_department.pk).update(name="اسم آخر")
    )


@pytest.mark.django_db
def test_a_code_taken_by_another_department_is_refused(
    chief: User, it_department: Department, business_department: Department
) -> None:
    error = refused(
        Conflict,
        lambda: services.change_department(
            actor=chief, department_id=business_department.pk, code="IT"
        ),
    )

    assert (error.code, error.state["department_id"]) == (
        "DEPARTMENT_CODE_EXISTS",
        it_department.pk,
    )


@pytest.mark.django_db
def test_a_stopped_department_takes_no_new_program_and_leaves_the_lists_until_resumed(
    chief: User, it_department: Department
) -> None:
    services.change_department(actor=chief, department_id=it_department.pk, is_active=False)

    error = refused(InvalidState, lambda: add_program(chief, it_department))
    listed = list(policy.departments_for(chief))
    directory = [(row.code, row.is_active) for row in services.department_directory(chief)]
    services.change_department(actor=chief, department_id=it_department.pk, is_active=True)

    assert error.code == "DEPARTMENT_INACTIVE"
    assert (listed, directory) == ([], [("IT", False)])
    assert add_program(chief, it_department).department == it_department


@pytest.mark.django_db
def test_sending_the_same_change_twice_changes_and_records_it_once(
    chief: User, it_department: Department
) -> None:
    for _ in range(2):
        services.change_department(actor=chief, department_id=it_department.pk, is_active=False)

    assert AuditEvent.objects.filter(action="college.department.change").count() == 1


@pytest.mark.django_db
def test_a_change_with_nothing_in_it_or_for_no_department_is_refused(
    chief: User, it_department: Department
) -> None:
    empty = refused(
        InvalidInput,
        lambda: services.change_department(actor=chief, department_id=it_department.pk),
    )
    missing = refused(
        InvalidState,
        lambda: services.change_department(
            actor=chief, department_id=it_department.pk + 99, name="قسم"
        ),
    )

    assert (empty.code, missing.code) == ("NOTHING_TO_CHANGE", "DEPARTMENT_NOT_FOUND")


# The routes.


@pytest.mark.django_db
def test_the_api_adds_changes_and_lists_departments(
    client_for: ClientFor, chief: User, registrar: User, it_department: Department
) -> None:
    client = client_for(chief)

    added = client.post(DEPARTMENTS, {"code": "nur", "name": "التمريض"}, format="json")
    stopped = client.patch(
        f"{DEPARTMENTS}{added.json()['id']}/", {"is_active": False}, format="json"
    )
    add_program(chief, it_department)
    directory = client.get(DIRECTORY)
    in_use = client.get(DEPARTMENTS)

    assert added.status_code == 201, added.content
    assert added.json() == {
        "id": added.json()["id"],
        "code": "NUR",
        "name": "التمريض",
        "is_active": True,
        "program_count": 0,
        "code_fixed": False,
    }
    assert stopped.json()["is_active"] is False
    assert [
        (row["code"], row["is_active"], row["program_count"], row["code_fixed"])
        for row in directory.json()
    ] == [("IT", True, 1, True), ("NUR", False, 0, False)]
    assert [row["code"] for row in in_use.json()] == ["IT"]
    assert [row["code"] for row in client_for(registrar).get(DEPARTMENTS).json()] == ["IT"]


@pytest.mark.django_db
def test_the_api_answers_others_with_403_twins_with_409_and_unknown_with_404(
    client_for: ClientFor, chief: User, registrar: User, it_department: Department
) -> None:
    outsider = client_for(registrar)

    forbidden_add = outsider.post(DEPARTMENTS, {"code": "NUR", "name": "التمريض"}, format="json")
    forbidden_change = outsider.patch(
        f"{DEPARTMENTS}{it_department.pk}/", {"name": "اسم آخر"}, format="json"
    )
    forbidden_directory = outsider.get(DIRECTORY)
    twin = client_for(chief).post(DEPARTMENTS, {"code": "IT", "name": "قسم"}, format="json")
    missing = client_for(chief).patch(
        f"{DEPARTMENTS}{it_department.pk + 99}/", {"name": "قسم"}, format="json"
    )

    assert (
        forbidden_add.status_code,
        forbidden_change.status_code,
        forbidden_directory.status_code,
    ) == (403, 403, 403)
    assert (twin.status_code, twin.json()["code"]) == (409, "DEPARTMENT_CODE_EXISTS")
    assert missing.status_code == 404
    assert list(Department.objects.values_list("code", "name")) == [("IT", "تقانة المعلومات")]
