"""HTTP for staff accounts and their passwords."""

from typing import Any

from django.conf import settings
from django.db.models import Exists, OuterRef, Q, QuerySet
from django_otp.plugins.otp_totp.models import TOTPDevice
from drf_spectacular.utils import OpenApiParameter, extend_schema, extend_schema_field
from rest_framework import generics, serializers, status
from rest_framework.permissions import AllowAny
from rest_framework.request import Request
from rest_framework.response import Response
from rest_framework.throttling import ScopedRateThrottle
from rest_framework.views import APIView

from apps.access import accounts, policy
from apps.identity import mfa, sessions
from apps.identity.api import SessionSerializer, current_user, session_id, session_response
from apps.identity.models import SessionPolicy, User
from apps.kernel.api import ErrorSerializer
from apps.kernel.errors import NotAllowed
from apps.kernel.letters import by_name

ERRORS = {
    400: ErrorSerializer,
    401: ErrorSerializer,
    403: ErrorSerializer,
    409: ErrorSerializer,
}


class StaffAccountSerializer(serializers.ModelSerializer[User]):
    has_password = serializers.BooleanField(source="has_usable_password", read_only=True)
    mfa_enabled = serializers.SerializerMethodField()

    class Meta:
        model = User
        fields = (
            "id",
            "email",
            "full_name",
            "is_active",
            "has_password",
            "mfa_enabled",
            "last_login",
        )

    @extend_schema_field(serializers.BooleanField())
    def get_mfa_enabled(self, account: User) -> bool:
        # Lists annotate the flag once; single accounts ask directly.
        annotated = getattr(account, "has_second_factor", None)
        return mfa.is_enabled(account) if annotated is None else bool(annotated)


class ResetSecondFactorSerializer(serializers.Serializer[Any]):
    reason = serializers.CharField(max_length=300)


class AccountCreateSerializer(serializers.Serializer[Any]):
    email = serializers.EmailField()
    full_name = serializers.CharField(max_length=150)


class DeactivateSerializer(serializers.Serializer[Any]):
    reason = serializers.CharField(max_length=300)


class SetupCodeSerializer(serializers.Serializer[Any]):
    code = serializers.CharField(help_text="يُعرض مرة واحدة ويُسلَّم للموظف.")
    valid_for_hours = serializers.IntegerField()


class SetPasswordSerializer(serializers.Serializer[Any]):
    email = serializers.EmailField()
    code = serializers.CharField()
    password = serializers.CharField(trim_whitespace=False, write_only=True)


class ChangePasswordSerializer(serializers.Serializer[Any]):
    current_password = serializers.CharField(trim_whitespace=False, write_only=True)
    new_password = serializers.CharField(trim_whitespace=False, write_only=True)


class AccountListCreateView(generics.ListAPIView[User]):
    serializer_class = StaffAccountSerializer

    def get_queryset(self) -> QuerySet[User]:
        if not policy.can_browse_accounts(current_user(self.request)):
            raise NotAllowed("CANNOT_BROWSE_ACCOUNTS", "قائمة الحسابات لمن يدير الأدوار.")
        accounts_found = (
            policy.accounts_for(current_user(self.request))
            .annotate(
                has_second_factor=Exists(
                    TOTPDevice.objects.filter(user=OuterRef("pk"), confirmed=True)
                )
            )
            .order_by(*by_name("full_name"), "id")
        )
        term = (self.request.query_params.get("search") or "").strip()
        if term:
            accounts_found = accounts_found.filter(
                Q(full_name__icontains=term) | Q(email__icontains=term)
            )
        return accounts_found

    @extend_schema(
        operation_id="accounts_list",
        parameters=[OpenApiParameter("search", str, description="جزء من الاسم أو البريد")],
    )
    def get(self, request: Request, *args: Any, **kwargs: Any) -> Response:
        return super().get(request, *args, **kwargs)

    @extend_schema(
        operation_id="accounts_create",
        request=AccountCreateSerializer,
        responses={201: StaffAccountSerializer, **ERRORS},
    )
    def post(self, request: Request) -> Response:
        serializer = AccountCreateSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        user = accounts.create_account(actor=current_user(request), **serializer.validated_data)
        return Response(StaffAccountSerializer(user).data, status=status.HTTP_201_CREATED)


class AccountDetailView(generics.RetrieveAPIView[User]):
    serializer_class = StaffAccountSerializer

    def get_queryset(self) -> QuerySet[User]:
        if not policy.can_browse_accounts(current_user(self.request)):
            raise NotAllowed("CANNOT_BROWSE_ACCOUNTS", "قائمة الحسابات لمن يدير الأدوار.")
        return policy.accounts_for(current_user(self.request))

    @extend_schema(
        operation_id="accounts_retrieve",
        responses={200: StaffAccountSerializer, 403: ErrorSerializer, 404: ErrorSerializer},
    )
    def get(self, request: Request, *args: Any, **kwargs: Any) -> Response:
        return super().get(request, *args, **kwargs)


