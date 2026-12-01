import pytest
from django.core.management import call_command
from django.core.management.base import CommandError

from apps.access import policy, services
from apps.access.models import Role, RoleAssignment
from apps.audit.models import AuditEvent
from apps.identity.models import User
from conftest import MakeUser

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
