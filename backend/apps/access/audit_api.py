"""HTTP for reading the audit trail of one office."""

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


class AuditEventSerializer(serializers.ModelSerializer[AuditEvent]):
    actor = AuditActorSerializer(read_only=True)

    class Meta:
        model = AuditEvent
        fields = ("id", "at", "action", "summary", "actor")
        read_only_fields = fields


class RegistryAuditView(generics.ListAPIView[AuditEvent]):
    serializer_class = AuditEventSerializer

    def get_queryset(self) -> QuerySet[AuditEvent]:
        events = policy.registry_audit_for(current_user(self.request))
        term = (self.request.query_params.get("search") or "").strip()
        if term:
            events = events.filter(Q(summary__icontains=term) | Q(actor__full_name__icontains=term))
        return events

    @extend_schema(
        operation_id="audit_registry_list",
        parameters=[OpenApiParameter("search", str, description="جزء من الوصف أو اسم الموظف")],
        responses={200: AuditEventSerializer(many=True), 403: ErrorSerializer},
    )
    def get(self, request: Request, *args: Any, **kwargs: Any) -> Response:
        return super().get(request, *args, **kwargs)
