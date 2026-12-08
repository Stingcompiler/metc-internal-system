from datetime import UTC, datetime, timedelta
from typing import Any
from unittest import mock

import pytest
from django.contrib.auth.tokens import default_token_generator
from rest_framework.test import APIClient

from apps.access.models import Role
from apps.audit.models import AuditEvent
from apps.identity.models import User
from conftest import Assign, ClientFor, MakeUser

USERS = "/api/v1/identity/users/"
LOGIN = "/api/v1/auth/login/"
SET_PASSWORD = "/api/v1/auth/set-password/"
CHANGE_PASSWORD = "/api/v1/auth/change-password/"
GOOD = "correct-horse-battery-7"


@pytest.fixture
def admin(make_user: MakeUser, assign: Assign) -> User:
    user = make_user("مدير النظام", email="admin@example.com", password=GOOD)
    assign(user, Role.SYSTEM_ADMIN)
    return user


def create(client: APIClient, email: str = "clerk@example.com", name: str = "مسجل جديد"):  # type: ignore[no-untyped-def]
    return client.post(USERS, {"email": email, "full_name": name}, format="json")


@pytest.mark.django_db
def test_an_account_goes_from_creation_to_first_sign_in_without_anyone_knowing_the_password(
    api: APIClient, client_for: ClientFor, admin: User
) -> None:
    admin_client = client_for(admin)

    created = create(admin_client, email="Clerk@Example.com")
    assert created.status_code == 201
    account = created.json()
    assert account["email"] == "clerk@example.com"
    assert account["has_password"] is False
    assert account["is_active"] is True

    issued = admin_client.post(f"{USERS}{account['id']}/password-setup/")
    assert issued.status_code == 200
    assert issued.json()["valid_for_hours"] == 24
    code = issued.json()["code"]

    chosen = api.post(
        SET_PASSWORD, {"email": "clerk@example.com", "code": code, "password": GOOD}, format="json"
    )
    assert chosen.status_code == 204
    signed_in = api.post(LOGIN, {"email": "clerk@example.com", "password": GOOD}, format="json")
    assert signed_in.status_code == 200

    actions = list(AuditEvent.objects.order_by("id").values_list("action", flat=True))
    assert actions == [
        "access.account_created",
        "access.password_setup_issued",
        "access.password_set_with_code",
    ]
    assert code not in str(list(AuditEvent.objects.values_list("data", "summary")))


@pytest.mark.django_db
def test_a_setup_code_works_once_and_only_for_its_owner(
    api: APIClient, client_for: ClientFor, admin: User, make_user: MakeUser
) -> None:
    clerk, other = (
        make_user("مسجل", email="clerk@example.com"),
        make_user("آخر", email="other@example.com"),
    )
    code = client_for(admin).post(f"{USERS}{clerk.pk}/password-setup/").json()["code"]

    def attempt(email: str, used_code: str, password: str = GOOD):  # type: ignore[no-untyped-def]
        return api.post(
            SET_PASSWORD, {"email": email, "code": used_code, "password": password}, format="json"
        )

    assert attempt(other.email, code).status_code == 401
    assert attempt("nobody@example.com", code).status_code == 401
    assert attempt(clerk.email, "made-up-code").status_code == 401
    assert attempt(clerk.email, code).status_code == 204
    again = attempt(clerk.email, code, "another-passphrase-9")
    assert again.status_code == 401
    assert again.json()["code"] == "INVALID_SETUP_CODE"
    clerk.refresh_from_db()
    assert clerk.check_password(GOOD), "The second use changed nothing."


@pytest.mark.django_db
def test_a_setup_code_expires_after_a_day(
    api: APIClient, client_for: ClientFor, admin: User, make_user: MakeUser
) -> None:
    clerk = make_user("مسجل", email="clerk@example.com")
    yesterday = datetime.now() - timedelta(hours=25)
    with mock.patch.object(default_token_generator, "_now", return_value=yesterday):
        old_code = client_for(admin).post(f"{USERS}{clerk.pk}/password-setup/").json()["code"]
    fresh_code = client_for(admin).post(f"{USERS}{clerk.pk}/password-setup/").json()["code"]

    def attempt(code: str):  # type: ignore[no-untyped-def]
        return api.post(
            SET_PASSWORD, {"email": clerk.email, "code": code, "password": GOOD}, format="json"
        )

    assert attempt(old_code).status_code == 401
    assert attempt(fresh_code).status_code == 204


