"""HTTP for payment permits.

Views translate a request into one command and its result into JSON. They hold
no rules: the role is checked in the command, the scope in the queryset.
"""

from typing import Any

from django.db.models import QuerySet
from django.utils import timezone
from drf_spectacular.utils import OpenApiParameter, extend_schema, extend_schema_field
from rest_framework import generics, serializers, status
from rest_framework.request import Request
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.college.models import AcademicYear
from apps.fees.api import StatementTermSerializer
from apps.fees.models import Charge
from apps.identity.api import UserBriefSerializer, current_user
from apps.kernel.api import ErrorSerializer, MoneyField
from apps.permits import services
from apps.permits.models import Permit, PermitLine
from apps.students.models import Student, TermRegistration

ERRORS = {
    400: ErrorSerializer,
    401: ErrorSerializer,
    403: ErrorSerializer,
    404: ErrorSerializer,
    409: ErrorSerializer,
}

STATES = (*Permit.Status.values, Permit.EXPIRED)


class PermitLineSerializer(serializers.ModelSerializer[PermitLine]):
    charge_id = serializers.IntegerField(read_only=True)
    fee_type = serializers.CharField(source="charge.fee_type", read_only=True)
    fee_label = serializers.CharField(source="charge.get_fee_type_display", read_only=True)
    term = StatementTermSerializer(source="charge.term", read_only=True)
    amount = MoneyField(read_only=True)

    class Meta:
        model = PermitLine
        fields = ("charge_id", "fee_type", "fee_label", "term", "amount")


class PermitStudentSerializer(serializers.ModelSerializer[Student]):
    class Meta:
        model = Student
        fields = ("id", "system_no", "university_no", "name_ar")


class PermitLinkSerializer(serializers.ModelSerializer[Permit]):
    class Meta:
        model = Permit
        fields = ("id", "number")


class PermitSerializer(serializers.ModelSerializer[Permit]):
    kind_label = serializers.CharField(source="get_kind_display", read_only=True)
    state = serializers.SerializerMethodField(
        help_text="حالة الإذن اليوم. «expired» إذن صادر مضى آخر يوم لتحصيله."
    )
    state_label = serializers.SerializerMethodField()
    currency = serializers.CharField(source="currency_id", read_only=True)
    total = MoneyField(read_only=True)
    enrollment_id = serializers.IntegerField(read_only=True)
    student = PermitStudentSerializer(source="enrollment.student", read_only=True)
    program_name = serializers.CharField(source="enrollment.program.name", read_only=True)
    department_name = serializers.CharField(
        source="enrollment.program.department.name", read_only=True
    )
    issued_at = serializers.DateTimeField(source="created_at", read_only=True)
    issued_by = serializers.CharField(source="created_by.full_name", read_only=True)
    cancelled_by = serializers.CharField(
        source="cancelled_by.full_name", read_only=True, allow_null=True
    )
    lines = PermitLineSerializer(many=True, read_only=True)
    replaces = PermitLinkSerializer(
        read_only=True, allow_null=True, help_text="الإذن الذي صدر هذا بديلاً عنه."
    )
    replaced_by = serializers.SerializerMethodField(
        help_text="الإذن البديل لإذن مستبدل، وهو ما يُحصَّل."
    )

    class Meta:
        model = Permit
        fields = (
            "id",
            "number",
            "kind",
            "kind_label",
            "state",
            "state_label",
            "currency",
            "total",
            "expires_on",
            "enrollment_id",
            "student",
            "program_name",
            "department_name",
            "issued_at",
            "issued_by",
            "cancel_reason",
            "cancelled_at",
            "cancelled_by",
            "replaces",
            "replaced_by",
            "lines",
        )

    @extend_schema_field(PermitLinkSerializer(allow_null=True))
    def get_replaced_by(self, permit: Permit) -> dict[str, Any] | None:
        replacement = getattr(permit, "replaced_by", None)
        return None if replacement is None else dict(PermitLinkSerializer(replacement).data)

    @extend_schema_field(serializers.ChoiceField(choices=STATES))
    def get_state(self, permit: Permit) -> str:
        return permit.state_on(timezone.localdate())

    @extend_schema_field(serializers.CharField())
    def get_state_label(self, permit: Permit) -> str:
        return Permit.STATE_LABELS[permit.state_on(timezone.localdate())]


