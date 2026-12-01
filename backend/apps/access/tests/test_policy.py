from datetime import timedelta

import pytest
from django.utils import timezone

from apps.access import policy
from apps.access.models import Role
from apps.college.models import Department
from apps.kernel.errors import NotAllowed
from conftest import Assign, MakeUser


@pytest.mark.django_db
def test_no_assignment_means_no_role(make_user: MakeUser) -> None:
    user = make_user()

    assert not policy.has_role(user, Role.REGISTRAR)
    assert policy.department_scope(user, Role.REGISTRAR) == set()


@pytest.mark.django_db
def test_assignment_for_all_departments_covers_every_department(
    make_user: MakeUser, assign: Assign, it_department: Department
) -> None:
    user = make_user()
    assign(user, Role.REGISTRAR)

    assert policy.has_role(user, Role.REGISTRAR)
    assert policy.has_role(user, Role.REGISTRAR, department=it_department)
    assert policy.department_scope(user, Role.REGISTRAR) is None


@pytest.mark.django_db
def test_department_assignment_does_not_reach_another_department(
    make_user: MakeUser,
    assign: Assign,
    it_department: Department,
    business_department: Department,
) -> None:
    user = make_user()
    assign(user, Role.REGISTRAR, it_department)

    assert policy.has_role(user, Role.REGISTRAR, department=it_department)
    assert not policy.has_role(user, Role.REGISTRAR, department=business_department)
    assert policy.department_scope(user, Role.REGISTRAR) == {it_department.pk}


@pytest.mark.django_db
def test_one_role_does_not_imply_another(make_user: MakeUser, assign: Assign) -> None:
    user = make_user()
    assign(user, Role.REGISTRAR)

    assert not policy.has_role(user, Role.ACCOUNTANT)
    assert not policy.has_role(user, Role.CHIEF_REGISTRAR)


@pytest.mark.django_db
def test_revoked_expired_and_future_assignments_do_not_count(
    make_user: MakeUser, assign: Assign
) -> None:
    now = timezone.now()
    revoked, expired, future = make_user(), make_user(), make_user()
    assign(revoked, Role.REGISTRAR, revoked_at=now, revoke_reason="نُقل")
    assign(
        expired, Role.REGISTRAR, starts_at=now - timedelta(days=9), ends_at=now - timedelta(days=1)
    )
    assign(future, Role.REGISTRAR, starts_at=now + timedelta(days=1))

    for user in (revoked, expired, future):
        assert not policy.has_role(user, Role.REGISTRAR)
        assert policy.department_scope(user, Role.REGISTRAR) == set()


@pytest.mark.django_db
def test_deactivating_the_account_removes_every_role_at_once(
    make_user: MakeUser, assign: Assign
) -> None:
    user = make_user()
    assign(user, Role.FINANCE_MANAGER)
    assert policy.has_role(user, Role.FINANCE_MANAGER)

    user.is_active = False
    user.save(update_fields=["is_active"])

    assert not policy.has_role(user, Role.FINANCE_MANAGER)
    assert policy.department_scope(user, Role.FINANCE_MANAGER) == set()


@pytest.mark.django_db
def test_require_role_raises_a_domain_error_with_the_role_name(make_user: MakeUser) -> None:
    with pytest.raises(NotAllowed) as error:
        policy.require_role(make_user(), Role.ACCOUNTANT)

    assert error.value.code == "ROLE_REQUIRED"
    assert Role.ACCOUNTANT.label in error.value.message
    assert error.value.state == {"required_role": "accountant"}


@pytest.mark.django_db
def test_who_may_request_and_decide_grants(make_user: MakeUser, assign: Assign) -> None:
    admin, approver, chief, finance, clerk = (make_user() for _ in range(5))
    assign(admin, Role.SYSTEM_ADMIN)
    assign(approver, Role.ROLE_APPROVER)
    assign(chief, Role.CHIEF_REGISTRAR)
    assign(finance, Role.FINANCE_MANAGER)
    assign(clerk, Role.REGISTRAR)

    # The administrator prepares any request but decides none.
    assert policy.can_request_grant(admin, Role.FINANCE_MANAGER)
    assert not policy.can_decide_grant(admin, Role.REGISTRAR)
    # The approver decides any request but prepares none.
    assert policy.can_decide_grant(approver, Role.FINANCE_MANAGER)
    assert not policy.can_request_grant(approver, Role.REGISTRAR)
    # Each office manager handles own staff only.
    assert policy.can_request_grant(chief, Role.REGISTRAR)
    assert policy.can_decide_grant(chief, Role.REGISTRAR)
    assert not policy.can_decide_grant(chief, Role.ACCOUNTANT)
    assert policy.can_decide_grant(finance, Role.ACCOUNTANT)
    assert policy.can_decide_grant(finance, Role.TREASURY_OPERATOR)
    assert not policy.can_decide_grant(finance, Role.REGISTRAR)
    assert not policy.can_decide_grant(chief, Role.CHIEF_REGISTRAR)
    # Ordinary staff handle nothing.
    assert not policy.can_request_grant(clerk, Role.REGISTRAR)
    assert not policy.can_decide_grant(clerk, Role.REGISTRAR)
    assert not policy.can_revoke(clerk, Role.REGISTRAR)
    assert policy.can_revoke(admin, Role.FINANCE_MANAGER)
