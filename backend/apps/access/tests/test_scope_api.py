"""Phase 2 acceptance: no access outside the department, even by calling the API directly."""

import pytest
from rest_framework.test import APIClient

from apps.access import services
from apps.access.models import Role
from apps.college.models import Department
from conftest import Assign, ClientFor, MakeUser

DEPARTMENTS = "/api/v1/college/departments/"


def codes(response) -> list[str]:  # type: ignore[no-untyped-def]
    return [row["code"] for row in response.json()]


@pytest.mark.django_db
def test_a_department_registrar_sees_only_that_department(
    client_for: ClientFor,
    make_user: MakeUser,
    assign: Assign,
    it_department: Department,
    business_department: Department,
) -> None:
    clerk = make_user("مسجل التقانة")
    assign(clerk, Role.REGISTRAR, it_department)
    client = client_for(clerk)

    assert codes(client.get(DEPARTMENTS)) == ["IT"]
    assert client.get(f"{DEPARTMENTS}{it_department.pk}/").status_code == 200

    # Asking for the other department by its id, as a tampered client would.
    outside = client.get(f"{DEPARTMENTS}{business_department.pk}/")
    assert outside.status_code == 404
    assert outside.json()["code"] == "NOT_FOUND"
    assert "إدارة الأعمال" not in outside.content.decode()


@pytest.mark.django_db
def test_scope_is_the_union_of_a_users_department_assignments(
    client_for: ClientFor,
    make_user: MakeUser,
    assign: Assign,
    it_department: Department,
    business_department: Department,
) -> None:
    Department.objects.create(code="EE", name="الهندسة الكهربائية")
    cashier = make_user("محاسب قسمين")
    assign(cashier, Role.ACCOUNTANT, it_department)
    assign(cashier, Role.REGISTRAR, business_department)

    assert codes(client_for(cashier).get(DEPARTMENTS)) == ["BA", "IT"]


@pytest.mark.django_db
@pytest.mark.parametrize(
    "role", [Role.CHIEF_REGISTRAR, Role.FINANCE_MANAGER, Role.ACADEMIC_AFFAIRS, Role.SYSTEM_ADMIN]
)
def test_a_college_wide_role_sees_every_active_department(
    role: Role,
    client_for: ClientFor,
    make_user: MakeUser,
    assign: Assign,
    it_department: Department,
    business_department: Department,
) -> None:
    Department.objects.create(code="OLD", name="قسم مغلق", is_active=False)
    user = make_user()
    assign(user, role)

    assert codes(client_for(user).get(DEPARTMENTS)) == ["BA", "IT"]


@pytest.mark.django_db
def test_a_user_without_any_role_sees_nothing(
    client_for: ClientFor, make_user: MakeUser, it_department: Department
) -> None:
    client = client_for(make_user("بلا دور"))

    assert client.get(DEPARTMENTS).json() == []
    assert client.get(f"{DEPARTMENTS}{it_department.pk}/").status_code == 404


@pytest.mark.django_db
def test_withdrawing_the_assignment_closes_the_department_on_the_next_request(
    client_for: ClientFor, make_user: MakeUser, assign: Assign, it_department: Department
) -> None:
    admin, clerk = make_user("مدير النظام"), make_user("مسجل")
    assign(admin, Role.SYSTEM_ADMIN)
    held = assign(clerk, Role.REGISTRAR, it_department)
    client = client_for(clerk)
    assert client.get(f"{DEPARTMENTS}{it_department.pk}/").status_code == 200

    services.revoke_assignment(actor=admin, assignment_id=held.pk, reason="نُقل")

    # Same token, still valid as a signature: the scope is read from the database.
    assert client.get(f"{DEPARTMENTS}{it_department.pk}/").status_code == 404
    assert client.get(DEPARTMENTS).json() == []


@pytest.mark.django_db
def test_departments_need_a_signed_in_user(api: APIClient, it_department: Department) -> None:
    assert api.get(DEPARTMENTS).status_code == 401
    assert api.get(f"{DEPARTMENTS}{it_department.pk}/").status_code == 401