class IssueSerializer(serializers.Serializer[Any]):
    enrollment_id = serializers.IntegerField(min_value=1)
    term_id = serializers.IntegerField(min_value=1)
    expires_on = serializers.DateField(help_text="آخر يوم يُحصَّل فيه الإذن.")
    amount = MoneyField(
        required=False,
        allow_null=True,
        help_text="بعملة الالتحاق. بدونه يصدر الإذن بكل المتبقي على الطالب في الفصل.",
    )
    advance = serializers.BooleanField(
        required=False,
        default=False,
        help_text="إذن الفصلين: من الفصل الأول، يشمل الثاني من العام نفسه في دفعة واحدة.",
    )
    attempt_key = serializers.CharField(
        max_length=80,
        help_text="تولّده الواجهة قبل الإرسال وتعيد به الطلب إن ضاع الرد، فلا يصدر إذنان.",
    )


class ReplaceSerializer(serializers.Serializer[Any]):
    reason = serializers.CharField(max_length=500)
    expires_on = serializers.DateField(help_text="آخر يوم يُحصَّل فيه الإذن البديل.")
    amount = MoneyField(
        required=False,
        allow_null=True,
        help_text="بدونه يصدر البديل بكل المتبقي في فصول الأصل. الأصغر للتقسيط.",
    )
    attempt_key = serializers.CharField(max_length=80)


class CancelSerializer(serializers.Serializer[Any]):
    reason = serializers.CharField(max_length=500)


def _permit(request: Request, pk: int) -> dict[str, Any]:
    permit = services.permits_for(current_user(request)).get(pk=pk)
    return dict(PermitSerializer(permit).data)


class PermitListCreateView(generics.ListAPIView[Permit]):
    """Permits of the enrollments in the caller's departments, the latest first."""

    serializer_class = PermitSerializer

    def get_queryset(self) -> QuerySet[Permit]:
        permits = services.permits_for(current_user(self.request))
        params = self.request.query_params
        enrollment = params.get("enrollment", "")
        if enrollment.isascii() and enrollment.isdigit():
            permits = permits.filter(enrollment_id=int(enrollment))
        if params.get("state") in STATES:
            permits = services.in_state(permits, params["state"])
        return services.search(permits, params.get("q", ""))

    @extend_schema(
        operation_id="permits_list",
        parameters=[
            OpenApiParameter("q", str, description="رقم الإذن، أو جزء من اسم الطالب، أو أحد رقميه"),
            OpenApiParameter("enrollment", int, description="أذونات التحاق بعينه"),
            OpenApiParameter("state", str, enum=STATES, description="أذونات في حالة بعينها"),
        ],
        responses={200: PermitSerializer(many=True), 403: ErrorSerializer},
    )
    def get(self, request: Request, *args: Any, **kwargs: Any) -> Response:
        return super().get(request, *args, **kwargs)

    @extend_schema(
        operation_id="permits_issue",
        request=IssueSerializer,
        responses={201: PermitSerializer, **ERRORS},
    )
    def post(self, request: Request) -> Response:
        serializer = IssueSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        permit = services.issue_permit(actor=current_user(request), **serializer.validated_data)
        return Response(_permit(request, permit.pk), status=status.HTTP_201_CREATED)


class PermitDetailView(generics.RetrieveAPIView[Permit]):
    """A permit outside the caller's departments answers 404, as if it did not exist."""

    serializer_class = PermitSerializer

    def get_queryset(self) -> QuerySet[Permit]:
        return services.permits_for(current_user(self.request))

    @extend_schema(
        operation_id="permits_retrieve",
        responses={200: PermitSerializer, 403: ErrorSerializer, 404: ErrorSerializer},
    )
    def get(self, request: Request, *args: Any, **kwargs: Any) -> Response:
        return super().get(request, *args, **kwargs)


class PermitCancelView(APIView):
    @extend_schema(
        operation_id="permits_cancel",
        request=CancelSerializer,
        responses={200: PermitSerializer, **ERRORS},
    )
    def post(self, request: Request, pk: int) -> Response:
        serializer = CancelSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        permit = services.cancel_permit(
            actor=current_user(request), permit_id=pk, **serializer.validated_data
        )
        return Response(_permit(request, permit.pk))


class PermitReplaceView(APIView):
    @extend_schema(
        operation_id="permits_replace",
        request=ReplaceSerializer,
        responses={201: PermitSerializer, **ERRORS},
    )
    def post(self, request: Request, pk: int) -> Response:
        serializer = ReplaceSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        permit = services.replace_permit(
            actor=current_user(request), permit_id=pk, **serializer.validated_data
        )
        return Response(_permit(request, permit.pk), status=status.HTTP_201_CREATED)


