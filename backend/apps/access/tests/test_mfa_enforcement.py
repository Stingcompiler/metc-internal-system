"""Privileged roles work only with a second factor; the rest of the staff are unaffected."""

import pytest
from rest_framework.test import APIClient

from apps.access.models import PRIVILEGED_ROLES, Role
from apps.audit.models import AuditEvent
from apps.identity import mfa
from conftest import Assign, ClientFor, MakeUser, code_for, enable_second_factor

ME = "/api/v1/auth/me/"
USERS = "/api/v1/identity/users/"
GRANTS = "/api/v1/access/grant-requests/"
DEPARTMENTS = "/api/v1/college/departments/"


def refused_for_missing_factor(response) -> bool:  # type: ignore[no-untyped-def]
    return bool(response.status_code == 403 and response.json()["code"] == "MFA_SETUP_REQUIRED")


@pytest.mark.django_db
@pytest.mark.parametrize("role", PRIVILEGED_ROLES)
def test_a_privileged_role_is_unusable_until_the_second_factor_is_set_up(
    role: str, client_for: ClientFor, make_user: MakeUser, assign: Assign
) -> None:
    user = make_user("صاحب دور مميز")
    assign(user, role, mfa=False)
    client = client_for(user)

    me = client.get(ME)
    assert me.status_code == 200, "They can still learn what is required of them."
    assert (me.json()["mfa_required"], me.json()["mfa_enabled"]) == (True, False)
    assert refused_for_missing_factor(client.get(DEPARTMENTS))
    assert refused_for_missing_factor(client.get(USERS))
    assert refused_for_missing_factor(client.get(GRANTS))
    assert refused_for_missing_factor(
        client.post(
            GRANTS, {"target_user_id": user.pk, "role": "registrar", "reason": "س"}, format="json"
        )
    )

    client.post("/api/v1/auth/mfa/setup/")
    confirmed = client.post(
        "/api/v1/auth/mfa/confirm/", {"code": code_for(user, confirmed=False)}, format="json"
    )
    assert confirmed.status_code == 200

    assert client.get(DEPARTMENTS).status_code == 200
    assert client.get(ME).json()["mfa_enabled"] is True


@pytest.mark.django_db
def test_ordinary_staff_are_not_asked_for_a_second_factor(
    client_for: ClientFor, make_user: MakeUser, assign: Assign
) -> None:
    clerk, cashier = make_user("مسجل"), make_user("محاسب")
    assign(clerk, Role.REGISTRAR)
    assign(cashier, Role.ACCOUNTANT)

    for user in (clerk, cashier):
        client = client_for(user)
        assert client.get(ME).json()["mfa_required"] is False
        assert client.get(DEPARTMENTS).status_code == 200


@pytest.mark.django_db
def test_the_requirement_follows_the_role_not_the_person(
    client_for: ClientFor, make_user: MakeUser, assign: Assign
) -> None:
    admin, chief = make_user("مدير النظام"), make_user("كبير المسجلين")
    assign(admin, Role.SYSTEM_ADMIN)
    held = assign(chief, Role.CHIEF_REGISTRAR, mfa=False)
    client = client_for(chief)
    assert refused_for_missing_factor(client.get(DEPARTMENTS))

    client_for(admin).post(
        f"/api/v1/access/assignments/{held.pk}/revoke/", {"reason": "انتهاء"}, format="json"
    )

    assert client.get(ME).json()["mfa_required"] is False
    assert client.get(DEPARTMENTS).status_code == 200


@pytest.mark.django_db
def test_an_administrator_resets_a_lost_second_factor_with_a_reason(
    api: APIClient, client_for: ClientFor, make_user: MakeUser, assign: Assign
) -> None:
    admin, finance = make_user("مدير النظام"), make_user("المدير المالي")
    assign(admin, Role.SYSTEM_ADMIN)
    assign(finance, Role.FINANCE_MANAGER)
    admin_client, finance_client = client_for(admin), client_for(finance)
    url = f"{USERS}{finance.pk}/reset-second-factor/"
    assert admin_client.get(f"{USERS}{finance.pk}/").json()["mfa_enabled"] is True

    assert admin_client.post(url, {}, format="json").status_code == 400
    assert finance_client.post(url, {"reason": "س"}, format="json").status_code == 403
    done = admin_client.post(url, {"reason": "فقد هاتفه"}, format="json")

    assert done.status_code == 200
    assert done.json()["mfa_enabled"] is False
    assert not mfa.is_enabled(finance)
    event = AuditEvent.objects.get(action="access.mfa_reset")
    assert (event.actor, event.data) == (admin, {"reason": "فقد هاتفه"})
    # Still a finance manager, so locked out of the work until a new factor is set up.
    assert refused_for_missing_factor(finance_client.get(DEPARTMENTS))
    again = admin_client.post(url, {"reason": "مرة ثانية"}, format="json")
    assert (again.status_code, again.json()["code"]) == (409, "MFA_NOT_ENABLED")


@pytest.mark.django_db
def test_an_administrator_cannot_reset_their_own_second_factor(
    client_for: ClientFor, make_user: MakeUser, assign: Assign
) -> None:
    admin = make_user("مدير النظام")
    assign(admin, Role.SYSTEM_ADMIN)

    response = client_for(admin).post(
        f"{USERS}{admin.pk}/reset-second-factor/", {"reason": "س"}, format="json"
    )

    assert (response.status_code, response.json()["code"]) == (403, "SELF_MFA_RESET")
    assert mfa.is_enabled(admin)


@pytest.mark.django_db
def test_the_accounts_list_shows_who_has_a_second_factor(
    client_for: ClientFor, make_user: MakeUser, assign: Assign
) -> None:
    admin, plain = make_user("مدير النظام"), make_user("بلا عامل ثانٍ")
    assign(admin, Role.SYSTEM_ADMIN)
    protected = make_user("له عامل ثانٍ")
    enable_second_factor(protected)

    rows = {row["id"]: row["mfa_enabled"] for row in client_for(admin).get(USERS).json()["results"]}

    assert rows == {admin.pk: True, plain.pk: False, protected.pk: True}
