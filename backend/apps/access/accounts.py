"""Commands for the life of a staff account: creation, suspension, and the password.

No one sets another person's password. The administrator issues a one-time
code; the employee uses it to choose their own. The code is never stored or
written to the audit log.
"""

from django.contrib.auth.password_validation import validate_password
from django.contrib.auth.tokens import default_token_generator
from django.core.exceptions import ValidationError
from django.db import transaction
from django.db.models import Q
from django.utils import timezone

from apps.access import policy
from apps.access.models import Role, RoleAssignment
from apps.access.services import ESSENTIAL_ROLES
from apps.audit.services import record
from apps.identity import mfa, sessions
from apps.identity import services as identity
from apps.identity.models import SessionPolicy, User
from apps.kernel.errors import Conflict, InvalidInput, InvalidState, NotAllowed, Unauthenticated


def _require_admin(actor: User) -> None:
    if not actor.is_active or not policy.has_role(actor, Role.SYSTEM_ADMIN):
        raise NotAllowed("ADMIN_REQUIRED", "إدارة الحسابات لمدير النظام.")


def _refuse_essential(user: User) -> None:
    """One administrator does not reset an account the system rests on.

    Whoever sets the role approver's password and second factor signs in as the
    approver and approves what they asked for themselves; the same holds for a second
    administrator. Such an account is reset on the server (`manage.py
    account_setup_code`), or after its role is withdrawn, and then the role comes back
    only through a request someone else approves. A role that has not started yet
    counts: it would start on an account already taken.
    """
    held = (
        RoleAssignment.objects.filter(user=user, role__in=ESSENTIAL_ROLES, revoked_at__isnull=True)
        .filter(Q(ends_at__isnull=True) | Q(ends_at__gt=timezone.now()))
        .order_by("pk")
        .first()
    )
    if held is not None:
        raise Conflict(
            "ESSENTIAL_ACCOUNT",
            f"هذا الحساب يحمل دور «{Role(held.role).label}». لا يعيد ضبطه مدير نظام وحده: "
            "أنهِ تكليفه أولاً ثم يُمنح الدور بطلب يعتمده شخص آخر، أو يُصدر الرمز من الخادم.",
            role=held.role,
        )


def _lock_account(user_id: int) -> User:
    try:
        return User.objects.select_for_update().get(pk=user_id)
    except User.DoesNotExist:
        raise InvalidState("ACCOUNT_NOT_FOUND", "الحساب غير موجود.") from None


def _checked_password(password: str, user: User) -> str:
    try:
        validate_password(password, user)
    except ValidationError as error:
        raise InvalidInput(
            "WEAK_PASSWORD", " ".join(str(message) for message in error.messages)
        ) from None
    return password


@transaction.atomic
def create_account(*, actor: User, email: str, full_name: str) -> User:
    _require_admin(actor)
    email = email.strip().lower()
    if User.objects.filter(email=email).exists():
        raise Conflict(
            "EMAIL_TAKEN", "يوجد حساب بهذا البريد. افتح الحساب القائم أو اكتب بريداً آخر."
        )
    try:
        # No password: the employee chooses one with a setup code.
        user = User.objects.create_user(email=email, full_name=full_name, password=None)
    except ValueError:
        raise InvalidInput("FULL_NAME_REQUIRED", "اكتب الاسم الكامل للموظف.") from None
    except ValidationError as error:
        raise InvalidInput(
            "INVALID_ACCOUNT", " ".join(str(message) for message in error.messages)
        ) from None
    record(
        actor=actor,
        action="access.account_created",
        target=user,
        summary=f"إنشاء حساب {user.full_name}",
        data={"email": email},
    )
    return user


@transaction.atomic
def deactivate_account(*, actor: User, user_id: int, reason: str) -> User:
    reason = reason.strip()
    if not reason:
        raise InvalidInput("REASON_REQUIRED", "اكتب سبب تعطيل الحساب.")
    _require_admin(actor)
    if actor.pk == user_id:
        raise NotAllowed("SELF_DEACTIVATION", "لا تعطّل حسابك بنفسك. يعطّله مدير نظام آخر.")
    user = _lock_account(user_id)
    if not user.is_active:
        raise InvalidState("ACCOUNT_ALREADY_INACTIVE", "الحساب معطَّل من قبل.")

    for role in sorted(ESSENTIAL_ROLES):
        holders = list(
            RoleAssignment.objects.select_for_update()
            .filter(role=role, revoked_at__isnull=True)
            .order_by("pk")
            .values_list("pk", flat=True)
        )
        active = RoleAssignment.objects.active().filter(pk__in=holders)
        if active.filter(user=user).exists() and not active.exclude(user=user).exists():
            raise Conflict(
                "LAST_ESSENTIAL_HOLDER",
                f"هذا آخر حساب نشط بدور «{Role(role).label}». امنح الدور لشخص آخر أولاً.",
                role=role,
            )

    user.is_active = False
    user.save(update_fields=["is_active"])
    identity.end_sessions(user)
    record(
        actor=actor,
        action="access.account_deactivated",
        target=user,
        summary=f"تعطيل حساب {user.full_name}",
        data={"reason": reason},
    )
    return user


@transaction.atomic
def activate_account(*, actor: User, user_id: int) -> User:
    _require_admin(actor)
    user = _lock_account(user_id)
    if user.is_active:
        raise InvalidState("ACCOUNT_ALREADY_ACTIVE", "الحساب نشط.")
    user.is_active = True
    user.save(update_fields=["is_active"])
    record(
        actor=actor,
        action="access.account_activated",
        target=user,
        summary=f"إعادة تفعيل حساب {user.full_name}",
    )
    return user


