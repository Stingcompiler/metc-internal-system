"""The database enforces the rules even when code bypasses the services."""

import pytest
from django.db import IntegrityError, models, transaction
from django.utils import timezone

from apps.access.models import Role, RoleAssignment, RoleGrantRequest
from apps.college.models import Department
from conftest import Assign, MakeUser


def insert_fails(row: models.Model) -> bool:
    try:
        with transaction.atomic():
            row.save(force_insert=True)
    except IntegrityError:
        return True
    return False


@pytest.mark.django_db
def test_two_open_managers_of_one_office(make_user: MakeUser, assign: Assign) -> None:
    assign(make_user(), Role.FINANCE_MANAGER)

    assert insert_fails(RoleAssignment(user=make_user(), role=Role.FINANCE_MANAGER))
    # The other office is independent.
    assert not insert_fails(RoleAssignment(user=make_user(), role=Role.CHIEF_REGISTRAR))


@pytest.mark.django_db
def test_the_same_open_assignment_twice(
    make_user: MakeUser, assign: Assign, it_department: Department
) -> None:
    clerk = make_user()
    assign(clerk, Role.REGISTRAR)
    assign(clerk, Role.ACCOUNTANT, it_department)

    assert insert_fails(RoleAssignment(user=clerk, role=Role.REGISTRAR))
    assert insert_fails(RoleAssignment(user=clerk, role=Role.ACCOUNTANT, department=it_department))


@pytest.mark.django_db
def test_a_department_on_a_role_that_covers_the_college(
    make_user: MakeUser, it_department: Department
) -> None:
    assert insert_fails(RoleAssignment(user=make_user(), role=Role.DEAN, department=it_department))


@pytest.mark.django_db
def test_an_end_before_the_start_and_a_revocation_without_reason(make_user: MakeUser) -> None:
    now = timezone.now()

    assert insert_fails(
        RoleAssignment(user=make_user(), role=Role.REGISTRAR, starts_at=now, ends_at=now)
    )
    assert insert_fails(RoleAssignment(user=make_user(), role=Role.REGISTRAR, revoked_at=now))


@pytest.mark.django_db
def test_a_grant_decided_by_its_target_or_its_requester(make_user: MakeUser) -> None:
    target, requester = make_user(), make_user()
    base = {"target_user": target, "role": Role.REGISTRAR, "reason": "س", "requested_by": requester}

    assert insert_fails(RoleGrantRequest(**base, status="approved", decided_by=target))
    assert insert_fails(RoleGrantRequest(**base, status="approved", decided_by=requester))
    assert insert_fails(RoleGrantRequest(**base, status="approved", decided_by=None))
    assert insert_fails(RoleGrantRequest(**base, status="pending", decided_by=make_user()))
