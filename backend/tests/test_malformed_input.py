"""Input no honest client sends must be refused cleanly, never answered with a server error."""

from typing import Any

import pytest
from rest_framework.test import APIClient

from apps.access.models import Role
from apps.identity.models import User
from apps.kernel.api import BoundedPagination
from conftest import Assign, ClientFor, MakeUser

KEYS = {"code", "message", "field_errors", "current_state"}
HUGE = "9" * 30

USERS = "/api/v1/identity/users/"
GRANTS = "/api/v1/access/grant-requests/"
ASSIGNMENTS = "/api/v1/access/assignments/"
DEPARTMENTS = "/api/v1/college/departments/"


@pytest.fixture
def admin(make_user: MakeUser, assign: Assign) -> User:
    user = make_user("مدير النظام")
    assign(user, Role.SYSTEM_ADMIN)
    return user


@pytest.mark.django_db
@pytest.mark.parametrize(
    "path",
    [
        f"{USERS}?search=%00",
        f"{USERS}?search=a%00b",
        f"{GRANTS}?status=%00",
        f"{ASSIGNMENTS}?user=%00",
        f"{DEPARTMENTS}?anything=%00",
        "/api/v1/auth/me/?%00=1",
    ],
)
def test_a_null_byte_in_the_query_is_refused(client_for: ClientFor, admin: User, path: str) -> None:
    response = client_for(admin).get(path)

    assert response.status_code == 400
    assert set(response.json()) == KEYS
    assert response.json()["code"] == "INVALID_INPUT"


@pytest.mark.django_db
def test_a_null_byte_is_refused_before_sign_in_is_even_looked_at(api: APIClient) -> None:
    response = api.get(f"{USERS}?search=%00")

    assert response.status_code == 400


@pytest.mark.django_db
@pytest.mark.parametrize("path", [USERS, GRANTS, ASSIGNMENTS])
@pytest.mark.parametrize("query", [f"limit={HUGE}", f"offset={HUGE}", "limit=-5", "limit=abc"])
def test_absurd_paging_is_answered_as_an_ordinary_page(
    client_for: ClientFor, admin: User, path: str, query: str
) -> None:
    response = client_for(admin).get(f"{path}?{query}")

    assert response.status_code == 200
    assert set(response.json()) >= {"count", "results"}


@pytest.mark.django_db
def test_a_page_never_holds_more_rows_than_the_limit_the_server_allows(
    client_for: ClientFor, admin: User, make_user: MakeUser, monkeypatch: pytest.MonkeyPatch
) -> None:
    for _ in range(4):
        make_user()
    monkeypatch.setattr(BoundedPagination, "max_limit", 3)

    page = client_for(admin).get(f"{USERS}?limit=1000").json()

    assert page["count"] == 5
    assert len(page["results"]) == 3


@pytest.mark.django_db
def test_a_filter_on_an_impossible_id_finds_nothing(client_for: ClientFor, admin: User) -> None:
    response = client_for(admin).get(f"{ASSIGNMENTS}?user={HUGE}")

    assert response.status_code == 200
    assert response.json()["results"] == []


def test_the_server_caps_a_page_at_two_hundred_rows() -> None:
    assert BoundedPagination.max_limit == 200


