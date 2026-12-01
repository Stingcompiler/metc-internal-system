"""The default gate for every endpoint."""

from typing import TYPE_CHECKING

from rest_framework.permissions import IsAuthenticated

if TYPE_CHECKING:
    # DRF loads this class while its own views module is still importing.
    from rest_framework.request import Request
    from rest_framework.views import APIView

from apps.access import policy
from apps.identity import mfa
from apps.identity.models import User
from apps.kernel.errors import NotAllowed


class SignedInWithSecondFactorWhereRequired(IsAuthenticated):
    """Signed in, and with a second factor set up when a held role demands one.

    A privileged user who has not set it up yet can sign in, read their own
    profile and set it up. Everything else is refused until they do. Views that
    stay open in that state set `mfa_exempt = True`.
    """

    def has_permission(self, request: "Request", view: "APIView") -> bool:
        if not super().has_permission(request, view):
            return False
        if getattr(view, "mfa_exempt", False):
            return True
        user = request.user
        if isinstance(user, User) and policy.mfa_required(user) and not mfa.is_enabled(user):
            raise NotAllowed(
                "MFA_SETUP_REQUIRED",
                "دورك يتطلب المصادقة الثنائية. فعّلها من حسابك للمتابعة.",
            )
        return True
