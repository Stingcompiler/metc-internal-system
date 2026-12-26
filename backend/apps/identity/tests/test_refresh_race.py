"""Two refreshes of one cookie at the same moment: the grace covers the second.

A page that navigates while its refresh is on the way cancels it in the browser, not on the
server. The next page asks again with the same cookie a moment later, while the first
exchange may still be under way. Seen in CI on 2026-12-16 (installable.e2e.ts:241): the
cookie was refused and the employee was sent back to sign in.
"""

import threading
from typing import Any

import pytest
from django.db import connection
from rest_framework.test import APIClient

from apps.identity import services
from apps.identity.models import RotatedRefreshToken, User
from conftest import MakeUser

PASSWORD = "a-long-passphrase"


@pytest.mark.django_db(transaction=True)
def test_a_second_refresh_during_the_first_exchange_is_not_refused(
    make_user: MakeUser, monkeypatch: pytest.MonkeyPatch
) -> None:
    make_user("آمنة محمد أحمد", email="amna@example.com", password=PASSWORD)
    signed_in = APIClient().post(
        "/api/v1/auth/login/",
        {"email": "amna@example.com", "password": PASSWORD},
        format="json",
    )
    cookie = signed_in.cookies["metc_refresh"].value

    # The first exchange is held at the moment it records the grace of the used token.
    first_thread = "first-refresh"
    holding = threading.Event()
    release = threading.Event()
    record = RotatedRefreshToken.objects.get_or_create

    def held_record(*args: Any, **kwargs: Any) -> Any:
        if threading.current_thread().name == first_thread:
            holding.set()
            release.wait(timeout=10)
        return record(*args, **kwargs)

    monkeypatch.setattr(RotatedRefreshToken.objects, "get_or_create", held_record)

    outcomes: dict[str, str] = {}

    def refresh(name: str) -> None:
        try:
            user, _ = services.rotate_session(cookie)
            outcomes[name] = "renewed" if isinstance(user, User) else "?"
        except Exception as error:  # the outcome is what is asserted
            outcomes[name] = getattr(error, "code", type(error).__name__)
        finally:
            connection.close()

    first = threading.Thread(target=refresh, args=("first",), name=first_thread)
    first.start()
    assert holding.wait(timeout=10), "the first exchange never reached the grace"
    second = threading.Thread(target=refresh, args=("second",))
    second.start()
    second.join(timeout=2)
    release.set()
    first.join(timeout=10)
    second.join(timeout=10)

    assert outcomes == {"first": "renewed", "second": "renewed"}
