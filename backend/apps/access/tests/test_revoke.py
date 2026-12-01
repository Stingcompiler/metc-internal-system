import pytest

from apps.access import policy, services
from apps.access.models import Role
from apps.audit.models import AuditEvent
from apps.kernel.errors import Conflict, InvalidInput, InvalidState, NotAllowed
from conftest import Assign, MakeUser


@pytest.mark.django_db
def test_revoking_ends_access_and_keeps_the_record(make_user: MakeUser, assign: Assign) -> None:
    admin, clerk = make_user("مدير النظام"), make_user("مسجل")
    assign(admin, Role.SYSTEM_ADMIN)
    held = assign(clerk, Role.REGISTRAR)

    revoked = services.revoke_assignment(actor=admin, assignment_id=held.pk, reason="نُقل لقسم آخر")

    assert not policy.has_role(clerk, Role.REGISTRAR)
    assert revoked.revoked_by == admin
    assert revoked.revoke_reason == "نُقل لقسم آخر"
    assert revoked.user == clerk, "The employee stays on the record of past assignments."
    event = AuditEvent.objects.get(action="access.assignment_revoked")
    assert event.actor == admin
    assert event.data == {"reason": "نُقل لقسم آخر"}


@pytest.mark.django_db
def test_revocation_needs_a_reason_permission_and_an_open_assignment(
    make_user: MakeUser, assign: Assign
) -> None:
    admin, chief, cashier, clerk = (make_user() for _ in range(4))
    assign(admin, Role.SYSTEM_ADMIN)
    assign(chief, Role.CHIEF_REGISTRAR)
    accountant = assign(cashier, Role.ACCOUNTANT)
    registrar = assign(clerk, Role.REGISTRAR)

    with pytest.raises(InvalidInput):
        services.revoke_assignment(actor=admin, assignment_id=registrar.pk, reason=" ")
    with pytest.raises(NotAllowed):
        services.revoke_assignment(actor=clerk, assignment_id=accountant.pk, reason="سبب")
    with pytest.raises(NotAllowed):
        services.revoke_assignment(actor=chief, assignment_id=accountant.pk, reason="سبب")
    with pytest.raises(InvalidState):
        services.revoke_assignment(actor=admin, assignment_id=999_999, reason="سبب")

    services.revoke_assignment(actor=chief, assignment_id=registrar.pk, reason="إعادة توزيع")
    with pytest.raises(InvalidState) as error:
        services.revoke_assignment(actor=chief, assignment_id=registrar.pk, reason="مرة ثانية")
    assert error.value.code == "ASSIGNMENT_ALREADY_ENDED"


@pytest.mark.django_db
@pytest.mark.parametrize("role", [Role.SYSTEM_ADMIN, Role.ROLE_APPROVER])
def test_the_last_holder_of_an_essential_role_cannot_be_removed(
    role: Role, make_user: MakeUser, assign: Assign
) -> None:
    admin = make_user("مدير النظام")
    admin_assignment = assign(admin, Role.SYSTEM_ADMIN)
    target = admin_assignment if role == Role.SYSTEM_ADMIN else assign(make_user("الوحيد"), role)

    with pytest.raises(Conflict) as error:
        services.revoke_assignment(actor=admin, assignment_id=target.pk, reason="خروج")
    assert error.value.code == "LAST_ESSENTIAL_HOLDER"
    assert policy.has_role(target.user, role), "A refused revocation changes nothing."

    successor = make_user("ثانٍ")
    assign(successor, role)
    services.revoke_assignment(actor=admin, assignment_id=target.pk, reason="خروج")

    assert not policy.has_role(target.user, role)
    assert policy.has_role(successor, role)
