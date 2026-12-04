"""HTTP for payment permits.

Views translate a request into one command and its result into JSON. They hold
no rules: the role is checked in the command, the scope in the queryset.
"""

from typing import Any

from django.db.models import QuerySet
from django.shortcuts import get_object_or_404
from django.utils import timezone
from drf_spectacular.utils import OpenApiParameter, extend_schema, extend_schema_field
from rest_framework import generics, serializers, status
from rest_framework.request import Request
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.college.models import AcademicYear
from apps.fees import services as fees
from apps.fees.api import StatementSerializer, StatementTermSerializer
from apps.fees.models import Charge
from apps.identity.api import UserBriefSerializer, current_user
from apps.kernel.api import ErrorSerializer, MoneyField
from apps.kernel.errors import InvalidInput
from apps.permits import services
from apps.permits.models import Permit, PermitBatch, PermitBatchRow, PermitLine
from apps.students import services as students
from apps.students.models import Enrollment, StatusDecision, Student, TermRegistration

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


class ExamIssueSerializer(serializers.Serializer[Any]):
    enrollment_id = serializers.IntegerField(min_value=1)
    term_id = serializers.IntegerField(
        min_value=1, help_text="فصل من عام الطالب فيه ممتحن من الخارج."
    )
    expires_on = serializers.DateField(help_text="آخر يوم يُحصَّل فيه الإذن.")
    attempt_key = serializers.CharField(
        max_length=80,
        help_text="تولّده الواجهة قبل الإرسال وتعيد به الطلب إن ضاع الرد، فلا يصدر إذنان.",
    )


class SettlementIssueSerializer(serializers.Serializer[Any]):
    enrollment_id = serializers.IntegerField(min_value=1)
    expires_on = serializers.DateField(help_text="آخر يوم يُحصَّل فيه الإذن.")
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


class SpendCreditSerializer(serializers.Serializer[Any]):
    enrollment_id = serializers.IntegerField(min_value=1)
    term_id = serializers.IntegerField(
        min_value=1,
        help_text="فصل مقيَّد فيه الطالب، أو فصل من عام هو فيه ممتحن من الخارج.",
    )
    attempt_key = serializers.CharField(
        max_length=80,
        help_text="تولّده الواجهة قبل الإرسال وتعيد به الطلب إن ضاع الرد، فلا يُخصم مرتين.",
    )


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


class ExamPermitView(APIView):
    @extend_schema(
        operation_id="permits_issue_exam",
        request=ExamIssueSerializer,
        responses={201: PermitSerializer, **ERRORS},
    )
    def post(self, request: Request) -> Response:
        serializer = ExamIssueSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        permit = services.issue_exam_permit(
            actor=current_user(request), **serializer.validated_data
        )
        return Response(_permit(request, permit.pk), status=status.HTTP_201_CREATED)


class SettlementPermitView(APIView):
    """A permit for everything a student still owes in the open years, in full."""

    @extend_schema(
        operation_id="permits_issue_settlement",
        request=SettlementIssueSerializer,
        responses={201: PermitSerializer, **ERRORS},
    )
    def post(self, request: Request) -> Response:
        serializer = SettlementIssueSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        permit = services.issue_settlement_permit(
            actor=current_user(request), **serializer.validated_data
        )
        return Response(_permit(request, permit.pk), status=status.HTTP_201_CREATED)


class SpendCreditView(APIView):
    @extend_schema(
        operation_id="permits_spend_credit",
        request=SpendCreditSerializer,
        responses={201: StatementSerializer, **ERRORS},
        description=(
            "يسدّد متبقي فصل من رصيد الطالب بلا إذن، حين يغطيه الرصيد كله، "
            "ويرد كشف الالتحاق بعد الخصم."
        ),
    )
    def post(self, request: Request) -> Response:
        serializer = SpendCreditSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        user = current_user(request)
        enrollment = services.spend_credit(actor=user, **serializer.validated_data)
        return Response(
            StatementSerializer(fees.statement(user, enrollment.pk)).data,
            status=status.HTTP_201_CREATED,
        )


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


# Status decisions: withdrawal, its cancellation, and return.