@pytest.mark.django_db
@pytest.mark.parametrize(
    "weak", ["short1", "12345678901234", "password123456", "clerk@example.com"]
)
def test_weak_passwords_are_refused_with_the_reason(
    weak: str, api: APIClient, client_for: ClientFor, admin: User, make_user: MakeUser
) -> None:
    clerk = make_user("مسجل", email="clerk@example.com")
    code = client_for(admin).post(f"{USERS}{clerk.pk}/password-setup/").json()["code"]

    response = api.post(
        SET_PASSWORD, {"email": clerk.email, "code": code, "password": weak}, format="json"
    )

    assert response.status_code == 400
    assert response.json()["code"] == "WEAK_PASSWORD"
    assert response.json()["message"]
    clerk.refresh_from_db()
    assert not clerk.has_usable_password()


@pytest.mark.django_db
def test_only_the_system_administrator_manages_accounts(
    client_for: ClientFor, admin: User, make_user: MakeUser, assign: Assign
) -> None:
    approver, chief, clerk = make_user("معتمِد"), make_user("كبير المسجلين"), make_user("مسجل")
    assign(approver, Role.ROLE_APPROVER)
    assign(chief, Role.CHIEF_REGISTRAR)
    assign(clerk, Role.REGISTRAR)

    for user in (approver, chief, clerk):
        client = client_for(user)
        assert create(client, email=f"new{user.pk}@example.com").json()["code"] == "ADMIN_REQUIRED"
        assert client.post(f"{USERS}{clerk.pk}/password-setup/").status_code == 403
        assert (
            client.post(
                f"{USERS}{clerk.pk}/deactivate/", {"reason": "س"}, format="json"
            ).status_code
            == 403
        )
    assert User.objects.count() == 4

    # People who handle grants may look accounts up; ordinary staff may not.
    assert client_for(approver).get(USERS).status_code == 200
    assert client_for(chief).get(USERS, {"search": "مسجل"}).json()["count"] == 2
    refused = client_for(clerk).get(USERS)
    assert (refused.status_code, refused.json()["code"]) == (403, "CANNOT_BROWSE_ACCOUNTS")


@pytest.mark.django_db
def test_creating_an_account_twice_or_without_a_name(client_for: ClientFor, admin: User) -> None:
    client = client_for(admin)
    assert create(client).status_code == 201

    duplicate = create(client, email="CLERK@example.com")
    blank = create(client, email="x@example.com", name="   ")

    assert (duplicate.status_code, duplicate.json()["code"]) == (409, "EMAIL_TAKEN")
    assert blank.status_code == 400
    assert User.objects.count() == 2


@pytest.mark.django_db
def test_deactivating_ends_access_and_reactivating_restores_it(
    api: APIClient, client_for: ClientFor, admin: User, make_user: MakeUser
) -> None:
    clerk = make_user("مسجل", email="clerk@example.com", password=GOOD)
    clerk_client = client_for(clerk)
    assert clerk_client.get("/api/v1/auth/me/").status_code == 200
    admin_client = client_for(admin)

    no_reason = admin_client.post(f"{USERS}{clerk.pk}/deactivate/", {}, format="json")
    stopped = admin_client.post(
        f"{USERS}{clerk.pk}/deactivate/", {"reason": "انتهاء الخدمة"}, format="json"
    )

    assert no_reason.status_code == 400
    assert stopped.json()["is_active"] is False
    assert clerk_client.get("/api/v1/auth/me/").status_code == 401
    assert (
        api.post(LOGIN, {"email": clerk.email, "password": GOOD}, format="json").status_code == 401
    )
    assert (
        admin_client.post(f"{USERS}{clerk.pk}/password-setup/").json()["code"] == "ACCOUNT_INACTIVE"
    )
    twice = admin_client.post(f"{USERS}{clerk.pk}/deactivate/", {"reason": "س"}, format="json")
    assert twice.json()["code"] == "ACCOUNT_ALREADY_INACTIVE"

    assert admin_client.post(f"{USERS}{clerk.pk}/activate/").json()["is_active"] is True
    assert (
        api.post(LOGIN, {"email": clerk.email, "password": GOOD}, format="json").status_code == 200
    )
    event = AuditEvent.objects.get(action="access.account_deactivated")
    assert (event.actor, event.data) == (admin, {"reason": "انتهاء الخدمة"})


@pytest.mark.django_db
def test_the_system_cannot_be_left_without_an_administrator_or_an_approver(
    client_for: ClientFor, admin: User, make_user: MakeUser, assign: Assign
) -> None:
    second_admin, approver = make_user("مدير ثانٍ"), make_user("المعتمِد الوحيد")
    assign(second_admin, Role.SYSTEM_ADMIN)
    assign(approver, Role.ROLE_APPROVER)
    client = client_for(admin)

    own = client.post(f"{USERS}{admin.pk}/deactivate/", {"reason": "س"}, format="json")
    only_approver = client.post(f"{USERS}{approver.pk}/deactivate/", {"reason": "س"}, format="json")
    own_code = client.post(f"{USERS}{admin.pk}/password-setup/")

    assert own.json()["code"] == "SELF_DEACTIVATION"
    assert (only_approver.status_code, only_approver.json()["code"]) == (
        409,
        "LAST_ESSENTIAL_HOLDER",
    )
    assert own_code.json()["code"] == "SELF_PASSWORD_SETUP"
    # With two administrators, one can be deactivated by the other.
    assert (
        client.post(
            f"{USERS}{second_admin.pk}/deactivate/", {"reason": "س"}, format="json"
        ).status_code
        == 200
    )


