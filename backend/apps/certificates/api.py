"""HTTP for certificate requests.

Views translate a request into one command and its result into JSON. They hold no
rules: the role is checked in the command, the scope in the queryset.
"""

from collections.abc import Callable
from datetime import date
from typing import Any

from django.db.models import F, QuerySet
from django.http import Http404
from drf_spectacular.utils import OpenApiParameter, extend_schema, extend_schema_field
from rest_framework import generics, serializers, status
from rest_framework.request import Request
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.access import policy
from apps.certificates import services
from apps.certificates.models import (
    CertificateRequest,
    CertificateTransition,
    DuesReview,
    Office,
)
from apps.identity.api import current_user
from apps.kernel.api import ErrorSerializer, MoneyField
from apps.students.models import TermRegistration

ERRORS = {
    400: ErrorSerializer,
    401: ErrorSerializer,
    403: ErrorSerializer,
    404: ErrorSerializer,
    409: ErrorSerializer,
}


class CertificateTransitionSerializer(serializers.ModelSerializer[CertificateTransition]):
    from_label = serializers.SerializerMethodField()
    to_label = serializers.CharField(source="get_to_status_display", read_only=True)
    office_label = serializers.CharField(source="get_office_display", read_only=True)
    actor = serializers.CharField(source="actor.full_name", read_only=True)
    reason = serializers.SerializerMethodField(
        help_text="سبب الخطوة. خطوات المالية فارغة لمن لا يطّلع على ملفات الطلاب."
    )

    class Meta:
        model = CertificateTransition
        fields = (
            "id",
            "from_status",
            "from_label",
            "to_status",
            "to_label",
            "office",
            "office_label",
            "actor",
            "reason",
            "at",
        )
        read_only_fields = fields

    def get_from_label(self, step: CertificateTransition) -> str:
        return step.get_from_status_display() if step.from_status else ""

    def get_reason(self, step: CertificateTransition) -> str:
        # What a student owes stays with those who read the student's account.
        if step.office == Office.FINANCE and not self.context.get("money", False):
            return ""
        return step.reason


class DuesReviewSerializer(serializers.ModelSerializer[DuesReview]):
    outcome_label = serializers.CharField(source="get_outcome_display", read_only=True)
    owed = MoneyField(
        read_only=True, allow_null=True, help_text="فارغ لمن لا يطّلع على ملفات الطلاب."
    )
    currency = serializers.CharField(source="currency_id", read_only=True, allow_null=True)
    reviewed_by = serializers.CharField(source="reviewed_by.full_name", read_only=True)

    class Meta:
        model = DuesReview
        fields = ("outcome", "outcome_label", "owed", "currency", "reviewed_by", "reviewed_at")
        read_only_fields = fields


class CertificateRequestSerializer(serializers.ModelSerializer[CertificateRequest]):
    kind_name = serializers.CharField(source="kind.name", read_only=True)
    needs_passport = serializers.BooleanField(source="kind.needs_passport", read_only=True)
    student_id = serializers.IntegerField(source="enrollment.student_id", read_only=True)
    system_no = serializers.CharField(source="enrollment.student.system_no", read_only=True)
    program = serializers.CharField(source="enrollment.program.name", read_only=True)
    department = serializers.CharField(source="enrollment.program.department.name", read_only=True)
    status_label = serializers.CharField(source="get_status_display", read_only=True)
    waits_on = serializers.SerializerMethodField(
        help_text="المكتب الذي تنتظره الخطوة التالية. فارغ للطلب المنتهي."
    )
    waits_on_label = serializers.SerializerMethodField()
    waiting_since = serializers.DateTimeField(
        read_only=True,
        allow_null=True,
        help_text="منذ متى الطلب في حالته: وقت آخر خطوة أدخلته فيها.",
    )
    dues = serializers.SerializerMethodField(
        help_text="آخر مراجعة للمستحقات من المالية. فارغ قبل أول مراجعة."
    )
    admin_status = serializers.CharField(source="enrollment.admin_status", read_only=True)
    admin_status_label = serializers.CharField(
        source="enrollment.get_admin_status_display", read_only=True
    )
    created_by = serializers.CharField(source="created_by.full_name", read_only=True)

    class Meta:
        model = CertificateRequest
        fields: tuple[str, ...] = (
            "id",
            "number",
            "enrollment",
            "student_id",
            "system_no",
            "program",
            "department",
            "admin_status",
            "admin_status_label",
            "kind",
            "kind_name",
            "needs_passport",
            "name_ar",
            "name_en",
            "specialisation",
            "passport_no",
            "status",
            "status_label",
            "waits_on",
            "waits_on_label",
            "waiting_since",
            "version",
            "dues",
            "cancel_reason",
            "printed_on",
            "print_note",
            "delivered_on",
            "received_by",
            "created_by",
            "created_at",
        )
        read_only_fields: tuple[str, ...] = fields

    def get_waits_on(self, request: CertificateRequest) -> str:
        return services.WAITS_ON[request.status] or ""

    @extend_schema_field(DuesReviewSerializer(allow_null=True))
    def get_dues(self, request: CertificateRequest) -> dict[str, Any] | None:
        reviews = list(request.dues_reviews.all())
        if not reviews:
            return None
        latest = max(reviews, key=lambda review: review.pk)
        shown = dict(DuesReviewSerializer(latest).data)
        if not self.context.get("money", False):
            shown.update(owed=None, currency=None)
        return shown

    def get_waits_on_label(self, request: CertificateRequest) -> str:
        office = services.WAITS_ON[request.status]
        return Office(office).label if office else ""