class DecisionPermitSerializer(serializers.ModelSerializer[Permit]):
    total = MoneyField(read_only=True)
    currency = serializers.CharField(source="currency_id", read_only=True)
    state = serializers.SerializerMethodField()
    state_label = serializers.SerializerMethodField()

    class Meta:
        model = Permit
        fields = ("id", "number", "currency", "total", "expires_on", "state", "state_label")

    def get_state(self, permit: Permit) -> str:
        return permit.state_on(timezone.localdate())

    def get_state_label(self, permit: Permit) -> str:
        return Permit.STATE_LABELS[permit.state_on(timezone.localdate())]


class StatusDecisionSerializer(serializers.ModelSerializer[StatusDecision]):
    enrollment_id = serializers.IntegerField(read_only=True)
    kind_label = serializers.CharField(source="get_kind_display", read_only=True)
    cause_label = serializers.CharField(source="get_cause_display", read_only=True)
    state_label = serializers.CharField(source="get_state_display", read_only=True)
    timing_label = serializers.CharField(source="get_timing_display", read_only=True)
    term = StatementTermSerializer(read_only=True, allow_null=True)
    requested_by = UserBriefSerializer(read_only=True)
    cancelled_by = UserBriefSerializer(read_only=True, allow_null=True)
    permits = DecisionPermitSerializer(many=True, read_only=True)

    class Meta:
        model = StatusDecision
        fields = (
            "id",
            "enrollment_id",
            "kind",
            "kind_label",
            "cause",
            "cause_label",
            "state",
            "state_label",
            "term",
            "timing",
            "timing_label",
            "reason",
            "reference",
            "requested_by",
            "requested_at",
            "approved_at",
            "cancelled_by",
            "cancelled_at",
            "cancel_reason",
            "permits",
        )


class WithdrawalSerializer(serializers.Serializer[Any]):
    cause = serializers.ChoiceField(
        choices=[c for c in StatusDecision.Cause.choices if c[0]],
        help_text="الاختياري يُسدَّد رسمه أولاً، والوفاة والانقطاع يوثَّقان بمرجع دون سداد.",
    )
    reason = serializers.CharField(max_length=300)
    reference = serializers.CharField(max_length=200, required=False, allow_blank=True, default="")
    term_id = serializers.IntegerField(
        min_value=1, required=False, allow_null=True, help_text="للاختياري: الفصل المقيَّد فيه."
    )
    expires_on = serializers.DateField(
        required=False, allow_null=True, help_text="للاختياري: آخر يوم لتحصيل رسم الانسحاب."
    )
    attempt_key = serializers.CharField(max_length=80)


class FreezeSerializer(serializers.Serializer[Any]):
    term_id = serializers.IntegerField(min_value=1, help_text="الفصل المقيَّد فيه الطالب.")
    expires_on = serializers.DateField(help_text="آخر يوم لتحصيل ما يطلبه التجميد.")
    reason = serializers.CharField(max_length=300)
    reference = serializers.CharField(max_length=200, required=False, allow_blank=True, default="")
    attempt_key = serializers.CharField(max_length=80)


class ReturnSerializer(serializers.Serializer[Any]):
    reason = serializers.CharField(max_length=300)
    reference = serializers.CharField(max_length=200)


def _decision(pk: int) -> dict[str, Any]:
    decision = StatusDecision.objects.select_related(
        "term__year", "requested_by", "cancelled_by"
    ).get(pk=pk)
    return dict(StatusDecisionSerializer(decision).data)


class EnrollmentDecisionsView(APIView):
    """The status decisions of an enrollment, the latest first. Outside scope answers 404."""

    @extend_schema(
        operation_id="enrollment_decisions_list",
        responses={200: StatusDecisionSerializer(many=True), 404: ErrorSerializer},
    )
    def get(self, request: Request, pk: int) -> Response:
        enrollment = get_object_or_404(students.enrollments_for(current_user(request)), pk=pk)
        decisions = (
            StatusDecision.objects.filter(enrollment=enrollment)
            .select_related("term__year", "requested_by", "cancelled_by")
            .prefetch_related("permits")
            .order_by("-requested_at", "-id")
        )
        return Response(StatusDecisionSerializer(decisions, many=True).data)


class EnrollmentWithdrawalView(APIView):
    @extend_schema(
        operation_id="enrollment_withdrawal",
        request=WithdrawalSerializer,
        responses={201: StatusDecisionSerializer, **ERRORS},
    )
    def post(self, request: Request, pk: int) -> Response:
        serializer = WithdrawalSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        decision = services.request_withdrawal(
            actor=current_user(request), enrollment_id=pk, **serializer.validated_data
        )
        return Response(_decision(decision.pk), status=status.HTTP_201_CREATED)


