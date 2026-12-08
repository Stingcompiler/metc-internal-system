from datetime import timedelta
from typing import Any

import pytest
from django.utils import timezone

from apps.access import policy, services
from apps.access.models import Role, RoleAssignment, RoleGrantRequest
from apps.audit.models import AuditEvent
from apps.college.models import Department
from apps.identity.models import User
from apps.kernel.errors import Conflict, DomainError, InvalidInput, InvalidState, NotAllowed
from conftest import Assign, MakeUser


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
def test_a_role_is_granted_by_request_then_approval_by_someone_else(
    admin: User, approver: User, make_user: MakeUser, it_department: Department
) -> None:
    clerk = make_user("مسجل القسم")

    request = services.request_grant(
        actor=admin,
        target_user=clerk,
        role=Role.REGISTRAR,
        department=it_department,
        reason="تكليف بقسم التقانة",
    )
    assert request.status == RoleGrantRequest.Status.PENDING
    assert not policy.has_role(clerk, Role.REGISTRAR), "A pending request grants nothing."

    assignment = services.approve_grant(actor=approver, request_id=request.pk)

    request.refresh_from_db()
    assert request.status == RoleGrantRequest.Status.APPROVED
    assert request.decided_by == approver
    assert assignment.grant == request
    assert policy.has_role(clerk, Role.REGISTRAR, department=it_department)
    assert list(AuditEvent.objects.order_by("id").values_list("action", "actor_id")) == [
        ("access.grant_requested", admin.pk),
        ("access.grant_approved", approver.pk),
    ]


@pytest.mark.django_db
def test_nobody_approves_a_role_for_themselves(
    admin: User, approver: User, make_user: MakeUser, assign: Assign
) -> None:
    request = services.request_grant(
        actor=admin, target_user=approver, role=Role.REVIEWER, reason="مراجعة"
    )

    with pytest.raises(NotAllowed) as error:
        services.approve_grant(actor=approver, request_id=request.pk)

    assert code_of(error) == "SELF_APPROVAL"
    assert not policy.has_role(approver, Role.REVIEWER)


@pytest.mark.django_db
def test_the_requester_cannot_approve_the_request_they_prepared(
    make_user: MakeUser, assign: Assign
) -> None:
    chief, clerk = make_user("كبير المسجلين"), make_user("مسجل")
    assign(chief, Role.CHIEF_REGISTRAR)
    request = services.request_grant(
        actor=chief, target_user=clerk, role=Role.REGISTRAR, reason="توزيع"
    )

    with pytest.raises(NotAllowed) as error:
        services.approve_grant(actor=chief, request_id=request.pk)

    assert code_of(error) == "REQUESTER_CANNOT_DECIDE"
    assert not RoleAssignment.objects.filter(user=clerk).exists()


@pytest.mark.django_db
def test_an_office_manager_approves_own_staff_but_not_another_office(
    admin: User, make_user: MakeUser, assign: Assign
) -> None:
    chief, clerk, cashier = make_user("كبير المسجلين"), make_user("مسجل"), make_user("محاسب")
    assign(chief, Role.CHIEF_REGISTRAR)
    registrar_request = services.request_grant(
        actor=admin, target_user=clerk, role=Role.REGISTRAR, reason="توزيع"
    )
    accountant_request = services.request_grant(
        actor=admin, target_user=cashier, role=Role.ACCOUNTANT, reason="توزيع"
    )

    services.approve_grant(actor=chief, request_id=registrar_request.pk)
    with pytest.raises(NotAllowed) as error:
        services.approve_grant(actor=chief, request_id=accountant_request.pk)

    assert code_of(error) == "CANNOT_DECIDE_GRANT"
    assert policy.has_role(clerk, Role.REGISTRAR)
    assert not policy.has_role(cashier, Role.ACCOUNTANT)


@pytest.mark.django_db
def test_the_system_administrator_cannot_approve_any_grant(
    admin: User, make_user: MakeUser, assign: Assign
) -> None:
    other_admin, clerk = make_user("مدير نظام ثانٍ"), make_user("مسجل")
    assign(other_admin, Role.SYSTEM_ADMIN)
    request = services.request_grant(
        actor=admin, target_user=clerk, role=Role.FINANCE_MANAGER, reason="تعيين"
    )

    with pytest.raises(NotAllowed) as error:
        services.approve_grant(actor=other_admin, request_id=request.pk)

    assert code_of(error) == "CANNOT_DECIDE_GRANT"


