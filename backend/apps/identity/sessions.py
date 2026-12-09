"""Sessions that lock, the security PIN that unlocks them, and the devices it works on.

A session is one sign-in, followed across every renewal of its refresh token by the `sid`
claim. The server holds its state: a locked session renews nothing, so skipping the lock
screen in the browser reaches no data. It unlocks with the account password anywhere, or
with the security PIN on a device its owner chose to trust when signing in. A PIN never
opens a session by itself: when the session has ended, only the full sign-in does.
"""

import re
import uuid
from datetime import timedelta
from typing import Any

from django.contrib.auth.hashers import check_password, make_password
from django.db import transaction
from django.http import HttpRequest
from django.utils import timezone
from rest_framework.throttling import BaseThrottle
from rest_framework_simplejwt.tokens import RefreshToken

from apps.identity.models import (
    AccountSession,
    LoginAttempt,
    SecurityPin,
    SessionPolicy,
    TrustedDevice,
    User,
)
from apps.identity.signals import security_event
from apps.kernel.errors import DomainError, InvalidInput, Locked, RateLimited, Unauthenticated

SID_CLAIM = "sid"
NO_ROW = uuid.UUID(int=0)
PIN_LENGTHS = (6, 8)
# After this many wrong PINs the session takes the password only.
MAX_PIN_FAILURES = 5


def session_expired() -> Unauthenticated:
    return Unauthenticated("SESSION_EXPIRED", "انتهت الجلسة. سجّل الدخول من جديد.")


def device_label(request: HttpRequest) -> str:
    """A name the owner will recognise in their list: the browser and the system."""
    agent = request.META.get("HTTP_USER_AGENT", "")
    browser = next(
        (
            name
            for pattern, name in (
                ("Edg/", "Edge"),
                ("CriOS", "Chrome"),
                ("FxiOS", "Firefox"),
                ("Firefox/", "Firefox"),
                ("Chrome/", "Chrome"),
                ("Safari/", "Safari"),
            )
            if pattern in agent
        ),
        "متصفح",
    )
    system = next(
        (
            name
            for pattern, name in (
                ("iPhone", "iPhone"),
                ("iPad", "iPad"),
                ("Android", "Android"),
                ("Windows", "Windows"),
                ("Mac OS X", "Mac"),
                ("Linux", "Linux"),
            )
            if pattern in agent
        ),
        "جهاز",
    )
    return f"{browser} على {system}"


def live_device(user: User, raw_id: str | None) -> TrustedDevice | None:
    """The device a cookie names, if it is this account's and still trusted."""
    if not raw_id:
        return None
    try:
        device_id = uuid.UUID(raw_id)
    except ValueError:
        return None
    return TrustedDevice.objects.filter(id=device_id, user=user, revoked_at=None).first()


def open_session(
    user: User,
    *,
    request: HttpRequest,
    device_cookie: str | None = None,
    trust: bool = False,
) -> tuple[RefreshToken, AccountSession]:
    """Start a session after a full sign-in, on the device it came from.

    A device this account already trusts stays trusted. A new one is trusted only when its
    owner asked, on a device of their own: nothing is trusted by default.
    """
    device = live_device(user, device_cookie)
    if device is not None:
        device.last_used_at = timezone.now()
        device.save(update_fields=["last_used_at"])
    elif trust:
        device = TrustedDevice.objects.create(user=user, label=device_label(request))
        security_event.send(
            sender=User,
            user=user,
            action="auth.device_trusted",
            summary=f"وثق {user.full_name} بجهاز: {device.label}",
        )
    session = AccountSession.objects.create(user=user, device=device)
    return token_for(session), session


def continue_session(user: User, sid: Any, *, request: HttpRequest) -> RefreshToken:
    """A fresh session on the same device after the password changed and ended all others."""
    old = AccountSession.objects.filter(id=as_uuid(sid), user=user).first() if sid else None
    end_all(user)
    refresh, _ = open_session(
        user,
        request=request,
        device_cookie=str(old.device_id) if old is not None and old.device_id else None,
    )
    return refresh


def token_for(session: AccountSession) -> RefreshToken:
    refresh = RefreshToken.for_user(session.user)
    refresh[SID_CLAIM] = str(session.id)
    return refresh


