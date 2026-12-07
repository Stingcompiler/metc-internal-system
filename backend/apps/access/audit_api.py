"""HTTP for reading the audit trail of one office."""

from collections.abc import Callable
from typing import Any

from django.db.models import Q, QuerySet
from drf_spectacular.utils import OpenApiParameter, extend_schema
from rest_framework import generics, serializers
from rest_framework.request import Request
from rest_framework.response import Response

from apps.access import policy
from apps.audit.models import AuditEvent
from apps.identity.api import current_user
from apps.identity.models import User
from apps.kernel.api import ErrorSerializer


class AuditActorSerializer(serializers.ModelSerializer[User]):
    class Meta:
        model = User
        fields = ("id", "full_name")
        read_only_fields = fields


class AuditEventSerializer(serializers.ModelSerializer[AuditEvent]):
    # Empty when the system did it by itself.
    actor = AuditActorSerializer(read_only=True, allow_null=True)

    class Meta:
        model = AuditEvent
        fields = ("id", "at", "action", "summary", "actor")
        read_only_fields = fields


SEARCH = OpenApiParameter("search", str, description="جزء من الوصف أو اسم الموظف")
ANSWERS = {200: AuditEventSerializer(many=True), 403: ErrorSerializer}


class _AuditView(generics.ListAPIView[AuditEvent]):
    serializer_class = AuditEventSerializer
    scope: Callable[[User], QuerySet[AuditEvent]]

    def get_queryset(self) -> QuerySet[AuditEvent]:
        events = type(self).scope(current_user(self.request))
        term = (self.request.query_params.get("search") or "").strip()
        if term:
            events = events.filter(Q(summary__icontains=term) | Q(actor__full_name__icontains=term))
        return events


class RegistryAuditView(_AuditView):
    scope = staticmethod(policy.registry_audit_for)

    @extend_schema(operation_id="audit_registry_list", parameters=[SEARCH], responses=ANSWERS)
    def get(self, request: Request, *args: Any, **kwargs: Any) -> Response:
        return super().get(request, *args, **kwargs)


class FinanceAuditView(_AuditView):
    scope = staticmethod(policy.finance_audit_for)

    @extend_schema(operation_id="audit_finance_list", parameters=[SEARCH], responses=ANSWERS)
    def get(self, request: Request, *args: Any, **kwargs: Any) -> Response:
        return super().get(request, *args, **kwargs)


class AccessAuditView(_AuditView):
    scope = staticmethod(policy.access_audit_for)

    @extend_schema(operation_id="audit_access_list", parameters=[SEARCH], responses=ANSWERS)
    def get(self, request: Request, *args: Any, **kwargs: Any) -> Response:
        return super().get(request, *args, **kwargs)
