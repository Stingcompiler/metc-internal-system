import pytest
from rest_framework.test import APIClient

from apps.access.models import Role
from apps.college.models import Department
from conftest import Assign, ClientFor, MakeUser

ME = "/api/v1/auth/me/"
ROLES = "/api/v1/access/roles/"


def able(client: APIClient, flag: str) -> set[str]:
    return {row["role"] for row in client.get(ROLES).json() if row[flag]}


@pytest.mark.django_db
def test_me_lists_what_the_interface_may_offer(
    client_for: ClientFor, make_user: MakeUser, assign: Assign
) -> None:
    admin, approver, chief, clerk, teller, nobody = (make_user() for _ in range(6))
    cashier, finance, academic = make_user(), make_user(), make_user()
    assign(admin, Role.SYSTEM_ADMIN)
    assign(cashier, Role.TREASURY_OPERATOR)
    assign(finance, Role.FINANCE_MANAGER)
    assign(approver, Role.ROLE_APPROVER)
    assign(chief, Role.CHIEF_REGISTRAR)
    assign(clerk, Role.REGISTRAR)
    assign(teller, Role.ACCOUNTANT)
    assign(academic, Role.ACADEMIC_AFFAIRS)

    def permissions(user) -> set[str]:  # type: ignore[no-untyped-def]
        return set(client_for(user).get(ME).json()["permissions"])

    assert permissions(admin) == {
        "accounts.browse",
        "audit.access",
        "accounts.manage",
        "grants.request",
        "assignments.revoke",
    }
    assert permissions(approver) == {"accounts.browse", "grants.decide", "assignments.revoke"}
    assert permissions(chief) == {
        "accounts.browse",
        "audit.registry",
        "grants.request",
        "grants.decide",
        "assignments.revoke",
        "college.manage",
        "imports.read",
        "imports.run",
        "students.read",
        "students.write",
        "reports.registry",
    }
    assert permissions(clerk) == {"students.read", "students.write", "reports.registry"}
    assert permissions(teller) == {"students.read", "treasury.read", "payments.collect"}
    assert permissions(cashier) == {"treasury.read", "treasury.keep", "expenses.spend"}
    assert permissions(finance) == {
        "accounts.browse",
        "audit.finance",
        "grants.request",
        "grants.decide",
        "assignments.revoke",
        "students.read",
        "treasury.read",
        "treasury.keep",
        "rates.set",
        "banks.open",
        "banks.reconcile",
        "payments.collect",
        "expenses.spend",
        "expenses.types",
        "expenses.approve",
        "payments.prior",
        "payments.paper_credit",
        "payments.paper_books",
        "reports.budget",
        "imports.read",
        "imports.balances",
    }
    assert permissions(academic) == {"certificates.decide", "discounts.delegate"}
    assert permissions(nobody) == set()


@pytest.mark.django_db
def test_the_role_catalogue_says_what_the_caller_may_do_with_each_role(
    client_for: ClientFor, make_user: MakeUser, assign: Assign
) -> None:
    admin, finance, clerk = make_user(), make_user(), make_user()
    assign(admin, Role.SYSTEM_ADMIN)
    assign(finance, Role.FINANCE_MANAGER)
    assign(clerk, Role.REGISTRAR)

    catalogue = client_for(admin).get(ROLES).json()
    by_role = {row["role"]: row for row in catalogue}

    # The dean's account is an add-on not built: its role is not offered (F-060).
    assert len(catalogue) == len(Role.values) - 1
    assert "dean" not in by_role
    assert by_role["registrar"]["role_label"] == "مسجل القسم"
    assert by_role["registrar"]["department_scoped"] is True
    assert by_role["chief_registrar"]["department_scoped"] is False
    assert by_role["finance_manager"]["single_holder"] is True
    assert able(client_for(admin), "can_request") == set(Role.values) - {"dean"}
    assert able(client_for(admin), "can_decide") == set()
    assert able(client_for(finance), "can_decide") == {"accountant", "treasury_operator"}
    assert able(client_for(finance), "can_request") == {"accountant", "treasury_operator"}
    assert able(client_for(clerk), "can_request") == set()


@pytest.mark.django_db
def test_assignments_can_be_listed_for_one_person_and_an_account_fetched(
    client_for: ClientFor, make_user: MakeUser, assign: Assign, it_department: Department
) -> None:
    admin, clerk, other = make_user("مدير النظام"), make_user("مسجل"), make_user("آخر")
    assign(admin, Role.SYSTEM_ADMIN)
    assign(clerk, Role.REGISTRAR, it_department)
    assign(other, Role.ACCOUNTANT)
    client = client_for(admin)

    mine = client.get("/api/v1/access/assignments/", {"user": str(clerk.pk), "open": "true"}).json()
    account = client.get(f"/api/v1/identity/users/{clerk.pk}/")

    assert [row["role"] for row in mine["results"]] == ["registrar"]
    assert account.json()["full_name"] == "مسجل"
    assert client.get("/api/v1/identity/users/999999/").status_code == 404
    refused = client_for(clerk).get(f"/api/v1/identity/users/{admin.pk}/")
    assert (refused.status_code, refused.json()["code"]) == (403, "CANNOT_BROWSE_ACCOUNTS")


@pytest.mark.django_db
def test_the_catalogue_needs_a_signed_in_user(api: APIClient) -> None:
    assert api.get(ROLES).status_code == 401
