from typing import Any

from django.conf import settings
from drf_spectacular.utils import extend_schema
from rest_framework import serializers, status
from rest_framework.permissions import AllowAny, IsAuthenticated
from rest_framework.request import Request
from rest_framework.response import Response
from rest_framework.throttling import ScopedRateThrottle
from rest_framework.views import APIView
from rest_framework_simplejwt.settings import api_settings as jwt_settings
from rest_framework_simplejwt.tokens import RefreshToken

from apps.identity import mfa, services
from apps.identity.models import User
from apps.kernel.api import ErrorSerializer, error_body
from apps.kernel.errors import NotAllowed, Unauthenticated


def current_user(request: Request) -> User:
    """The signed-in employee. Views that need one are behind IsAuthenticated."""
    user = request.user
    if not isinstance(user, User):
        raise Unauthenticated("NOT_AUTHENTICATED", "سجّل الدخول للمتابعة.")
    return user


class UserBriefSerializer(serializers.ModelSerializer[User]):
    class Meta:
        model = User
        fields = ("id", "full_name")


class AccountSerializer(serializers.ModelSerializer[User]):
    class Meta:
        model = User
        fields = ("id", "email", "full_name", "ui_theme")


class LoginSerializer(serializers.Serializer[Any]):
    email = serializers.EmailField()
    password = serializers.CharField(trim_whitespace=False, write_only=True)
    otp = serializers.CharField(
        required=False,
        allow_blank=True,
        write_only=True,
        help_text="رمز تطبيق المصادقة أو رمز استرداد. يُطلب إذا أجاب الخادم بـMFA_CODE_REQUIRED.",
    )


class MfaSetupSerializer(serializers.Serializer[Any]):
    secret = serializers.CharField(help_text="يُدخل يدوياً في تطبيق المصادقة إن تعذّر مسح الرمز.")
    otpauth_uri = serializers.CharField(help_text="يُعرض رمزاً مربعاً يمسحه تطبيق المصادقة.")


class MfaConfirmSerializer(serializers.Serializer[Any]):
    code = serializers.CharField(max_length=12)


class RecoveryCodesSerializer(serializers.Serializer[Any]):
    recovery_codes = serializers.ListField(
        child=serializers.CharField(), help_text="تُعرض مرة واحدة. كل رمز يصلح مرة واحدة."
    )


class SessionSerializer(serializers.Serializer[Any]):
    access = serializers.CharField(help_text="رمز وصول قصير العمر، يُحفظ في الذاكرة فقط.")
    user = AccountSerializer()


class ThemeSerializer(serializers.ModelSerializer[User]):
    class Meta:
        model = User
        fields = ("ui_theme",)


def _set_refresh_cookie(response: Response, refresh: RefreshToken) -> None:
    response.set_cookie(
        settings.REFRESH_COOKIE_NAME,
        str(refresh),
        max_age=int(jwt_settings.REFRESH_TOKEN_LIFETIME.total_seconds()),
        path=settings.REFRESH_COOKIE_PATH,
        secure=settings.REFRESH_COOKIE_SECURE,
        httponly=True,
        samesite="Strict",
    )


def _clear_refresh_cookie(response: Response) -> None:
    response.delete_cookie(
        settings.REFRESH_COOKIE_NAME, path=settings.REFRESH_COOKIE_PATH, samesite="Strict"
    )


def session_response(user: User, refresh: RefreshToken) -> Response:
    response = Response({"access": str(refresh.access_token), "user": AccountSerializer(user).data})
    _set_refresh_cookie(response, refresh)
    return response


def _require_same_site_header(request: Request) -> None:
    """Cookie-driven endpoints need a header a cross-site form cannot send."""
    if not request.headers.get("X-Requested-With"):
        raise NotAllowed("CLIENT_HEADER_REQUIRED", "طلب غير مكتمل. حدّث الصفحة وأعد المحاولة.")


class LoginView(APIView):
    authentication_classes = ()
    permission_classes = (AllowAny,)
    throttle_classes = (ScopedRateThrottle,)
    throttle_scope = "login"

    @extend_schema(
        operation_id="auth_login",
        request=LoginSerializer,
        responses={
            200: SessionSerializer,
            400: ErrorSerializer,
            401: ErrorSerializer,
            429: ErrorSerializer,
        },
    )
    def post(self, request: Request) -> Response:
        serializer = LoginSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        user, refresh = services.sign_in(
            email=serializer.validated_data["email"],
            password=serializer.validated_data["password"],
            otp=serializer.validated_data.get("otp"),
            request=request._request,
        )
        return session_response(user, refresh)


class RefreshView(APIView):
    authentication_classes = ()
    permission_classes = (AllowAny,)

    @extend_schema(
        operation_id="auth_refresh",
        request=None,
        responses={200: SessionSerializer, 401: ErrorSerializer, 403: ErrorSerializer},
    )
    def post(self, request: Request) -> Response:
        _require_same_site_header(request)
        try:
            user, refresh = services.rotate_session(
                request.COOKIES.get(settings.REFRESH_COOKIE_NAME)
            )
        except Unauthenticated as error:
            # Answer here rather than through the handler so the dead cookie is removed.
            response = Response(
                error_body(error.code, error.message), status=status.HTTP_401_UNAUTHORIZED
            )
            _clear_refresh_cookie(response)
            return response
        return session_response(user, refresh)


class LogoutView(APIView):
    authentication_classes = ()
    permission_classes = (AllowAny,)

    @extend_schema(
        operation_id="auth_logout", request=None, responses={204: None, 403: ErrorSerializer}
    )
    def post(self, request: Request) -> Response:
        _require_same_site_header(request)
        services.sign_out(request.COOKIES.get(settings.REFRESH_COOKIE_NAME))
        response = Response(status=status.HTTP_204_NO_CONTENT)
        _clear_refresh_cookie(response)
        return response


class ThemeView(APIView):
    permission_classes = (IsAuthenticated,)
    mfa_exempt = True

    @extend_schema(
        operation_id="auth_set_theme",
        request=ThemeSerializer,
        responses={200: ThemeSerializer, 400: ErrorSerializer, 401: ErrorSerializer},
    )
    def put(self, request: Request) -> Response:
        user = current_user(request)
        serializer = ThemeSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        services.set_theme(user, serializer.validated_data["ui_theme"])
        return Response(ThemeSerializer(user).data)


class MfaSetupView(APIView):
    """Open even when a role demands the second factor: this is how one gets it."""

    permission_classes = (IsAuthenticated,)
    mfa_exempt = True

    @extend_schema(
        operation_id="auth_mfa_setup",
        request=None,
        responses={200: MfaSetupSerializer, 401: ErrorSerializer, 409: ErrorSerializer},
    )
    def post(self, request: Request) -> Response:
        return Response(mfa.begin_setup(current_user(request)))


class MfaConfirmView(APIView):
    permission_classes = (IsAuthenticated,)
    mfa_exempt = True

    @extend_schema(
        operation_id="auth_mfa_confirm",
        request=MfaConfirmSerializer,
        responses={
            200: RecoveryCodesSerializer,
            400: ErrorSerializer,
            401: ErrorSerializer,
            409: ErrorSerializer,
        },
    )
    def post(self, request: Request) -> Response:
        serializer = MfaConfirmSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        codes = mfa.confirm_setup(current_user(request), serializer.validated_data["code"])
        return Response({"recovery_codes": codes})
