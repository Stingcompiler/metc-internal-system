"""Signing in and out.

The access token lives a few minutes and travels in the Authorization header.
The refresh token lives in an HttpOnly cookie, is replaced on every use, and
the used one is blacklisted. Roles are never stored in a token: every command
reads the caller's assignments from the database.
"""

from datetime import timedelta

from django.conf import settings
from django.contrib.auth import authenticate
from django.http import HttpRequest
from django.utils import timezone
from rest_framework.throttling import BaseThrottle
from rest_framework_simplejwt.exceptions import TokenError
from rest_framework_simplejwt.settings import api_settings as jwt_settings
from rest_framework_simplejwt.token_blacklist.models import BlacklistedToken, OutstandingToken
from rest_framework_simplejwt.tokens import RefreshToken, Token, UntypedToken
from rest_framework_simplejwt.utils import get_md5_hash_password

from apps.identity import mfa
from apps.identity.models import LoginAttempt, RotatedRefreshToken, User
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


def sign_in(
    *, email: str, password: str, request: HttpRequest, otp: str | None = None
) -> tuple[User, RefreshToken]:
    """Check the credentials and open a session, or refuse without saying which part was wrong."""
    email = email.strip().lower()
    # The address the throttle counts by: what the proxy saw, not what the client claims.
    ip_address = BaseThrottle().get_ident(request) or None  # type: ignore[arg-type]

    if _recent_failures(email) >= MAX_FAILED_ATTEMPTS:
        raise RateLimited(
            "TOO_MANY_LOGIN_ATTEMPTS",
            "محاولات دخول فاشلة كثيرة. انتظر ربع ساعة ثم أعد المحاولة.",
        )

    user = authenticate(request, username=email, password=password)
    if not isinstance(user, User) or not user.is_active:
        LoginAttempt.objects.create(email=email, succeeded=False, ip_address=ip_address)
        raise Unauthenticated("INVALID_CREDENTIALS", "البريد أو كلمة المرور غير صحيحة.")

    if mfa.is_enabled(user):
        if not otp or not otp.strip():
            # The password was right; this is the second step, not a failed attempt.
            raise Unauthenticated(
                "MFA_CODE_REQUIRED", "أدخل الرمز الظاهر في تطبيق المصادقة على هاتفك."
            )
        if not mfa.verify(user, otp):
            # Wrong codes count toward the lockout, so six digits cannot be guessed.
            LoginAttempt.objects.create(email=email, succeeded=False, ip_address=ip_address)
            raise Unauthenticated(
                "INVALID_MFA_CODE", "الرمز غير صحيح أو سبق استعماله. انتظر رمزاً جديداً وأدخله."
            )

    LoginAttempt.objects.create(email=email, succeeded=True, ip_address=ip_address)
    user.last_login = timezone.now()
    user.save(update_fields=["last_login"])
    return user, RefreshToken.for_user(user)


def _session_expired() -> Unauthenticated:
    return Unauthenticated("SESSION_EXPIRED", "انتهت الجلسة. سجّل الدخول من جديد.")


def _recently_rotated(raw_refresh: str) -> Token:
    """Accept a token exchanged moments ago, whose replacement may never have arrived.

    The signature and expiry are still verified. Only the "already used" mark is
    forgiven, and only inside the grace period. Signing out ends the grace.
    """
    try:
        token = UntypedToken(raw_refresh)  # type: ignore[arg-type]
    except TokenError:
        raise _session_expired() from None
    if token.get(jwt_settings.TOKEN_TYPE_CLAIM) != RefreshToken.token_type:
        raise _session_expired()
    grace_starts = timezone.now() - timedelta(seconds=settings.REFRESH_REUSE_GRACE_SECONDS)
    in_grace = RotatedRefreshToken.objects.filter(
        jti=token.get(jwt_settings.JTI_CLAIM), rotated_at__gte=grace_starts
    ).exists()
    if not in_grace:
        raise _session_expired()
    return token


def rotate_session(raw_refresh: str | None) -> tuple[User, RefreshToken]:
    """Exchange a refresh token for a new one.

    The used token stops working, except for a short grace period that covers
    a response lost on the way back.
    """
    if not raw_refresh:
        raise _session_expired()
    current: RefreshToken | None
    try:
        current = RefreshToken(raw_refresh)  # type: ignore[arg-type]
        claims: Token = current
    except TokenError:
        current = None
        claims = _recently_rotated(raw_refresh)

    user = User.objects.filter(pk=claims.get(jwt_settings.USER_ID_CLAIM)).first()
    if user is None or not user.is_active:
        raise _session_expired()
    # A password change ends every session opened before it.
    if claims.get(jwt_settings.REVOKE_TOKEN_CLAIM) != get_md5_hash_password(user.password):
        raise _session_expired()

    if current is not None:
        current.blacklist()
        RotatedRefreshToken.objects.get_or_create(
            jti=current[jwt_settings.JTI_CLAIM], defaults={"user": user}
        )
        RotatedRefreshToken.objects.filter(
            rotated_at__lt=timezone.now() - timedelta(days=1)
        ).delete()
    return user, RefreshToken.for_user(user)


def sign_out(raw_refresh: str | None) -> None:
    """End the session. Signing out twice is not an error."""
    if not raw_refresh:
        return
    try:
        # Whatever state the token is in, a valid signature tells us whose grace to end.
        owner = UntypedToken(raw_refresh).get(jwt_settings.USER_ID_CLAIM)  # type: ignore[arg-type]
    except TokenError:
        return
    RotatedRefreshToken.objects.filter(user_id=owner).delete()
    try:
        RefreshToken(raw_refresh).blacklist()  # type: ignore[arg-type]
    except TokenError:
        return


def end_sessions(user: User) -> None:
    """End every session the account has open, for good.

    A deactivated account is refused anyway. This is what keeps its old cookies
    refused after the account is activated again.
    """
    RotatedRefreshToken.objects.filter(user=user).delete()
    BlacklistedToken.objects.bulk_create(
        [
            BlacklistedToken(token=token)
            for token in OutstandingToken.objects.filter(
                user=user, expires_at__gt=timezone.now(), blacklistedtoken__isnull=True
            )
        ],
        ignore_conflicts=True,
    )


def set_theme(user: User, theme: str) -> None:
    """The look the person chose, kept with the account so the next device opens in it.

    The value is one of `User.Theme`: the interface's serializer has refused any other,
    and the table's own constraint refuses it again.
    """
    user.ui_theme = theme
    user.save(update_fields=["ui_theme"])
