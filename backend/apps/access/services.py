"""Commands that change who holds which role.

Each command checks permission, checks state while holding a row lock, writes
the change and its audit row in one transaction, and either completes or
raises a DomainError.
"""

from datetime import datetime

from django.db import IntegrityError, transaction
from django.utils import timezone

from apps.access import policy
from apps.access.models import (
    DEPARTMENT_SCOPED_ROLES,
    SINGLE_HOLDER_ROLES,
    Role,
    RoleAssignment,
    RoleGrantRequest,
)
from apps.audit.services import record
from apps.college.models import Department
from apps.identity.models import User
from apps.kernel.errors import Conflict, InvalidInput, InvalidState, NotAllowed

# Roles the system cannot be left without: losing the last holder locks everyone out.
ESSENTIAL_ROLES: tuple[str, ...] = (Role.SYSTEM_ADMIN.value, Role.ROLE_APPROVER.value)


def _role_label(role: str) -> str:
    return str(Role(role).label)


def _validated_role(role: str) -> str:
    if role not in Role.values:
        raise InvalidInput("UNKNOWN_ROLE", "الدور المطلوب غير معروف.", role=role)
    return role


def _lock_request(request_id: int) -> RoleGrantRequest:
    try:
        return RoleGrantRequest.objects.select_for_update().get(pk=request_id)
    except RoleGrantRequest.DoesNotExist:
        raise InvalidState("GRANT_REQUEST_NOT_FOUND", "طلب المنح غير موجود.") from None


def _require_pending(request: RoleGrantRequest) -> None:
    if request.status != RoleGrantRequest.Status.PENDING:
        raise InvalidState(
            "GRANT_REQUEST_NOT_PENDING",
            f"سبق البت في هذا الطلب: {request.get_status_display()}.",
            status=request.status,
        )


def _require_decider(actor: User, request: RoleGrantRequest) -> None:
    if not actor.is_active:
        raise NotAllowed("ACTOR_INACTIVE", "حسابك غير نشط.")
    if actor.pk == request.target_user_id:
        raise NotAllowed("SELF_APPROVAL", "لا يعتمد أحد دوراً لنفسه. يعتمده شخص آخر مخوّل.")
    if actor.pk == request.requested_by_id:
        raise NotAllowed("REQUESTER_CANNOT_DECIDE", "من طلب المنح لا يعتمده. يعتمده شخص آخر مخوّل.")
    if not policy.can_decide_grant(actor, request.role):
        raise NotAllowed(
            "CANNOT_DECIDE_GRANT",
            f"لا تملك صلاحية البت في منح دور «{_role_label(request.role)}».",
            role=request.role,
        )


@transaction.atomic
def request_grant(
    *,
    actor: User,
    target_user: User,
    role: str,
    reason: str,
    department: Department | None = None,
    ends_at: datetime | None = None,
) -> RoleGrantRequest:
    role = _validated_role(role)
    reason = reason.strip()
    if not reason:
        raise InvalidInput("REASON_REQUIRED", "اكتب سبب طلب المنح.")
    if not actor.is_active:
        raise NotAllowed("ACTOR_INACTIVE", "حسابك غير نشط.")
    if not policy.can_request_grant(actor, role):
        raise NotAllowed(
            "CANNOT_REQUEST_GRANT",
            f"لا تملك صلاحية طلب منح دور «{_role_label(role)}».",
            role=role,
        )
    if not target_user.is_active:
        raise InvalidState("TARGET_INACTIVE", "حساب الموظف غير نشط. فعّله أولاً.")
    if department is not None:
        if role not in DEPARTMENT_SCOPED_ROLES:
            raise InvalidInput(
                "ROLE_NOT_DEPARTMENT_SCOPED",
                f"دور «{_role_label(role)}» يشمل كل الأقسام ولا يُقيَّد بقسم.",
                role=role,
            )
        if not department.is_active:
            raise InvalidState("DEPARTMENT_INACTIVE", "القسم غير نشط.")
    if ends_at is not None and ends_at <= timezone.now():
        raise InvalidInput("ENDS_IN_THE_PAST", "تاريخ انتهاء التكليف يجب أن يكون في المستقبل.")

    already = RoleAssignment.objects.active().filter(
        user=target_user, role=role, department=department
    )
    if already.exists():
        raise Conflict("ALREADY_ASSIGNED", "للموظف تكليف قائم بهذا الدور والنطاق.")

    try:
        with transaction.atomic():
            request = RoleGrantRequest.objects.create(
                target_user=target_user,
                role=role,
                department=department,
                ends_at=ends_at,
                reason=reason,
                requested_by=actor,
            )
    except IntegrityError:
        raise Conflict(
            "GRANT_REQUEST_ALREADY_PENDING", "يوجد طلب منح معلّق للموظف بهذا الدور والنطاق."
        ) from None

    record(
        actor=actor,
        action="access.grant_requested",
        target=request,
        summary=f"طلب منح دور «{_role_label(role)}» للموظف {target_user.full_name}",
        data={"role": role, "department_id": department.pk if department else None},
    )
    return request


def _close_expired_holders(role: str) -> None:
    """An office manager whose term ran out no longer blocks the next appointment."""
    now = timezone.now()
    expired = RoleAssignment.objects.select_for_update().filter(
        role=role, revoked_at__isnull=True, ends_at__lte=now
    )
    for assignment in expired:
        assignment.revoked_at = assignment.ends_at
        assignment.revoke_reason = "انتهت مدة التكليف"
        assignment.save(update_fields=["revoked_at", "revoke_reason"])
        record(
            actor=None,
            action="access.assignment_expired",
            target=assignment,
            summary=f"انتهت مدة تكليف {assignment.user.full_name} بدور «{_role_label(role)}»",
        )