@transaction.atomic
def issue_password_setup_code(*, actor: User, user_id: int) -> str:
    """A one-time code the employee uses to choose a password. Valid for a limited time."""
    _require_admin(actor)
    if actor.pk == user_id:
        raise NotAllowed("SELF_PASSWORD_SETUP", "لا تُصدر رمزاً لنفسك. غيّر كلمة مرورك من حسابك.")
    user = _lock_account(user_id)
    if not user.is_active:
        raise InvalidState("ACCOUNT_INACTIVE", "الحساب معطَّل. فعّله أولاً.")
    _refuse_essential(user)
    code = default_token_generator.make_token(user)
    record(
        actor=actor,
        action="access.password_setup_issued",
        target=user,
        summary=f"إصدار رمز وضع كلمة المرور للموظف {user.full_name}",
    )
    return code


def _invalid_code() -> Unauthenticated:
    return Unauthenticated(
        "INVALID_SETUP_CODE", "الرمز غير صحيح أو انتهت صلاحيته. اطلب رمزاً جديداً من مدير النظام."
    )


@transaction.atomic
def set_password_with_code(*, email: str, code: str, password: str) -> User:
    """Choose a password with a setup code. The code stops working once used."""
    user = User.objects.select_for_update().filter(email=email.strip().lower()).first()
    if user is None or not user.is_active:
        raise _invalid_code()
    if not default_token_generator.check_token(user, code):
        raise _invalid_code()
    user.set_password(_checked_password(password, user))
    user.save(update_fields=["password"])
    record(
        actor=user,
        action="access.password_set_with_code",
        target=user,
        summary=f"وضع {user.full_name} كلمة مروره برمز",
    )
    return user


@transaction.atomic
def change_own_password(*, actor: User, current_password: str, new_password: str) -> User:
    """Change one's own password. Every session opened before the change ends."""
    user = _lock_account(actor.pk)
    if not user.is_active or not user.check_password(current_password):
        raise NotAllowed("WRONG_CURRENT_PASSWORD", "كلمة المرور الحالية غير صحيحة. أعد كتابتها.")
    if current_password == new_password:
        raise InvalidInput("SAME_PASSWORD", "اختر كلمة مرور مختلفة عن الحالية.")
    user.set_password(_checked_password(new_password, user))
    user.save(update_fields=["password"])
    record(
        actor=user,
        action="access.password_changed",
        target=user,
        summary=f"غيّر {user.full_name} كلمة مروره",
    )
    return user


@transaction.atomic
def reset_second_factor(*, actor: User, user_id: int, reason: str) -> User:
    """Remove a lost second factor so the employee can set up a new one."""
    reason = reason.strip()
    if not reason:
        raise InvalidInput("REASON_REQUIRED", "اكتب سبب إعادة ضبط المصادقة الثنائية.")
    _require_admin(actor)
    if actor.pk == user_id:
        raise NotAllowed("SELF_MFA_RESET", "لا تُعد ضبط مصادقتك بنفسك. يعيدها مدير نظام آخر.")
    user = _lock_account(user_id)
    _refuse_essential(user)
    if not mfa.is_enabled(user):
        raise InvalidState("MFA_NOT_ENABLED", "المصادقة الثنائية غير مفعّلة على هذا الحساب.")
    mfa.remove(user)
    record(
        actor=actor,
        action="access.mfa_reset",
        target=user,
        summary=f"إعادة ضبط المصادقة الثنائية للموظف {user.full_name}",
        data={"reason": reason},
    )
    return user


@transaction.atomic
def issue_setup_code_on_server(
    *, email: str, reason: str, operator: str, reset_second_factor: bool = False
) -> str:
    """A setup code issued by whoever holds the server, for the accounts no one inside can reset.

    The first two accounts start without a password, and a lone administrator who loses
    theirs has no one to ask. There is no signed-in actor: the trace names the server
    account that ran the command, and why.
    """
    reason = reason.strip()
    if not reason:
        raise InvalidInput("REASON_REQUIRED", "اكتب سبب إصدار الرمز من الخادم.")
    user = User.objects.select_for_update().filter(email=email.strip().lower()).first()
    if user is None:
        raise InvalidState("ACCOUNT_NOT_FOUND", "لا حساب بهذا البريد.")
    if not user.is_active:
        raise InvalidState("ACCOUNT_INACTIVE", "الحساب معطَّل. فعّله أولاً.")
    if reset_second_factor and mfa.is_enabled(user):
        mfa.remove(user)
        record(
            actor=None,
            action="access.mfa_reset_on_server",
            target=user,
            summary=f"إعادة ضبط المصادقة الثنائية للموظف {user.full_name} من الخادم",
            data={"reason": reason, "operator": operator},
        )
    code = default_token_generator.make_token(user)
    record(
        actor=None,
        action="access.password_setup_issued_on_server",
        target=user,
        summary=f"إصدار رمز وضع كلمة المرور للموظف {user.full_name} من الخادم",
        data={"reason": reason, "operator": operator},
    )
    return code


def set_session_policy(*, actor: User, idle_lock_minutes: int, session_hours: int) -> SessionPolicy:
    """The college's idle lock and session length: the system admin's to keep."""
    _require_admin(actor)
    return sessions.set_policy(
        actor, idle_lock_minutes=idle_lock_minutes, session_hours=session_hours
    )