class CertificateRegistrationSerializer(serializers.ModelSerializer[TermRegistration]):
    """A term the student was registered in: what academic affairs reads to decide."""

    year = serializers.CharField(source="term.year.name", read_only=True)
    half = serializers.IntegerField(source="term.half", read_only=True)
    half_label = serializers.CharField(source="term.get_half_display", read_only=True)
    kind_label = serializers.CharField(source="get_kind_display", read_only=True)
    academic_decision_label = serializers.CharField(
        source="get_academic_decision_display", read_only=True
    )

    class Meta:
        model = TermRegistration
        fields = (
            "year",
            "half",
            "half_label",
            "semester_no",
            "level_no",
            "kind",
            "kind_label",
            "academic_decision",
            "academic_decision_label",
        )
        read_only_fields = fields


class RequestFeeSerializer(serializers.Serializer[Any]):
    """The certificate's fee as raised, and the latest permit issued for it."""

    total = MoneyField(allow_null=True, help_text="فارغ لمن لا يطّلع على المبالغ.")
    paid = MoneyField(allow_null=True)
    currency = serializers.CharField(allow_null=True)
    term = serializers.CharField(help_text="الفصل الذي رُفع عليه الرسم.")
    permit_id = serializers.IntegerField(allow_null=True)
    permit_number = serializers.IntegerField(
        allow_null=True, help_text="فارغ إن سُدِّد من الرصيد بلا إذن."
    )
    permit_status = serializers.CharField(allow_null=True)
    permit_status_label = serializers.CharField(allow_null=True)


class CertificateRequestDetailSerializer(CertificateRequestSerializer):
    transitions = CertificateTransitionSerializer(many=True, read_only=True)
    registrations = serializers.SerializerMethodField(
        help_text="فصول الطالب في هذا الالتحاق، الأقدم أولاً، بلا سدادها."
    )
    fee = serializers.SerializerMethodField(help_text="رسم الشهادة بعد إصدار إذنه. فارغ قبله.")

    class Meta(CertificateRequestSerializer.Meta):
        fields = (
            *CertificateRequestSerializer.Meta.fields,
            "transitions",
            "registrations",
            "fee",
        )
        read_only_fields = fields

    @extend_schema_field(RequestFeeSerializer(allow_null=True))
    def get_fee(self, request: CertificateRequest) -> dict[str, Any] | None:
        charge = request.fee_charge
        if charge is None:
            return None
        permit = services.fee_permit(request)
        money = self.context.get("money", False)
        return dict(
            RequestFeeSerializer(
                {
                    "total": charge.net if money else None,
                    "paid": charge.paid if money else None,
                    "currency": charge.currency_id if money else None,
                    "term": str(charge.term),
                    "permit_id": None if permit is None else permit.pk,
                    "permit_number": None if permit is None else permit.number,
                    "permit_status": None if permit is None else permit.status,
                    "permit_status_label": None if permit is None else permit.get_status_display(),
                }
            ).data
        )

    @extend_schema_field(CertificateRegistrationSerializer(many=True))
    def get_registrations(self, request: CertificateRequest) -> list[dict[str, Any]]:
        terms = (
            TermRegistration.objects.filter(enrollment_id=request.enrollment_id)
            .select_related("term__year")
            .order_by("term__year__start_year", "term__half", "id")
        )
        return list(CertificateRegistrationSerializer(terms, many=True).data)