# Closing a year.


class ClosingYearSerializer(serializers.ModelSerializer[AcademicYear]):
    name = serializers.CharField(read_only=True)
    status_label = serializers.CharField(source="get_status_display", read_only=True)
    closed_by = UserBriefSerializer(read_only=True, allow_null=True)

    class Meta:
        model = AcademicYear
        fields = (
            "id",
            "name",
            "status",
            "status_label",
            "close_reference",
            "closed_by",
            "closed_at",
        )


class OpenPermitSerializer(serializers.ModelSerializer[Permit]):
    student = PermitStudentSerializer(source="enrollment.student", read_only=True)
    department = serializers.CharField(source="enrollment.program.department.code")
    currency = serializers.CharField(source="currency_id", read_only=True)
    total = MoneyField(read_only=True)
    state = serializers.SerializerMethodField(help_text="issued أو expired.")

    class Meta:
        model = Permit
        fields = (
            "id",
            "number",
            "student",
            "department",
            "currency",
            "total",
            "expires_on",
            "state",
        )

    def get_state(self, permit: Permit) -> str:
        return permit.state_on(timezone.localdate())


class PendingReviewSerializer(serializers.ModelSerializer[TermRegistration]):
    enrollment_id = serializers.IntegerField(read_only=True)
    student = PermitStudentSerializer(source="enrollment.student", read_only=True)
    department = serializers.CharField(source="enrollment.program.department.code")
    half = serializers.IntegerField(source="term.half")

    class Meta:
        model = TermRegistration
        fields = ("id", "enrollment_id", "student", "department", "half", "semester_no")


class PaidAheadSerializer(serializers.ModelSerializer[Charge]):
    enrollment_id = serializers.IntegerField(read_only=True)
    student = PermitStudentSerializer(source="enrollment.student", read_only=True)
    department = serializers.CharField(source="enrollment.program.department.code")
    half = serializers.IntegerField(source="term.half")
    fee_label = serializers.CharField(source="get_fee_type_display", read_only=True)
    currency = serializers.CharField(source="currency_id", read_only=True)
    paid = MoneyField(read_only=True)

    class Meta:
        model = Charge
        fields = (
            "id",
            "enrollment_id",
            "student",
            "department",
            "half",
            "fee_type",
            "fee_label",
            "currency",
            "paid",
        )


class YearCloseSerializer(serializers.Serializer[Any]):
    year = ClosingYearSerializer()
    open_permits = OpenPermitSerializer(
        many=True, help_text="أذونات صادرة لم تُحصَّل. يبقى العام مفتوحاً ما بقي منها شيء."
    )
    pending_review = PendingReviewSerializer(
        many=True, help_text="قيود رُحِّل إليها أصحابها قبل مراجعتهم الأكاديمية. تُعرض ولا تمنع."
    )
    paid_ahead = PaidAheadSerializer(
        many=True, help_text="بنود سُدِّد منها شيء في فصل لم يُقيَّد فيه الطالب. تُعرض ولا تمنع."
    )


class CloseYearSerializer(serializers.Serializer[Any]):
    reference = serializers.CharField(
        max_length=120, help_text="مرجع قرار الإقفال، مثل رقم المحضر."
    )


class YearCloseView(APIView):
    """Closing a year once no permit of it is left open."""

    @extend_schema(
        operation_id="years_close_preview",
        responses={200: YearCloseSerializer, **ERRORS},
        description="ما يلقاه الإقفال: الأذونات المفتوحة، ومن ينتظر المراجعة، والدفعات المقدمة.",
    )
    def get(self, request: Request, pk: int) -> Response:
        preview = services.year_close_preview(current_user(request), pk)
        return Response(YearCloseSerializer(preview).data)

    @extend_schema(
        operation_id="years_close",
        request=CloseYearSerializer,
        responses={200: YearCloseSerializer, **ERRORS},
        description="يقفل العام بمرجع مكتوب. لا يُفتح بعدها، ولا يصدر فيه إذن ولا يُحصَّل.",
    )
    def post(self, request: Request, pk: int) -> Response:
        serializer = CloseYearSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        done = services.close_year(
            actor=current_user(request), year_id=pk, **serializer.validated_data
        )
        return Response(YearCloseSerializer(done).data)
