"""Every error the API returns has the same four keys."""

import pytest
from rest_framework.test import APIClient

from apps.access.models import Role
from conftest import Assign, ClientFor, MakeUser

KEYS = {"code", "message", "field_errors", "current_state"}


@pytest.mark.django_db
def test_not_signed_in(api: APIClient) -> None:
    response = api.get("/api/v1/auth/me/")

    assert response.status_code == 401
    assert set(response.json()) == KEYS
    assert response.json()["code"] == "NOT_AUTHENTICATED"


@pytest.mark.django_db
def test_a_forged_or_expired_token(api: APIClient) -> None:
    api.credentials(HTTP_AUTHORIZATION="Bearer not.a.token")

    response = api.get("/api/v1/auth/me/")

    assert response.status_code == 401
    assert response.json()["code"] == "NOT_AUTHENTICATED"


@pytest.mark.django_db
def test_invalid_input_names_the_fields(api: APIClient) -> None:
    response = api.post("/api/v1/auth/login/", {"email": "not-an-email"}, format="json")

    assert response.status_code == 400
    body = response.json()
    assert set(body) == KEYS
    assert body["code"] == "INVALID_INPUT"
    assert set(body["field_errors"]) == {"email", "password"}


@pytest.mark.django_db
def test_not_found_and_method_not_allowed(
    client_for: ClientFor, make_user: MakeUser, assign: Assign
) -> None:
    chief = make_user("كبير المسجلين")
    assign(chief, Role.CHIEF_REGISTRAR)
    client = client_for(chief)

    missing = client.get("/api/v1/college/departments/999999/")
    wrong_method = client.delete("/api/v1/college/departments/")

    assert (missing.status_code, missing.json()["code"]) == (404, "NOT_FOUND")
    assert (wrong_method.status_code, wrong_method.json()["code"]) == (405, "METHOD_NOT_ALLOWED")
    assert set(missing.json()) == set(wrong_method.json()) == KEYS


@pytest.mark.django_db
def test_a_refused_command_carries_its_code_message_and_state(
    client_for: ClientFor, make_user: MakeUser
) -> None:
    nobody = make_user("بلا دور")

    response = client_for(nobody).post(
        "/api/v1/access/grant-requests/",
        {"target_user_id": nobody.pk, "role": "registrar", "reason": "أريد الدور"},
        format="json",
    )

    assert response.status_code == 403
    body = response.json()
    assert set(body) == KEYS
    assert body["code"] == "CANNOT_REQUEST_GRANT"
    assert "مسجل القسم" in body["message"]
    assert body["current_state"] == {"role": "registrar"}
