"""Direct grants (FEATURE_DIRECT_GRANTS, the developer's decision of 2026-12-09).

While on, the system administrator grants a role at once, the two sensitive roles excepted,
and the role approver's decisions are suspended. Off, nothing of it exists.
"""

from typing import Any

import pytest
from django.db import IntegrityError, transaction

from apps.access import policy, services
from apps.access.models import Role, RoleAssignment, RoleGrantRequest
from apps.audit.models import AuditEvent
from apps.college.models import Department
from apps.identity.models import User
from apps.kernel.errors import Conflict, DomainError, NotAllowed
from conftest import Assign, ClientFor, MakeUser

DIRECT = "/api/v1/access/direct-grants/"


@pytest.fixture
def direct(settings: Any) -> None:
    settings.FEATURE_DIRECT_GRANTS = True


@pytest.fixture
def admin(make_user: MakeUser, assign: Assign) -> User:
    user = make_user("مدير النظام")
    assign(user, Role.SYSTEM_ADMIN)
    return user


@pytest.fixture
def approver(make_user: MakeUser, assign: Assign) -> User:
    user = make_user("معتمِد الأدوار")
    assign(user, Role.ROLE_APPROVER)
    return user


def code_of(error: pytest.ExceptionInfo[DomainError]) -> str:
    return error.value.code


@pytest.mark.django_db
def test_the_administrator_grants_a_role_at_once_and_it_is_written_down(
    direct: None, admin: User, make_user: MakeUser, it_department: Department
) -> None:
    clerk = make_user("مسجل القسم")

    assignment = services.grant_directly(
        actor=admin,
        target_user=clerk,
        role=Role.REGISTRAR,
        department=it_department,
        reason="تكليف بقسم التقانة",
    )

    assert assignment.granted_by == admin
    assert assignment.grant is None
    assert assignment.grant_reason == "تكليف بقسم التقانة"
    assert policy.has_role(clerk, Role.REGISTRAR, department=it_department)
    event = AuditEvent.objects.get(action="access.granted_directly")
    assert event.actor_id == admin.pk
    assert event.data["reason"] == "تكليف بقسم التقانة"


@pytest.mark.django_db
def test_the_api_answers_the_assignment_and_a_second_send_grants_nothing_more(
    direct: None, admin: User, make_user: MakeUser, client_for: ClientFor
) -> None:
    reviewer = make_user("مراجع")
    payload = {"target_user_id": reviewer.pk, "role": Role.REVIEWER.value, "reason": "مراجعة"}
    client = client_for(admin)

    first = client.post(DIRECT, payload, format="json")
    assert first.status_code == 201, first.content
    assert first.json()["granted_by"]["id"] == admin.pk
    assert first.json()["grant_reason"] == "مراجعة"

    again = client.post(DIRECT, payload, format="json")
    assert again.status_code == 409
    assert again.json()["code"] == "ALREADY_ASSIGNED"
    assert RoleAssignment.objects.filter(user=reviewer, role=Role.REVIEWER).count() == 1


@pytest.mark.django_db
def test_only_the_administrator_grants_directly(
    direct: None, approver: User, make_user: MakeUser, assign: Assign, client_for: ClientFor
) -> None:
    chief = make_user("كبير المسجلين")
    assign(chief, Role.CHIEF_REGISTRAR)
    clerk = make_user("موظف")
    for outsider in (approver, chief):
        answer = client_for(outsider).post(
            DIRECT,
            {"target_user_id": clerk.pk, "role": Role.REGISTRAR.value, "reason": "تكليف"},
            format="json",
        )
        assert answer.status_code == 403
        assert answer.json()["code"] == "CANNOT_GRANT_DIRECTLY"
    assert not RoleAssignment.objects.filter(user=clerk).exists()


@pytest.mark.django_db
def test_the_two_sensitive_roles_and_oneself_are_never_granted_directly(
    direct: None, admin: User, make_user: MakeUser
) -> None:
    colleague = make_user("زميل")
    for role in (Role.SYSTEM_ADMIN, Role.ROLE_APPROVER):
        with pytest.raises(NotAllowed) as refused:
            services.grant_directly(actor=admin, target_user=colleague, role=role, reason="س")
        assert code_of(refused) == "CANNOT_GRANT_DIRECTLY"
    with pytest.raises(NotAllowed) as refused:
        services.grant_directly(actor=admin, target_user=admin, role=Role.REVIEWER, reason="س")
    assert code_of(refused) == "SELF_GRANT"


