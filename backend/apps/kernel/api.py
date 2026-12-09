"""One error body for the whole API.

    {"code": "...", "message": "...", "field_errors": {...}, "current_state": {...}}

`code` is stable and safe to branch on. `message` is Arabic text written for
the employee: what happened and what to do next.
"""

import re
from decimal import Decimal
from typing import Any

from django.db.utils import OperationalError
from psycopg import errors as postgres
from rest_framework import exceptions, serializers, status
from rest_framework.pagination import LimitOffsetPagination
from rest_framework.response import Response
from rest_framework.views import exception_handler as drf_exception_handler

from apps.kernel.errors import (
    Conflict,
    DomainError,
    InvalidInput,
    InvalidState,
    Locked,
    NotAllowed,
    RateLimited,
    Unauthenticated,
)
from apps.kernel.money import MONEY_DIGITS, MONEY_PLACES

DOMAIN_STATUS: dict[type[DomainError], int] = {
    Unauthenticated: status.HTTP_401_UNAUTHORIZED,
    NotAllowed: status.HTTP_403_FORBIDDEN,
    InvalidInput: status.HTTP_400_BAD_REQUEST,
    InvalidState: status.HTTP_409_CONFLICT,
    Conflict: status.HTTP_409_CONFLICT,
    RateLimited: status.HTTP_429_TOO_MANY_REQUESTS,
    Locked: status.HTTP_423_LOCKED,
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


_ENDED_FOR_A_LOCK = (postgres.DeadlockDetected, postgres.LockNotAvailable)
"""Two commands waited for each other, or one waited past the lock timeout."""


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


def _collect(path: str, detail: Any, into: dict[str, list[str]]) -> None:
    """Walk a validation error of any depth, keeping each message under its full path."""
    if isinstance(detail, dict):
        for key, inner in detail.items():
            _collect(f"{path}.{key}" if path else str(key), inner, into)
    elif isinstance(detail, list) and any(isinstance(item, dict | list) for item in detail):
        # Rows of a list: one entry per row, empty where the row is sound.
        for index, inner in enumerate(detail):
            if inner:
                _collect(f"{path}.{index}" if path else str(index), inner, into)
    else:
        messages = detail if isinstance(detail, list) else [detail]
        into.setdefault(path or "non_field_errors", []).extend(str(item) for item in messages)


def _field_errors(detail: Any) -> dict[str, list[str]]:
    """Messages by field. A field inside a list is named by its path: `amounts.1.amount`."""
    errors: dict[str, list[str]] = {}
    _collect("", detail, errors)
    return errors


def exception_handler(exc: Exception, context: dict[str, Any]) -> Response | None:
    if isinstance(exc, DomainError):
        http_status = next(
            (code for kind, code in DOMAIN_STATUS.items() if isinstance(exc, kind)),
            status.HTTP_400_BAD_REQUEST,
        )
        return Response(
            error_body(exc.code, exc.message, current_state=exc.state), status=http_status
        )

    if isinstance(exc, OperationalError) and isinstance(exc.__cause__, _ENDED_FOR_A_LOCK):
        # PostgreSQL ended this command so another could go on. Its transaction was rolled
        # back whole, its attempt key with it: sent again with the same key, it runs once.
        return Response(
            error_body(
                "BUSY_RETRY",
                "النظام مشغول بعملية أخرى على السجل نفسه، ولم يُكتب شيء. أعد المحاولة.",
            ),
            status=status.HTTP_503_SERVICE_UNAVAILABLE,
            headers={"Retry-After": "1"},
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


_PLAIN_AMOUNT = re.compile(r"[0-9]{1,16}(\.[0-9]{1,2})?")


class MoneyField(serializers.DecimalField):
    """An amount: text in JSON, Decimal in Python, never a float on the way.

    It goes out as text with two decimals. Coming in it must be text of plain
    digits with at most two decimals, so a JSON number, which a client may have
    passed through a float, is refused instead of being trusted.
    """

    default_error_messages = {  # noqa: RUF012 - the name and shape are DRF's
        "not_text": 'اكتب المبلغ نصاً بين علامتي تنصيص، مثل "600.00".',
        "not_plain": "اكتب المبلغ بأرقام وخانتين عشريتين على الأكثر، مثل 600.00.",
    }

    def __init__(self, **kwargs: Any) -> None:
        kwargs.setdefault("max_digits", MONEY_DIGITS)
        kwargs.setdefault("decimal_places", MONEY_PLACES)
        super().__init__(coerce_to_string=True, **kwargs)

    def to_internal_value(self, data: Any) -> Decimal:
        if not isinstance(data, str):
            self.fail("not_text")
        if not _PLAIN_AMOUNT.fullmatch(data.strip()):
            self.fail("not_plain")
        value: Decimal = super().to_internal_value(data.strip())
        return value


_PLAIN_PERCENT = re.compile(r"[0-9]{1,3}(\.[0-9]{1,2})?")


class PercentField(serializers.DecimalField):
    """A percent, as text both ways like an amount: "12.50" is twelve and a half percent."""

    default_error_messages = {  # noqa: RUF012 - the name and shape are DRF's
        "not_text": 'اكتب النسبة نصاً بين علامتي تنصيص، مثل "25".',
        "not_plain": "اكتب النسبة بأرقام وخانتين عشريتين على الأكثر، مثل 12.50.",
    }

    def __init__(self, **kwargs: Any) -> None:
        kwargs.setdefault("max_digits", 5)
        kwargs.setdefault("decimal_places", 2)
        super().__init__(coerce_to_string=True, **kwargs)

    def to_internal_value(self, data: Any) -> Decimal:
        if not isinstance(data, str):
            self.fail("not_text")
        if not _PLAIN_PERCENT.fullmatch(data.strip()):
            self.fail("not_plain")
        value: Decimal = super().to_internal_value(data.strip())
        return value