class EnrollmentReturnView(APIView):
    @extend_schema(
        operation_id="enrollment_return",
        request=ReturnSerializer,
        responses={201: StatusDecisionSerializer, **ERRORS},
    )
    def post(self, request: Request, pk: int) -> Response:
        serializer = ReturnSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        decision = students.return_from_withdrawal(
            actor=current_user(request), enrollment_id=pk, **serializer.validated_data
        )
        return Response(_decision(decision.pk), status=status.HTTP_201_CREATED)


class EnrollmentFreezeView(APIView):
    @extend_schema(
        operation_id="enrollment_freeze",
        request=FreezeSerializer,
        responses={201: StatusDecisionSerializer, **ERRORS},
    )
    def post(self, request: Request, pk: int) -> Response:
        serializer = FreezeSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        decision = services.request_freeze(
            actor=current_user(request), enrollment_id=pk, **serializer.validated_data
        )
        return Response(_decision(decision.pk), status=status.HTTP_201_CREATED)


class EnrollmentUnfreezeView(APIView):
    @extend_schema(
        operation_id="enrollment_unfreeze",
        request=ReturnSerializer,
        responses={201: StatusDecisionSerializer, **ERRORS},
    )
    def post(self, request: Request, pk: int) -> Response:
        serializer = ReturnSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        decision = students.unfreeze(
            actor=current_user(request), enrollment_id=pk, **serializer.validated_data
        )
        return Response(_decision(decision.pk), status=status.HTTP_201_CREATED)


class EnrollmentUnsuspendView(APIView):
    @extend_schema(
        operation_id="enrollment_unsuspend",
        request=ReturnSerializer,
        responses={201: StatusDecisionSerializer, **ERRORS},
    )
    def post(self, request: Request, pk: int) -> Response:
        serializer = ReturnSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        decision = students.unsuspend(
            actor=current_user(request), enrollment_id=pk, **serializer.validated_data
        )
        return Response(_decision(decision.pk), status=status.HTTP_201_CREATED)


class EnrollmentGraduateView(APIView):
    @extend_schema(
        operation_id="enrollment_graduate",
        request=ReturnSerializer,
        responses={201: StatusDecisionSerializer, **ERRORS},
    )
    def post(self, request: Request, pk: int) -> Response:
        serializer = ReturnSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        decision = students.graduate(
            actor=current_user(request), enrollment_id=pk, **serializer.validated_data
        )
        return Response(_decision(decision.pk), status=status.HTTP_201_CREATED)


class DecisionCancelView(APIView):
    @extend_schema(
        operation_id="decisions_cancel",
        request=CancelSerializer,
        responses={200: StatusDecisionSerializer, **ERRORS},
    )
    def post(self, request: Request, pk: int) -> Response:
        serializer = CancelSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        decision = services.cancel_request(
            actor=current_user(request), decision_id=pk, **serializer.validated_data
        )
        return Response(_decision(decision.pk))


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


class ToSuspendSerializer(serializers.ModelSerializer[Enrollment]):
    enrollment_id = serializers.IntegerField(source="pk", read_only=True)
    student = PermitStudentSerializer(read_only=True)
    department = serializers.CharField(source="program.department.code")
    currency = serializers.CharField(source="currency_id", read_only=True)
    year_net = MoneyField(read_only=True, help_text="ما يطلبه العام من الطالب.")

    class Meta:
        model = Enrollment
        fields = ("enrollment_id", "student", "department", "currency", "year_net")


