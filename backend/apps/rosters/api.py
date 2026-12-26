"""HTTP for the lists of students.

Views translate a request into one command and its result into JSON. They hold no
rules: the role and the departments are checked in the command and the reading.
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
from apps.kernel.api import ErrorSerializer, MoneyField
from apps.rosters import corrections, reading, services
from apps.rosters.models import Roster, RosterRow

ERRORS = {
    400: ErrorSerializer,
    401: ErrorSerializer,
    403: ErrorSerializer,
    404: ErrorSerializer,
}
XLSX = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"


class RosterSummarySerializer(serializers.Serializer[services.Summary]):
    rows = serializers.IntegerField()
    with_problems = serializers.IntegerField()
    with_notes = serializers.IntegerField(
        help_text="السطور المقبولة التي معها تنبيه لا يمنع ترحيلها."
    )
    on_file = serializers.IntegerField(
        help_text="قبل الترحيل: من له ملف الآن بالرقم الجامعي. بعده: من تُرك كما هو."
    )
    opened = serializers.IntegerField()
    refused = serializers.IntegerField()
    left = serializers.IntegerField(help_text="السطور السليمة التي لم يبلغها الترحيل بعد.")


class RosterSerializer(serializers.ModelSerializer[Roster]):
    status_label = serializers.CharField(source="get_status_display", read_only=True)
    kind_label = serializers.CharField(source="get_kind_display", read_only=True)
    program_name = serializers.CharField(source="program.name", read_only=True)
    department_code = serializers.CharField(source="program.department.code", read_only=True)
    admission_year_name = serializers.CharField(source="admission_year.name", read_only=True)
    study_start_year_name = serializers.CharField(
        source="study_start_year.name",
        read_only=True,
        allow_null=True,
        default=None,
        help_text="لقائمة الطلاب القدامى وحدها.",
    )
    term_label = serializers.CharField(
        source="term.get_half_display",
        read_only=True,
        allow_null=True,
        default=None,
        help_text="لقائمة الطلاب الجدد وحدها: الفصل الذي يُقيَّدون فيه عند الترحيل.",
    )
    certificate_name = serializers.CharField(source="prior_certificate_type.name", read_only=True)
    currency = serializers.CharField(source="currency_id", read_only=True)
    tuition_annual = MoneyField(read_only=True)
    uploaded_by = serializers.CharField(source="uploaded_by.full_name", read_only=True)
    posted_by = serializers.CharField(
        source="posted_by.full_name", read_only=True, allow_null=True, default=None
    )

    class Meta:
        model = Roster
        fields: tuple[str, ...] = (
            "id",
            "file_name",
            "status",
            "status_label",
            "kind",
            "kind_label",
            "program_name",
            "department_code",
            "admission_year_name",
            "study_start_year_name",
            "term_label",
            "certificate_name",
            "currency",
            "tuition_annual",
            "uploaded_by",
            "uploaded_at",
            "posted_by",
            "posted_at",
        )
        read_only_fields: tuple[str, ...] = fields


class RosterFindingSerializer(serializers.Serializer[dict[str, str]]):
    code = serializers.CharField()
    message = serializers.CharField()


class RosterRowSerializer(serializers.ModelSerializer[RosterRow]):
    problems = RosterFindingSerializer(many=True, read_only=True)
    notes = RosterFindingSerializer(
        many=True, read_only=True, help_text="ما يُقال عن السطر ولا يمنع ترحيله."
    )
    outcome = serializers.ChoiceField(
        choices=RosterRow.Outcome.choices,
        allow_blank=True,
        read_only=True,
        help_text="فارغ ما لم يبلغ الترحيل السطر.",
    )
    outcome_label = serializers.CharField(source="get_outcome_display", read_only=True)
    student_id = serializers.IntegerField(read_only=True, allow_null=True)
    system_no = serializers.CharField(
        source="student.system_no", read_only=True, allow_null=True, default=None
    )
    refusal = serializers.SerializerMethodField()

    class Meta:
        model = RosterRow
        fields = (
            "row_no",
            "name_ar",
            "university_no",
            "current_semester",
            "problems",
            "notes",
            "outcome",
            "outcome_label",
            "student_id",
            "system_no",
            "refusal",
        )
        read_only_fields = fields

    @extend_schema_field(RosterFindingSerializer(allow_null=True))
    def get_refusal(self, row: RosterRow) -> dict[str, str] | None:
        return row.refusal or None


class RosterDetailSerializer(RosterSerializer):
    summary = serializers.SerializerMethodField()
    flagged = serializers.SerializerMethodField()

    class Meta(RosterSerializer.Meta):
        fields = (*RosterSerializer.Meta.fields, "summary", "flagged")
        read_only_fields = fields

    @extend_schema_field(RosterSummarySerializer)
    def get_summary(self, roster: Roster) -> dict[str, Any]:
        return RosterSummarySerializer(services.summary(roster)).data

    @extend_schema_field(RosterRowSerializer(many=True))
    def get_flagged(self, roster: Roster) -> Any:
        return RosterRowSerializer(
            services.flagged(roster, self.context["request"].user), many=True
        ).data


class RosterUploadSerializer(serializers.Serializer[dict[str, Any]]):
    file = serializers.FileField(help_text="القائمة، xlsx: عمود للاسم وعمود للرقم الجامعي.")
    kind = serializers.ChoiceField(
        choices=Roster.Kind.choices,
        default=Roster.Kind.NEW,
        help_text="طلاب جدد يُقيَّدون عند الترحيل، أو طلاب قدامى يُقيَّدون لاحقاً من ملفاتهم.",
    )
    study_start_year_id = serializers.IntegerField(
        min_value=1,
        required=False,
        allow_null=True,
        default=None,
        help_text="لقائمة الطلاب القدامى: تُكتب فصول الأعوام المغلقة منذه فصولاً سابقة.",
    )
    program_id = serializers.IntegerField(min_value=1)
    admission_year_id = serializers.IntegerField(min_value=1)
    prior_certificate_type_id = serializers.IntegerField(
        min_value=1, help_text="لكل طلاب القائمة، وبه عملة رسومهم."
    )
    tuition_annual = MoneyField(help_text="الرسوم الدراسية السنوية لكل طالب في القائمة.")


class RosterTemplateView(APIView):
    @extend_schema(
        operation_id="rosters_template",
        responses={(200, XLSX): OpenApiResponse(OpenApiTypes.BINARY), **ERRORS},
        description="قائمة فارغة بعموديها، بورقة إرشادات.",
    )
    def get(self, request: Request) -> HttpResponse:
        services.rosters_for(current_user(request))
        answer = HttpResponse(reading.template(), content_type=XLSX)
        answer["Content-Disposition"] = 'attachment; filename="metc-students-list.xlsx"'
        return answer


class RosterListView(APIView):
    parser_classes = (MultiPartParser,)

    @extend_schema(
        operation_id="rosters_list",
        responses={200: RosterSerializer(many=True), **ERRORS},
    )
    def get(self, request: Request) -> Response:
        found = services.rosters_for(current_user(request))
        return Response(RosterSerializer(found, many=True).data)

    @extend_schema(
        operation_id="rosters_upload",
        request={"multipart/form-data": RosterUploadSerializer},
        responses={201: RosterDetailSerializer, **ERRORS},
        description=(
            "يقرأ قائمة طلاب جدد أو قدامى ويفحص كل سطر ويحفظها بما وُجد. لا يكتب في ملف "
            "طالب: يجرّب طالباً واحداً ويتراجع عنه، فالقائمة التي يرفضها العام أو الرسوم "
            "تُرفض بسببها."
        ),
    )
    def post(self, request: Request) -> Response:
        services.rosters_for(current_user(request))  # asked before the sent file is read
        serializer = RosterUploadSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        sent = serializer.validated_data
        roster = services.upload(
            actor=current_user(request),
            file_name=sent["file"].name or "",
            content=sent["file"].read(),
            program_id=sent["program_id"],
            admission_year_id=sent["admission_year_id"],
            prior_certificate_type_id=sent["prior_certificate_type_id"],
            tuition_annual=sent["tuition_annual"],
            kind=sent["kind"],
            study_start_year_id=sent["study_start_year_id"],
        )
        return Response(
            RosterDetailSerializer(roster, context={"request": request}).data,
            status=status.HTTP_201_CREATED,
        )


class RosterDetailView(APIView):
    @extend_schema(
        operation_id="rosters_retrieve",
        responses={200: RosterDetailSerializer, **ERRORS},
    )
    def get(self, request: Request, pk: int) -> Response:
        roster = services.rosters_for(current_user(request)).filter(pk=pk).first()
        if roster is None:
            raise Http404
        return Response(RosterDetailSerializer(roster, context={"request": request}).data)


class RosterPostView(APIView):
    @extend_schema(
        operation_id="rosters_post",
        request=None,
        responses={200: RosterDetailSerializer, **ERRORS},
        description=(
            "يرحّل القائمة السليمة: ملف ناقص لكل طالب، وقيد الطالب الجديد في الفصل الأول. "
            "الطالب القديم يُفتح ملفه بفصوله السابقة ويُقيَّد لاحقاً من ملفه. يعمل حتى دقيقة "
            "تقريباً ثم يرد، والقائمة «جاهزة للترحيل» ما بقي سطر: يُعاد الطلب فيكمل، ولا "
            "يُرحَّل سطر مرتين."
        ),
    )
    def post(self, request: Request, pk: int) -> Response:
        roster = services.post_roster(actor=current_user(request), roster_id=pk)
        return Response(RosterDetailSerializer(roster, context={"request": request}).data)


class SemesterFileSerializer(serializers.Serializer[dict[str, Any]]):
    file = serializers.FileField(
        help_text="ملف xlsx: عمود «الرقم الجامعي» وعمود «الفصل الحالي»، سطر لكل طالب."
    )
    reason = serializers.CharField(max_length=300)
    reference = serializers.CharField(max_length=200)
    confirm = serializers.BooleanField(
        default=False,
        help_text="بدونه يُقرأ الملف ويُعرض ما سيُصحَّح ولا يُكتب شيء. به يُنفَّذ التصحيح.",
    )


class SemesterLineSerializer(serializers.Serializer[corrections.Line]):
    row_no = serializers.IntegerField()
    university_no = serializers.CharField()
    semester = serializers.CharField(allow_blank=True)
    state = serializers.ChoiceField(
        choices=[
            (corrections.State.CORRECT, "يُصحَّح"),
            (corrections.State.SAME, "في فصله"),
            (corrections.State.BLANK, "بلا فصل مكتوب"),
            (corrections.State.PROBLEM, "فيه خطأ"),
        ]
    )
    student_id = serializers.IntegerField(allow_null=True)
    name_ar = serializers.CharField(allow_blank=True)
    program = serializers.CharField(allow_blank=True)
    standing = serializers.IntegerField(allow_null=True)
    cancels = serializers.IntegerField()
    restores = serializers.IntegerField(help_text="فصول ألغاها تصحيح سابق وتُعاد.")
    problem = RosterFindingSerializer(allow_null=True)


class SemesterOutcomeSerializer(serializers.Serializer[dict[str, Any]]):
    done = serializers.BooleanField()
    rows = serializers.IntegerField()
    to_correct = serializers.IntegerField()
    same = serializers.IntegerField()
    blank = serializers.IntegerField()
    problems = serializers.IntegerField()
    terms_cancelled = serializers.IntegerField()
    terms_restored = serializers.IntegerField()
    lines = SemesterLineSerializer(many=True)


class SemesterCorrectionsView(APIView):
    parser_classes = (MultiPartParser,)

    @extend_schema(
        operation_id="rosters_semesters_correct",
        request={"multipart/form-data": SemesterFileSerializer},
        responses={200: SemesterOutcomeSerializer, **ERRORS},
        description=(
            "يصحّح الفصل الحالي لطلاب قدامى من ملف. بلا `confirm` يعرض ما سيفعله بكل سطر "
            "ولا يكتب شيئاً. مع `confirm` يُصحَّح كل طلاب الملف أو لا أحد: إن رُفض سطر عاد "
            "الرد كما في القراءة الأولى و`done` خطأ."
        ),
    )
    def post(self, request: Request) -> Response:
        services.rosters_for(current_user(request))  # asked before the sent file is read
        serializer = SemesterFileSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        sent = serializer.validated_data
        outcome = corrections.correct_semesters(
            actor=current_user(request),
            file_name=sent["file"].name or "",
            content=sent["file"].read(),
            reason=sent["reason"],
            reference=sent["reference"],
            confirm=sent["confirm"],
        )
        return Response(SemesterOutcomeSerializer(outcome.as_json()).data)