@pytest.mark.django_db
def test_ordinary_staff_cannot_request_a_grant(make_user: MakeUser, assign: Assign) -> None:
    clerk, friend = make_user("مسجل"), make_user("زميل")
    assign(clerk, Role.REGISTRAR)

    with pytest.raises(NotAllowed) as error:
        services.request_grant(
            actor=clerk, target_user=friend, role=Role.REGISTRAR, reason="مساعدة"
        )

    assert code_of(error) == "CANNOT_REQUEST_GRANT"
    assert not RoleGrantRequest.objects.exists()


@pytest.mark.django_db
def test_each_office_has_one_manager_at_a_time(
    admin: User, approver: User, make_user: MakeUser, assign: Assign
) -> None:
    current, successor = make_user("المدير الحالي"), make_user("المدير الجديد")
    held = assign(current, Role.FINANCE_MANAGER)
    request = services.request_grant(
        actor=admin, target_user=successor, role=Role.FINANCE_MANAGER, reason="تعيين"
    )

    with pytest.raises(Conflict) as error:
        services.approve_grant(actor=approver, request_id=request.pk)
    assert code_of(error) == "OFFICE_MANAGER_EXISTS"
    assert "المدير الحالي" in error.value.message
    request.refresh_from_db()
    assert request.status == RoleGrantRequest.Status.PENDING, "A refused approval changes nothing."

    services.revoke_assignment(actor=admin, assignment_id=held.pk, reason="انتهاء الخدمة")
    services.approve_grant(actor=approver, request_id=request.pk)

    assert policy.has_role(successor, Role.FINANCE_MANAGER)
    assert not policy.has_role(current, Role.FINANCE_MANAGER)


@pytest.mark.django_db
def test_a_manager_whose_term_ran_out_does_not_block_the_successor(
    admin: User, approver: User, make_user: MakeUser, assign: Assign
) -> None:
    now = timezone.now()
    former, successor = make_user("مدير سابق"), make_user("مدير جديد")
    old = assign(
        former,
        Role.CHIEF_REGISTRAR,
        starts_at=now - timedelta(days=30),
        ends_at=now - timedelta(days=1),
    )
    request = services.request_grant(
        actor=admin, target_user=successor, role=Role.CHIEF_REGISTRAR, reason="تعيين"
    )

    services.approve_grant(actor=approver, request_id=request.pk)

    old.refresh_from_db()
    assert old.revoked_at == old.ends_at
    assert policy.has_role(successor, Role.CHIEF_REGISTRAR)
    assert AuditEvent.objects.filter(action="access.assignment_expired", actor=None).exists()


@pytest.mark.django_db
def test_a_request_is_decided_only_once(admin: User, approver: User, make_user: MakeUser) -> None:
    clerk = make_user("مسجل")
    request = services.request_grant(
        actor=admin, target_user=clerk, role=Role.REGISTRAR, reason="توزيع"
    )
    services.approve_grant(actor=approver, request_id=request.pk)

    with pytest.raises(InvalidState) as second:
        services.approve_grant(actor=approver, request_id=request.pk)
    with pytest.raises(InvalidState) as rejected:
        services.reject_grant(actor=approver, request_id=request.pk, note="تراجع")

    assert code_of(second) == code_of(rejected) == "GRANT_REQUEST_NOT_PENDING"
    assert second.value.state == {"status": "approved"}
    assert RoleAssignment.objects.filter(user=clerk).count() == 1


@pytest.mark.django_db
def test_rejection_needs_a_reason_and_grants_nothing(
    admin: User, approver: User, make_user: MakeUser
) -> None:
    clerk = make_user("مسجل")
    request = services.request_grant(
        actor=admin, target_user=clerk, role=Role.REGISTRAR, reason="توزيع"
    )

    with pytest.raises(InvalidInput):
        services.reject_grant(actor=approver, request_id=request.pk, note="   ")
    rejected = services.reject_grant(actor=approver, request_id=request.pk, note="لم يكتمل ملفه")

    assert rejected.status == RoleGrantRequest.Status.REJECTED
    assert rejected.decision_note == "لم يكتمل ملفه"
    assert not policy.has_role(clerk, Role.REGISTRAR)


@pytest.mark.django_db
def test_the_requester_or_the_administrator_cancels_a_pending_request(
    admin: User, approver: User, make_user: MakeUser, assign: Assign
) -> None:
    chief, clerk = make_user("كبير المسجلين"), make_user("مسجل")
    assign(chief, Role.CHIEF_REGISTRAR)
    request = services.request_grant(
        actor=chief, target_user=clerk, role=Role.REGISTRAR, reason="توزيع"
    )

    with pytest.raises(NotAllowed):
        services.cancel_grant(actor=approver, request_id=request.pk)
    cancelled = services.cancel_grant(actor=chief, request_id=request.pk)

    assert cancelled.status == RoleGrantRequest.Status.CANCELLED
    with pytest.raises(InvalidState):
        services.approve_grant(actor=approver, request_id=request.pk)


