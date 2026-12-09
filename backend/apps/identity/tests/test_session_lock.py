"""The screen locks on the server, and opens with the PIN on a trusted device or the password."""

from datetime import timedelta
from typing import Any

import pytest
from django.contrib.auth.hashers import check_password
from django.utils import timezone
from rest_framework.test import APIClient

from apps.audit.models import AuditEvent
from apps.identity.models import AccountSession, SecurityPin, SessionPolicy, TrustedDevice, User
from conftest import MakeUser

LOGIN = "/api/v1/auth/login/"
REFRESH = "/api/v1/auth/refresh/"
LOGOUT = "/api/v1/auth/logout/"
LOCK = "/api/v1/auth/lock/"
UNLOCK = "/api/v1/auth/unlock/"
PIN = "/api/v1/auth/pin/"
PIN_REMOVE = "/api/v1/auth/pin/remove/"
DEVICES = "/api/v1/auth/devices/"
ME = "/api/v1/auth/me/"
PASSWORD = "a-long-passphrase"
SAME_SITE = {"X-Requested-With": "XMLHttpRequest"}
GOOD_PIN = "480317"


@pytest.fixture
def amna(make_user: MakeUser) -> User:
    return make_user("آمنة محمد أحمد", email="amna@example.com", password=PASSWORD)


def sign_in(api: APIClient, *, trust: bool = False) -> dict[str, Any]:
    response = api.post(
        LOGIN,
        {"email": "amna@example.com", "password": PASSWORD, "trust_device": trust},
        format="json",
    )
    assert response.status_code == 200, response.content
    body: dict[str, Any] = response.json()
    api.credentials(HTTP_AUTHORIZATION=f"Bearer {body['access']}")
    return body


def with_pin(api: APIClient, pin: str = GOOD_PIN) -> None:
    response = api.put(PIN, {"password": PASSWORD, "pin": pin}, format="json")
    assert response.status_code == 200, response.content


def lock(api: APIClient) -> None:
    assert api.post(LOCK, headers=SAME_SITE).status_code == 204


def unlock(api: APIClient, **secret: str) -> Any:
    return api.post(UNLOCK, secret, format="json", headers=SAME_SITE)


def the_session(user: User) -> AccountSession:
    return AccountSession.objects.get(user=user, ended_at=None)


@pytest.mark.django_db
def test_a_session_opens_with_the_colleges_idle_minutes(api: APIClient, amna: User) -> None:
    SessionPolicy.objects.filter(id=1).update(idle_lock_minutes=15)

    body = sign_in(api)

    assert body["idle_lock_minutes"] == 15
    assert the_session(amna).device is None, "No device is trusted unless its owner asks."
    assert "metc_device" not in api.cookies or not api.cookies["metc_device"].value


@pytest.mark.django_db
def test_a_locked_session_renews_nothing_and_its_token_reads_nothing(
    api: APIClient, amna: User
) -> None:
    sign_in(api)
    assert api.get(ME).status_code == 200

    lock(api)

    renewed = api.post(REFRESH, headers=SAME_SITE)
    assert renewed.status_code == 423
    body = renewed.json()
    assert body["code"] == "SESSION_LOCKED"
    assert body["current_state"] == {
        "full_name": "آمنة محمد أحمد",
        "email": "amna@example.com",
        "pin_available": False,
        "pin_length": None,
    }
    # The access token the page still holds is refused too: the lock is not a screen.
    assert api.get(ME).status_code == 423
    assert renewed.cookies.get("metc_refresh") is None or renewed.cookies["metc_refresh"].value


@pytest.mark.django_db
def test_the_password_opens_it_and_the_session_carries_on(api: APIClient, amna: User) -> None:
    sign_in(api)
    lock(api)

    wrong = unlock(api, password="not-the-password")
    assert wrong.status_code == 401
    assert wrong.json()["code"] == "INVALID_PASSWORD"

    opened = unlock(api, password=PASSWORD)
    assert opened.status_code == 200, opened.content
    api.credentials(HTTP_AUTHORIZATION=f"Bearer {opened.json()['access']}")
    assert api.get(ME).status_code == 200
    assert api.post(REFRESH, headers=SAME_SITE).status_code == 200