class CertificateWordingSerializer(serializers.Serializer[Any]):
    name_ar = serializers.CharField(max_length=400, trim_whitespace=False)
    name_en = serializers.CharField(max_length=400, trim_whitespace=False)
    specialisation = serializers.CharField(max_length=400, trim_whitespace=False)
    passport_no = serializers.CharField(
        max_length=100, required=False, allow_blank=True, default="", trim_whitespace=False
    )
    attempt_key = serializers.CharField(max_length=80)

    def wording(self) -> services.Wording:
        data = self.validated_data
        return services.Wording(
            name_ar=data["name_ar"],
            name_en=data["name_en"],
            specialisation=data["specialisation"],
            passport_no=data["passport_no"],
        )


class CertificateSubmitSerializer(CertificateWordingSerializer):
    enrollment = serializers.IntegerField(min_value=1)
    kind = serializers.IntegerField(min_value=1)


class CertificateChangeSerializer(CertificateWordingSerializer):
    version = serializers.IntegerField(min_value=1)


class CertificateReferSerializer(serializers.Serializer[Any]):
    version = serializers.IntegerField(min_value=1)
    attempt_key = serializers.CharField(max_length=80)


class CertificateReviewSerializer(serializers.Serializer[Any]):
    attempt_key = serializers.CharField(max_length=80)


class CertificateDecideSerializer(serializers.Serializer[Any]):
    outcome = serializers.ChoiceField(
        choices=list(services.OUTCOMES), help_text="مؤهل، أو يحتاج استكمالاً، أو غير مؤهل."
    )
    reason = serializers.CharField(
        max_length=2000,
        required=False,
        allow_blank=True,
        default="",
        trim_whitespace=False,
        help_text="المطلوب استكماله، أو سبب عدم الأهلية. اختياري للمؤهل.",
    )
    attempt_key = serializers.CharField(max_length=80)


class CertificateFeePermitSerializer(serializers.Serializer[Any]):
    term_id = serializers.IntegerField(
        required=False,
        allow_null=True,
        default=None,
        help_text="الفصل الذي يُرفع عليه الرسم، في عام مفتوح. لا يُطلب عند إعادة إصدار إذن أُلغي.",
    )
    expires_on = serializers.DateField(help_text="آخر يوم للتحصيل.")
    attempt_key = serializers.CharField(max_length=80)


class CertificatePrintSerializer(serializers.Serializer[Any]):
    printed_on = serializers.DateField(help_text="يوم الطباعة: من تأكيد سداد الرسم إلى اليوم.")
    note = serializers.CharField(
        max_length=2000,
        required=False,
        allow_blank=True,
        default="",
        trim_whitespace=False,
        help_text="أين طُبعت أو مرجعها. اختيارية.",
    )
    attempt_key = serializers.CharField(max_length=80)


class CertificateDeliverySerializer(serializers.Serializer[Any]):
    delivered_on = serializers.DateField(help_text="يوم التسليم: من يوم الطباعة إلى اليوم.")
    received_by = serializers.CharField(
        max_length=2000, trim_whitespace=False, help_text="اسم من استلم الشهادة."
    )
    attempt_key = serializers.CharField(max_length=80)


class CertificateCancelSerializer(serializers.Serializer[Any]):
    reason = serializers.CharField(max_length=2000, trim_whitespace=False)
    attempt_key = serializers.CharField(max_length=80)


def _money(user: Any) -> bool:
    """Whether the reader sees what a student owes: those who read student files do."""
    return policy.can_read_student_files(user)


def _shown(user: Any, request: CertificateRequest) -> Response:
    found = services.requests_for(user).prefetch_related("transitions__actor").get(pk=request.pk)
    return Response(CertificateRequestDetailSerializer(found, context={"money": _money(user)}).data)


def _registry(user: Any) -> None:
    policy.student_files_scope(user, write=True)


def _visible(request: Request, pk: int, role: Callable[[Any], object] | None = None) -> Any:
    """The user, once the request is one they read. The command's role is checked first,
    so a role with no part in the command is refused as such, not told the request is missing."""
    actor = current_user(request)
    if role is not None:
        role(actor)
    if not services.requests_for(actor).filter(pk=pk).exists():
        raise Http404
    return actor


def _day(given: str) -> date | None:
    """A day given as YYYY-MM-DD; anything else is none."""
    try:
        return date.fromisoformat(given)
    except ValueError:
        return None