@pytest.mark.django_db
def test_requests_that_make_no_sense_are_refused(
    admin: User, make_user: MakeUser, assign: Assign, it_department: Department
) -> None:
    clerk, gone = make_user("مسجل"), make_user("غادر", is_active=False)
    assign(clerk, Role.REGISTRAR, it_department)
    closed = Department.objects.create(code="OLD", name="قسم مغلق", is_active=False)
    cases: list[tuple[dict[str, object], str]] = [
        ({"target_user": clerk, "role": "wizard"}, "UNKNOWN_ROLE"),
        ({"target_user": clerk, "role": Role.REGISTRAR, "reason": "  "}, "REASON_REQUIRED"),
        ({"target_user": gone, "role": Role.REGISTRAR}, "TARGET_INACTIVE"),
        (
            {"target_user": clerk, "role": Role.CHIEF_REGISTRAR, "department": it_department},
            "ROLE_NOT_DEPARTMENT_SCOPED",
        ),
        (
            {"target_user": clerk, "role": Role.ACCOUNTANT, "department": closed},
            "DEPARTMENT_INACTIVE",
        ),
        (
            {"target_user": clerk, "role": Role.REGISTRAR, "department": it_department},
            "ALREADY_ASSIGNED",
        ),
        (
            {
                "target_user": clerk,
                "role": Role.ACCOUNTANT,
                "ends_at": timezone.now() - timedelta(hours=1),
            },
            "ENDS_IN_THE_PAST",
        ),
    ]

    for arguments, expected in cases:
        with pytest.raises(DomainError) as error:
            services.request_grant(**{"actor": admin, "reason": "سبب", **arguments})  # type: ignore[arg-type]
        assert code_of(error) == expected

    assert not RoleGrantRequest.objects.exists()


@pytest.mark.django_db
def test_only_one_pending_request_per_person_role_and_scope(
    admin: User, make_user: MakeUser, it_department: Department
) -> None:
    clerk = make_user("مسجل")
    services.request_grant(actor=admin, target_user=clerk, role=Role.REGISTRAR, reason="أول")

    with pytest.raises(Conflict) as error:
        services.request_grant(actor=admin, target_user=clerk, role=Role.REGISTRAR, reason="ثانٍ")
    # A different scope is a different request.
    services.request_grant(
        actor=admin,
        target_user=clerk,
        role=Role.REGISTRAR,
        department=it_department,
        reason="قسم محدد",
    )

    assert code_of(error) == "GRANT_REQUEST_ALREADY_PENDING"
    assert RoleGrantRequest.objects.count() == 2


@pytest.mark.django_db
def test_approval_fails_if_the_person_left_while_the_request_waited(
    admin: User, approver: User, make_user: MakeUser
) -> None:
    clerk = make_user("مسجل")
    request = services.request_grant(
        actor=admin, target_user=clerk, role=Role.REGISTRAR, reason="توزيع"
    )
    clerk.is_active = False
    clerk.save(update_fields=["is_active"])

    with pytest.raises(InvalidState) as error:
        services.approve_grant(actor=approver, request_id=request.pk)

    assert code_of(error) == "TARGET_INACTIVE"


@pytest.mark.django_db
def test_an_approver_who_lost_the_role_can_no_longer_approve(
    admin: User, make_user: MakeUser, assign: Assign
) -> None:
    first, second, clerk = make_user("معتمِد أول"), make_user("معتمِد ثانٍ"), make_user("مسجل")
    held = assign(first, Role.ROLE_APPROVER)
    assign(second, Role.ROLE_APPROVER)
    request = services.request_grant(
        actor=admin, target_user=clerk, role=Role.REGISTRAR, reason="توزيع"
    )

    services.revoke_assignment(actor=admin, assignment_id=held.pk, reason="نُقل")

    with pytest.raises(NotAllowed):
        services.approve_grant(actor=first, request_id=request.pk)
    services.approve_grant(actor=second, request_id=request.pk)


@pytest.mark.django_db
def test_the_dean_role_is_granted_only_once_its_add_on_is_on(
    admin: User, make_user: MakeUser, settings: Any
) -> None:
    """F-060: the dean's own account is an add-on not built, so its role is not handed out."""
    dean = make_user("العميد")

    settings.FEATURE_DEAN_APPROVAL = False
    with pytest.raises(NotAllowed) as refused:
        services.request_grant(actor=admin, target_user=dean, role=Role.DEAN, reason="تكليف")
    assert code_of(refused) == "CANNOT_REQUEST_GRANT"

    settings.FEATURE_DEAN_APPROVAL = True
    request = services.request_grant(actor=admin, target_user=dean, role=Role.DEAN, reason="تكليف")
    assert request.status == RoleGrantRequest.Status.PENDING
