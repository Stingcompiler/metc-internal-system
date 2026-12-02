"""Requests refused before any view runs."""

from collections.abc import Callable
from urllib.parse import unquote

from django.http import HttpRequest, HttpResponse, JsonResponse

from apps.kernel.api import error_body


class RefuseNullBytes:
    """Refuse a query string that carries a NUL byte.

    PostgreSQL text cannot hold one, so a filter built from such a value fails
    inside the database and the caller gets a server error. Request bodies are
    already covered, because every text field of a serializer refuses it. The
    query string reaches filters directly, so it is checked here, once, for
    every endpoint present and future.
    """

    def __init__(self, get_response: Callable[[HttpRequest], HttpResponse]) -> None:
        self.get_response = get_response

    def __call__(self, request: HttpRequest) -> HttpResponse:
        if "\x00" in unquote(request.META.get("QUERY_STRING", "")):
            return JsonResponse(
                error_body("INVALID_INPUT", "في الطلب رموز غير مقبولة. حدّث الصفحة وأعد المحاولة."),
                status=400,
            )
        return self.get_response(request)