def as_uuid(value: Any) -> uuid.UUID:
    """A session or device identifier; anything malformed names no row."""
    try:
        return uuid.UUID(str(value))
    except ValueError:
        return NO_ROW


def pin_available(session: AccountSession) -> bool:
    device = session.device
    return (
        device is not None
        and device.revoked_at is None
        and session.pin_failures < MAX_PIN_FAILURES
        and SecurityPin.objects.filter(user_id=session.user_id).exists()
    )


def locked_state(session: AccountSession) -> dict[str, Any]:
    """What the lock screen needs: whose session it is, and how it may be opened."""
    pin = SecurityPin.objects.filter(user_id=session.user_id).first()
    return {
        "full_name": session.user.full_name,
        "email": session.user.email,
        "pin_available": pin_available(session),
        "pin_length": pin.length if pin is not None else None,
    }


def live_session(user: User, sid: Any, *, allow_locked: bool = False) -> AccountSession:
    """The session a token belongs to, refused when it ended, ran out or is locked."""
    session_id = as_uuid(sid) if sid else None
    session = (
        AccountSession.objects.select_related("user", "device")
        .filter(id=session_id, user=user, ended_at=None)
        .first()
        if session_id
        else None
    )
    if session is None:
        raise session_expired()
    hours = SessionPolicy.current().session_hours
    if session.started_at + timedelta(hours=hours) <= timezone.now():
        end(session)
        raise session_expired()
    if session.locked_at is not None and not allow_locked:
        raise Locked("SESSION_LOCKED", "الشاشة مقفلة. افتحها للمتابعة.", **locked_state(session))
    return session


def end(session: AccountSession) -> None:
    if session.ended_at is None:
        session.ended_at = timezone.now()
        session.save(update_fields=["ended_at"])


def end_all(user: User) -> None:
    AccountSession.objects.filter(user=user, ended_at=None).update(ended_at=timezone.now())


def lock(user: User, sid: Any) -> None:
    """Lock the session, in every tab at once. Locking twice is not an error."""
    session_id = as_uuid(sid) if sid else None
    if session_id is None:
        return
    AccountSession.objects.filter(id=session_id, user=user, ended_at=None, locked_at=None).update(
        locked_at=timezone.now()
    )


def unlock(
    session: AccountSession,
    *,
    request: HttpRequest,
    pin: str | None = None,
    password: str | None = None,
) -> None:
    """Open a locked session with the PIN on a trusted device, or with the password.

    A wrong secret is written down before it is refused: the count and the wait must
    survive the refusal, or a guesser would never be slowed.
    """
    refusal = _try_unlock(session, request=request, pin=pin, password=password)
    if refusal is not None:
        raise refusal


@transaction.atomic
def _try_unlock(
    session: AccountSession,
    *,
    request: HttpRequest,
    pin: str | None,
    password: str | None,
) -> DomainError | None:
    session = AccountSession.objects.select_for_update().get(pk=session.pk)
    user = session.user
    now = timezone.now()
    if pin:
        if not pin_available(session):
            return InvalidInput("PIN_NOT_AVAILABLE", "رمز الأمان غير متاح هنا. استعمل كلمة المرور.")
        if session.pin_retry_at is not None and session.pin_retry_at > now:
            wait = int((session.pin_retry_at - now).total_seconds()) + 1
            return RateLimited("PIN_WAIT", f"انتظر {wait} ثانية ثم أعد المحاولة.", wait=wait)
        stored = SecurityPin.objects.get(user=user)
        if not check_password(pin, stored.pin_hash):
            session.pin_failures += 1
            session.pin_retry_at = now + timedelta(seconds=2**session.pin_failures)
            session.save(update_fields=["pin_failures", "pin_retry_at"])
            left = MAX_PIN_FAILURES - session.pin_failures
            if left <= 0:
                return Unauthenticated(
                    "PIN_EXHAUSTED", "أخطأت الرمز مرات كثيرة. افتح الشاشة بكلمة المرور."
                )
            return Unauthenticated(
                "INVALID_PIN", f"رمز الأمان غير صحيح. بقيت {left} محاولات.", left=left
            )
    elif password:
        from apps.identity.services import MAX_FAILED_ATTEMPTS, recent_failures

        ip_address = BaseThrottle().get_ident(request) or None  # type: ignore[arg-type]
        if recent_failures(user.email) >= MAX_FAILED_ATTEMPTS:
            return RateLimited(
                "TOO_MANY_LOGIN_ATTEMPTS",
                "محاولات فاشلة كثيرة. انتظر ربع ساعة ثم أعد المحاولة.",
            )
        if not user.check_password(password):
            LoginAttempt.objects.create(email=user.email, succeeded=False, ip_address=ip_address)
            return Unauthenticated("INVALID_PASSWORD", "كلمة المرور غير صحيحة.")
        LoginAttempt.objects.create(email=user.email, succeeded=True, ip_address=ip_address)
    else:
        return InvalidInput("UNLOCK_SECRET_REQUIRED", "أدخل رمز الأمان أو كلمة المرور.")
    session.locked_at = None
    session.pin_failures = 0
    session.pin_retry_at = None
    session.save(update_fields=["locked_at", "pin_failures", "pin_retry_at"])
    return None