@pytest.mark.django_db
def test_the_pin_does_not_open_a_session_on_a_device_nobody_trusted(
    api: APIClient, amna: User
) -> None:
    sign_in(api)
    with_pin(api)
    lock(api)

    assert api.post(REFRESH, headers=SAME_SITE).json()["current_state"]["pin_available"] is False
    refused = unlock(api, pin=GOOD_PIN)

    assert refused.status_code == 400
    assert refused.json()["code"] == "PIN_NOT_AVAILABLE"


@pytest.mark.django_db
def test_on_a_trusted_device_the_pin_opens_it(api: APIClient, amna: User) -> None:
    sign_in(api, trust=True)
    device = TrustedDevice.objects.get(user=amna)
    assert api.cookies["metc_device"].value == str(device.pk)
    assert api.cookies["metc_device"]["httponly"] is True
    with_pin(api)
    lock(api)

    state = api.post(REFRESH, headers=SAME_SITE).json()["current_state"]
    assert state["pin_available"] is True
    assert state["pin_length"] == 6
    opened = unlock(api, pin=GOOD_PIN)

    assert opened.status_code == 200, opened.content
    assert the_session(amna).locked_at is None


@pytest.mark.django_db
def test_wrong_pins_wait_longer_each_time_then_only_the_password_opens_it(
    api: APIClient, amna: User
) -> None:
    sign_in(api, trust=True)
    with_pin(api)
    lock(api)

    first = unlock(api, pin="111222")
    assert first.status_code == 401
    assert first.json()["code"] == "INVALID_PIN"
    assert first.json()["current_state"] == {"left": 4}
    too_soon = unlock(api, pin=GOOD_PIN)
    assert too_soon.status_code == 429
    assert too_soon.json()["code"] == "PIN_WAIT"

    waits = []
    for _ in range(4):
        session = the_session(amna)
        waits.append((session.pin_retry_at - timezone.now()).total_seconds())  # type: ignore[operator]
        AccountSession.objects.filter(pk=session.pk).update(pin_retry_at=None)
        last = unlock(api, pin="111222")
    assert waits == sorted(waits), "Each wrong PIN waits longer than the one before."
    assert last.json()["code"] == "PIN_EXHAUSTED"

    # Even the right PIN does not open it now.
    AccountSession.objects.filter(user=amna).update(pin_retry_at=None)
    assert unlock(api, pin=GOOD_PIN).json()["code"] == "PIN_NOT_AVAILABLE"
    assert unlock(api, password=PASSWORD).status_code == 200
    assert the_session(amna).pin_failures == 0


@pytest.mark.django_db
def test_a_revoked_device_takes_the_password_only(api: APIClient, amna: User) -> None:
    sign_in(api, trust=True)
    with_pin(api)
    device = TrustedDevice.objects.get(user=amna)

    listed = api.get(DEVICES).json()
    assert [(row["label"], row["current"]) for row in listed] == [(device.label, True)]
    assert api.post(f"{DEVICES}{device.pk}/revoke/").status_code == 200
    lock(api)

    assert unlock(api, pin=GOOD_PIN).json()["code"] == "PIN_NOT_AVAILABLE"
    assert AuditEvent.objects.filter(action="auth.device_revoked", actor=amna).exists()


@pytest.mark.django_db
def test_signing_in_again_on_a_trusted_device_keeps_the_trust(api: APIClient, amna: User) -> None:
    sign_in(api, trust=True)
    api.post(LOGOUT, headers=SAME_SITE)

    sign_in(api)

    assert TrustedDevice.objects.filter(user=amna).count() == 1
    assert the_session(amna).device == TrustedDevice.objects.get(user=amna)