class AccountDeactivateView(APIView):
    @extend_schema(
        operation_id="accounts_deactivate",
        request=DeactivateSerializer,
        responses={200: StaffAccountSerializer, **ERRORS},
    )
    def post(self, request: Request, pk: int) -> Response:
        serializer = DeactivateSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        user = accounts.deactivate_account(
            actor=current_user(request), user_id=pk, reason=serializer.validated_data["reason"]
        )
        return Response(StaffAccountSerializer(user).data)


class AccountActivateView(APIView):
    @extend_schema(
        operation_id="accounts_activate",
        request=None,
        responses={200: StaffAccountSerializer, **ERRORS},
    )
    def post(self, request: Request, pk: int) -> Response:
        user = accounts.activate_account(actor=current_user(request), user_id=pk)
        return Response(StaffAccountSerializer(user).data)


class AccountPasswordSetupView(APIView):
    @extend_schema(
        operation_id="accounts_issue_password_setup",
        request=None,
        responses={200: SetupCodeSerializer, **ERRORS},
    )
    def post(self, request: Request, pk: int) -> Response:
        code = accounts.issue_password_setup_code(actor=current_user(request), user_id=pk)
        return Response({"code": code, "valid_for_hours": settings.PASSWORD_RESET_TIMEOUT // 3600})


class AccountResetSecondFactorView(APIView):
    @extend_schema(
        operation_id="accounts_reset_second_factor",
        request=ResetSecondFactorSerializer,
        responses={200: StaffAccountSerializer, **ERRORS},
    )
    def post(self, request: Request, pk: int) -> Response:
        serializer = ResetSecondFactorSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        user = accounts.reset_second_factor(
            actor=current_user(request), user_id=pk, reason=serializer.validated_data["reason"]
        )
        return Response(StaffAccountSerializer(user).data)


class SetPasswordView(APIView):
    authentication_classes = ()
    permission_classes = (AllowAny,)
    throttle_classes = (ScopedRateThrottle,)
    throttle_scope = "login"

    @extend_schema(
        operation_id="auth_set_password",
        request=SetPasswordSerializer,
        responses={204: None, 400: ErrorSerializer, 401: ErrorSerializer, 429: ErrorSerializer},
    )
    def post(self, request: Request) -> Response:
        serializer = SetPasswordSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        accounts.set_password_with_code(**serializer.validated_data)
        return Response(status=status.HTTP_204_NO_CONTENT)


class ChangePasswordView(APIView):
    mfa_exempt = True
    # Whoever finds a session left open guesses the current password no faster than one
    # signs in (F-042).
    throttle_classes = (ScopedRateThrottle,)
    throttle_scope = "login"

    @extend_schema(
        operation_id="auth_change_password",
        request=ChangePasswordSerializer,
        responses={200: SessionSerializer, 429: ErrorSerializer, **ERRORS},
    )
    def post(self, request: Request) -> Response:
        serializer = ChangePasswordSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        user = accounts.change_own_password(
            actor=current_user(request), **serializer.validated_data
        )
        # Older sessions died with the old password; this one continues on a fresh pair,
        # on the same device.
        return session_response(
            user, sessions.continue_session(user, session_id(request), request=request._request)
        )


class SessionPolicySerializer(serializers.ModelSerializer[SessionPolicy]):
    idle_lock_minutes = serializers.IntegerField(min_value=1, max_value=120)
    session_hours = serializers.IntegerField(min_value=1, max_value=24)

    class Meta:
        model = SessionPolicy
        fields = ("idle_lock_minutes", "session_hours", "updated_at")
        read_only_fields = ("updated_at",)


class SessionPolicyView(APIView):
    """The college's idle lock and session length."""

    @extend_schema(
        operation_id="session_policy",
        request=None,
        responses={200: SessionPolicySerializer, **ERRORS},
    )
    def get(self, request: Request) -> Response:
        accounts._require_admin(current_user(request))
        return Response(SessionPolicySerializer(SessionPolicy.current()).data)

    @extend_schema(
        operation_id="session_policy_set",
        request=SessionPolicySerializer,
        responses={200: SessionPolicySerializer, **ERRORS},
    )
    def put(self, request: Request) -> Response:
        serializer = SessionPolicySerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        policy_row = accounts.set_session_policy(
            actor=current_user(request), **serializer.validated_data
        )
        return Response(SessionPolicySerializer(policy_row).data)
