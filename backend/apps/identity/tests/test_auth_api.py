from datetime import timedelta

import pytest
from django.test import override_settings
from django.utils import timezone
from rest_framework.test import APIClient

from apps.identity.models import LoginAttempt, User
from conftest import ClientFor, MakeUser

LOGIN = "/api/v1/auth/login/"
REFRESH = "/api/v1/auth/refresh/"
LOGOUT = "/api/v1/auth/logout/"
ME = "/api/v1/auth/me/"
PASSWORD = "a-long-passphrase"
SAME_SITE = {"X-Requested-With": "XMLHttpRequest"}


@pytest.fixture
def amna(make_user: MakeUser) -> User:
    return make_user("آمنة محمد أحمد", email="amna@example.com", password=PASSWORD)


def sign_in(api: APIClient, email: str = "amna@example.com", password: str = PASSWORD):  # type: ignore[no-untyped-def]
    return api.post(LOGIN, {"email": email, "password": password}, format="json")


def bearer(api: APIClient, access: str) -> None:
    api.credentials(HTTP_AUTHORIZATION=f"Bearer {access}")


@pytest.mark.django_db
def test_sign_in_returns_an_access_token_and_sets_a_locked_down_cookie(
    api: APIClient, amna: User
) -> None:
    response = sign_in(api, email="Amna@Example.com")

    assert response.status_code == 200
    body = response.json()
    assert body["user"] == {
        "id": amna.pk,
        "email": "amna@example.com",
        "full_name": "آمنة محمد أحمد",
        "ui_theme": "system",
    }
    assert body["access"].count(".") == 2
    assert "refresh" not in body, "The refresh token never reaches JavaScript."
    cookie = response.cookies["metc_refresh"]
    assert cookie["httponly"] is True
    assert cookie["samesite"] == "Strict"
    assert cookie["path"] == "/api/v1/auth/"
    assert int(cookie["max-age"]) == 12 * 60 * 60

    bearer(api, body["access"])
    assert api.get(ME).status_code == 200
    amna.refresh_from_db()
    assert amna.last_login is not None


@pytest.mark.django_db
@override_settings(REFRESH_COOKIE_SECURE=True)
def test_the_cookie_is_https_only_outside_development(api: APIClient, amna: User) -> None:
    assert sign_in(api).cookies["metc_refresh"]["secure"] is True


@pytest.mark.django_db
def test_wrong_password_unknown_email_and_inactive_account_look_the_same(
    api: APIClient, amna: User, make_user: MakeUser
) -> None:
    make_user("غادر", email="gone@example.com", password=PASSWORD, is_active=False)

    wrong = sign_in(api, password="not-the-password")
    unknown = sign_in(api, email="nobody@example.com")
    inactive = sign_in(api, email="gone@example.com")

    for response in (wrong, unknown, inactive):
        assert response.status_code == 401
        assert response.json()["code"] == "INVALID_CREDENTIALS"
        assert "metc_refresh" not in response.cookies
    assert wrong.json() == unknown.json() == inactive.json()


@pytest.mark.django_db
def test_five_failures_lock_the_address_even_for_the_right_password(
    api: APIClient, amna: User
) -> None:
    for _ in range(5):
        assert sign_in(api, password="guess").status_code == 401

    locked = sign_in(api)

    assert locked.status_code == 429
    assert locked.json()["code"] == "TOO_MANY_LOGIN_ATTEMPTS"
    assert LoginAttempt.objects.filter(email="amna@example.com", succeeded=False).count() == 5

    # The lock lifts once the failures are older than the window.
    LoginAttempt.objects.update(at=timezone.now() - timedelta(minutes=16))
    assert sign_in(api).status_code == 200


@pytest.mark.django_db
def test_a_successful_sign_in_resets_the_failure_count(api: APIClient, amna: User) -> None:
    for _ in range(4):
        sign_in(api, password="guess")
    assert sign_in(api).status_code == 200

    for _ in range(4):
        assert sign_in(api, password="guess").status_code == 401
    assert sign_in(api).status_code == 200


@pytest.mark.django_db
def test_locking_one_address_does_not_lock_another(
    api: APIClient, amna: User, make_user: MakeUser
) -> None:
    make_user("موظف آخر", email="other@example.com", password=PASSWORD)
    for _ in range(5):
        sign_in(api, password="guess")

    assert sign_in(api).status_code == 429
    assert sign_in(api, email="other@example.com").status_code == 200


