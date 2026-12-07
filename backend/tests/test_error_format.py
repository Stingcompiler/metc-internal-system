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


@pytest.mark.django_db
def test_an_error_inside_a_list_names_the_row_and_the_field_in_plain_words(
    client_for: ClientFor, make_user: MakeUser, assign: Assign
) -> None:
    chief = make_user("كبير المسجلين")
    assign(chief, Role.CHIEF_REGISTRAR)
    fee = [{"currency": "SDG", "amount": "100.00"}, {"currency": "USD", "amount": 100}]

    response = client_for(chief).post(
        "/api/v1/college/years/", {"start_year": 2026, "registration_fee": fee}, format="json"
    )

    assert response.status_code == 400
    assert response.json()["field_errors"] == {
        "registration_fee.1.amount": ['اكتب المبلغ نصاً بين علامتي تنصيص، مثل "600.00".']
    }


@pytest.mark.django_db
def test_several_errors_in_several_rows_each_keep_their_place(
    client_for: ClientFor, make_user: MakeUser, assign: Assign
) -> None:
    chief = make_user("كبير المسجلين")
    assign(chief, Role.CHIEF_REGISTRAR)
    fee = [{"amount": "1e5"}, {"currency": "USD", "amount": "100.00"}, {"currency": "US"}]

    response = client_for(chief).post(
        "/api/v1/college/years/", {"registration_fee": fee}, format="json"
    )

    errors = response.json()["field_errors"]
    assert set(errors) == {
        "start_year",
        "registration_fee.0.currency",
        "registration_fee.0.amount",
        "registration_fee.2.currency",
        "registration_fee.2.amount",
    }
    assert all(
        isinstance(message, str) and "ErrorDetail" not in message
        for messages in errors.values()
        for message in messages
    )


def _database_error(cause: Exception) -> Exception:
    """What Django raises when PostgreSQL ends a statement: its own error around psycopg's."""
    from django.db.utils import OperationalError

    error = OperationalError(str(cause))
    error.__cause__ = cause
    return error


@pytest.mark.parametrize("ended", ["DeadlockDetected", "LockNotAvailable"])
def test_a_command_ended_for_a_lock_says_try_again(ended: str) -> None:
    """F-026: two commands waited for each other and PostgreSQL ended one. Nothing was written."""
    from psycopg import errors

    from apps.kernel.api import exception_handler

    response = exception_handler(_database_error(getattr(errors, ended)("ended")), {})

    assert response is not None
    assert response.status_code == 503
    assert set(response.data) == KEYS
    assert response.data["code"] == "BUSY_RETRY"
    assert response["Retry-After"] == "1"


def test_another_database_failure_is_not_dressed_as_busy() -> None:
    from psycopg import errors

    from apps.kernel.api import exception_handler

    assert exception_handler(_database_error(errors.AdminShutdown("gone")), {}) is None
