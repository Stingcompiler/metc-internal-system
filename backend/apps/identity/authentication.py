"""Every request checks the session behind its token, not only the token's signature.

An access token lives a few minutes. Without this, a screen locked or a sign-out made in
another tab would still let a copy of the token read data until it ran out.
"""

from typing import Any

from drf_spectacular.contrib.rest_framework_simplejwt import SimpleJWTScheme
from rest_framework.request import Request
from rest_framework_simplejwt.authentication import JWTAuthentication

from apps.identity import sessions
from apps.identity.models import User


class SessionJWTAuthentication(JWTAuthentication):
    def authenticate(self, request: Request) -> Any:
        result = super().authenticate(request)
        if result is None:
            return None
        user, token = result
        sid = token.get(sessions.SID_CLAIM)
        if sid is not None and isinstance(user, User):
            # Refuses an ended, expired or locked session, as renewing it would.
            sessions.live_session(user, sid)
        return user, token


class SessionJWTScheme(SimpleJWTScheme):  # type: ignore[no-untyped-call]
    """The contract names the same bearer scheme as before: the check is behind it."""

    target_class = "apps.identity.authentication.SessionJWTAuthentication"
    name = "jwtAuth"
