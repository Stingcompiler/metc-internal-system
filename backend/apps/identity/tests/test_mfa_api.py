import re

import pytest
from django_otp.plugins.otp_totp.models import TOTPDevice
from rest_framework.test import APIClient

from apps.audit.models import AuditEvent
from apps.identity import mfa
from apps.identity.models import LoginAttempt, RecoveryCode, User
from conftest import ClientFor, MakeUser, code_for, enable_second_factor

LOGIN = "/api/v1/auth/login/"
SETUP = "/api/v1/auth/mfa/setup/"
CONFIRM = "/api/v1/auth/mfa/confirm/"
ME = "/api/v1/auth/me/"
PASSWORD = "a-long-passphrase"


@pytest.fixture
def amna(make_user: MakeUser) -> User:
    return make_user("آمنة محمد أحمد", email="amna@example.com", password=PASSWORD)


def sign_in(api: APIClient, otp: str | None = None, password: str = PASSWORD):  # type: ignore[no-untyped-def]
    payload = {"email": "amna@example.com", "password": password}
    if otp is not None:
        payload["otp"] = otp
    return api.post(LOGIN, payload, format="json")


def set_up(client: APIClient, user: User) -> list[str]:
    client.post(SETUP)
    confirmed = client.post(CONFIRM, {"code": code_for(user, confirmed=False)}, format="json")
    assert confirmed.status_code == 200
    return list(confirmed.json()["recovery_codes"])


@pytest.mark.django_db
def test_setting_up_takes_a_secret_then_proof_that_the_app_works(
    client_for: ClientFor, amna: User
) -> None:
    client = client_for(amna)

    started = client.post(SETUP)

    assert started.status_code == 200
    assert re.fullmatch(r"[A-Z2-7]{32}", started.json()["secret"])
    uri = started.json()["otpauth_uri"]
    assert uri.startswith("otpauth://totp/METC%3Aamna%40example.com?")
    assert "issuer=METC" in uri
    assert not mfa.is_enabled(amna), "Nothing is on until the code is proven."

    wrong = client.post(CONFIRM, {"code": "000000"}, format="json")
    assert (wrong.status_code, wrong.json()["code"]) == (400, "INVALID_MFA_CODE")
    assert not mfa.is_enabled(amna)

    confirmed = client.post(CONFIRM, {"code": code_for(amna, confirmed=False)}, format="json")

    assert confirmed.status_code == 200
    codes = confirmed.json()["recovery_codes"]
    assert len(codes) == len(set(codes)) == 8
    assert all(re.fullmatch(r"[A-Z2-9]{5}-[A-Z2-9]{5}", code) for code in codes)
    assert mfa.is_enabled(amna)
    assert client.get(ME).json()["mfa_enabled"] is True
    assert AuditEvent.objects.filter(action="auth.mfa_enabled", actor=amna).count() == 1
    stored = "".join(RecoveryCode.objects.values_list("code_hash", flat=True))
    assert not any(code.replace("-", "") in stored for code in codes), "Only hashes are stored."


@pytest.mark.django_db
def test_setup_can_be_restarted_but_not_repeated_once_on(client_for: ClientFor, amna: User) -> None:
    client = client_for(amna)

    first = client.post(SETUP).json()["secret"]
    second = client.post(SETUP).json()["secret"]
    assert first != second
    assert TOTPDevice.objects.filter(user=amna).count() == 1

    set_up(client, amna)
    again = client.post(SETUP)
    assert (again.status_code, again.json()["code"]) == (409, "MFA_ALREADY_ENABLED")
    nothing_pending = client.post(CONFIRM, {"code": "123456"}, format="json")
    assert nothing_pending.json()["code"] == "MFA_SETUP_NOT_STARTED"


@pytest.mark.django_db
def test_sign_in_asks_for_the_code_only_after_the_password_is_right(
    api: APIClient, amna: User
) -> None:
    enable_second_factor(amna)

    wrong_password = sign_in(api, password="guess")
    no_code = sign_in(api)
    blank_code = sign_in(api, otp="  ")

    assert wrong_password.json()["code"] == "INVALID_CREDENTIALS"
    for response in (no_code, blank_code):
        assert response.status_code == 401
        assert response.json()["code"] == "MFA_CODE_REQUIRED"
        assert "metc_refresh" not in response.cookies
    # Being asked for the code is a step, not a failure.
    assert LoginAttempt.objects.filter(succeeded=False).count() == 1

    signed_in = sign_in(api, otp=code_for(amna))
    assert signed_in.status_code == 200
    assert "metc_refresh" in signed_in.cookies


@pytest.mark.django_db
def test_a_code_works_once(api: APIClient, amna: User) -> None:
    enable_second_factor(amna)
    code = code_for(amna)

    assert sign_in(api, otp=code).status_code == 200
    replay = sign_in(APIClient(), otp=code)

    assert (replay.status_code, replay.json()["code"]) == (401, "INVALID_MFA_CODE")
    assert sign_in(APIClient(), otp=code_for(amna, steps_ahead=1)).status_code == 200


@pytest.mark.django_db
def test_wrong_codes_count_toward_the_lockout(api: APIClient, amna: User) -> None:
    enable_second_factor(amna)

    for _ in range(5):
        wrong = sign_in(api, otp="000000")
        assert wrong.json()["code"] == "INVALID_MFA_CODE"

    locked = sign_in(api, otp=code_for(amna))
    assert (locked.status_code, locked.json()["code"]) == (429, "TOO_MANY_LOGIN_ATTEMPTS")


@pytest.mark.django_db
def test_a_recovery_code_signs_in_once_and_leaves_a_trace(
    api: APIClient, client_for: ClientFor, amna: User
) -> None:
    codes = set_up(client_for(amna), amna)

    with_recovery = sign_in(api, otp=codes[0].lower().replace("-", " "))
    again = sign_in(APIClient(), otp=codes[0])
    another = sign_in(APIClient(), otp=codes[1])

    assert with_recovery.status_code == 200
    assert (again.status_code, again.json()["code"]) == (401, "INVALID_MFA_CODE")
    assert another.status_code == 200
    assert AuditEvent.objects.filter(action="auth.recovery_code_used", actor=amna).count() == 2
    assert RecoveryCode.objects.filter(user=amna, used_at__isnull=True).count() == 6


@pytest.mark.django_db
def test_an_account_without_a_second_factor_signs_in_with_the_password_alone(
    api: APIClient, amna: User
) -> None:
    assert sign_in(api).status_code == 200
    assert sign_in(APIClient(), otp="123456").status_code == 200, "A stray code is ignored."


@pytest.mark.django_db
def test_renewing_the_session_does_not_ask_for_the_code_again(api: APIClient, amna: User) -> None:
    enable_second_factor(amna)
    assert sign_in(api, otp=code_for(amna)).status_code == 200

    renewed = api.post("/api/v1/auth/refresh/", headers={"X-Requested-With": "XMLHttpRequest"})

    assert renewed.status_code == 200


@pytest.mark.django_db
def test_setup_endpoints_need_a_signed_in_user(api: APIClient) -> None:
    assert api.post(SETUP).status_code == 401
    assert api.post(CONFIRM, {"code": "123456"}, format="json").status_code == 401