_RUNS = ("0123456789", "9876543210")


def weak(pin: str) -> bool:
    """All one digit, or a straight run up or down: the first guesses anyone tries."""
    return len(set(pin)) == 1 or any(pin in run for run in _RUNS)


def _check_password(user: User, password: str) -> None:
    if not user.check_password(password):
        raise Unauthenticated("INVALID_PASSWORD", "كلمة المرور غير صحيحة.")


@transaction.atomic
def set_pin(user: User, *, password: str, pin: str) -> SecurityPin:
    """Choose or change the PIN. The password proves it is the owner at the keyboard."""
    _check_password(user, password)
    if not re.fullmatch(r"\d+", pin) or len(pin) not in PIN_LENGTHS:
        raise InvalidInput("PIN_FORMAT", "رمز الأمان ستة أرقام أو ثمانية.")
    if weak(pin):
        raise InvalidInput(
            "PIN_TOO_SIMPLE",
            "اختر رمزاً لا يسهل تخمينه: لا أرقام متكررة ولا متسلسلة.",
        )
    existed = SecurityPin.objects.filter(user=user).exists()
    stored, _ = SecurityPin.objects.update_or_create(
        user=user,
        defaults={"pin_hash": make_password(pin), "length": len(pin), "updated_at": timezone.now()},
    )
    # A new PIN starts with a clean count everywhere.
    AccountSession.objects.filter(user=user, ended_at=None).update(
        pin_failures=0, pin_retry_at=None
    )
    security_event.send(
        sender=User,
        user=user,
        action="auth.pin_changed" if existed else "auth.pin_set",
        summary=f"{'غيّر' if existed else 'اختار'} {user.full_name} رمز الأمان",
    )
    return stored


@transaction.atomic
def remove_pin(user: User, *, password: str) -> None:
    _check_password(user, password)
    deleted, _ = SecurityPin.objects.filter(user=user).delete()
    if deleted:
        security_event.send(
            sender=User,
            user=user,
            action="auth.pin_removed",
            summary=f"ألغى {user.full_name} رمز الأمان",
        )


def revoke_device(user: User, device_id: uuid.UUID) -> TrustedDevice:
    """The device stops being trusted: its sessions unlock with the password only."""
    device = TrustedDevice.objects.filter(id=device_id, user=user).first()
    if device is None:
        raise InvalidInput("DEVICE_NOT_FOUND", "لا يوجد جهاز بهذا المعرّف في حسابك.")
    if device.revoked_at is None:
        device.revoked_at = timezone.now()
        device.save(update_fields=["revoked_at"])
        security_event.send(
            sender=User,
            user=user,
            action="auth.device_revoked",
            summary=f"ألغى {user.full_name} الثقة بجهاز: {device.label}",
        )
    return device


def set_policy(actor: User, *, idle_lock_minutes: int, session_hours: int) -> SessionPolicy:
    policy = SessionPolicy.current()
    policy.idle_lock_minutes = idle_lock_minutes
    policy.session_hours = session_hours
    policy.updated_at = timezone.now()
    policy.save()
    security_event.send(
        sender=User,
        user=actor,
        action="auth.session_policy_changed",
        summary=(
            f"ضبط {actor.full_name} قفل الشاشة على {idle_lock_minutes} دقيقة"
            f" والجلسة على {session_hours} ساعة"
        ),
    )
    return policy
