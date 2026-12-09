import uuid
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

from apps.identity import mfa, services, sessions
from apps.identity.models import AccountSession, SecurityPin, SessionPolicy, TrustedDevice, User
from apps.kernel.api import ErrorSerializer, error_body
from apps.kernel.errors import NotAllowed, Unauthenticated

# Names a trusted device on the device itself, for as long as a browser keeps a cookie.
DEVICE_COOKIE_NAME = "metc_device"
DEVICE_COOKIE_AGE = 400 * 24 * 3600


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
    trust_device = serializers.BooleanField(
        required=False,
        default=False,
        help_text="جهاز شخصي يوثق به صاحبه: يُفتح قفل شاشته برمز الأمان. لا يُختار على جهاز مشترك.",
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
    idle_lock_minutes = serializers.IntegerField(help_text="دقائق الخمول قبل قفل الشاشة.")


class UnlockSerializer(serializers.Serializer[Any]):
    pin = serializers.CharField(required=False, allow_blank=True, write_only=True)
    password = serializers.CharField(
        required=False, allow_blank=True, trim_whitespace=False, write_only=True
    )


class PinStateSerializer(serializers.Serializer[Any]):
    is_set = serializers.BooleanField()
    length = serializers.IntegerField(allow_null=True)
    this_device_trusted = serializers.BooleanField(
        help_text="هل يُفتح قفل هذه الجلسة بالرمز: جهاز موثوق لم تُلغَ الثقة به."
    )


class PinSetSerializer(serializers.Serializer[Any]):
    password = serializers.CharField(trim_whitespace=False, write_only=True)
    pin = serializers.CharField(write_only=True)

    def validate_pin(self, pin: str) -> str:
        if not pin.isascii() or not pin.isdigit() or len(pin) not in sessions.PIN_LENGTHS:
            raise serializers.ValidationError("رمز الأمان ستة أرقام أو ثمانية.")
        if sessions.weak(pin):
            raise serializers.ValidationError("لا أرقام متكررة ولا متسلسلة: اختر رمزاً لا يُخمَّن.")
        return pin


class PasswordOnlySerializer(serializers.Serializer[Any]):
    password = serializers.CharField(trim_whitespace=False, write_only=True)


class TrustedDeviceSerializer(serializers.ModelSerializer[TrustedDevice]):
    current = serializers.SerializerMethodField(help_text="الجهاز الذي جاء منه هذا الطلب.")

    class Meta:
        model = TrustedDevice
        fields = ("id", "label", "created_at", "last_used_at", "revoked_at", "current")
        read_only_fields = fields

    def get_current(self, device: TrustedDevice) -> bool:
        return str(device.id) == self.context.get("device_id")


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


def _set_device_cookie(response: Response, refresh: RefreshToken) -> None:
    """Remember a trusted device on itself, so the next sign-in there keeps the trust."""
    session = AccountSession.objects.filter(
        id=sessions.as_uuid(refresh.get(sessions.SID_CLAIM))
    ).first()
    if session is None or session.device_id is None:
        return
    response.set_cookie(
        DEVICE_COOKIE_NAME,
        str(session.device_id),
        max_age=DEVICE_COOKIE_AGE,
        path=settings.REFRESH_COOKIE_PATH,
        secure=settings.REFRESH_COOKIE_SECURE,
        httponly=True,
        samesite="Strict",
    )


def session_response(user: User, refresh: RefreshToken) -> Response:
    response = Response(
        {
            "access": str(refresh.access_token),
            "user": AccountSerializer(user).data,
            "idle_lock_minutes": SessionPolicy.current().idle_lock_minutes,
        }
    )
    _set_refresh_cookie(response, refresh)
    _set_device_cookie(response, refresh)
    return response


def session_id(request: Request) -> Any:
    """The session the access token belongs to."""
    token = request.auth
    return token.get(sessions.SID_CLAIM) if token is not None else None  # type: ignore[union-attr]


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
            device_cookie=request.COOKIES.get(DEVICE_COOKIE_NAME),
            trust_device=serializer.validated_data["trust_device"],
        )
        return session_response(user, refresh)