@transaction.atomic
def approve_grant(*, actor: User, request_id: int) -> RoleAssignment:
    request = _lock_request(request_id)
    _require_pending(request)
    _require_decider(actor, request)

    target = request.target_user
    if not target.is_active:
        raise InvalidState("TARGET_INACTIVE", "حساب الموظف غير نشط. فعّله أولاً.")
    now = timezone.now()
    if request.ends_at is not None and request.ends_at <= now:
        raise InvalidState("GRANT_REQUEST_EXPIRED", "انقضى تاريخ انتهاء التكليف المطلوب.")

    if request.role in SINGLE_HOLDER_ROLES:
        _close_expired_holders(request.role)
        holder = (
            RoleAssignment.objects.filter(role=request.role, revoked_at__isnull=True)
            .select_related("user")
            .first()
        )
        if holder is not None:
            raise Conflict(
                "OFFICE_MANAGER_EXISTS",
                f"يشغل {holder.user.full_name} دور «{_role_label(request.role)}» حالياً. "
                "أنهِ تكليفه أولاً.",
                holder_id=holder.user_id,
            )

    try:
        with transaction.atomic():
            assignment = RoleAssignment.objects.create(
                user=target,
                role=request.role,
                department=request.department,
                starts_at=now,
                ends_at=request.ends_at,
                grant=request,
            )
    except IntegrityError:
        # Lost a race with another approval for the same role and scope.
        raise Conflict(
            "ASSIGNMENT_CONFLICT",
            "يوجد تكليف قائم يتعارض مع هذا الطلب. حدّث الصفحة وراجع التكليفات.",
        ) from None

    request.status = RoleGrantRequest.Status.APPROVED
    request.decided_by = actor
    request.decided_at = now
    request.save(update_fields=["status", "decided_by", "decided_at"])

    record(
        actor=actor,
        action="access.grant_approved",
        target=assignment,
        summary=f"اعتماد منح دور «{_role_label(request.role)}» للموظف {target.full_name}",
        data={"request_id": request.pk, "role": request.role},
    )
    return assignment


@transaction.atomic
def reject_grant(*, actor: User, request_id: int, note: str) -> RoleGrantRequest:
    note = note.strip()
    if not note:
        raise InvalidInput("NOTE_REQUIRED", "اكتب سبب الرفض.")
    request = _lock_request(request_id)
    _require_pending(request)
    _require_decider(actor, request)

    request.status = RoleGrantRequest.Status.REJECTED
    request.decided_by = actor
    request.decided_at = timezone.now()
    request.decision_note = note
    request.save(update_fields=["status", "decided_by", "decided_at", "decision_note"])

    record(
        actor=actor,
        action="access.grant_rejected",
        target=request,
        summary=f"رفض منح دور «{_role_label(request.role)}» للموظف {request.target_user.full_name}",
        data={"note": note},
    )
    return request


@transaction.atomic
def cancel_grant(*, actor: User, request_id: int) -> RoleGrantRequest:
    request = _lock_request(request_id)
    _require_pending(request)
    if actor.pk != request.requested_by_id and not policy.has_role(actor, Role.SYSTEM_ADMIN):
        raise NotAllowed("CANNOT_CANCEL_GRANT", "يلغي الطلبَ صاحبُه أو مدير النظام.")

    request.status = RoleGrantRequest.Status.CANCELLED
    request.decided_by = actor
    request.decided_at = timezone.now()
    request.save(update_fields=["status", "decided_by", "decided_at"])

    record(
        actor=actor,
        action="access.grant_cancelled",
        target=request,
        summary=f"إلغاء طلب منح دور «{_role_label(request.role)}»",
    )
    return request


@transaction.atomic
def revoke_assignment(*, actor: User, assignment_id: int, reason: str) -> RoleAssignment:
    reason = reason.strip()
    if not reason:
        raise InvalidInput("REASON_REQUIRED", "اكتب سبب إنهاء التكليف.")
    try:
        assignment = (
            RoleAssignment.objects.select_for_update().select_related("user").get(pk=assignment_id)
        )
    except RoleAssignment.DoesNotExist:
        raise InvalidState("ASSIGNMENT_NOT_FOUND", "التكليف غير موجود.") from None
    if assignment.revoked_at is not None:
        raise InvalidState("ASSIGNMENT_ALREADY_ENDED", "سبق إنهاء هذا التكليف.")
    if not actor.is_active or not policy.can_revoke(actor, assignment.role):
        raise NotAllowed(
            "CANNOT_REVOKE",
            f"لا تملك صلاحية إنهاء تكليف بدور «{_role_label(assignment.role)}».",
            role=assignment.role,
        )

    if assignment.role in ESSENTIAL_ROLES:
        # Lock every open holder so two revocations cannot each believe another remains.
        open_holders = list(
            RoleAssignment.objects.select_for_update()
            .filter(role=assignment.role, revoked_at__isnull=True)
            .values_list("pk", flat=True)
        )
        still_active = RoleAssignment.objects.active().filter(pk__in=open_holders)
        if not still_active.exclude(pk=assignment.pk).exists():
            raise Conflict(
                "LAST_ESSENTIAL_HOLDER",
                f"لا يُنهى آخر تكليف بدور «{_role_label(assignment.role)}». "
                "امنح الدور لشخص آخر أولاً.",
                role=assignment.role,
            )

    assignment.revoked_at = timezone.now()
    assignment.revoked_by = actor
    assignment.revoke_reason = reason
    assignment.save(update_fields=["revoked_at", "revoked_by", "revoke_reason"])

    record(
        actor=actor,
        action="access.assignment_revoked",
        target=assignment,
        summary=(f"إنهاء تكليف {assignment.user.full_name} بدور «{_role_label(assignment.role)}»"),
        data={"reason": reason},
    )
    return assignment
