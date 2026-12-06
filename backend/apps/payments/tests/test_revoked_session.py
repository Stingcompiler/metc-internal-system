"""A withdrawn assignment stops the employee's next request, from a session already open.

The plan's acceptance for phase 8: withdrawing a department's assignment refuses the
employee's following request. The access token still verifies; what it may do is read from
the assignments at each request, so nothing waits for the token to expire.
"""

import pytest

from apps.access import services
from apps.access.models import Role
from apps.college.models import Department
from apps.identity.models import User
from apps.payments.models import Receipt
from apps.permits.models import Permit
from conftest import Assign, ClientFor, MakeUser

from .conftest import KEY

pytestmark = pytest.mark.usefixtures("box")

RECEIPTS = "/api/v1/payments/receipts/"


@pytest.fixture
def admin(make_user: MakeUser, assign: Assign) -> User:
    user = make_user("مدير النظام")
    assign(user, Role.SYSTEM_ADMIN)
    return user


def _collection(permit: Permit) -> dict[str, object]:
    return {
        "permit_id": permit.pk,
        "parts": [{"method": "cash", "currency": permit.currency_id, "amount": str(permit.total)}],
        "attempt_key": KEY,
    }


@pytest.mark.django_db
def test_the_next_request_of_an_open_session_is_refused_once_the_assignment_is_withdrawn(
    accountant: User, admin: User, permit: Permit, client_for: ClientFor
) -> None:
    session = client_for(accountant)
    assert session.get(f"/api/v1/permits/{permit.pk}/").status_code == 200
    held = accountant.role_assignments.active().get(role=Role.ACCOUNTANT)

    services.revoke_assignment(actor=admin, assignment_id=held.pk, reason="نُقل لقسم آخر")

    # The same token, a moment later: neither reading nor collecting is allowed any more.
    assert session.get(f"/api/v1/permits/{permit.pk}/").status_code in (403, 404)
    refused = session.post(RECEIPTS, _collection(permit), format="json")
    assert refused.status_code == 403
    permit.refresh_from_db()
    assert permit.status == Permit.Status.ISSUED
    assert not Receipt.objects.exists()
    # The session itself stands: the account is still signed in, with nothing left to do.
    me = session.get("/api/v1/auth/me/")
    assert me.status_code == 200
    assert "payments.collect" not in me.json()["permissions"]


@pytest.mark.django_db
def test_an_assignment_in_another_department_keeps_only_what_it_covers(
    accountant: User,
    admin: User,
    permit: Permit,
    assign: Assign,
    business_department: Department,
    client_for: ClientFor,
) -> None:
    assign(accountant, Role.ACCOUNTANT, business_department)
    session = client_for(accountant)
    held = accountant.role_assignments.active().get(
        role=Role.ACCOUNTANT, department=permit.enrollment.program.department
    )

    services.revoke_assignment(actor=admin, assignment_id=held.pk, reason="نُقل لقسم آخر")

    refused = session.post(RECEIPTS, _collection(permit), format="json")
    # Outside the departments left to it, the permit is not found, as for any other.
    assert (refused.status_code, refused.json()["code"]) == (409, "PERMIT_NOT_FOUND")
    assert "payments.collect" in session.get("/api/v1/auth/me/").json()["permissions"]
    assert not Receipt.objects.exists()