class RefreshView(APIView):
    authentication_classes = ()
    permission_classes = (AllowAny,)

    @extend_schema(
        operation_id="auth_refresh",
        request=None,
        responses={
            200: SessionSerializer,
            401: ErrorSerializer,
            403: ErrorSerializer,
            423: ErrorSerializer,
        },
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


class LockView(APIView):
    """Locks the session in every tab: idle too long, or its owner stepped away."""

    authentication_classes = ()
    permission_classes = (AllowAny,)

    @extend_schema(
        operation_id="auth_lock", request=None, responses={204: None, 403: ErrorSerializer}
    )
    def post(self, request: Request) -> Response:
        _require_same_site_header(request)
        services.lock_session(request.COOKIES.get(settings.REFRESH_COOKIE_NAME))
        return Response(status=status.HTTP_204_NO_CONTENT)


class UnlockView(APIView):
    """Opens a locked session: the PIN on a trusted device, or the password anywhere."""

    authentication_classes = ()
    permission_classes = (AllowAny,)
    throttle_classes = (ScopedRateThrottle,)
    throttle_scope = "login"

    @extend_schema(
        operation_id="auth_unlock",
        request=UnlockSerializer,
        responses={
            200: SessionSerializer,
            400: ErrorSerializer,
            401: ErrorSerializer,
            403: ErrorSerializer,
            429: ErrorSerializer,
        },
    )
    def post(self, request: Request) -> Response:
        _require_same_site_header(request)
        serializer = UnlockSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        user, refresh = services.unlock_session(
            request.COOKIES.get(settings.REFRESH_COOKIE_NAME),
            request=request._request,
            pin=serializer.validated_data.get("pin") or None,
            password=serializer.validated_data.get("password") or None,
        )
        return session_response(user, refresh)


def _pin_state(request: Request) -> dict[str, Any]:
    user = current_user(request)
    pin = SecurityPin.objects.filter(user=user).first()
    session = (
        AccountSession.objects.filter(id=sessions.as_uuid(session_id(request)), user=user)
        .select_related("device")
        .first()
    )
    trusted = (
        session is not None and session.device is not None and session.device.revoked_at is None
    )
    return {
        "is_set": pin is not None,
        "length": pin.length if pin is not None else None,
        "this_device_trusted": trusted,
    }


class PinView(APIView):
    @extend_schema(
        operation_id="auth_pin",
        request=None,
        responses={200: PinStateSerializer, 401: ErrorSerializer},
    )
    def get(self, request: Request) -> Response:
        return Response(_pin_state(request))

    @extend_schema(
        operation_id="auth_pin_set",
        request=PinSetSerializer,
        responses={200: PinStateSerializer, 400: ErrorSerializer, 401: ErrorSerializer},
    )
    def put(self, request: Request) -> Response:
        serializer = PinSetSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        sessions.set_pin(current_user(request), **serializer.validated_data)
        return Response(_pin_state(request))


class PinRemoveView(APIView):
    @extend_schema(
        operation_id="auth_pin_remove",
        request=PasswordOnlySerializer,
        responses={200: PinStateSerializer, 400: ErrorSerializer, 401: ErrorSerializer},
    )
    def post(self, request: Request) -> Response:
        serializer = PasswordOnlySerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        sessions.remove_pin(current_user(request), **serializer.validated_data)
        return Response(_pin_state(request))


def _current_device_id(request: Request) -> str | None:
    session = AccountSession.objects.filter(id=sessions.as_uuid(session_id(request))).first()
    return str(session.device_id) if session is not None and session.device_id else None


class TrustedDeviceListView(APIView):
    @extend_schema(
        operation_id="auth_devices",
        request=None,
        responses={200: TrustedDeviceSerializer(many=True), 401: ErrorSerializer},
    )
    def get(self, request: Request) -> Response:
        devices = TrustedDevice.objects.filter(user=current_user(request)).order_by(
            "revoked_at", "-last_used_at"
        )
        context = {"device_id": _current_device_id(request)}
        return Response(TrustedDeviceSerializer(devices, many=True, context=context).data)


class TrustedDeviceRevokeView(APIView):
    @extend_schema(
        operation_id="auth_device_revoke",
        request=None,
        responses={200: TrustedDeviceSerializer, 400: ErrorSerializer, 401: ErrorSerializer},
    )
    def post(self, request: Request, pk: uuid.UUID) -> Response:
        device = sessions.revoke_device(current_user(request), pk)
        context = {"device_id": _current_device_id(request)}
        return Response(TrustedDeviceSerializer(device, context=context).data)