class RunningBatchSerializer(serializers.ModelSerializer[PermitBatch]):
    class Meta:
        model = PermitBatch
        fields = ("id", "semester_no", "expires_on", "started_at")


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
    running_batches = RunningBatchSerializer(
        many=True, help_text="إصدارات جماعية لم تكتمل. يبقى العام مفتوحاً حتى تُستأنف وتكتمل."
    )
    to_suspend = ToSuspendSerializer(
        many=True,
        help_text=(
            "طلاب نشطون قُيِّدوا في الفصلين ولم يُسدَّد من رسوم العام شيء. يوقفهم الإقفال "
            "مالياً بمرجعه. بعد الإقفال: من أُوقف فعلاً. لا يمنعون الإقفال."
        ),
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
        description=(
            "ما يلقاه الإقفال: الأذونات المفتوحة، ومن ينتظر المراجعة، والدفعات المقدمة، "
            "ومن سيوقفه الإقفال مالياً."
        ),
    )
    def get(self, request: Request, pk: int) -> Response:
        preview = services.year_close_preview(current_user(request), pk)
        return Response(YearCloseSerializer(preview).data)

    @extend_schema(
        operation_id="years_close",
        request=CloseYearSerializer,
        responses={200: YearCloseSerializer, **ERRORS},
        description=(
            "يقفل العام بمرجع مكتوب. لا يُفتح بعدها، ولا يصدر فيه إذن ولا يُحصَّل. "
            "ويوقف مالياً بالمرجع نفسه من قُيِّد في الفصلين ولم يسدد شيئاً."
        ),
    )
    def post(self, request: Request, pk: int) -> Response:
        serializer = CloseYearSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        done = services.close_year(
            actor=current_user(request), year_id=pk, **serializer.validated_data
        )
        return Response(YearCloseSerializer(done).data)


# Issuing a semester's permits at once.


class BatchYearSerializer(serializers.ModelSerializer[AcademicYear]):
    name = serializers.CharField(read_only=True)

    class Meta:
        model = AcademicYear
        fields = ("id", "name")


class BatchRegistrationSerializer(serializers.ModelSerializer[TermRegistration]):
    enrollment_id = serializers.IntegerField(read_only=True)
    student = PermitStudentSerializer(source="enrollment.student", read_only=True)
    department = serializers.CharField(source="enrollment.program.department.code")
    currency = serializers.CharField(source="enrollment.currency_id")
    kind_label = serializers.CharField(source="get_kind_display", read_only=True)

    class Meta:
        model = TermRegistration
        fields = (
            "id",
            "enrollment_id",
            "student",
            "department",
            "currency",
            "semester_no",
            "kind",
            "kind_label",
        )


class BatchSerializer(serializers.Serializer[Any]):
    """A batch with its counts. `waiting` is what a run cut off left to issue."""

    id = serializers.IntegerField(source="batch.pk")
    year = BatchYearSerializer(source="batch.year")
    semester_no = serializers.IntegerField(source="batch.semester_no")
    half = serializers.IntegerField(source="batch.term.half")
    expires_on = serializers.DateField(source="batch.expires_on")
    status = serializers.ChoiceField(source="batch.status", choices=PermitBatch.Status.choices)
    status_label = serializers.CharField(source="batch.get_status_display")
    started_by = UserBriefSerializer(source="batch.started_by")
    started_at = serializers.DateTimeField(source="batch.started_at")
    finished_at = serializers.DateTimeField(source="batch.finished_at", allow_null=True)
    issued = serializers.IntegerField(help_text="من صدر له إذن.")
    excluded = serializers.IntegerField(help_text="من استُبعد، ولكلٍّ سببه.")
    waiting = serializers.IntegerField(
        help_text="قيود لم يصل إليها الإصدار بعد. صفر بعد اكتماله، وأكثر منه إن انقطع."
    )


class BatchPermitSerializer(serializers.ModelSerializer[Permit]):
    currency = serializers.CharField(source="currency_id", read_only=True)
    total = MoneyField(read_only=True)

    class Meta:
        model = Permit
        fields = ("id", "number", "currency", "total")


class BatchRowSerializer(serializers.ModelSerializer[PermitBatchRow]):
    registration = BatchRegistrationSerializer(read_only=True)
    outcome_label = serializers.CharField(source="get_outcome_display", read_only=True)
    permit = BatchPermitSerializer(read_only=True, allow_null=True)

    class Meta:
        model = PermitBatchRow
        fields = ("registration", "outcome", "outcome_label", "reason", "note", "permit")


class BatchReportSerializer(BatchSerializer):
    rows = BatchRowSerializer(many=True, help_text="نتيجة كل قيد: إذن صدر، أو استبعاد وسببه.")


class BatchCandidateSerializer(serializers.Serializer[Any]):
    registration = BatchRegistrationSerializer()
    due = MoneyField(help_text="المتبقي على الطالب في الفصل بعد خصم رصيده، بعملته. به يصدر الإذن.")
    credit = MoneyField(
        help_text="ما يُخصم من رصيد الطالب قبل الإذن، وصفر لمن لا رصيد له أو لمن استُبعد."
    )
    reason = serializers.CharField(help_text="رمز الاستبعاد، فارغ لمن يصدر له إذن.")
    note = serializers.CharField()


