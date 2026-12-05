"""HTTP for the offices' reports: each read through its module's scope, never written."""

from __future__ import annotations

from datetime import date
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


def _day(request: Request, name: str) -> date | None:
    """A filter given as a day, YYYY-MM-DD; anything else is no filter."""
    try:
        return date.fromisoformat(request.query_params.get(name, ""))
    except ValueError:
        return None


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


class DecisionCountSerializer(serializers.Serializer[Any]):
    kind = serializers.IntegerField()
    kind_name = serializers.CharField()
    department = serializers.IntegerField()
    department_name = serializers.CharField()
    eligible = serializers.IntegerField(help_text="طلبات قُرّرت أهليتها.")
    incomplete = serializers.IntegerField(help_text="طلبات أُعيدت للاستكمال.")
    ineligible = serializers.IntegerField(help_text="طلبات قُرّر عدم أهليتها.")


class CertificateReturnSerializer(serializers.Serializer[Any]):
    request = serializers.IntegerField()
    number = serializers.IntegerField()
    name_ar = serializers.CharField()
    kind_name = serializers.CharField()
    department_name = serializers.CharField()
    reason = serializers.CharField(help_text="ما طلبته الشؤون العلمية لاستكمال الطلب.")
    at = serializers.DateTimeField()
    status = serializers.CharField(help_text="حالة الطلب الآن.")
    status_label = serializers.CharField()


class AcademicDecisionsSerializer(serializers.Serializer[Any]):
    extracted_at = serializers.DateTimeField(help_text="وقت استخراج التقرير، يُطبع معه.")
    kind = serializers.IntegerField(allow_null=True)
    department = serializers.IntegerField(allow_null=True)
    since = serializers.DateField(allow_null=True, help_text="أول يوم من أيام القرارات.")
    until = serializers.DateField(allow_null=True, help_text="آخر يوم من أيام القرارات.")
    counts = DecisionCountSerializer(many=True)
    returns = CertificateReturnSerializer(many=True, help_text="أحدث الإعادات أولاً، حتى ٢٠٠.")
    returns_total = serializers.IntegerField(help_text="كل الإعادات في الفترة.")


class AcademicDecisionsView(APIView):
    """Academic affairs' decisions by kind and department, and every return with its reason."""

    @extend_schema(
        operation_id="reports_certificate_decisions",
        parameters=[
            OpenApiParameter("kind", int, description="نوع الشهادة"),
            OpenApiParameter("department", int, description="قسم الطالب"),
            OpenApiParameter("from", str, description="من يوم (YYYY-MM-DD)"),
            OpenApiParameter("to", str, description="إلى يوم (YYYY-MM-DD)"),
        ],
        responses={200: AcademicDecisionsSerializer, 403: ErrorSerializer},
    )
    def get(self, request: Request) -> Response:
        kind = _number(request, "kind")
        department = _number(request, "department")
        since = _day(request, "from")
        until = _day(request, "to")
        found = services.academic_decisions(
            current_user(request),
            kind_id=kind,
            department_id=department,
            since=since,
            until=until,
        )
        report = {
            "extracted_at": timezone.now(),
            "kind": kind,
            "department": department,
            "since": since,
            "until": until,
            "counts": found.counts,
            "returns": found.returns,
            "returns_total": found.returns_total,
        }
        return Response(AcademicDecisionsSerializer(report).data)
