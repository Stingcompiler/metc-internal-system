"""Commands that change who holds which role.

Each command checks permission, checks state while holding a row lock, writes
the change and its audit row in one transaction, and either completes or
raises a DomainError.
"""

from datetime import date, datetime
from decimal import Decimal

from django.db import IntegrityError, transaction
from django.utils import timezone

from apps.access import policy
from apps.access.models import (
    DEPARTMENT_SCOPED_ROLES,
    SINGLE_HOLDER_ROLES,
    DiscountDelegation,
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
        raise NotAllowed("ACTOR_INACTIVE", "حسابك غير نشط. يعيد تفعيله مدير النظام.")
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
        raise NotAllowed("ACTOR_INACTIVE", "حسابك غير نشط. يعيد تفعيله مدير النظام.")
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
            raise InvalidState(
                "DEPARTMENT_INACTIVE", "القسم غير نشط، فلا يُمنح فيه دور. اختر قسماً نشطاً."
            )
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


def _lock_open_holders(role: str) -> list[int]:
    """Lock every open assignment of a role, always in the same order. Their ids."""
    return list(
        RoleAssignment.objects.select_for_update()
        .filter(role=role, revoked_at__isnull=True)
        .order_by("pk")
        .values_list("pk", flat=True)
    )


def _close_expired_holders(role: str) -> None:
    """An office manager whose term ran out no longer blocks the next appointment."""
    now = timezone.now()
    expired = (
        RoleAssignment.objects.select_for_update()
        .filter(role=role, revoked_at__isnull=True, ends_at__lte=now)
        .order_by("pk")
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


def _open_assignment(
    *,
    user: User,
    role: str,
    department: Department | None,
    ends_at: datetime | None,
    grant: RoleGrantRequest | None = None,
    granted_by: User | None = None,
    grant_reason: str = "",
) -> RoleAssignment:
    """Open an assignment, approved or granted directly: one office manager at a time."""
    if role in SINGLE_HOLDER_ROLES:
        _close_expired_holders(role)
        holder = (
            RoleAssignment.objects.filter(role=role, revoked_at__isnull=True)
            .select_related("user")
            .first()
        )
        if holder is not None:
            raise Conflict(
                "OFFICE_MANAGER_EXISTS",
                f"يشغل {holder.user.full_name} دور «{_role_label(role)}» حالياً. أنهِ تكليفه أولاً.",
                holder_id=holder.user_id,
            )
    try:
        with transaction.atomic():
            return RoleAssignment.objects.create(
                user=user,
                role=role,
                department=department,
                starts_at=timezone.now(),
                ends_at=ends_at,
                grant=grant,
                granted_by=granted_by,
                grant_reason=grant_reason,
            )
    except IntegrityError:
        # Lost a race with another grant for the same role and scope.
        raise Conflict(
            "ASSIGNMENT_CONFLICT",
            "يوجد تكليف قائم يتعارض مع هذا المنح. حدّث الصفحة وراجع التكليفات.",
        ) from None


def approve_grant(*, actor: User, request_id: int) -> RoleAssignment:
    """Approve a request, and keep a record of anyone who tries to approve a role for themselves.

    The refusal undoes whatever its transaction wrote, so the attempt is written after it,
    in a transaction of its own (plan §14: "the server refuses it and records the attempt").
    """
    try:
        return _approve_grant(actor=actor, request_id=request_id)
    except NotAllowed as refusal:
        if refusal.code == "SELF_APPROVAL":
            _record_self_approval(actor, request_id)
        raise


@transaction.atomic
def _record_self_approval(actor: User, request_id: int) -> None:
    request = RoleGrantRequest.objects.get(pk=request_id)
    record(
        actor=actor,
        action="access.grant_self_approval_refused",
        target=request,
        summary=f"حاول {actor.full_name} اعتماد دور «{_role_label(request.role)}» لنفسه فرُفض",
        data={"role": request.role},
    )


@transaction.atomic
def _approve_grant(*, actor: User, request_id: int) -> RoleAssignment:
    request = _lock_request(request_id)
    _require_pending(request)
    _require_decider(actor, request)

    target = request.target_user
    if not target.is_active:
        raise InvalidState("TARGET_INACTIVE", "حساب الموظف غير نشط. فعّله أولاً.")
    now = timezone.now()
    if request.ends_at is not None and request.ends_at <= now:
        raise InvalidState(
            "GRANT_REQUEST_EXPIRED",
            "انقضى تاريخ انتهاء التكليف المطلوب. ألغِ الطلب وقدِّم غيره بتاريخ لاحق.",
        )

    assignment = _open_assignment(
        user=target,
        role=request.role,
        department=request.department,
        ends_at=request.ends_at,
        grant=request,
    )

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
def grant_directly(
    *,
    actor: User,
    target_user: User,
    role: str,
    reason: str,
    department: Department | None = None,
    ends_at: datetime | None = None,
) -> RoleAssignment:
    """Grant a role at once, while FEATURE_DIRECT_GRANTS is on: no request, no approver.

    A pending request for the same employee, role and scope is the one this grant answers:
    it is cancelled, with a note saying so, so it does not wait for an approver who cannot act.
    """
    role = _validated_role(role)
    reason = reason.strip()
    if not reason:
        raise InvalidInput("REASON_REQUIRED", "اكتب سبب المنح.")
    if not actor.is_active:
        raise NotAllowed("ACTOR_INACTIVE", "حسابك غير نشط. يعيد تفعيله مدير النظام.")
    if actor.pk == target_user.pk:
        raise NotAllowed("SELF_GRANT", "لا يمنح أحد دوراً لنفسه. يمنحه شخص آخر مخوّل.")
    if not policy.can_grant_directly(actor, role):
        raise NotAllowed(
            "CANNOT_GRANT_DIRECTLY",
            f"دور «{_role_label(role)}» لا يُمنح مباشرة. قدّم طلب منح يعتمده شخص آخر.",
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
            raise InvalidState(
                "DEPARTMENT_INACTIVE", "القسم غير نشط، فلا يُمنح فيه دور. اختر قسماً نشطاً."
            )
    if ends_at is not None and ends_at <= timezone.now():
        raise InvalidInput("ENDS_IN_THE_PAST", "تاريخ انتهاء التكليف يجب أن يكون في المستقبل.")
    if (
        RoleAssignment.objects.active()
        .filter(user=target_user, role=role, department=department)
        .exists()
    ):
        raise Conflict("ALREADY_ASSIGNED", "للموظف تكليف قائم بهذا الدور والنطاق.")

    assignment = _open_assignment(
        user=target_user,
        role=role,
        department=department,
        ends_at=ends_at,
        granted_by=actor,
        grant_reason=reason,
    )

    answered = RoleGrantRequest.objects.select_for_update().filter(
        target_user=target_user,
        role=role,
        department=department,
        status=RoleGrantRequest.Status.PENDING,
    )
    for request in answered:
        request.status = RoleGrantRequest.Status.CANCELLED
        request.decided_by = actor
        request.decided_at = timezone.now()
        request.decision_note = "مُنح الدور مباشرة"
        request.save(update_fields=["status", "decided_by", "decided_at", "decision_note"])
        record(
            actor=actor,
            action="access.grant_cancelled",
            target=request,
            summary=f"إلغاء طلب منح دور «{_role_label(role)}»: مُنح مباشرة",
        )

    record(
        actor=actor,
        action="access.granted_directly",
        target=assignment,
        summary=f"منح دور «{_role_label(role)}» للموظف {target_user.full_name} مباشرة",
        data={
            "role": role,
            "department_id": department.pk if department else None,
            "reason": reason,
        },
    )
    return assignment


@transaction.atomic
def revoke_assignment(*, actor: User, assignment_id: int, reason: str) -> RoleAssignment:
    reason = reason.strip()
    if not reason:
        raise InvalidInput("REASON_REQUIRED", "اكتب سبب إنهاء التكليف.")
    role = RoleAssignment.objects.filter(pk=assignment_id).values_list("role", flat=True).first()
    open_holders: list[int] = []
    if role in ESSENTIAL_ROLES:
        # Every open holder is locked, in one order, before this assignment itself: two
        # revocations then queue here, and neither holds its own row while it waits for
        # the other's. Locked so they cannot each believe another holder remains.
        open_holders = _lock_open_holders(role)
    try:
        # The assignment alone: its user's row is left to whoever manages the account.
        assignment = (
            RoleAssignment.objects.select_for_update(of=("self",))
            .select_related("user")
            .get(pk=assignment_id)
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


# Discount delegations: academic affairs lets a registrar reduce tuition.

_PERCENT = Decimal("0.01")


@transaction.atomic
def grant_discount_delegation(
    *,
    actor: User,
    registrar_id: int,
    max_percent: Decimal,
    valid_from: date,
    valid_to: date,
    reference: str,
) -> DiscountDelegation:
    """Delegate tuition discounts to a registrar, up to a ceiling, for a period.

    It writes no financial document, so it takes no attempt key: sent twice, the
    second is refused because the first already covers those days.
    """
    if not actor.is_active or not policy.can_delegate_discounts(actor):
        raise NotAllowed(
            "ROLE_REQUIRED",
            "تفويض التخفيض تمنحه الشؤون العلمية.",
            required_roles=list(policy.DELEGATES_DISCOUNTS),
        )
    reference = reference.strip()
    if not reference:
        raise InvalidInput("REFERENCE_REQUIRED", "اكتب مرجع قرار التفويض.")
    if max_percent != max_percent.quantize(_PERCENT) or not 0 < max_percent <= 100:
        raise InvalidInput(
            "PERCENT_INVALID", "السقف نسبة أكبر من صفر وحتى 100، بخانتين عشريتين على الأكثر."
        )
    if valid_to < valid_from:
        raise InvalidInput("PERIOD_INVALID", "آخر يوم في التفويض لا يسبق أوله.")
    if valid_to < timezone.localdate():
        raise InvalidInput("PERIOD_PAST", "تفويض انتهت مدته لا يُمنح.")
    # The registrar's row is locked so two grants to one person wait on each other.
    registrar = User.objects.select_for_update().filter(pk=registrar_id).first()
    if registrar is None:
        raise InvalidState("USER_NOT_FOUND", "الموظف غير موجود.")
    if registrar.pk == actor.pk:
        raise NotAllowed("SELF_DELEGATION", "لا يفوِّض أحد نفسه.")
    if not policy.can_write_student_files(registrar):
        raise InvalidState(
            "NOT_A_REGISTRAR",
            f"{registrar.full_name} لا يحمل دور المسجل، والتخفيض لا يمنحه غيره.",
        )
    overlapping = (
        DiscountDelegation.objects.filter(registrar=registrar, revoked_at__isnull=True)
        .filter(valid_from__lte=valid_to, valid_to__gte=valid_from)
        .first()
    )
    if overlapping is not None:
        raise Conflict(
            "DELEGATION_OVERLAP",
            f"لـ{registrar.full_name} تفويض قائم من {overlapping.valid_from} إلى "
            f"{overlapping.valid_to} بسقف {overlapping.max_percent}٪. يُسحب أولاً ثم يُمنح غيره.",
            delegation_id=overlapping.pk,
        )
    delegation = DiscountDelegation.objects.create(
        registrar=registrar,
        max_percent=max_percent,
        valid_from=valid_from,
        valid_to=valid_to,
        reference=reference,
        granted_by=actor,
    )
    record(
        actor=actor,
        action="access.discount_delegated",
        target=delegation,
        summary=(
            f"فوّض {registrar.full_name} بالتخفيض حتى {max_percent}٪ من {valid_from} إلى {valid_to}"
        ),
        data={
            "registrar_id": registrar.pk,
            "max_percent": str(max_percent),
            "valid_from": valid_from.isoformat(),
            "valid_to": valid_to.isoformat(),
            "reference": reference,
        },
    )
    return delegation


@transaction.atomic
def revoke_discount_delegation(
    *, actor: User, delegation_id: int, reason: str
) -> DiscountDelegation:
    """Withdraw a delegation. Discounts granted under it stay as they were granted."""
    if not actor.is_active or not policy.can_delegate_discounts(actor):
        raise NotAllowed(
            "ROLE_REQUIRED",
            "سحب تفويض التخفيض للشؤون العلمية.",
            required_roles=list(policy.DELEGATES_DISCOUNTS),
        )
    reason = reason.strip()
    if not reason:
        raise InvalidInput("REASON_REQUIRED", "اكتب سبب سحب التفويض.")
    delegation = (
        DiscountDelegation.objects.select_for_update()
        .select_related("registrar")
        .filter(pk=delegation_id)
        .first()
    )
    if delegation is None:
        raise InvalidState("DELEGATION_NOT_FOUND", "التفويض غير موجود.")
    if delegation.revoked_at is not None:
        raise InvalidState("DELEGATION_ALREADY_REVOKED", "سبق سحب هذا التفويض.")
    delegation.revoked_at = timezone.now()
    delegation.revoked_by = actor
    delegation.revoke_reason = reason
    delegation.save(update_fields=["revoked_at", "revoked_by", "revoke_reason"])
    record(
        actor=actor,
        action="access.discount_delegation_revoked",
        target=delegation,
        summary=f"سحب تفويض التخفيض من {delegation.registrar.full_name}",
        data={"reason": reason},
    )
    return delegation
