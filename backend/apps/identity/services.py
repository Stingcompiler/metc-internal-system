"""Signing in and out.

The access token lives a few minutes and travels in the Authorization header.
The refresh token lives in an HttpOnly cookie, is replaced on every use, and
the used one is blacklisted. Roles are never stored in a token: every command
reads the caller's assignments from the database.
"""

from datetime import timedelta

from django.contrib.auth import authenticate
from django.http import HttpRequest
from django.utils import timezone
from rest_framework_simplejwt.exceptions import TokenError
from rest_framework_simplejwt.settings import api_settings as jwt_settings
from rest_framework_simplejwt.tokens import RefreshToken
from rest_framework_simplejwt.utils import get_md5_hash_password

from apps.identity.models import LoginAttempt, User
from apps.kernel.errors import RateLimited, Unauthenticated

MAX_FAILED_ATTEMPTS = 5
LOCKOUT_WINDOW = timedelta(minutes=15)


def _recent_failures(email: str) -> int:
    since = timezone.now() - LOCKOUT_WINDOW
    last_success = (
        LoginAttempt.objects.filter(email=email, succeeded=True, at__gte=since)
        .order_by("-at")
        .values_list("at", flat=True)
        .first()
    )
    return LoginAttempt.objects.filter(
        email=email, succeeded=False, at__gt=last_success or since
    ).count()


def sign_in(*, email: str, password: str, request: HttpRequest) -> tuple[User, RefreshToken]:
    """Check the credentials and open a session, or refuse without saying which part was wrong."""
    email = email.strip().lower()
    ip_address = request.META.get("REMOTE_ADDR") or None

    if _recent_failures(email) >= MAX_FAILED_ATTEMPTS:
        raise RateLimited(
            "TOO_MANY_LOGIN_ATTEMPTS",
            "محاولات دخول فاشلة كثيرة. انتظر ربع ساعة ثم أعد المحاولة.",
        )

    user = authenticate(request, username=email, password=password)
    if not isinstance(user, User) or not user.is_active:
        LoginAttempt.objects.create(email=email, succeeded=False, ip_address=ip_address)
        raise Unauthenticated("INVALID_CREDENTIALS", "البريد أو كلمة المرور غير صحيحة.")

    LoginAttempt.objects.create(email=email, succeeded=True, ip_address=ip_address)
    user.last_login = timezone.now()
    user.save(update_fields=["last_login"])
    return user, RefreshToken.for_user(user)


def _session_expired() -> Unauthenticated:
    return Unauthenticated("SESSION_EXPIRED", "انتهت الجلسة. سجّل الدخول من جديد.")


def rotate_session(raw_refresh: str | None) -> tuple[User, RefreshToken]:
    """Exchange a refresh token for a new one. The old one stops working at once."""
    if not raw_refresh:
        raise _session_expired()
    try:
        old = RefreshToken(raw_refresh)  # type: ignore[arg-type]
    except TokenError:
        raise _session_expired() from None

    user = User.objects.filter(pk=old.get(jwt_settings.USER_ID_CLAIM)).first()
    if user is None or not user.is_active:
        raise _session_expired()
    # A password change ends every session opened before it.
    if old.get(jwt_settings.REVOKE_TOKEN_CLAIM) != get_md5_hash_password(user.password):
        raise _session_expired()

    old.blacklist()
    return user, RefreshToken.for_user(user)


def sign_out(raw_refresh: str | None) -> None:
    """Blacklist the refresh token. Signing out twice is not an error."""
    if not raw_refresh:
        return
    try:
        RefreshToken(raw_refresh).blacklist()  # type: ignore[arg-type]
    except TokenError:
        return