class BatchPreviewSerializer(serializers.Serializer[Any]):
    year = BatchYearSerializer()
    semester_no = serializers.IntegerField()
    half = serializers.IntegerField(source="term.half")
    batch = serializers.SerializerMethodField(
        help_text="إصدار الفصل إن بدأ. لا يصدر غيره، والجاري يُستأنف."
    )
    to_issue = BatchCandidateSerializer(many=True)
    excluded = BatchCandidateSerializer(many=True)

    @extend_schema_field(BatchSerializer(allow_null=True))
    def get_batch(self, preview: services.BatchPreview) -> dict[str, Any] | None:
        if preview.batch is None:
            return None
        return dict(BatchSerializer(services.batch_summary(preview.batch)).data)


class StartBatchSerializer(serializers.Serializer[Any]):
    year_id = serializers.IntegerField(min_value=1)
    semester_no = serializers.IntegerField(min_value=1)
    expires_on = serializers.DateField(help_text="آخر يوم يُحصَّل فيه كل إذن من الإصدار.")
    attempt_key = serializers.CharField(max_length=80)


def _number(request: Request, name: str) -> int | None:
    value = request.query_params.get(name, "")
    return int(value) if value.isascii() and value.isdigit() else None


class PermitBatchListView(APIView):
    @extend_schema(
        operation_id="permit_batches_list",
        parameters=[OpenApiParameter("year", int, description="إصدارات عام بعينه")],
        responses={200: BatchSerializer(many=True), 403: ErrorSerializer},
    )
    def get(self, request: Request) -> Response:
        found = services.batches(current_user(request), _number(request, "year"))
        return Response(BatchSerializer(found, many=True).data)

    @extend_schema(
        operation_id="permit_batches_issue",
        request=StartBatchSerializer,
        responses={201: BatchReportSerializer, **ERRORS},
        description=(
            "يصدر أذونات فصل دراسي من عام مرة واحدة، ويجيب بتقرير التنفيذ. "
            "المفتاح نفسه يجيب بالإصدار نفسه ويكمله إن انقطع."
        ),
    )
    def post(self, request: Request) -> Response:
        serializer = StartBatchSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        actor = current_user(request)
        batch = services.start_batch(actor=actor, **serializer.validated_data)
        if batch.status == PermitBatch.Status.RUNNING:
            services.run_batch(actor=actor, batch_id=batch.pk)
        report = services.batch_report(actor, batch.pk)
        return Response(BatchReportSerializer(report).data, status=status.HTTP_201_CREATED)


class PermitBatchPreviewView(APIView):
    @extend_schema(
        operation_id="permit_batches_preview",
        parameters=[
            OpenApiParameter("year", int, required=True),
            OpenApiParameter("semester_no", int, required=True),
        ],
        responses={200: BatchPreviewSerializer, **ERRORS},
        description="من يصدر له إذن ومن يُستبعد ولماذا، دون إصدار شيء.",
    )
    def get(self, request: Request) -> Response:
        year, semester_no = _number(request, "year"), _number(request, "semester_no")
        if year is None or semester_no is None:
            raise InvalidInput("YEAR_AND_SEMESTER_REQUIRED", "اختر العام والفصل الدراسي.")
        preview = services.batch_preview(current_user(request), year, semester_no)
        return Response(BatchPreviewSerializer(preview).data)


class PermitBatchDetailView(APIView):
    @extend_schema(
        operation_id="permit_batches_retrieve",
        responses={200: BatchReportSerializer, **ERRORS},
    )
    def get(self, request: Request, pk: int) -> Response:
        report = services.batch_report(current_user(request), pk)
        return Response(BatchReportSerializer(report).data)


class PermitBatchResumeView(APIView):
    @extend_schema(
        operation_id="permit_batches_resume",
        request=None,
        responses={200: BatchReportSerializer, **ERRORS},
        description="يكمل إصداراً انقطع من القيود التي لا نتيجة لها، دون تكرار ما صدر.",
    )
    def post(self, request: Request, pk: int) -> Response:
        actor = current_user(request)
        services.run_batch(actor=actor, batch_id=pk)
        return Response(BatchReportSerializer(services.batch_report(actor, pk)).data)