@pytest.mark.django_db
def test_changing_ones_own_password_keeps_this_session_and_ends_the_others(
    api: APIClient, make_user: MakeUser
) -> None:
    admin = make_user("موظف", email="staff@example.com", password=GOOD)
    first = api.post(LOGIN, {"email": admin.email, "password": GOOD}, format="json").json()[
        "access"
    ]
    other_device = APIClient()
    other = other_device.post(LOGIN, {"email": admin.email, "password": GOOD}, format="json")
    other_device.credentials(HTTP_AUTHORIZATION=f"Bearer {other.json()['access']}")
    api.credentials(HTTP_AUTHORIZATION=f"Bearer {first}")
    new = "an-entirely-new-passphrase-4"

    wrong = api.post(
        CHANGE_PASSWORD, {"current_password": "nope", "new_password": new}, format="json"
    )
    same = api.post(
        CHANGE_PASSWORD, {"current_password": GOOD, "new_password": GOOD}, format="json"
    )
    changed = api.post(
        CHANGE_PASSWORD, {"current_password": GOOD, "new_password": new}, format="json"
    )

    assert wrong.json()["code"] == "WRONG_CURRENT_PASSWORD"
    assert same.json()["code"] == "SAME_PASSWORD"
    assert changed.status_code == 200
    api.credentials(HTTP_AUTHORIZATION=f"Bearer {changed.json()['access']}")
    assert api.get("/api/v1/auth/me/").status_code == 200, "This device continues."
    assert other_device.get("/api/v1/auth/me/").status_code == 401, "The other device is out."
    assert (
        other_device.post(
            "/api/v1/auth/refresh/", headers={"X-Requested-With": "XMLHttpRequest"}
        ).status_code
        == 401
    )
    assert (
        APIClient().post(LOGIN, {"email": admin.email, "password": new}, format="json").status_code
        == 200
    )


@pytest.mark.django_db
def test_account_endpoints_need_a_signed_in_user(api: APIClient) -> None:
    assert api.get(USERS).status_code == 401
    assert create(api).status_code == 401
    assert api.post(f"{USERS}1/password-setup/").status_code == 401
    assert api.post(CHANGE_PASSWORD, {}, format="json").status_code == 401


@pytest.mark.django_db
def test_a_reactivated_account_does_not_get_back_the_session_it_was_deactivated_with(
    api: APIClient, client_for: ClientFor, admin: User, make_user: MakeUser
) -> None:
    clerk = make_user("مسجل موقوف", email="clerk@example.com", password=GOOD)
    same_site = {"X-Requested-With": "XMLHttpRequest"}
    assert (
        api.post(LOGIN, {"email": clerk.email, "password": GOOD}, format="json").status_code == 200
    )
    kept_cookie = api.cookies["metc_refresh"].value

    admin_client = client_for(admin)
    stopped = admin_client.post(
        f"{USERS}{clerk.pk}/deactivate/", {"reason": "جهاز مفقود"}, format="json"
    )
    assert stopped.status_code == 200
    assert api.post("/api/v1/auth/refresh/", headers=same_site).status_code == 401

    assert admin_client.post(f"{USERS}{clerk.pk}/activate/").status_code == 200
    # Whoever holds the lost device still holds this cookie.
    api.cookies["metc_refresh"] = kept_cookie
    assert api.post("/api/v1/auth/refresh/", headers=same_site).status_code == 401
    assert (
        api.post(LOGIN, {"email": clerk.email, "password": GOOD}, format="json").status_code == 200
    )


@pytest.mark.django_db
def test_one_administrator_cannot_take_over_an_account_the_system_rests_on(
    client_for: ClientFor, admin: User, make_user: MakeUser, assign: Assign
) -> None:
    # Whoever sets the approver's password and second factor approves their own requests.
    approver, second_admin = make_user("معتمِد الأدوار"), make_user("مدير ثانٍ")
    assign(approver, Role.ROLE_APPROVER)
    assign(second_admin, Role.SYSTEM_ADMIN)
    client = client_for(admin)

    for target in (approver, second_admin):
        code = client.post(f"{USERS}{target.pk}/password-setup/")
        reset = client.post(
            f"{USERS}{target.pk}/reset-second-factor/", {"reason": "فقد هاتفه"}, format="json"
        )
        assert (code.status_code, code.json()["code"]) == (409, "ESSENTIAL_ACCOUNT")
        assert (reset.status_code, reset.json()["code"]) == (409, "ESSENTIAL_ACCOUNT")
    assert not AuditEvent.objects.filter(
        action__in=["access.password_setup_issued", "access.mfa_reset"]
    ).exists()