@pytest.mark.django_db
def test_refresh_replaces_the_cookie_and_the_old_one_stops_working(
    api: APIClient, amna: User
) -> None:
    first = sign_in(api)
    old_cookie = first.cookies["metc_refresh"].value

    refreshed = api.post(REFRESH, headers=SAME_SITE)

    assert refreshed.status_code == 200
    new_cookie = refreshed.cookies["metc_refresh"].value
    assert new_cookie != old_cookie
    bearer(api, refreshed.json()["access"])
    assert api.get(ME).status_code == 200

    replay = APIClient()
    replay.cookies["metc_refresh"] = old_cookie
    replayed = replay.post(REFRESH, headers=SAME_SITE)
    assert replayed.status_code == 401
    assert replayed.json()["code"] == "SESSION_EXPIRED"
    assert replayed.cookies["metc_refresh"].value == "", "A dead cookie is removed."


@pytest.mark.django_db
def test_cookie_endpoints_need_a_header_a_cross_site_form_cannot_send(
    api: APIClient, amna: User
) -> None:
    sign_in(api)

    for path in (REFRESH, LOGOUT):
        response = api.post(path)
        assert response.status_code == 403
        assert response.json()["code"] == "CLIENT_HEADER_REQUIRED"

    assert api.post(REFRESH, headers=SAME_SITE).status_code == 200, "The session survived."


@pytest.mark.django_db
def test_refresh_without_a_session_is_refused(api: APIClient) -> None:
    api.cookies["metc_refresh"] = "not-a-token"

    assert api.post(REFRESH, headers=SAME_SITE).status_code == 401
    assert APIClient().post(REFRESH, headers=SAME_SITE).status_code == 401


@pytest.mark.django_db
def test_sign_out_ends_the_session_and_can_be_repeated(api: APIClient, amna: User) -> None:
    cookie = sign_in(api).cookies["metc_refresh"].value

    out = api.post(LOGOUT, headers=SAME_SITE)

    assert out.status_code == 204
    assert out.cookies["metc_refresh"].value == ""
    stolen = APIClient()
    stolen.cookies["metc_refresh"] = cookie
    assert stolen.post(REFRESH, headers=SAME_SITE).status_code == 401
    assert api.post(LOGOUT, headers=SAME_SITE).status_code == 204


@pytest.mark.django_db
def test_deactivating_an_account_ends_its_sessions_at_once(api: APIClient, amna: User) -> None:
    access = sign_in(api).json()["access"]
    bearer(api, access)
    assert api.get(ME).status_code == 200

    amna.is_active = False
    amna.save(update_fields=["is_active"])

    assert api.get(ME).status_code == 401
    assert api.post(REFRESH, headers=SAME_SITE).status_code == 401


@pytest.mark.django_db
def test_changing_the_password_ends_sessions_opened_before_it(api: APIClient, amna: User) -> None:
    access = sign_in(api).json()["access"]
    bearer(api, access)

    amna.set_password("a-different-passphrase")
    amna.save(update_fields=["password"])

    assert api.get(ME).status_code == 401
    assert api.post(REFRESH, headers=SAME_SITE).status_code == 401
    api.credentials()
    assert sign_in(api, password="a-different-passphrase").status_code == 200


@pytest.mark.django_db
def test_an_account_without_a_password_cannot_sign_in(api: APIClient, make_user: MakeUser) -> None:
    make_user("حساب بداية", email="first@example.com", password=None)

    assert sign_in(api, email="first@example.com", password="").status_code == 400
    assert sign_in(api, email="first@example.com", password="anything").status_code == 401


@pytest.mark.django_db
def test_a_user_sets_their_own_theme(client_for: ClientFor, amna: User) -> None:
    client = client_for(amna)

    saved = client.put("/api/v1/auth/me/theme/", {"ui_theme": "warm"}, format="json")
    rejected = client.put("/api/v1/auth/me/theme/", {"ui_theme": "neon"}, format="json")

    assert saved.status_code == 200
    assert saved.json() == {"ui_theme": "warm"}
    assert rejected.status_code == 400
    amna.refresh_from_db()
    assert amna.ui_theme == "warm"
    assert client.get(ME).json()["user"]["ui_theme"] == "warm"