@pytest.mark.django_db
def test_another_accounts_device_cookie_trusts_nothing(
    api: APIClient, amna: User, make_user: MakeUser
) -> None:
    other = make_user("آخر", email="other@example.com", password=PASSWORD)
    theirs = TrustedDevice.objects.create(user=other, label="Chrome على Windows")
    api.cookies["metc_device"] = str(theirs.pk)

    sign_in(api)

    assert the_session(amna).device is None


@pytest.mark.django_db
def test_an_ended_session_is_not_opened_by_any_secret(api: APIClient, amna: User) -> None:
    sign_in(api, trust=True)
    with_pin(api)
    lock(api)
    raw = api.cookies["metc_refresh"].value
    api.post(LOGOUT, headers=SAME_SITE)
    api.cookies["metc_refresh"] = raw

    for secret in ({"pin": GOOD_PIN}, {"password": PASSWORD}):
        refused = unlock(api, **secret)
        assert refused.status_code == 401
        assert refused.json()["code"] == "SESSION_EXPIRED"


@pytest.mark.django_db
def test_a_session_ends_after_the_colleges_hours(api: APIClient, amna: User) -> None:
    sign_in(api)
    AccountSession.objects.filter(user=amna).update(
        started_at=timezone.now() - timedelta(hours=8, minutes=1)
    )

    expired = api.post(REFRESH, headers=SAME_SITE)

    assert expired.status_code == 401
    assert expired.json()["code"] == "SESSION_EXPIRED"
    assert api.get(ME).status_code == 401


@pytest.mark.django_db
def test_the_pin_is_kept_as_a_hash_and_set_with_the_password(api: APIClient, amna: User) -> None:
    sign_in(api)

    wrong = api.put(PIN, {"password": "not-the-password", "pin": GOOD_PIN}, format="json")
    assert wrong.status_code == 401
    eight = api.put(PIN, {"password": PASSWORD, "pin": "48031726"}, format="json")

    assert eight.status_code == 200
    assert eight.json() == {"is_set": True, "length": 8, "this_device_trusted": False}
    stored = SecurityPin.objects.get(user=amna)
    assert "48031726" not in stored.pin_hash
    assert check_password("48031726", stored.pin_hash)
    assert AuditEvent.objects.filter(action="auth.pin_set", actor=amna).exists()


@pytest.mark.django_db
@pytest.mark.parametrize(
    "pin", ["12345", "1234567", "123456789", "48a317", "111111", "123456", "87654321"]
)
def test_a_pin_is_six_or_eight_digits_and_not_a_first_guess(
    api: APIClient, amna: User, pin: str
) -> None:
    sign_in(api)

    refused = api.put(PIN, {"password": PASSWORD, "pin": pin}, format="json")

    assert refused.status_code == 400
    assert "pin" in refused.json()["field_errors"]
    assert not SecurityPin.objects.filter(user=amna).exists()


@pytest.mark.django_db
def test_the_pin_is_removed_with_the_password(api: APIClient, amna: User) -> None:
    sign_in(api)
    with_pin(api)

    assert api.post(PIN_REMOVE, {"password": "nope"}, format="json").status_code == 401
    removed = api.post(PIN_REMOVE, {"password": PASSWORD}, format="json")

    assert removed.json()["is_set"] is False
    assert not SecurityPin.objects.filter(user=amna).exists()


@pytest.mark.django_db
def test_changing_the_password_keeps_this_device_and_ends_the_others(
    api: APIClient, amna: User
) -> None:
    other = APIClient()
    sign_in(other)
    sign_in(api, trust=True)

    changed = api.post(
        "/api/v1/auth/change-password/",
        {"current_password": PASSWORD, "new_password": "another-passphrase-82"},
        format="json",
    )

    assert changed.status_code == 200, changed.content
    live = AccountSession.objects.get(user=amna, ended_at=None)
    assert live.device == TrustedDevice.objects.get(user=amna)
    assert other.post(REFRESH, headers=SAME_SITE).status_code == 401