class CertificateRequestListCreateView(generics.ListAPIView[CertificateRequest]):
    """Certificate requests of the user's departments, the latest first."""

    serializer_class = CertificateRequestSerializer

    def get_serializer_context(self) -> dict[str, Any]:
        return {**super().get_serializer_context(), "money": _money(current_user(self.request))}

    def get_queryset(self) -> QuerySet[CertificateRequest]:
        requests = services.requests_for(current_user(self.request))
        wanted = self.request.query_params.get("status", "")
        if wanted:
            requests = requests.filter(status=wanted)
        params = self.request.query_params
        enrollment = params.get("enrollment", "")
        if enrollment.isdecimal():
            requests = requests.filter(enrollment_id=int(enrollment))
        kind = params.get("kind", "")
        if kind.isdecimal():
            requests = requests.filter(kind_id=int(kind))
        department = params.get("department", "")
        if department.isdecimal():
            requests = requests.filter(enrollment__program__department_id=int(department))
        decision = params.get("decision", "")
        if decision in services.OUTCOMES:
            requests = services.decided(
                requests,
                decision,
                since=_day(params.get("decided_from", "")),
                until=_day(params.get("decided_to", "")),
            )
        if params.get("order") == "waiting":
            requests = requests.order_by(F("waiting_since").asc(), "number")
        return requests

    @extend_schema(
        operation_id="certificate_requests_list",
        parameters=[
            OpenApiParameter(
                "status",
                str,
                enum=list(CertificateRequest.Status.values),
                description="حالة الطلب",
            ),
            OpenApiParameter("enrollment", int, description="طلبات التحاق واحد"),
            OpenApiParameter("kind", int, description="نوع الشهادة"),
            OpenApiParameter("department", int, description="قسم الطالب"),
            OpenApiParameter(
                "decision",
                str,
                enum=list(services.OUTCOMES),
                description="ما قررته الشؤون العلمية في الطلب، ولو تغيّرت حالته بعد ذلك",
            ),
            OpenApiParameter("decided_from", str, description="قرار من يوم (YYYY-MM-DD)"),
            OpenApiParameter("decided_to", str, description="قرار إلى يوم (YYYY-MM-DD)"),
            OpenApiParameter(
                "order",
                str,
                enum=["waiting"],
                description="waiting: الأطول انتظاراً في حالته أولاً، بدل الأحدث رقماً",
            ),
        ],
        responses={200: CertificateRequestSerializer(many=True), 403: ErrorSerializer},
    )
    def get(self, request: Request, *args: Any, **kwargs: Any) -> Response:
        return super().get(request, *args, **kwargs)

    @extend_schema(
        operation_id="certificate_requests_submit",
        request=CertificateSubmitSerializer,
        responses={201: CertificateRequestDetailSerializer, **ERRORS},
    )
    def post(self, request: Request) -> Response:
        serializer = CertificateSubmitSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        actor = current_user(request)
        data = serializer.validated_data
        written = services.submit_request(
            actor=actor,
            enrollment_id=data["enrollment"],
            kind_id=data["kind"],
            wording=serializer.wording(),
            attempt_key=data["attempt_key"],
        )
        response = _shown(actor, written)
        response.status_code = status.HTTP_201_CREATED
        return response


class CertificateRequestDetailView(APIView):
    """One request with its tracking. What will be printed is corrected while it is prepared."""

    @extend_schema(
        operation_id="certificate_requests_read",
        responses={
            200: CertificateRequestDetailSerializer,
            403: ErrorSerializer,
            404: ErrorSerializer,
        },
    )
    def get(self, request: Request, pk: int) -> Response:
        actor = _visible(request, pk)
        return _shown(actor, CertificateRequest(pk=pk))

    @extend_schema(
        operation_id="certificate_requests_change",
        request=CertificateChangeSerializer,
        responses={200: CertificateRequestDetailSerializer, **ERRORS},
    )
    def patch(self, request: Request, pk: int) -> Response:
        actor = _visible(request, pk, _registry)
        serializer = CertificateChangeSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data
        written = services.change_request(
            actor=actor,
            request_id=pk,
            version=data["version"],
            wording=serializer.wording(),
            attempt_key=data["attempt_key"],
        )
        return _shown(actor, written)


class CertificateRequestReferView(APIView):
    @extend_schema(
        operation_id="certificate_requests_refer_to_finance",
        request=CertificateReferSerializer,
        responses={200: CertificateRequestDetailSerializer, **ERRORS},
    )
    def post(self, request: Request, pk: int) -> Response:
        actor = _visible(request, pk, _registry)
        serializer = CertificateReferSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        written = services.refer_to_finance(actor=actor, request_id=pk, **serializer.validated_data)
        return _shown(actor, written)