@pytest.mark.django_db
def test_the_database_refuses_what_the_command_refuses(admin: User, make_user: MakeUser) -> None:
    colleague = make_user("زميل")
    with pytest.raises(IntegrityError), transaction.atomic():
        RoleAssignment.objects.create(
            user=colleague, role=Role.SYSTEM_ADMIN, granted_by=admin, grant_reason="س"
        )
    with pytest.raises(IntegrityError), transaction.atomic():
        RoleAssignment.objects.create(
            user=admin, role=Role.REVIEWER, granted_by=admin, grant_reason="س"
        )
    with pytest.raises(IntegrityError), transaction.atomic():
        RoleAssignment.objects.create(user=colleague, role=Role.REVIEWER, granted_by=admin)


@pytest.mark.django_db
def test_off_nothing_is_granted_directly_and_the_approver_decides(
    admin: User, approver: User, make_user: MakeUser
) -> None:
    clerk = make_user("مراجع")
    with pytest.raises(NotAllowed) as refused:
        services.grant_directly(actor=admin, target_user=clerk, role=Role.REVIEWER, reason="س")
    assert code_of(refused) == "CANNOT_GRANT_DIRECTLY"
    request = services.request_grant(
        actor=admin, target_user=clerk, role=Role.REVIEWER, reason="مراجعة"
    )
    assert services.approve_grant(actor=approver, request_id=request.pk).grant == request


@pytest.mark.django_db
def test_on_the_approver_decides_nothing_but_office_managers_still_do(
    direct: None, admin: User, approver: User, make_user: MakeUser, assign: Assign
) -> None:
    sensitive = services.request_grant(
        actor=admin, target_user=make_user("زميل"), role=Role.SYSTEM_ADMIN, reason="إدارة"
    )
    with pytest.raises(NotAllowed) as refused:
        services.approve_grant(actor=approver, request_id=sensitive.pk)
    assert code_of(refused) == "CANNOT_DECIDE_GRANT"
    with pytest.raises(NotAllowed):
        services.reject_grant(actor=approver, request_id=sensitive.pk, note="لا")
    assert not policy.can_revoke(approver, Role.REVIEWER)

    chief = make_user("كبير المسجلين")
    assign(chief, Role.CHIEF_REGISTRAR)
    staff = services.request_grant(
        actor=admin, target_user=make_user("مسجل"), role=Role.REGISTRAR, reason="تكليف"
    )
    assert services.approve_grant(actor=chief, request_id=staff.pk).grant == staff


@pytest.mark.django_db
def test_a_pending_request_is_answered_by_the_direct_grant(
    direct: None, admin: User, make_user: MakeUser
) -> None:
    clerk = make_user("مراجع")
    waiting = services.request_grant(
        actor=admin, target_user=clerk, role=Role.REVIEWER, reason="مراجعة"
    )

    services.grant_directly(actor=admin, target_user=clerk, role=Role.REVIEWER, reason="مراجعة")

    waiting.refresh_from_db()
    assert waiting.status == RoleGrantRequest.Status.CANCELLED
    assert waiting.decision_note == "مُنح الدور مباشرة"


@pytest.mark.django_db
def test_one_office_manager_still_holds_an_office(
    direct: None, admin: User, make_user: MakeUser, assign: Assign
) -> None:
    assign(make_user("كبير المسجلين"), Role.CHIEF_REGISTRAR)
    with pytest.raises(Conflict) as refused:
        services.grant_directly(
            actor=admin, target_user=make_user("آخر"), role=Role.CHIEF_REGISTRAR, reason="س"
        )
    assert code_of(refused) == "OFFICE_MANAGER_EXISTS"


@pytest.mark.django_db
def test_the_catalogue_tells_the_form_which_roles_are_granted_directly(
    direct: None, admin: User, approver: User, client_for: ClientFor
) -> None:
    mine = {row["role"]: row for row in client_for(admin).get("/api/v1/access/roles/").json()}
    assert mine[Role.REGISTRAR.value]["can_grant_directly"] is True
    assert mine[Role.SYSTEM_ADMIN.value]["can_grant_directly"] is False
    assert mine[Role.ROLE_APPROVER.value]["can_grant_directly"] is False
    theirs = client_for(approver).get("/api/v1/access/roles/").json()
    assert not any(row["can_decide"] or row["can_grant_directly"] for row in theirs)


@pytest.mark.django_db
def test_the_session_tells_the_interface_who_grants_and_who_waits(
    direct: None, admin: User, approver: User
) -> None:
    assert "grants.direct" in policy.permissions_for(admin)
    assert "grants.suspended" not in policy.permissions_for(admin)
    approvers = policy.permissions_for(approver)
    assert "grants.suspended" in approvers
    assert "grants.decide" not in approvers
    assert "assignments.revoke" not in approvers


@pytest.mark.django_db
def test_off_the_session_says_nothing_of_direct_grants(admin: User, approver: User) -> None:
    assert "grants.direct" not in policy.permissions_for(admin)
    assert "grants.suspended" not in policy.permissions_for(approver)
    assert "grants.decide" in policy.permissions_for(approver)
