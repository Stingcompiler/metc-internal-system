"""HTTP for the offices' reports: each read through its module's scope, never written."""

from __future__ import annotations

from typing import Any

from django.utils import timezone
from drf_spectacular.utils import OpenApiParameter, extend_schema
from rest_framework import serializers
from rest_framework.request import Request
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.identity.api import current_user
from apps.kernel.api import ErrorSerializer
from apps.reports import services


def _number(request: Request, name: str) -> int | None:
    """A filter given as a whole number; anything else is no filter."""
    given = request.query_params.get(name, "")
    return int(given) if given.isdigit() else None


class StatusCountSerializer(serializers.Serializer[Any]):
    status = serializers.CharField()
    status_label = serializers.CharField()
    waits_on = serializers.CharField(help_text="المكتب الذي تنتظره الخطوة التالية. فارغ للمنتهي.")
    waits_on_label = serializers.CharField()
    count = serializers.IntegerField()
    oldest_since = serializers.DateTimeField(
        allow_null=True, help_text="منذ متى أقدم طلب في هذه الحالة. فارغ إن لم يكن فيها طلب."
    )


class CertificateTrackingSerializer(serializers.Serializer[Any]):
    extracted_at = serializers.DateTimeField(help_text="وقت استخراج التقرير، يُطبع معه.")
    kind = serializers.IntegerField(allow_null=True, help_text="نوع الشهادة المصفّى به.")
    department = serializers.IntegerField(allow_null=True, help_text="القسم المصفّى به.")
    statuses = StatusCountSerializer(many=True)


class CertificateTrackingView(APIView):
    """Where the certificate requests stand: how many in each status, and who each waits on."""

    @extend_schema(
        operation_id="reports_certificates",
        parameters=[
            OpenApiParameter("kind", int, description="نوع الشهادة"),
            OpenApiParameter("department", int, description="قسم الطالب"),
        ],
        responses={200: CertificateTrackingSerializer, 403: ErrorSerializer},
    )
    def get(self, request: Request) -> Response:
        kind = _number(request, "kind")
        department = _number(request, "department")
        rows = services.certificate_tracking(
            current_user(request), kind_id=kind, department_id=department
        )
        report = {
            "extracted_at": timezone.now(),
            "kind": kind,
            "department": department,
            "statuses": rows,
        }
        return Response(CertificateTrackingSerializer(report).data)