class CertificateRequestReviewDuesView(APIView):
    @extend_schema(
        operation_id="certificate_requests_review_dues",
        request=CertificateReviewSerializer,
        responses={200: CertificateRequestDetailSerializer, **ERRORS},
    )
    def post(self, request: Request, pk: int) -> Response:
        actor = _visible(request, pk, policy.collection_scope)
        serializer = CertificateReviewSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        written = services.review_dues(actor=actor, request_id=pk, **serializer.validated_data)
        return _shown(actor, written)


class CertificateRequestReferToAcademicView(APIView):
    @extend_schema(
        operation_id="certificate_requests_refer_to_academic",
        request=CertificateReferSerializer,
        responses={200: CertificateRequestDetailSerializer, **ERRORS},
    )
    def post(self, request: Request, pk: int) -> Response:
        actor = _visible(request, pk, _registry)
        serializer = CertificateReferSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        written = services.refer_to_academic(
            actor=actor, request_id=pk, **serializer.validated_data
        )
        return _shown(actor, written)


class CertificateRequestDecideView(APIView):
    """Academic affairs decides whether the student is eligible for this certificate."""

    @extend_schema(
        operation_id="certificate_requests_decide",
        request=CertificateDecideSerializer,
        responses={200: CertificateRequestDetailSerializer, **ERRORS},
    )
    def post(self, request: Request, pk: int) -> Response:
        actor = _visible(request, pk, policy.require_eligibility_reviewer)
        serializer = CertificateDecideSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        written = services.decide_eligibility(
            actor=actor, request_id=pk, **serializer.validated_data
        )
        return _shown(actor, written)


class CertificateRequestFeePermitView(APIView):
    """The registrar asks for the fee of an eligible request: a permit, or credit that covers it."""

    @extend_schema(
        operation_id="certificate_requests_issue_fee_permit",
        request=CertificateFeePermitSerializer,
        responses={200: CertificateRequestDetailSerializer, **ERRORS},
    )
    def post(self, request: Request, pk: int) -> Response:
        actor = _visible(request, pk, _registry)
        serializer = CertificateFeePermitSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        written = services.issue_fee_permit(actor=actor, request_id=pk, **serializer.validated_data)
        return _shown(actor, written)


class CertificateRequestConfirmFeeView(APIView):
    """Finance confirms the fee was paid in full, and the certificate is ready to print."""

    @extend_schema(
        operation_id="certificate_requests_confirm_fee",
        request=CertificateReviewSerializer,
        responses={200: CertificateRequestDetailSerializer, **ERRORS},
    )
    def post(self, request: Request, pk: int) -> Response:
        actor = _visible(request, pk, policy.collection_scope)
        serializer = CertificateReviewSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        written = services.confirm_fee(actor=actor, request_id=pk, **serializer.validated_data)
        return _shown(actor, written)


class CertificateRequestRecordPrintView(APIView):
    """The registrar records the day the certificate was printed outside."""

    @extend_schema(
        operation_id="certificate_requests_record_print",
        request=CertificatePrintSerializer,
        responses={200: CertificateRequestDetailSerializer, **ERRORS},
    )
    def post(self, request: Request, pk: int) -> Response:
        actor = _visible(request, pk, _registry)
        serializer = CertificatePrintSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        written = services.record_print(actor=actor, request_id=pk, **serializer.validated_data)
        return _shown(actor, written)


class CertificateRequestDeliverView(APIView):
    """The registrar records who received the certificate, and when."""

    @extend_schema(
        operation_id="certificate_requests_deliver",
        request=CertificateDeliverySerializer,
        responses={200: CertificateRequestDetailSerializer, **ERRORS},
    )
    def post(self, request: Request, pk: int) -> Response:
        actor = _visible(request, pk, _registry)
        serializer = CertificateDeliverySerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        written = services.record_delivery(actor=actor, request_id=pk, **serializer.validated_data)
        return _shown(actor, written)


class CertificateRequestCancelView(APIView):
    @extend_schema(
        operation_id="certificate_requests_cancel",
        request=CertificateCancelSerializer,
        responses={200: CertificateRequestDetailSerializer, **ERRORS},
    )
    def post(self, request: Request, pk: int) -> Response:
        actor = _visible(request, pk, _registry)
        serializer = CertificateCancelSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        written = services.cancel_request(actor=actor, request_id=pk, **serializer.validated_data)
        return _shown(actor, written)
