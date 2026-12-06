"""HTTP for the start-up import.

Views translate a request into one command and its result into JSON. They hold no
rules: the role is checked in the command and the reading.
"""

from typing import Any

from django.http import Http404, HttpResponse
from drf_spectacular.types import OpenApiTypes
from drf_spectacular.utils import OpenApiResponse, extend_schema, extend_schema_field
from rest_framework import serializers, status
from rest_framework.parsers import MultiPartParser
from rest_framework.request import Request
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.identity.api import current_user
from apps.imports import services, template
from apps.imports.models import ImportBatch, ImportRow
from apps.kernel.api import ErrorSerializer
from apps.kernel.errors import NotAllowed

ERRORS = {
    400: ErrorSerializer,
    401: ErrorSerializer,
    403: ErrorSerializer,
    404: ErrorSerializer,
}
XLSX = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"


class ImportBatchSerializer(serializers.ModelSerializer[ImportBatch]):
    status_label = serializers.CharField(source="get_status_display", read_only=True)
    uploaded_by = serializers.CharField(source="uploaded_by.full_name", read_only=True)

    class Meta:
        model = ImportBatch
        fields: tuple[str, ...] = (
            "id",
            "file_name",
            "file_sha256",
            "reference",
            "status",
            "status_label",
            "uploaded_by",
            "uploaded_at",
        )
        read_only_fields: tuple[str, ...] = fields


class FindingSerializer(serializers.Serializer[dict[str, str]]):
    column = serializers.CharField()
    code = serializers.CharField()
    message = serializers.CharField()


class ImportRowSerializer(serializers.ModelSerializer[ImportRow]):
    sheet_label = serializers.CharField(source="get_sheet_display", read_only=True)
    problems = FindingSerializer(many=True, read_only=True)
    warnings = FindingSerializer(many=True, read_only=True)

    class Meta:
        model = ImportRow
        fields = ("id", "sheet", "sheet_label", "row_no", "key", "problems", "warnings")
        read_only_fields = fields


class SummarySerializer(serializers.Serializer[services.Summary]):
    rows = serializers.DictField(
        child=serializers.IntegerField(), help_text="عدد الأسطر في كل ورقة."
    )
    with_problems = serializers.IntegerField()
    with_warnings = serializers.IntegerField()
    students_by_department = serializers.DictField(
        child=serializers.IntegerField(), help_text="عدد الطلاب في الملف لكل رمز قسم."
    )


class ImportBatchDetailSerializer(ImportBatchSerializer):
    summary = serializers.SerializerMethodField()
    flagged = serializers.SerializerMethodField(
        help_text="الأسطر التي فيها خطأ أو تنبيه، بترتيب الملف. السطر ٠ للورقة كلها."
    )

    class Meta(ImportBatchSerializer.Meta):
        fields = (*ImportBatchSerializer.Meta.fields, "summary", "flagged")
        read_only_fields = fields

    @extend_schema_field(SummarySerializer)
    def get_summary(self, batch: ImportBatch) -> dict[str, Any]:
        return dict(SummarySerializer(services.summary(batch)).data)

    @extend_schema_field(ImportRowSerializer(many=True))
    def get_flagged(self, batch: ImportBatch) -> list[dict[str, Any]]:
        return list(ImportRowSerializer(services.flagged(batch), many=True).data)


class UploadSerializer(serializers.Serializer[dict[str, Any]]):
    file = serializers.FileField(help_text="القالب مملوءاً، xlsx.")
    reference = serializers.CharField(
        max_length=200, help_text="السجلات التي أُخذ منها القالب وتاريخها."
    )


class ImportTemplateView(APIView):
    @extend_schema(
        operation_id="imports_template",
        responses={(200, XLSX): OpenApiResponse(OpenApiTypes.BINARY), **ERRORS},
        description="قالب بيانات بدء التشغيل فارغاً، بورقة إرشادات.",
    )
    def get(self, request: Request) -> HttpResponse:
        if not services.can_read(current_user(request)):
            raise NotAllowed("ROLE_REQUIRED", "الاستيراد لكبير المسجلين والمدير المالي.")
        answer = HttpResponse(template.build(), content_type=XLSX)
        answer["Content-Disposition"] = 'attachment; filename="metc-start-up-template.xlsx"'
        return answer


class ImportBatchListView(APIView):
    parser_classes = (MultiPartParser,)

    @extend_schema(
        operation_id="imports_list",
        responses={200: ImportBatchSerializer(many=True), **ERRORS},
    )
    def get(self, request: Request) -> Response:
        found = services.batches_for(current_user(request))
        return Response(ImportBatchSerializer(found, many=True).data)

    @extend_schema(
        operation_id="imports_upload",
        request={"multipart/form-data": UploadSerializer},
        responses={201: ImportBatchDetailSerializer, **ERRORS},
        description="يقرأ القالب ويفحص كل سطر ويحفظه دفعة بما وُجد. لا يكتب في ملف طالب.",
    )
    def post(self, request: Request) -> Response:
        serializer = UploadSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        sent = serializer.validated_data["file"]
        batch = services.upload(
            actor=current_user(request),
            file_name=sent.name or "",
            content=sent.read(),
            reference=serializer.validated_data["reference"],
        )
        return Response(ImportBatchDetailSerializer(batch).data, status=status.HTTP_201_CREATED)


class ImportBatchDetailView(APIView):
    @extend_schema(
        operation_id="imports_retrieve",
        responses={200: ImportBatchDetailSerializer, **ERRORS},
    )
    def get(self, request: Request, pk: int) -> Response:
        batch = services.batches_for(current_user(request)).filter(pk=pk).first()
        if batch is None:
            raise Http404
        return Response(ImportBatchDetailSerializer(batch).data)
