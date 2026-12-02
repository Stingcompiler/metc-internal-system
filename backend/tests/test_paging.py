"""The list screens walk a list page by page; every row must turn up exactly once."""

from typing import Any

import pytest
from rest_framework.test import APIClient

from apps.access import services
from apps.access.models import Role
from apps.identity.models import User
from conftest import Assign, ClientFor, MakeUser

USERS = "/api/v1/identity/users/"
GRANTS = "/api/v1/access/grant-requests/"
ASSIGNMENTS = "/api/v1/access/assignments/"

ROWS = 23


def walk(client: APIClient, path: str, size: int) -> tuple[int, list[int]]:
    """Follow a list the way the pager does: fixed size, growing offset, until there is no next."""
    joiner = "&" if "?" in path else "?"
    seen: list[int] = []
    offset = 0
    while True:
        response: Any = client.get(f"{path}{joiner}limit={size}&offset={offset}")
        assert response.status_code == 200
        body = response.json()
        seen += [row["id"] for row in body["results"]]
        if body["next"] is None:
            return body["count"], seen
        offset += size
        assert offset <= body["count"], "A list must end once its rows are used up."


@pytest.fixture
def admin(make_user: MakeUser, assign: Assign) -> User:
    user = make_user("مدير النظام")
    assign(user, Role.SYSTEM_ADMIN)
    return user


@pytest.fixture
def crowd(make_user: MakeUser, assign: Assign, admin: User) -> list[User]:
    """People who share one name, each holding a role and waiting for another."""
    people = [make_user("موظف بالاسم نفسه") for _ in range(ROWS)]
    for person in people:
        assign(person, Role.REVIEWER)
        services.request_grant(
            actor=admin, target_user=person, role=Role.ACADEMIC_AFFAIRS, reason="للاختبار"
        )
    return people


@pytest.mark.django_db
@pytest.mark.parametrize(
    ("path", "expected"),
    [
        (USERS, ROWS + 1),
        (f"{USERS}?search=%D8%A8%D8%A7%D9%84%D8%A7%D8%B3%D9%85", ROWS),
        (GRANTS, ROWS),
        (f"{GRANTS}?status=pending", ROWS),
        (ASSIGNMENTS, ROWS + 1),
        (f"{ASSIGNMENTS}?open=true", ROWS + 1),
    ],
)
@pytest.mark.parametrize("size", [1, 7, 50])
def test_walking_a_list_meets_every_row_once(
    client_for: ClientFor, admin: User, crowd: list[User], path: str, expected: int, size: int
) -> None:
    client = client_for(admin)

    count, seen = walk(client, path, size)

    assert count == expected
    assert len(seen) == expected
    assert len(set(seen)) == expected, "No row may appear on two pages."
    # The order does not depend on where the pages are cut.
    assert walk(client, path, 200) == (expected, seen)


@pytest.mark.django_db
def test_the_default_page_is_the_size_the_screens_ask_for(
    client_for: ClientFor, admin: User, make_user: MakeUser
) -> None:
    for _ in range(55):
        make_user("موظف")

    unsized = client_for(admin).get(USERS).json()
    sized = client_for(admin).get(f"{USERS}?limit=50&offset=0").json()

    assert unsized["count"] == 56
    assert len(unsized["results"]) == 50
    assert [row["id"] for row in sized["results"]] == [row["id"] for row in unsized["results"]]