MALFORMED: list[tuple[str, str, Any]] = [
    ("get", f"{USERS}{HUGE}/", None),
    ("get", f"{DEPARTMENTS}{HUGE}/", None),
    ("post", GRANTS, {"target_user_id": int(HUGE), "role": "registrar", "reason": "س"}),
    ("post", GRANTS, {"target_user_id": -1, "role": "registrar", "reason": "س"}),
    ("post", GRANTS, {"target_user_id": 1, "role": "registrar", "reason": "a\u0000b"}),
    ("post", GRANTS, {"target_user_id": 1, "role": "registrar", "department_id": int(HUGE)}),
    ("post", f"{GRANTS}{HUGE}/approve/", {}),
    ("post", f"{ASSIGNMENTS}{HUGE}/revoke/", {"reason": "س"}),
    ("post", f"{USERS}{HUGE}/deactivate/", {"reason": "س"}),
    ("post", USERS, {"email": "a@example.com", "full_name": "س" * 151}),
    ("post", USERS, {"email": "a" * 300 + "@example.com", "full_name": "س"}),
    ("post", USERS, ["not", "an", "object"]),
    ("post", USERS, "just a string"),
    ("post", "/api/v1/auth/login/", {"email": "a@example.com", "password": "x" * 100_000}),
    ("post", "/api/v1/auth/login/", {"email": "a@example.com", "password": "x", "otp": "1" * 5000}),
    ("post", "/api/v1/auth/set-password/", {"email": "a@example.com", "code": "x" * 5000}),
    ("post", "/api/v1/auth/mfa/confirm/", {"code": "١٢٣٤٥٦"}),
    ("put", "/api/v1/auth/me/theme/", {"ui_theme": "a\u0000"}),
    ("delete", f"{USERS}1/", None),
]


@pytest.mark.django_db
@pytest.mark.parametrize(("method", "path", "body"), MALFORMED)
def test_malformed_requests_get_a_client_error_in_the_usual_shape(
    client_for: ClientFor, admin: User, method: str, path: str, body: Any
) -> None:
    client = client_for(admin)
    client.raise_request_exception = False

    response = getattr(client, method)(path, body, format="json")

    assert 400 <= response.status_code < 500
    assert set(response.json()) == KEYS


@pytest.mark.django_db
def test_a_body_that_is_not_json_is_refused(client_for: ClientFor, admin: User) -> None:
    client = client_for(admin)

    broken = client.post(USERS, "{not json", content_type="application/json")
    form = client.post(USERS, "a=b", content_type="application/x-www-form-urlencoded")

    assert (broken.status_code, broken.json()["code"]) == (400, "INVALID_INPUT")
    assert (form.status_code, form.json()["code"]) == (415, "UNSUPPORTED_MEDIA_TYPE")


@pytest.mark.django_db
@pytest.mark.parametrize(
    "path",
    [
        "/api/v1/students/?department=",
        "/api/v1/students/?program=",
        f"{ASSIGNMENTS}?user=",
        "/api/v1/college/programs/?department=",
    ],
)
@pytest.mark.parametrize("value", ["²", "①", "٣", "abc"])
def test_a_filter_that_only_looks_like_a_number_is_no_server_error(
    client_for: ClientFor, admin: User, assign: Assign, path: str, value: str
) -> None:
    assign(admin, Role.CHIEF_REGISTRAR)

    assert client_for(admin).get(path + value).status_code == 200


def test_no_filter_trusts_isdigit_to_mean_int_will_accept_it() -> None:
    # "²".isdigit() is true and int("²") raises: isdecimal(), or isascii() beside it.
    from pathlib import Path

    apps = Path(__file__).resolve().parent.parent / "apps"
    loose = [
        f"{source.relative_to(apps)}:{number}"
        for source in apps.rglob("*.py")
        if "tests" not in source.parts and source.name != "mfa.py"
        for number, line in enumerate(source.read_text(encoding="utf-8").splitlines(), 1)
        if ".isdigit()" in line and ".isascii()" not in line
    ]
    assert loose == []


def test_a_body_announced_larger_than_any_request_needs_is_refused(
    api: APIClient, settings: Any
) -> None:
    response = api.generic(
        "POST",
        "/api/v1/auth/login/",
        data="{}",
        content_type="application/json",
        CONTENT_LENGTH=str(settings.MAX_REQUEST_BYTES + 1),
    )

    assert response.status_code == 413
    assert set(response.json()) == KEYS
    within = api.generic(
        "POST",
        "/api/v1/auth/login/",
        data="{}",
        content_type="application/json",
        CONTENT_LENGTH=str(settings.MAX_REQUEST_BYTES),
    )
    assert within.status_code != 413
