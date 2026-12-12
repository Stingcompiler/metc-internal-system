import pytest
from django.core.management import call_command
from django.core.management.base import CommandError

from apps.access import policy, services
from apps.access.models import Role, RoleAssignment
from apps.audit.models import AuditEvent
from apps.identity.models import User
from conftest import Assign, MakeUser

ARGS = {
    "admin_email": "Admin@Example.com",
    "admin_name": "مدير النظام",
    "approver_email": "approver@example.com",
    "approver_name": "معتمِد الأدوار",
}


@pytest.mark.django_db
def test_bootstrap_creates_the_two_accounts_that_start_everything(make_user: MakeUser) -> None:
    call_command("bootstrap_access", **ARGS)

    admin = User.objects.get(email="admin@example.com")
    approver = User.objects.get(email="approver@example.com")
    assert policy.has_role(admin, Role.SYSTEM_ADMIN)
    assert policy.has_role(approver, Role.ROLE_APPROVER)
    assert not admin.has_usable_password()
    assert AuditEvent.objects.filter(action="access.bootstrap", actor=None).count() == 2

    # From here on, roles flow through request and approval.
    clerk = make_user("مسجل")
    request = services.request_grant(
        actor=admin, target_user=clerk, role=Role.REGISTRAR, reason="توزيع"
    )
    services.approve_grant(actor=approver, request_id=request.pk)
    assert policy.has_role(clerk, Role.REGISTRAR)


@pytest.mark.django_db
def test_bootstrap_runs_only_once() -> None:
    call_command("bootstrap_access", **ARGS)

    with pytest.raises(CommandError):
        call_command("bootstrap_access", **{**ARGS, "admin_email": "x@example.com"})

    assert RoleAssignment.objects.count() == 2


@pytest.mark.django_db
def test_bootstrap_needs_two_different_people() -> None:
    with pytest.raises(CommandError):
        call_command("bootstrap_access", **{**ARGS, "approver_email": "ADMIN@example.com"})

    assert not User.objects.exists()


@pytest.mark.django_db
def test_the_server_command_gives_a_first_account_its_code_and_leaves_a_trace(
    capsys: pytest.CaptureFixture[str],
) -> None:
    from django.contrib.auth.tokens import default_token_generator

    call_command("bootstrap_access", **ARGS)
    call_command("account_setup_code", email="Approver@example.com", reason="أول دخول")

    approver = User.objects.get(email="approver@example.com")
    code = capsys.readouterr().out.split()[-1]
    assert default_token_generator.check_token(approver, code)
    event = AuditEvent.objects.get(action="access.password_setup_issued_on_server")
    assert event.actor is None
    assert event.object_id == str(approver.pk)
    assert event.data["reason"] == "أول دخول"
    assert event.data["operator"]
    assert code not in str(event.data)


@pytest.mark.django_db
def test_the_server_command_wants_a_reason_and_an_active_account(make_user: MakeUser) -> None:
    make_user("موقوف", email="gone@example.com", is_active=False)

    with pytest.raises(CommandError):
        call_command("account_setup_code", email="gone@example.com", reason="س")
    with pytest.raises(CommandError):
        call_command("account_setup_code", email="nobody@example.com", reason="س")
    with pytest.raises(CommandError):
        call_command("account_setup_code", email="gone@example.com", reason="  ")


@pytest.mark.django_db
def test_the_server_command_removes_a_lost_second_factor_only_when_asked(
    make_user: MakeUser, assign: Assign
) -> None:
    from apps.identity import mfa

    only_admin = make_user("المدير الوحيد", email="only@example.com")
    assign(only_admin, Role.SYSTEM_ADMIN)
    assert mfa.is_enabled(only_admin)

    call_command("account_setup_code", email="only@example.com", reason="فقد هاتفه")
    assert mfa.is_enabled(only_admin)
    call_command(
        "account_setup_code", email="only@example.com", reason="فقد هاتفه", reset_second_factor=True
    )

    assert not mfa.is_enabled(only_admin)
    assert AuditEvent.objects.filter(action="access.mfa_reset_on_server", actor=None).count() == 1


ADMIN_ALONE = {"admin_email": "admin@example.com", "admin_name": "مدير النظام"}
APPROVER_LATER = {"approver_email": "approver@example.com", "approver_name": "معتمِد الأدوار"}


@pytest.mark.django_db
def test_the_administrator_can_start_alone_and_the_approver_join_later() -> None:
    """The developer's decision of 2026-12-12: production restarted with its administrator
    alone, granting directly, and the approver joins when there is one."""
    call_command("bootstrap_access", **ADMIN_ALONE)

    admin = User.objects.get(email="admin@example.com")
    assert policy.has_role(admin, Role.SYSTEM_ADMIN)
    assert not admin.has_usable_password()
    assert RoleAssignment.objects.count() == 1

    call_command("bootstrap_access", **APPROVER_LATER)

    approver = User.objects.get(email="approver@example.com")
    assert policy.has_role(approver, Role.ROLE_APPROVER)
    assert not approver.has_usable_password()
    assert AuditEvent.objects.filter(action="access.bootstrap", actor=None).count() == 2


@pytest.mark.django_db
def test_the_approver_joins_later_only_once() -> None:
    call_command("bootstrap_access", **ARGS)

    with pytest.raises(CommandError):
        call_command(
            "bootstrap_access", approver_email="second@example.com", approver_name="معتمد ثان"
        )

    assert not User.objects.filter(email="second@example.com").exists()


@pytest.mark.django_db
def test_an_approver_held_once_and_revoked_is_not_replaced_from_the_server(
    make_user: MakeUser, assign: Assign
) -> None:
    call_command("bootstrap_access", **ADMIN_ALONE)
    former = make_user("معتمد سابق", email="former@example.com")
    assignment = assign(former, Role.ROLE_APPROVER)
    RoleAssignment.objects.filter(pk=assignment.pk).update(
        revoked_at=assignment.starts_at, revoke_reason="انتهى تكليفه"
    )

    with pytest.raises(CommandError):
        call_command("bootstrap_access", **APPROVER_LATER)

    assert not User.objects.filter(email="approver@example.com").exists()


@pytest.mark.django_db
def test_the_approver_does_not_start_a_system_with_no_administrator() -> None:
    with pytest.raises(CommandError):
        call_command("bootstrap_access", **APPROVER_LATER)

    assert not User.objects.exists()


@pytest.mark.django_db
def test_a_person_is_named_by_email_and_name_together() -> None:
    with pytest.raises(CommandError):
        call_command("bootstrap_access", admin_email="admin@example.com")
    with pytest.raises(CommandError):
        call_command("bootstrap_access")

    assert not User.objects.exists()


@pytest.mark.django_db
def test_a_second_administrator_is_not_made_from_the_server() -> None:
    call_command("bootstrap_access", **ADMIN_ALONE)

    with pytest.raises(CommandError):
        call_command("bootstrap_access", admin_email="other@example.com", admin_name="مدير آخر")

    assert not User.objects.filter(email="other@example.com").exists()
