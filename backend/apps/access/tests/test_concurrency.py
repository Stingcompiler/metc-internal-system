"""Two people pressing the button at the same moment must not both succeed."""

import threading

import pytest
from django.db import connection

from apps.access import services
from apps.access.models import Role, RoleAssignment
from apps.identity.models import User
from apps.kernel.errors import DomainError
from conftest import Assign, MakeUser


def run_together(*calls: tuple[User, int]) -> list[str]:
    barrier = threading.Barrier(len(calls))
    outcomes: list[str] = []

    def approve(actor: User, request_id: int) -> None:
        try:
            barrier.wait(timeout=10)
            services.approve_grant(actor=actor, request_id=request_id)
            outcomes.append("approved")
        except DomainError as error:
            outcomes.append(error.code)
        finally:
            connection.close()

    threads = [threading.Thread(target=approve, args=call) for call in calls]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=30)
    return sorted(outcomes)


@pytest.mark.django_db(transaction=True)
def test_two_approvals_of_one_request_grant_the_role_once(
    make_user: MakeUser, assign: Assign
) -> None:
    admin, first, second, clerk = (make_user() for _ in range(4))
    assign(admin, Role.SYSTEM_ADMIN)
    assign(first, Role.ROLE_APPROVER)
    assign(second, Role.ROLE_APPROVER)
    request = services.request_grant(
        actor=admin, target_user=clerk, role=Role.REGISTRAR, reason="توزيع"
    )

    outcomes = run_together((first, request.pk), (second, request.pk))

    assert outcomes == ["GRANT_REQUEST_NOT_PENDING", "approved"]
    assert RoleAssignment.objects.filter(user=clerk, role=Role.REGISTRAR).count() == 1


@pytest.mark.django_db(transaction=True)
def test_two_candidates_approved_at_once_leave_one_office_manager(
    make_user: MakeUser, assign: Assign
) -> None:
    admin, first, second, one, other = (make_user() for _ in range(5))
    assign(admin, Role.SYSTEM_ADMIN)
    assign(first, Role.ROLE_APPROVER)
    assign(second, Role.ROLE_APPROVER)
    request_one = services.request_grant(
        actor=admin, target_user=one, role=Role.FINANCE_MANAGER, reason="تعيين"
    )
    request_other = services.request_grant(
        actor=admin, target_user=other, role=Role.FINANCE_MANAGER, reason="تعيين"
    )

    outcomes = run_together((first, request_one.pk), (second, request_other.pk))

    assert outcomes.count("approved") == 1
    assert set(outcomes) - {"approved"} <= {"OFFICE_MANAGER_EXISTS", "ASSIGNMENT_CONFLICT"}
    assert RoleAssignment.objects.filter(role=Role.FINANCE_MANAGER).count() == 1


@pytest.mark.django_db(transaction=True)
def test_two_holders_of_an_essential_role_are_ended_at_once_without_a_deadlock(
    make_user: MakeUser, assign: Assign
) -> None:
    """F-027: each revocation locked its own assignment, then reached for the other's."""
    admin = make_user()
    assign(admin, Role.SYSTEM_ADMIN)
    assign(make_user(), Role.ROLE_APPROVER)  # one always remains
    failures: list[BaseException] = []

    def revoke(assignment_id: int, barrier: threading.Barrier) -> None:
        try:
            barrier.wait(timeout=10)
            services.revoke_assignment(actor=admin, assignment_id=assignment_id, reason="تدوير")
        except BaseException as error:
            failures.append(error)
        finally:
            connection.close()

    for _ in range(8):
        pair = [assign(make_user(), Role.ROLE_APPROVER) for _ in range(2)]
        barrier = threading.Barrier(2)
        threads = [threading.Thread(target=revoke, args=(a.pk, barrier)) for a in pair]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join(timeout=30)

    assert failures == []
    assert RoleAssignment.objects.active().filter(role=Role.ROLE_APPROVER).count() == 1