@pytest.mark.django_db
def test_an_essential_role_that_has_not_started_yet_protects_its_account_already(
    client_for: ClientFor, admin: User, make_user: MakeUser, assign: Assign
) -> None:
    from django.utils import timezone

    coming = make_user("معتمِد قادم")
    assignment = assign(coming, Role.ROLE_APPROVER)
    type(assignment).objects.filter(pk=assignment.pk).update(
        starts_at=timezone.now() + timedelta(days=3)
    )

    code = client_for(admin).post(f"{USERS}{coming.pk}/password-setup/")

    assert code.json()["code"] == "ESSENTIAL_ACCOUNT"


@pytest.mark.django_db
def test_once_the_role_is_withdrawn_the_account_is_reset_like_any_other(
    client_for: ClientFor, admin: User, make_user: MakeUser, assign: Assign
) -> None:
    first, second = make_user("معتمِد أول"), make_user("معتمِد ثانٍ")
    assignment = assign(first, Role.ROLE_APPROVER)
    assign(second, Role.ROLE_APPROVER)
    client = client_for(admin)

    ended = client.post(
        f"/api/v1/access/assignments/{assignment.pk}/revoke/",
        {"reason": "نسي كلمته"},
        format="json",
    )
    code = client.post(f"{USERS}{first.pk}/password-setup/")

    assert ended.status_code == 200
    # He comes back as an approver only through a request someone else approves.
    assert code.status_code == 200


@pytest.mark.django_db
def test_an_office_manager_sees_only_the_accounts_of_the_office(
    client_for: ClientFor, make_user: MakeUser, assign: Assign, admin: User
) -> None:
    chief = make_user("كبير المسجلين", email="chief@example.com")
    assign(chief, Role.CHIEF_REGISTRAR)
    registrar = make_user("مسجل", email="registrar@example.com")
    assign(registrar, Role.REGISTRAR)
    manager = make_user("مدير المالية", email="finance@example.com")
    assign(manager, Role.FINANCE_MANAGER)
    accountant = make_user("محاسب", email="accountant@example.com")
    assign(accountant, Role.ACCOUNTANT)
    newcomer = make_user("موظف جديد", email="new@example.com")

    def listed(viewer: User) -> set[str]:
        answer = client_for(viewer).get(USERS)
        assert answer.status_code == 200
        return {row["email"] for row in answer.json()["results"]}

    # Own account, own staff, and whoever holds no role yet and may be given one.
    assert listed(chief) == {chief.email, registrar.email, newcomer.email}
    assert listed(manager) == {manager.email, accountant.email, newcomer.email}
    assert len(listed(admin)) == 6

    chief_client = client_for(chief)
    assert chief_client.get(f"{USERS}{registrar.pk}/").status_code == 200
    for outsider in (accountant, manager, admin):
        assert chief_client.get(f"{USERS}{outsider.pk}/").status_code == 404
    assert chief_client.get(USERS, {"search": "example"}).json()["count"] == 3


@pytest.mark.django_db
def test_an_account_that_left_another_office_does_not_show_up_as_new(
    client_for: ClientFor, make_user: MakeUser, assign: Assign
) -> None:
    chief = make_user("كبير المسجلين", email="chief@example.com")
    assign(chief, Role.CHIEF_REGISTRAR)
    former = make_user("محاسب سابق", email="former@example.com")
    long_ago = datetime.now(tz=UTC) - timedelta(days=30)
    assign(former, Role.ACCOUNTANT, starts_at=long_ago, ends_at=long_ago + timedelta(days=1))

    answer = client_for(chief).get(USERS)

    assert {row["email"] for row in answer.json()["results"]} == {chief.email}


@pytest.mark.django_db
def test_the_current_password_is_guessed_no_faster_than_one_signs_in(
    api: APIClient, make_user: MakeUser, settings: Any
) -> None:
    """F-042: a session left open let anyone at the desk guess the password without limit."""
    rate = settings.REST_FRAMEWORK["DEFAULT_THROTTLE_RATES"]["login"]
    allowed = int(rate.split("/")[0])
    staff = make_user("موظف", email="desk@example.com", password=GOOD)
    token = api.post(LOGIN, {"email": staff.email, "password": GOOD}, format="json").json()[
        "access"
    ]
    api.credentials(HTTP_AUTHORIZATION=f"Bearer {token}")

    def guess() -> int:
        body = {"current_password": "guess", "new_password": "an-entirely-new-passphrase-5"}
        return api.post(CHANGE_PASSWORD, body, format="json").status_code

    answers = [guess() for _ in range(allowed)]

    assert set(answers) == {403}
    assert guess() == 429
