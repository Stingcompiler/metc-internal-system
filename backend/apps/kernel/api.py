"""One error body for the whole API.

    {"code": "...", "message": "...", "field_errors": {...}, "current_state": {...}}

`code` is stable and safe to branch on. `message` is Arabic text written for
the employee: what happened and what to do next.
"""

from typing import Any

from rest_framework import exceptions, serializers, status
from rest_framework.pagination import LimitOffsetPagination
from rest_framework.response import Response
from rest_framework.views import exception_handler as drf_exception_handler

from apps.kernel.errors import (
    Conflict,
    DomainError,
    InvalidInput,
    InvalidState,
    NotAllowed,
    RateLimited,
    Unauthenticated,
)

DOMAIN_STATUS: dict[type[DomainError], int] = {
    Unauthenticated: status.HTTP_401_UNAUTHORIZED,
    NotAllowed: status.HTTP_403_FORBIDDEN,
    InvalidInput: status.HTTP_400_BAD_REQUEST,
    InvalidState: status.HTTP_409_CONFLICT,
    Conflict: status.HTTP_409_CONFLICT,
    RateLimited: status.HTTP_429_TOO_MANY_REQUESTS,
}

FRAMEWORK_ERRORS: dict[int, tuple[str, str]] = {
    400: ("INVALID_INPUT", "راجع الحقول المشار إليها ثم أعد المحاولة."),
    401: ("NOT_AUTHENTICATED", "سجّل الدخول للمتابعة."),
    403: ("NOT_ALLOWED", "لا تملك صلاحية هذا الإجراء."),
    404: ("NOT_FOUND", "السجل المطلوب غير موجود أو خارج نطاقك."),
    405: ("METHOD_NOT_ALLOWED", "هذا الإجراء غير متاح على هذا المسار."),
    415: ("UNSUPPORTED_MEDIA_TYPE", "صيغة الطلب غير مدعومة."),
    429: ("TOO_MANY_REQUESTS", "محاولات كثيرة. انتظر قليلاً ثم أعد المحاولة."),
}


class ErrorSerializer(serializers.Serializer[Any]):
    """Documents the error body in the OpenAPI contract."""

    code = serializers.CharField()
    message = serializers.CharField()
    field_errors = serializers.DictField(child=serializers.ListField(child=serializers.CharField()))
    current_state = serializers.DictField()


def error_body(
    code: str,
    message: str,
    *,
    field_errors: dict[str, Any] | None = None,
    current_state: dict[str, Any] | None = None,
) -> dict[str, Any]:
    return {
        "code": code,
        "message": message,
        "field_errors": field_errors or {},
        "current_state": current_state or {},
    }


def _field_errors(detail: Any) -> dict[str, list[str]]:
    if isinstance(detail, dict):
        return {
            str(field): [str(item) for item in (errors if isinstance(errors, list) else [errors])]
            for field, errors in detail.items()
        }
    if isinstance(detail, list):
        return {"non_field_errors": [str(item) for item in detail]}
    return {}


def exception_handler(exc: Exception, context: dict[str, Any]) -> Response | None:
    if isinstance(exc, DomainError):
        http_status = next(
            (code for kind, code in DOMAIN_STATUS.items() if isinstance(exc, kind)),
            status.HTTP_400_BAD_REQUEST,
        )
        return Response(
            error_body(exc.code, exc.message, current_state=exc.state), status=http_status
        )

    response = drf_exception_handler(exc, context)
    if response is None:
        return None

    code, message = FRAMEWORK_ERRORS.get(response.status_code, ("ERROR", "تعذّر تنفيذ الطلب."))
    field_errors: dict[str, list[str]] = {}
    if isinstance(exc, exceptions.ValidationError):
        field_errors = _field_errors(response.data)
    response.data = error_body(code, message, field_errors=field_errors)
    return response


class BoundedPagination(LimitOffsetPagination):
    """Pages of fifty rows, and never more than two hundred however many are asked for.

    The cap also keeps an absurd `limit` from ever reaching the database.
    """

    max_limit = 200
