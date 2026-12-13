"""HTTP for the offices' reports: each read through its module's scope, never written."""

from __future__ import annotations

from datetime import date
from typing import Any

from django.db.models import QuerySet
from django.http import Http404
from django.utils import timezone
from drf_spectacular.utils import OpenApiParameter, extend_schema, extend_schema_field
from rest_framework import generics, serializers
from rest_framework.request import Request
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.certificates.models import CertificateRequest, DuesReview
from apps.college.api import AmountSerializer
from apps.college.models import FeeType, Term
from apps.expenses.models import ExpenseVoucher
from apps.identity.api import current_user
from apps.kernel.api import ErrorSerializer, MoneyField, PercentField
from apps.kernel.errors import InvalidInput
from apps.payments.models import EmergencyReceipt, Receipt, ReceiptPart
from apps.permits.api import PermitStudentSerializer
from apps.permits.models import Permit, PermitBatchRow
from apps.reports import services
from apps.students.models import Enrollment, PromotionDecision, StatusDecision, TermRegistration


def _number(request: Request, name: str) -> int | None:
    """A filter given as a whole number; anything else is no filter."""
    given = request.query_params.get(name, "")
    return int(given) if given.isdecimal() else None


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


class DelegationUseSerializer(serializers.Serializer[Any]):
    delegation = serializers.IntegerField()
    registrar_name = serializers.CharField()
    max_percent = PercentField()
    valid_from = serializers.DateField()
    valid_to = serializers.DateField()
    reference = serializers.CharField()
    granted_by_name = serializers.CharField()
    state = serializers.ChoiceField(
        choices=services.DELEGATION_STATES,
        help_text="نافذ اليوم، أو لم يبدأ بعد، أو انتهت مدته، أو مسحوب أياً كانت مدته.",
    )
    revoked_at = serializers.DateTimeField(allow_null=True)
    revoke_reason = serializers.CharField()
    used_count = serializers.IntegerField(help_text="عدد التخفيضات الممنوحة به.")
    highest_percent = PercentField(allow_null=True, help_text="أعلى نسبة مُنحت به.")
    used = AmountSerializer(many=True, help_text="مجموع التخفيضات بكل عملة على حدة.")


class DelegationsReportSerializer(serializers.Serializer[Any]):
    extracted_at = serializers.DateTimeField(help_text="وقت استخراج التقرير، يُطبع معه.")
    in_force_only = serializers.BooleanField()
    delegations = DelegationUseSerializer(many=True)


class DiscountUsedSerializer(serializers.Serializer[Any]):
    discount = serializers.IntegerField()
    student = serializers.IntegerField()
    system_no = serializers.CharField()
    student_name = serializers.CharField()
    term = serializers.CharField()
    percent = PercentField()
    amount = MoneyField()
    currency = serializers.CharField()
    reason = serializers.CharField()
    decided_by_name = serializers.CharField()
    decided_at = serializers.DateTimeField()


class DelegationsReportView(APIView):
    """Delegations to reduce tuition, each with what was reduced under it."""

    @extend_schema(
        operation_id="reports_discount_delegations",
        parameters=[OpenApiParameter("in_force", bool, description="النافذة اليوم فقط")],
        responses={200: DelegationsReportSerializer},
    )
    def get(self, request: Request) -> Response:
        in_force_only = request.query_params.get("in_force") == "true"
        report = {
            "extracted_at": timezone.now(),
            "in_force_only": in_force_only,
            "delegations": services.delegation_use(
                current_user(request), in_force_only=in_force_only
            ),
        }
        return Response(DelegationsReportSerializer(report).data)


class DelegationDiscountsView(APIView):
    """The reductions made under one delegation, the latest first."""

    @extend_schema(
        operation_id="reports_discount_delegation_discounts",
        responses={200: DiscountUsedSerializer(many=True), 404: ErrorSerializer},
    )
    def get(self, request: Request, pk: int) -> Response:
        found = services.discounts_under(current_user(request), pk)
        if found is None:
            raise Http404
        return Response(DiscountUsedSerializer(found, many=True).data)


class CountedTermSerializer(serializers.Serializer[Any]):
    """The term counted, its year and half apart, so the year keeps its own direction."""

    id = serializers.IntegerField()
    year_name = serializers.CharField(source="year.name")
    half_label = serializers.CharField(source="get_half_display")


class RegistrationCountSerializer(serializers.Serializer[Any]):
    department = serializers.IntegerField()
    department_name = serializers.CharField()
    program = serializers.IntegerField()
    program_name = serializers.CharField()
    level_no = serializers.IntegerField()
    semester_no = serializers.IntegerField()
    unregistered = serializers.IntegerField(help_text="لم يسدّد رسم التسجيل بعد.")
    registered = serializers.IntegerField(help_text="سدّد رسم التسجيل، وبقي عليه من الدراسة.")
    fully_registered = serializers.IntegerField(help_text="سدّد التسجيل والدراسة كاملين.")


class StudentCountsSerializer(serializers.Serializer[Any]):
    extracted_at = serializers.DateTimeField(help_text="وقت استخراج التقرير، يُطبع معه.")
    term = CountedTermSerializer(
        allow_null=True, help_text="الفصل المعدود: المطلوب، وإلا أحدث فصل دُرس في الأقسام."
    )
    department = serializers.IntegerField(allow_null=True, help_text="القسم المصفّى به.")
    rows = RegistrationCountSerializer(many=True)
    unregistered = serializers.IntegerField()
    registered = serializers.IntegerField()
    fully_registered = serializers.IntegerField()
    students = serializers.IntegerField(help_text="الطلاب في الفصل، كلٌّ مرة واحدة وإن تعدد التحاقه.")


class StudentCountsView(APIView):
    """How many study a term, by department, program and semester, and how far each paid."""

    @extend_schema(
        operation_id="reports_students",
        parameters=[
            OpenApiParameter("term", int, description="الفصل. دونه أحدث فصل دُرس."),
            OpenApiParameter("department", int, description="القسم"),
        ],
        responses={200: StudentCountsSerializer, 403: ErrorSerializer},
    )
    def get(self, request: Request) -> Response:
        user = current_user(request)
        term = services.counted_term(user, _number(request, "term"))
        department = _number(request, "department")
        found = services.student_counts(user, term, department_id=department)
        report = {
            "extracted_at": timezone.now(),
            "term": term,
            "department": department,
            "rows": found.rows,
            "unregistered": found.unregistered,
            "registered": found.registered,
            "fully_registered": found.fully_registered,
            "students": found.students,
        }
        return Response(StudentCountsSerializer(report).data)


class RegistrationBehindSerializer(serializers.ModelSerializer[TermRegistration]):
    student = serializers.IntegerField(source="enrollment.student_id")
    system_no = serializers.CharField(source="enrollment.student.system_no")
    name_ar = serializers.CharField(source="enrollment.student.name_ar")
    enrollment = serializers.IntegerField(source="enrollment_id")
    department_name = serializers.CharField(source="enrollment.program.department.name")
    program_name = serializers.CharField(source="enrollment.program.name")
    kind_label = serializers.CharField(source="get_kind_display")
    payment_label = serializers.CharField(source="get_payment_status_display")
    academic_label = serializers.CharField(source="get_academic_decision_display")

    class Meta:
        model = TermRegistration
        fields = (
            "id",
            "student",
            "system_no",
            "name_ar",
            "enrollment",
            "department_name",
            "program_name",
            "level_no",
            "semester_no",
            "kind",
            "kind_label",
            "payment_status",
            "payment_label",
            "academic_decision",
            "academic_label",
        )
        read_only_fields = fields


class RegistrationsBehindView(generics.ListAPIView[TermRegistration]):
    """The registrations behind one number of the student counts, by the student's name."""

    serializer_class = RegistrationBehindSerializer

    def get_queryset(self) -> QuerySet[TermRegistration]:
        user = current_user(self.request)
        params = self.request.query_params
        term_id = _number(self.request, "term")
        year_id = _number(self.request, "year")
        # Within a year a term is only what was asked for; otherwise the latest is counted.
        if year_id is None:
            term = services.counted_term(user, term_id)
        else:
            term = None if term_id is None else Term.objects.filter(pk=term_id).first()
        payment = params.get("payment")
        decision = params.get("decision")
        moved = params.get("moved")
        return services.registrations_behind(
            user,
            term,
            year_id=year_id,
            department_id=_number(self.request, "department"),
            program_id=_number(self.request, "program"),
            semester_no=_number(self.request, "semester"),
            payment=payment if payment in TermRegistration.Payment.values else None,
            decision=decision if decision in TermRegistration.Academic.values else None,
            moved=moved if moved in PromotionDecision.Method.values else None,
        )

    @extend_schema(
        operation_id="reports_students_registrations",
        parameters=[
            OpenApiParameter("term", int, description="الفصل. دونه ودون العام أحدث فصل دُرس."),
            OpenApiParameter("year", int, description="العام: قيود فصليه، أو الفصل المسمّى منه"),
            OpenApiParameter("department", int, description="القسم"),
            OpenApiParameter("program", int, description="البرنامج"),
            OpenApiParameter("semester", int, description="الفصل الدراسي في البرنامج"),
            OpenApiParameter(
                "payment",
                str,
                enum=TermRegistration.Payment.values,
                description="موقف التسجيل",
            ),
            OpenApiParameter(
                "decision",
                str,
                enum=TermRegistration.Academic.values,
                description="القرار الأكاديمي على القيد",
            ),
            OpenApiParameter(
                "moved",
                str,
                enum=PromotionDecision.Method.values,
                description="الترحيل الذي فتح القيد",
            ),
        ],
        responses={200: RegistrationBehindSerializer(many=True), 403: ErrorSerializer},
    )
    def get(self, request: Request, *args: Any, **kwargs: Any) -> Response:
        return super().get(request, *args, **kwargs)


class CountedYearSerializer(serializers.Serializer[Any]):
    id = serializers.IntegerField()
    name = serializers.CharField(help_text="العام بأرقامه، مثل 2026-2027.")


class MoveCountSerializer(serializers.Serializer[Any]):
    department = serializers.IntegerField()
    department_name = serializers.CharField()
    program = serializers.IntegerField()
    program_name = serializers.CharField()
    moved_within = serializers.IntegerField(help_text="رُحِّلوا من الفصل الأول إلى الثاني.")
    moved_in = serializers.IntegerField(
        help_text="رُحِّلوا إلى العام من العام السابق، أياً كان ما قُرّر بعدها."
    )
    repeating = serializers.IntegerField(help_text="يعيدون المستوى.")
    pending_review = serializers.IntegerField(help_text="رُحِّلوا مباشرة وينتظرون المراجعة.")
    suspended = serializers.IntegerField(help_text="عُلِّقوا أكاديمياً عند هذا القيد.")


class MovesSerializer(serializers.Serializer[Any]):
    extracted_at = serializers.DateTimeField(help_text="وقت استخراج التقرير، يُطبع معه.")
    year = CountedYearSerializer(
        allow_null=True, help_text="العام المعدود: المطلوب، وإلا أحدث عام دُرس في الأقسام."
    )
    department = serializers.IntegerField(allow_null=True, help_text="القسم المصفّى به.")
    rows = MoveCountSerializer(many=True)
    moved_within = serializers.IntegerField()
    moved_in = serializers.IntegerField()
    repeating = serializers.IntegerField()
    pending_review = serializers.IntegerField()
    suspended = serializers.IntegerField()


class MovesView(APIView):
    """Who moved on in a year, who repeats, who waits on the review, and who was suspended."""

    @extend_schema(
        operation_id="reports_moves",
        parameters=[
            OpenApiParameter("year", int, description="العام. دونه أحدث عام دُرس."),
            OpenApiParameter("department", int, description="القسم"),
        ],
        responses={200: MovesSerializer, 403: ErrorSerializer},
    )
    def get(self, request: Request) -> Response:
        user = current_user(request)
        year = services.counted_year(user, _number(request, "year"))
        department = _number(request, "department")
        rows = services.moves(user, year, department_id=department)
        report: dict[str, Any] = {
            "extracted_at": timezone.now(),
            "year": year,
            "department": department,
            "rows": rows,
        }
        for column in (
            "moved_within",
            "moved_in",
            "repeating",
            "pending_review",
            "suspended",
        ):
            report[column] = sum(getattr(row, column) for row in rows)
        return Response(MovesSerializer(report).data)


class StatusChangeCountSerializer(serializers.Serializer[Any]):
    department = serializers.IntegerField()
    department_name = serializers.CharField()
    program = serializers.IntegerField()
    program_name = serializers.CharField()
    frozen = serializers.IntegerField(help_text="جُمِّدوا.")
    unfrozen = serializers.IntegerField(help_text="فُكّ تجميدهم.")
    voluntary = serializers.IntegerField(help_text="انسحبوا اختيارياً بعد سداد الرسم.")
    death = serializers.IntegerField(help_text="وُثّق انسحابهم بسبب الوفاة.")
    dropout = serializers.IntegerField(help_text="وُثّق انسحابهم بسبب الانقطاع.")
    returned = serializers.IntegerField(help_text="عادوا بعد الانسحاب.")


STATUS_CHANGE_COLUMNS = tuple(services.STATUS_CHANGES)


class StatusChangesSerializer(serializers.Serializer[Any]):
    extracted_at = serializers.DateTimeField(help_text="وقت استخراج التقرير، يُطبع معه.")
    since = serializers.DateField(allow_null=True, help_text="أول يوم من أيام الاعتماد.")
    until = serializers.DateField(allow_null=True, help_text="آخر يوم من أيام الاعتماد.")
    department = serializers.IntegerField(allow_null=True, help_text="القسم المصفّى به.")
    rows = StatusChangeCountSerializer(many=True)
    frozen = serializers.IntegerField()
    unfrozen = serializers.IntegerField()
    voluntary = serializers.IntegerField()
    death = serializers.IntegerField()
    dropout = serializers.IntegerField()
    returned = serializers.IntegerField()


class StatusChangesView(APIView):
    """Freezes and withdrawals approved within the days, by program, and the way back."""

    @extend_schema(
        operation_id="reports_status_changes",
        parameters=[
            OpenApiParameter("from", date, description="أول يوم من أيام الاعتماد"),
            OpenApiParameter("to", date, description="آخر يوم من أيام الاعتماد"),
            OpenApiParameter("department", int, description="القسم"),
        ],
        responses={200: StatusChangesSerializer, 403: ErrorSerializer},
    )
    def get(self, request: Request) -> Response:
        user = current_user(request)
        since = _day(request, "from")
        until = _day(request, "to")
        department = _number(request, "department")
        rows = services.status_changes(user, since=since, until=until, department_id=department)
        report: dict[str, Any] = {
            "extracted_at": timezone.now(),
            "since": since,
            "until": until,
            "department": department,
            "rows": rows,
        }
        for column in STATUS_CHANGE_COLUMNS:
            report[column] = sum(getattr(row, column) for row in rows)
        return Response(StatusChangesSerializer(report).data)


class ChangeBehindSerializer(serializers.ModelSerializer[StatusDecision]):
    student = serializers.IntegerField(source="enrollment.student_id")
    system_no = serializers.CharField(source="enrollment.student.system_no")
    name_ar = serializers.CharField(source="enrollment.student.name_ar")
    enrollment = serializers.IntegerField(source="enrollment_id")
    department_name = serializers.CharField(source="enrollment.program.department.name")
    program_name = serializers.CharField(source="enrollment.program.name")
    kind_label = serializers.CharField(source="get_kind_display")
    cause_label = serializers.CharField(source="get_cause_display")
    term = CountedTermSerializer(allow_null=True, help_text="الفصل الذي حُسب الرسم بحدّه.")
    timing_label = serializers.CharField(source="get_timing_display")

    class Meta:
        model = StatusDecision
        fields = (
            "id",
            "student",
            "system_no",
            "name_ar",
            "enrollment",
            "department_name",
            "program_name",
            "kind",
            "kind_label",
            "cause",
            "cause_label",
            "term",
            "timing",
            "timing_label",
            "reason",
            "reference",
            "approved_at",
        )
        read_only_fields = fields


class ChangesBehindView(generics.ListAPIView[StatusDecision]):
    """The approved decisions behind one number of the freezes and withdrawals, latest first."""

    serializer_class = ChangeBehindSerializer

    def get_queryset(self) -> QuerySet[StatusDecision]:
        change = self.request.query_params.get("change")
        return services.changes_behind(
            current_user(self.request),
            since=_day(self.request, "from"),
            until=_day(self.request, "to"),
            department_id=_number(self.request, "department"),
            program_id=_number(self.request, "program"),
            change=change if change in services.STATUS_CHANGES else None,
        )

    @extend_schema(
        operation_id="reports_status_changes_decisions",
        parameters=[
            OpenApiParameter("from", date, description="أول يوم من أيام الاعتماد"),
            OpenApiParameter("to", date, description="آخر يوم من أيام الاعتماد"),
            OpenApiParameter("department", int, description="القسم"),
            OpenApiParameter("program", int, description="البرنامج"),
            OpenApiParameter(
                "change", str, enum=list(STATUS_CHANGE_COLUMNS), description="التغيير المعدود"
            ),
        ],
        responses={200: ChangeBehindSerializer(many=True), 403: ErrorSerializer},
    )
    def get(self, request: Request, *args: Any, **kwargs: Any) -> Response:
        return super().get(request, *args, **kwargs)


class WaitingPermitSerializer(serializers.Serializer[Any]):
    """The permit a request waits on: what is asked for, and until when."""

    id = serializers.IntegerField()
    number = serializers.IntegerField()
    total = MoneyField()
    currency = serializers.CharField(source="currency_id")
    expires_on = serializers.DateField(help_text="آخر يوم لتحصيل الإذن.")
    expired = serializers.SerializerMethodField(
        help_text="مضى آخر يوم للتحصيل: يُلغى الطلب أو يُستبدل إذنه."
    )

    def get_expired(self, permit: Any) -> bool:
        return bool(permit.expires_on < timezone.localdate())


class AwaitingPaymentSerializer(serializers.ModelSerializer[StatusDecision]):
    student = serializers.IntegerField(source="enrollment.student_id")
    system_no = serializers.CharField(source="enrollment.student.system_no")
    name_ar = serializers.CharField(source="enrollment.student.name_ar")
    enrollment = serializers.IntegerField(source="enrollment_id")
    department_name = serializers.CharField(source="enrollment.program.department.name")
    program_name = serializers.CharField(source="enrollment.program.name")
    kind_label = serializers.CharField(source="get_kind_display")
    term = CountedTermSerializer(allow_null=True, help_text="الفصل الذي حُسب الرسم بحدّه.")
    timing_label = serializers.CharField(source="get_timing_display")
    requested_by_name = serializers.CharField(source="requested_by.full_name")
    permit = serializers.SerializerMethodField()

    class Meta:
        model = StatusDecision
        fields = (
            "id",
            "student",
            "system_no",
            "name_ar",
            "enrollment",
            "department_name",
            "program_name",
            "kind",
            "kind_label",
            "term",
            "timing",
            "timing_label",
            "reason",
            "requested_at",
            "requested_by_name",
            "permit",
        )
        read_only_fields = fields

    @extend_schema_field(WaitingPermitSerializer(allow_null=True))
    def get_permit(self, decision: StatusDecision) -> dict[str, Any] | None:
        permits = getattr(decision, "open_permits", [])
        return WaitingPermitSerializer(permits[0]).data if permits else None


AWAITING_KINDS = [str(kind) for kind in services.AWAITING_KINDS]


class AwaitingPaymentView(generics.ListAPIView[StatusDecision]):
    """Freezes and withdrawals asked for and not paid yet, the longest waiting first."""

    serializer_class = AwaitingPaymentSerializer

    def get_queryset(self) -> QuerySet[StatusDecision]:
        kind = self.request.query_params.get("kind")
        return services.awaiting_payment(
            current_user(self.request),
            department_id=_number(self.request, "department"),
            kind=kind if kind in AWAITING_KINDS else None,
        )

    @extend_schema(
        operation_id="reports_awaiting_payment",
        parameters=[
            OpenApiParameter("department", int, description="القسم"),
            OpenApiParameter("kind", str, enum=AWAITING_KINDS, description="تجميد أو انسحاب"),
        ],
        responses={200: AwaitingPaymentSerializer(many=True), 403: ErrorSerializer},
    )
    def get(self, request: Request, *args: Any, **kwargs: Any) -> Response:
        return super().get(request, *args, **kwargs)


class PermitCountSerializer(serializers.Serializer[Any]):
    department = serializers.IntegerField()
    department_name = serializers.CharField()
    program = serializers.IntegerField()
    program_name = serializers.CharField()
    issued = serializers.IntegerField(help_text="قائمة لم يمضِ آخر يوم لتحصيلها.")
    expired = serializers.IntegerField(help_text="قائمة مضى آخر يوم لتحصيلها.")
    collected = serializers.IntegerField(help_text="حُصِّلت.")
    cancelled = serializers.IntegerField(help_text="أُلغيت.")
    replaced = serializers.IntegerField(help_text="استُبدلت بغيرها، والبديل معدود في حالته.")


class ExclusionCountSerializer(serializers.Serializer[Any]):
    reason = serializers.CharField(help_text="رمز الاستبعاد كما كتبه الإصدار الجماعي.")
    reason_label = serializers.CharField()
    count = serializers.IntegerField()


class PermitCountsSerializer(serializers.Serializer[Any]):
    extracted_at = serializers.DateTimeField(help_text="وقت استخراج التقرير، يُطبع معه.")
    year = CountedYearSerializer(allow_null=True, help_text="العام المعدود.")
    department = serializers.IntegerField(allow_null=True, help_text="القسم المصفّى به.")
    kind = serializers.CharField(allow_null=True, help_text="نوع الإذن المصفّى به.")
    rows = PermitCountSerializer(many=True)
    issued = serializers.IntegerField()
    expired = serializers.IntegerField()
    collected = serializers.IntegerField()
    cancelled = serializers.IntegerField()
    replaced = serializers.IntegerField()
    exclusions = ExclusionCountSerializer(
        many=True, help_text="من استبعدتهم الإصدارات الجماعية للعام، حسب السبب، الأكثر أولاً."
    )
    excluded = serializers.IntegerField(help_text="مجموع المستبعدين.")


PERMIT_KINDS = [str(kind) for kind in Permit.Kind.values]
PERMIT_STATES = list(services.PERMIT_STATES)


def _kind(request: Request) -> str | None:
    kind = request.query_params.get("kind")
    return kind if kind in PERMIT_KINDS else None


class PermitCountsView(APIView):
    """A year's permits by program and state, and who its batches left out and why."""

    @extend_schema(
        operation_id="reports_permits",
        parameters=[
            OpenApiParameter("year", int, description="العام. دونه أحدث عام دُرس."),
            OpenApiParameter("department", int, description="القسم"),
            OpenApiParameter("kind", str, enum=PERMIT_KINDS, description="نوع الإذن"),
        ],
        responses={200: PermitCountsSerializer, 403: ErrorSerializer},
    )
    def get(self, request: Request) -> Response:
        user = current_user(request)
        year = services.counted_year(user, _number(request, "year"))
        department = _number(request, "department")
        kind = _kind(request)
        rows = services.permit_counts(user, year, department_id=department, kind=kind)
        left_out = services.exclusions(user, year, department_id=department)
        report: dict[str, Any] = {
            "extracted_at": timezone.now(),
            "year": year,
            "department": department,
            "kind": kind,
            "rows": rows,
            "exclusions": left_out,
            "excluded": sum(one.count for one in left_out),
        }
        for state in services.PERMIT_STATES:
            report[state] = sum(getattr(row, state) for row in rows)
        return Response(PermitCountsSerializer(report).data)


def _year(request: Request) -> Any:
    return services.counted_year(current_user(request), _number(request, "year"))


class PermitBehindSerializer(serializers.ModelSerializer[Permit]):
    student = serializers.IntegerField(source="enrollment.student_id")
    system_no = serializers.CharField(source="enrollment.student.system_no")
    name_ar = serializers.CharField(source="enrollment.student.name_ar")
    department_name = serializers.CharField(source="enrollment.program.department.name")
    program_name = serializers.CharField(source="enrollment.program.name")
    year_name = serializers.CharField(source="year.name", help_text="العام الذي صدر فيه.")
    kind_label = serializers.CharField(source="get_kind_display")
    total = MoneyField()
    currency = serializers.CharField(source="currency_id")
    state = serializers.SerializerMethodField(help_text="الحالة اليوم.")
    state_label = serializers.SerializerMethodField()

    class Meta:
        model = Permit
        fields = (
            "id",
            "number",
            "student",
            "system_no",
            "name_ar",
            "department_name",
            "program_name",
            "year_name",
            "kind",
            "kind_label",
            "total",
            "currency",
            "state",
            "state_label",
            "expires_on",
            "created_at",
        )
        read_only_fields = fields

    def get_state(self, permit: Permit) -> str:
        return permit.state_on(timezone.localdate())

    def get_state_label(self, permit: Permit) -> str:
        return Permit.STATE_LABELS[permit.state_on(timezone.localdate())]


class PermitsBehindView(generics.ListAPIView[Permit]):
    """The permits behind one number of the permits report, the latest first."""

    serializer_class = PermitBehindSerializer

    def get_queryset(self) -> QuerySet[Permit]:
        state = self.request.query_params.get("state")
        return services.permits_behind(
            current_user(self.request),
            _year(self.request),
            department_id=_number(self.request, "department"),
            program_id=_number(self.request, "program"),
            kind=_kind(self.request),
            state=state if state in services.PERMIT_STATES else None,
        )

    @extend_schema(
        operation_id="reports_permits_list",
        parameters=[
            OpenApiParameter("year", int, description="العام. دونه أحدث عام دُرس."),
            OpenApiParameter("department", int, description="القسم"),
            OpenApiParameter("program", int, description="البرنامج"),
            OpenApiParameter("kind", str, enum=PERMIT_KINDS, description="نوع الإذن"),
            OpenApiParameter("state", str, enum=PERMIT_STATES, description="الحالة اليوم"),
        ],
        responses={200: PermitBehindSerializer(many=True), 403: ErrorSerializer},
    )
    def get(self, request: Request, *args: Any, **kwargs: Any) -> Response:
        return super().get(request, *args, **kwargs)


class ExcludedBehindSerializer(serializers.ModelSerializer[PermitBatchRow]):
    student = serializers.IntegerField(source="registration.enrollment.student_id")
    system_no = serializers.CharField(source="registration.enrollment.student.system_no")
    name_ar = serializers.CharField(source="registration.enrollment.student.name_ar")
    department_name = serializers.CharField(
        source="registration.enrollment.program.department.name"
    )
    program_name = serializers.CharField(source="registration.enrollment.program.name")
    semester_no = serializers.IntegerField(source="batch.semester_no")
    term = CountedTermSerializer(source="registration.term")
    reason_label = serializers.SerializerMethodField()
    batch_started_at = serializers.DateTimeField(source="batch.started_at")

    class Meta:
        model = PermitBatchRow
        fields = (
            "id",
            "student",
            "system_no",
            "name_ar",
            "department_name",
            "program_name",
            "semester_no",
            "term",
            "reason",
            "reason_label",
            "note",
            "batch_started_at",
        )
        read_only_fields = fields

    def get_reason_label(self, row: PermitBatchRow) -> str:
        return services.exclusion_label(row.reason)


class ExcludedBehindView(generics.ListAPIView[PermitBatchRow]):
    """Who the year's batches left out for one reason, by semester and student number."""

    serializer_class = ExcludedBehindSerializer

    def get_queryset(self) -> QuerySet[PermitBatchRow]:
        return services.excluded_behind(
            current_user(self.request),
            _year(self.request),
            department_id=_number(self.request, "department"),
            reason=self.request.query_params.get("reason") or None,
        )

    @extend_schema(
        operation_id="reports_permits_excluded",
        parameters=[
            OpenApiParameter("year", int, description="العام. دونه أحدث عام دُرس."),
            OpenApiParameter("department", int, description="القسم"),
            OpenApiParameter("reason", str, description="رمز الاستبعاد"),
        ],
        responses={200: ExcludedBehindSerializer(many=True), 403: ErrorSerializer},
    )
    def get(self, request: Request, *args: Any, **kwargs: Any) -> Response:
        return super().get(request, *args, **kwargs)


class PendingDocumentsSerializer(serializers.ModelSerializer[Enrollment]):
    enrollment = serializers.IntegerField(source="id")
    system_no = serializers.CharField(source="student.system_no")
    name_ar = serializers.CharField(source="student.name_ar")
    department_name = serializers.CharField(source="program.department.name")
    program_name = serializers.CharField(source="program.name")
    admission_year_name = serializers.CharField(source="admission_year.name")
    admission_path_label = serializers.CharField(source="get_admission_path_display")
    admin_status_label = serializers.CharField(source="get_admin_status_display")

    class Meta:
        model = Enrollment
        fields = (
            "enrollment",
            "student",
            "system_no",
            "name_ar",
            "department_name",
            "program_name",
            "admission_year_name",
            "admission_path",
            "admission_path_label",
            "docs_note",
            "admin_status",
            "admin_status_label",
            "created_at",
        )
        read_only_fields = fields


class PendingDocumentsView(generics.ListAPIView[Enrollment]):
    """Files whose admission documents are still awaited, the longest admitted first."""

    serializer_class = PendingDocumentsSerializer

    def get_queryset(self) -> QuerySet[Enrollment]:
        return services.pending_documents(
            current_user(self.request), department_id=_number(self.request, "department")
        )

    @extend_schema(
        operation_id="reports_pending_documents",
        parameters=[OpenApiParameter("department", int, description="القسم")],
        responses={200: PendingDocumentsSerializer(many=True), 403: ErrorSerializer},
    )
    def get(self, request: Request, *args: Any, **kwargs: Any) -> Response:
        return super().get(request, *args, **kwargs)


class GraduateCountSerializer(serializers.Serializer[Any]):
    department = serializers.IntegerField()
    department_name = serializers.CharField()
    program = serializers.IntegerField()
    program_name = serializers.CharField()
    graduates = serializers.IntegerField(help_text="تخرجوا في فصول العام.")
    owing = serializers.IntegerField(help_text="منهم من ما زال عليه دين اليوم.")


class GraduatesSerializer(serializers.Serializer[Any]):
    extracted_at = serializers.DateTimeField(help_text="وقت استخراج التقرير، يُطبع معه.")
    year = CountedYearSerializer(
        allow_null=True, help_text="العام المعدود: المطلوب، وإلا أحدث عام دُرس في الأقسام."
    )
    department = serializers.IntegerField(allow_null=True, help_text="القسم المصفّى به.")
    rows = GraduateCountSerializer(many=True)
    graduates = serializers.IntegerField()
    owing = serializers.IntegerField()


class GraduatesView(APIView):
    """A year's graduates by program, and how many of them still owe."""

    @extend_schema(
        operation_id="reports_graduates",
        parameters=[
            OpenApiParameter("year", int, description="العام. دونه أحدث عام دُرس."),
            OpenApiParameter("department", int, description="القسم"),
        ],
        responses={200: GraduatesSerializer, 403: ErrorSerializer},
    )
    def get(self, request: Request) -> Response:
        user = current_user(request)
        year = services.counted_year(user, _number(request, "year"))
        department = _number(request, "department")
        rows = services.graduate_counts(user, year, department_id=department)
        report: dict[str, Any] = {
            "extracted_at": timezone.now(),
            "year": year,
            "department": department,
            "rows": rows,
            "graduates": sum(row.graduates for row in rows),
            "owing": sum(row.owing for row in rows),
        }
        return Response(GraduatesSerializer(report).data)


class GraduateBehindSerializer(serializers.ModelSerializer[StatusDecision]):
    enrollment = serializers.IntegerField(source="enrollment_id")
    student = serializers.IntegerField(source="enrollment.student_id")
    system_no = serializers.CharField(source="enrollment.student.system_no")
    university_no = serializers.CharField(source="enrollment.student.university_no")
    name_ar = serializers.CharField(source="enrollment.student.name_ar")
    department_name = serializers.CharField(source="enrollment.program.department.name")
    program_name = serializers.CharField(source="enrollment.program.name")
    term = CountedTermSerializer(help_text="الفصل الذي أغلقه التخرج.")
    owed = MoneyField(help_text="ما زال على الالتحاق اليوم، بعملته.")
    currency = serializers.CharField(source="enrollment.currency_id")

    class Meta:
        model = StatusDecision
        fields = (
            "id",
            "enrollment",
            "student",
            "system_no",
            "university_no",
            "name_ar",
            "department_name",
            "program_name",
            "term",
            "reference",
            "approved_at",
            "owed",
            "currency",
        )
        read_only_fields = fields


class GraduatesBehindView(generics.ListAPIView[StatusDecision]):
    """The graduates behind one number of the graduates report, by name."""

    serializer_class = GraduateBehindSerializer

    def get_queryset(self) -> QuerySet[StatusDecision]:
        return services.graduates_behind(
            current_user(self.request),
            _year(self.request),
            department_id=_number(self.request, "department"),
            program_id=_number(self.request, "program"),
            owing=self.request.query_params.get("owing") == "1",
        )

    @extend_schema(
        operation_id="reports_graduates_list",
        parameters=[
            OpenApiParameter("year", int, description="العام. دونه أحدث عام دُرس."),
            OpenApiParameter("department", int, description="القسم"),
            OpenApiParameter("program", int, description="البرنامج"),
            OpenApiParameter("owing", str, enum=["1"], description="من ما زال عليه دين فقط"),
        ],
        responses={200: GraduateBehindSerializer(many=True), 403: ErrorSerializer},
    )
    def get(self, request: Request, *args: Any, **kwargs: Any) -> Response:
        return super().get(request, *args, **kwargs)


class CollectedTotalSerializer(serializers.Serializer[Any]):
    currency = serializers.CharField()
    receipts = serializers.IntegerField()
    amount = MoneyField()


class CollectorTotalSerializer(serializers.Serializer[Any]):
    collector = serializers.IntegerField()
    collector_name = serializers.CharField()
    currency = serializers.CharField()
    receipts = serializers.IntegerField()
    amount = MoneyField()


class FeeTotalSerializer(serializers.Serializer[Any]):
    fee_type = serializers.CharField()
    fee_label = serializers.CharField()
    currency = serializers.CharField(help_text="عملة البند الذي سُدِّد.")
    amount = MoneyField()


class MethodTotalSerializer(serializers.Serializer[Any]):
    method = serializers.CharField(help_text="cash أو bank")
    method_label = serializers.CharField()
    bank_account = serializers.IntegerField(allow_null=True)
    bank_account_name = serializers.CharField(help_text="البنك واسم الحساب، وفارغ للنقد.")
    currency = serializers.CharField(help_text="العملة التي دُفع بها الجزء.")
    amount = MoneyField()


class CurrencyAmountSerializer(serializers.Serializer[Any]):
    currency = serializers.CharField()
    amount = MoneyField()


class CollectionSerializer(serializers.Serializer[Any]):
    extracted_at = serializers.DateTimeField(help_text="وقت استخراج التقرير، يُطبع معه.")
    since = serializers.DateField(allow_null=True, help_text="من يوم العمل. دون الأيام: اليوم.")
    until = serializers.DateField(allow_null=True, help_text="إلى يوم العمل.")
    department = serializers.IntegerField(allow_null=True, help_text="القسم المصفّى به.")
    totals = CollectedTotalSerializer(many=True, help_text="الإيصالات ومجموعها لكل عملة.")
    collectors = CollectorTotalSerializer(many=True)
    fees = FeeTotalSerializer(many=True)
    credited = CurrencyAmountSerializer(
        many=True, help_text="ما زاد به التحويل على الإذن وصار رصيداً للطالب."
    )
    methods = MethodTotalSerializer(many=True)
    change = CurrencyAmountSerializer(many=True, help_text="الباقي المردود من الخزينة.")


def _days(request: Request) -> tuple[date | None, date | None]:
    """The business days asked for; without either, today."""
    since, until = _day(request, "from"), _day(request, "to")
    if since is None and until is None:
        today = timezone.localdate()
        return today, today
    return since, until


class CollectionView(APIView):
    """What the receipts of the days took in: by employee, by fee, and cash or bank."""

    @extend_schema(
        operation_id="reports_collection",
        parameters=[
            OpenApiParameter("from", date, description="من يوم العمل. دونه ودون «إلى»: اليوم."),
            OpenApiParameter("to", date, description="إلى يوم العمل"),
            OpenApiParameter("department", int, description="القسم"),
        ],
        responses={200: CollectionSerializer, 403: ErrorSerializer},
    )
    def get(self, request: Request) -> Response:
        since, until = _days(request)
        department = _number(request, "department")
        found = services.collection(
            current_user(request), since=since, until=until, department_id=department
        )
        report = {
            "extracted_at": timezone.now(),
            "since": since,
            "until": until,
            "department": department,
            **vars(found),
        }
        return Response(CollectionSerializer(report).data)


class CollectedBehindSerializer(serializers.ModelSerializer[Receipt]):
    student = serializers.IntegerField(source="enrollment.student_id")
    system_no = serializers.CharField(source="enrollment.student.system_no")
    name_ar = serializers.CharField(source="enrollment.student.name_ar")
    program_name = serializers.CharField(source="enrollment.program.name")
    received_by_name = serializers.CharField(source="received_by.full_name")
    source_label = serializers.CharField(source="get_source_display")
    total = MoneyField()
    credited = MoneyField()
    currency = serializers.CharField(source="currency_id")

    class Meta:
        model = Receipt
        fields: tuple[str, ...] = (
            "id",
            "number",
            "business_date",
            "posted_at",
            "source",
            "source_label",
            "student",
            "system_no",
            "name_ar",
            "program_name",
            "received_by_name",
            "total",
            "credited",
            "currency",
        )
        read_only_fields: tuple[str, ...] = fields


FEE_TYPES = [str(fee) for fee in FeeType.values]
METHODS = [str(method) for method in ReceiptPart.Method.values]


class CollectedBehindView(generics.ListAPIView[Receipt]):
    """The receipts behind one number of the day's collection, the latest first."""

    serializer_class = CollectedBehindSerializer

    def get_queryset(self) -> QuerySet[Receipt]:
        params = self.request.query_params
        year = _number(self.request, "year")
        # A year of the comparison stands for all its days, unless days are asked for too.
        if year is not None and not (params.get("from") or params.get("to")):
            since, until = None, None
        else:
            since, until = _days(self.request)
        fee = params.get("fee")
        method = params.get("method")
        currency = params.get("currency", "")
        return services.collection_behind(
            current_user(self.request),
            since=since,
            until=until,
            department_id=_number(self.request, "department"),
            collector_id=_number(self.request, "collector"),
            fee=fee if fee in FEE_TYPES else None,
            method=method if method in METHODS else None,
            account_id=_number(self.request, "account"),
            currency=currency.upper() if currency.isascii() and currency.isalpha() else None,
            change=params.get("change") == "1",
            credited=params.get("credited") == "1",
            year_id=year,
        )

    @extend_schema(
        operation_id="reports_collection_receipts",
        parameters=[
            OpenApiParameter("from", date, description="من يوم العمل. دونه ودون «إلى»: اليوم."),
            OpenApiParameter("to", date, description="إلى يوم العمل"),
            OpenApiParameter("department", int, description="القسم"),
            OpenApiParameter("collector", int, description="المحصِّل"),
            OpenApiParameter("fee", str, enum=FEE_TYPES, description="الرسم الذي سدّده الإيصال"),
            OpenApiParameter("method", str, enum=METHODS, description="نقد أو تحويل"),
            OpenApiParameter("account", int, description="الحساب البنكي الذي حُوِّل إليه"),
            OpenApiParameter(
                "currency",
                str,
                description="عملة الإيصال، أو عملة الجزء مع الطريقة، أو عملة الباقي معه",
            ),
            OpenApiParameter("change", str, enum=["1"], description="ما رُدَّ فيه باقٍ"),
            OpenApiParameter("credited", str, enum=["1"], description="ما زاد منه رصيداً"),
            OpenApiParameter(
                "year",
                int,
                description="عام الإذن الذي حُصِّل به الإيصال. معه دون الأيام: كل أيام العام.",
            ),
        ],
        responses={200: CollectedBehindSerializer(many=True), 403: ErrorSerializer},
    )
    def get(self, request: Request, *args: Any, **kwargs: Any) -> Response:
        return super().get(request, *args, **kwargs)


class CollectedSpanSerializer(serializers.Serializer[Any]):
    start = serializers.DateField(help_text="اليوم، أو أول الشهر حين يُجمع بالشهور.")
    currency = serializers.CharField()
    receipts = serializers.IntegerField()
    amount = MoneyField()


class CollectorSerializer(serializers.Serializer[Any]):
    id = serializers.IntegerField()
    name = serializers.CharField()


class CollectedReceiptsSerializer(serializers.Serializer[Any]):
    extracted_at = serializers.DateTimeField(help_text="وقت استخراج التقرير، يُطبع معه.")
    since = serializers.DateField(help_text="أول يوم عمل في الفترة.")
    until = serializers.DateField(help_text="آخر يوم عمل فيها.")
    by = serializers.ChoiceField(choices=["day", "month"], help_text="ما تُجمع به الفترة.")
    totals = CollectedTotalSerializer(many=True, help_text="إيصالات الفترة ومجموعها لكل عملة.")
    spans = CollectedSpanSerializer(many=True, help_text="كل يوم أو شهر، الأحدث أولاً.")
    collectors = CollectorSerializer(many=True, help_text="من حصّل في الفترة، للتصفية به.")


class CollectedReceiptSerializer(CollectedBehindSerializer):
    fees = serializers.SerializerMethodField(help_text="أنواع الرسوم التي سدّدها.")
    methods = serializers.SerializerMethodField(help_text="كيف دخل: نقد، تحويل، أو كلاهما.")

    class Meta(CollectedBehindSerializer.Meta):
        fields = (*CollectedBehindSerializer.Meta.fields, "fees", "methods")
        read_only_fields = fields

    @extend_schema_field(serializers.ListField(child=serializers.CharField()))
    def get_fees(self, receipt: Receipt) -> list[str]:
        kinds = {one.charge.fee_type for one in receipt.allocations.all()}
        return [services.FEE_LABELS[kind] for kind in FEE_TYPES if kind in kinds]

    @extend_schema_field(serializers.ListField(child=serializers.CharField()))
    def get_methods(self, receipt: Receipt) -> list[str]:
        used = {part.method for part in receipt.parts.all()}
        return [services.METHOD_LABELS[method] for method in METHODS if method in used]


def _period(request: Request) -> tuple[date, date]:
    """The period asked for, both of its days; without either, today. One day alone is a
    period of that day. A period that ends before it starts is refused, not read as empty."""
    asked_since, asked_until = _day(request, "from"), _day(request, "to")
    today = timezone.localdate()
    since = asked_since or asked_until or today
    until = asked_until or asked_since or today
    if until < since:
        raise InvalidInput("INVALID_PERIOD", "آخر يوم في الفترة قبل أولها.")
    return since, until


def _collected_filters(request: Request) -> dict[str, Any]:
    params = request.query_params
    method = params.get("method")
    since, until = _period(request)
    return {
        "since": since,
        "until": until,
        "department_id": _number(request, "department"),
        "collector_id": _number(request, "collector"),
        "method": method if method in METHODS else None,
        "currency": _currency(request),
    }


COLLECTED_PARAMETERS = [
    OpenApiParameter("from", date, description="أول يوم عمل. دونه ودون «إلى»: اليوم."),
    OpenApiParameter("to", date, description="آخر يوم عمل"),
    OpenApiParameter("department", int, description="القسم"),
    OpenApiParameter("collector", int, description="المحصِّل"),
    OpenApiParameter("method", str, enum=METHODS, description="ما دخل جزء منه نقداً أو بتحويل"),
    OpenApiParameter("currency", str, description="عملة الإيصال"),
]


class CollectedReceiptsView(APIView):
    """What a period's receipts came to, over all of it and day by day or month by month."""

    @extend_schema(
        operation_id="reports_receipts",
        parameters=[
            *COLLECTED_PARAMETERS,
            OpenApiParameter("by", str, enum=["day", "month"], description="يُجمع باليوم أو بالشهر"),
        ],
        responses={200: CollectedReceiptsSerializer, 400: ErrorSerializer, 403: ErrorSerializer},
    )
    def get(self, request: Request) -> Response:
        filters = _collected_filters(request)
        by = "month" if request.query_params.get("by") == "month" else "day"
        found = services.collected_summary(current_user(request), by_month=by == "month", **filters)
        report = {
            "extracted_at": timezone.now(),
            "since": filters["since"],
            "until": filters["until"],
            "by": by,
            **vars(found),
        }
        return Response(CollectedReceiptsSerializer(report).data)


class CollectedReceiptsListView(generics.ListAPIView[Receipt]):
    """The period's receipts one by one, the latest first."""

    serializer_class = CollectedReceiptSerializer

    def get_queryset(self) -> QuerySet[Receipt]:
        return services.collected_receipts(
            current_user(self.request), **_collected_filters(self.request)
        )

    @extend_schema(
        operation_id="reports_receipts_list",
        parameters=COLLECTED_PARAMETERS,
        responses={
            200: CollectedReceiptSerializer(many=True),
            400: ErrorSerializer,
            403: ErrorSerializer,
        },
    )
    def get(self, request: Request, *args: Any, **kwargs: Any) -> Response:
        return super().get(request, *args, **kwargs)


class ComparedYearSerializer(serializers.Serializer[Any]):
    id = serializers.IntegerField()
    name = serializers.CharField()


class ComparedDepartmentSerializer(serializers.Serializer[Any]):
    id = serializers.IntegerField()
    name = serializers.CharField()


class ComparedCellSerializer(serializers.Serializer[Any]):
    year = serializers.IntegerField()
    department = serializers.IntegerField()
    currency = serializers.CharField()
    receipts = serializers.IntegerField()
    amount = MoneyField()


class ComparedYearTotalSerializer(serializers.Serializer[Any]):
    year = serializers.IntegerField()
    currency = serializers.CharField()
    receipts = serializers.IntegerField()
    amount = MoneyField()


class ComparedBaseTotalSerializer(serializers.Serializer[Any]):
    year = serializers.IntegerField()
    amount = MoneyField(
        allow_null=True, help_text="بالعملة الأساسية بسعر وقت الترحيل. فارغ إن نقص سعر."
    )


class CollectionComparisonSerializer(serializers.Serializer[Any]):
    extracted_at = serializers.DateTimeField()
    department = serializers.IntegerField(allow_null=True)
    base_currency = serializers.CharField()
    years = ComparedYearSerializer(many=True, help_text="الأعوام التي حُصِّل فيها، الأقدم أولاً.")
    departments = ComparedDepartmentSerializer(many=True)
    cells = ComparedCellSerializer(many=True, help_text="ما حصّله كل قسم في كل عام بكل عملة.")
    totals = ComparedYearTotalSerializer(many=True, help_text="مجموع كل عام بكل عملة.")
    base_totals = ComparedBaseTotalSerializer(many=True)


class CollectionComparisonView(APIView):
    """Collection compared by year and department, each currency apart."""

    @extend_schema(
        operation_id="reports_collection_comparison",
        parameters=[OpenApiParameter("department", int, description="القسم")],
        responses={200: CollectionComparisonSerializer, 403: ErrorSerializer},
    )
    def get(self, request: Request) -> Response:
        department = _number(request, "department")
        found = services.collection_comparison(current_user(request), department_id=department)
        report = {"extracted_at": timezone.now(), "department": department, **vars(found)}
        return Response(CollectionComparisonSerializer(report).data)


class CreditCountSerializer(serializers.Serializer[Any]):
    admin_status = serializers.CharField()
    admin_status_label = serializers.CharField()
    currency = serializers.CharField()
    students = serializers.IntegerField()
    amount = MoneyField()


class StudentsTotalSerializer(serializers.Serializer[Any]):
    currency = serializers.CharField()
    students = serializers.IntegerField()
    amount = MoneyField()


class CreditsSerializer(serializers.Serializer[Any]):
    extracted_at = serializers.DateTimeField()
    department = serializers.IntegerField(allow_null=True)
    rows = CreditCountSerializer(many=True)
    totals = StudentsTotalSerializer(many=True)


class CreditsView(APIView):
    """The credit students hold today, by their standing, in each currency apart."""

    @extend_schema(
        operation_id="reports_credits",
        parameters=[OpenApiParameter("department", int, description="القسم")],
        responses={200: CreditsSerializer, 403: ErrorSerializer},
    )
    def get(self, request: Request) -> Response:
        department = _number(request, "department")
        found = services.credits(current_user(request), department_id=department)
        report = {"extracted_at": timezone.now(), "department": department, **vars(found)}
        return Response(CreditsSerializer(report).data)


class CreditBehindSerializer(serializers.ModelSerializer[Enrollment]):
    enrollment = serializers.IntegerField(source="id")
    system_no = serializers.CharField(source="student.system_no")
    name_ar = serializers.CharField(source="student.name_ar")
    department_name = serializers.CharField(source="program.department.name")
    program_name = serializers.CharField(source="program.name")
    admin_status_label = serializers.CharField(source="get_admin_status_display")
    held = MoneyField()
    currency = serializers.CharField(source="currency_id")
    last_moved_at = serializers.DateTimeField()

    class Meta:
        model = Enrollment
        fields = (
            "enrollment",
            "student",
            "system_no",
            "name_ar",
            "department_name",
            "program_name",
            "admin_status",
            "admin_status_label",
            "held",
            "currency",
            "last_moved_at",
        )
        read_only_fields = fields


ADMIN_STATUSES = [str(status) for status in Enrollment.Admin.values]


class CreditsBehindView(generics.ListAPIView[Enrollment]):
    """The students behind one number of the credit report, the largest credit first."""

    serializer_class = CreditBehindSerializer

    def get_queryset(self) -> QuerySet[Enrollment]:
        params = self.request.query_params
        status = params.get("status")
        currency = params.get("currency", "")
        return services.credits_behind(
            current_user(self.request),
            department_id=_number(self.request, "department"),
            status=status if status in ADMIN_STATUSES else None,
            currency=currency.upper() if currency.isascii() and currency.isalpha() else None,
        )

    @extend_schema(
        operation_id="reports_credits_students",
        parameters=[
            OpenApiParameter("department", int, description="القسم"),
            OpenApiParameter("status", str, enum=ADMIN_STATUSES, description="وضع الطالب"),
            OpenApiParameter("currency", str, description="عملة الرصيد"),
        ],
        responses={200: CreditBehindSerializer(many=True), 403: ErrorSerializer},
    )
    def get(self, request: Request, *args: Any, **kwargs: Any) -> Response:
        return super().get(request, *args, **kwargs)


class ArrearsCountSerializer(serializers.Serializer[Any]):
    fee_type = serializers.CharField()
    fee_label = serializers.CharField()
    currency = serializers.CharField()
    students = serializers.IntegerField()
    amount = MoneyField()


class ArrearsSerializer(serializers.Serializer[Any]):
    extracted_at = serializers.DateTimeField()
    department = serializers.IntegerField(allow_null=True)
    status = serializers.CharField(allow_null=True)
    fees = ArrearsCountSerializer(many=True)
    totals = StudentsTotalSerializer(many=True)


def _status(request: Request) -> str | None:
    status = request.query_params.get("status")
    return status if status in ADMIN_STATUSES else None


def _currency(request: Request) -> str | None:
    currency = request.query_params.get("currency", "")
    return currency.upper() if currency.isascii() and currency.isalpha() else None


class ArrearsView(APIView):
    """What students owe today on every charge due, by fee, in each currency apart."""

    @extend_schema(
        operation_id="reports_arrears",
        parameters=[
            OpenApiParameter("department", int, description="القسم"),
            OpenApiParameter("status", str, enum=ADMIN_STATUSES, description="وضع الطالب"),
        ],
        responses={200: ArrearsSerializer, 403: ErrorSerializer},
    )
    def get(self, request: Request) -> Response:
        department = _number(request, "department")
        status = _status(request)
        found = services.arrears(current_user(request), department_id=department, status=status)
        report = {
            "extracted_at": timezone.now(),
            "department": department,
            "status": status,
            **vars(found),
        }
        return Response(ArrearsSerializer(report).data)


class OwingSinceSerializer(serializers.Serializer[Any]):
    """The oldest term a student still owes for, its year and half apart."""

    id = serializers.IntegerField(source="since_term")
    year_name = serializers.SerializerMethodField()
    half_label = serializers.SerializerMethodField()

    def get_year_name(self, enrollment: Enrollment) -> str:
        start: int = enrollment.since_year  # type: ignore[attr-defined]
        return f"{start}-{start + 1}"

    def get_half_label(self, enrollment: Enrollment) -> str:
        return str(Term.Half(enrollment.since_half).label)  # type: ignore[attr-defined]


class ArrearsBehindSerializer(serializers.ModelSerializer[Enrollment]):
    enrollment = serializers.IntegerField(source="id")
    system_no = serializers.CharField(source="student.system_no")
    name_ar = serializers.CharField(source="student.name_ar")
    department_name = serializers.CharField(source="program.department.name")
    program_name = serializers.CharField(source="program.name")
    admin_status_label = serializers.CharField(source="get_admin_status_display")
    owed = MoneyField()
    currency = serializers.CharField(source="currency_id")
    fee_label = serializers.SerializerMethodField(
        help_text="The fee the debt is narrowed to, or empty for every fee."
    )
    since = OwingSinceSerializer(source="*")

    def get_fee_label(self, enrollment: Enrollment) -> str:
        return services.FEE_LABELS.get(self.context.get("fee") or "", "")

    class Meta:
        model = Enrollment
        fields = (
            "enrollment",
            "student",
            "system_no",
            "name_ar",
            "department_name",
            "program_name",
            "admin_status",
            "admin_status_label",
            "owed",
            "currency",
            "fee_label",
            "since",
        )
        read_only_fields = fields


class ArrearsBehindView(generics.ListAPIView[Enrollment]):
    """The students behind one number of the arrears report, the largest debt first."""

    serializer_class = ArrearsBehindSerializer

    def _fee(self) -> str | None:
        fee = self.request.query_params.get("fee")
        return fee if fee in FEE_TYPES else None

    def get_serializer_context(self) -> dict[str, Any]:
        return {**super().get_serializer_context(), "fee": self._fee()}

    def get_queryset(self) -> QuerySet[Enrollment]:
        return services.arrears_behind(
            current_user(self.request),
            department_id=_number(self.request, "department"),
            status=_status(self.request),
            fee=self._fee(),
            currency=_currency(self.request),
        )

    @extend_schema(
        operation_id="reports_arrears_students",
        parameters=[
            OpenApiParameter("department", int, description="القسم"),
            OpenApiParameter("status", str, enum=ADMIN_STATUSES, description="وضع الطالب"),
            OpenApiParameter("fee", str, enum=FEE_TYPES, description="الرسم"),
            OpenApiParameter("currency", str, description="عملة الدَّين"),
        ],
        responses={200: ArrearsBehindSerializer(many=True), 403: ErrorSerializer},
    )
    def get(self, request: Request, *args: Any, **kwargs: Any) -> Response:
        return super().get(request, *args, **kwargs)


class CashDaySerializer(serializers.Serializer[Any]):
    session = serializers.IntegerField()
    business_date = serializers.DateField(
        help_text="يوم فتح الجلسة. اليوم الواحد قد يحمل أكثر من جلسة."
    )
    opened_at = serializers.DateTimeField()
    status = serializers.CharField()
    closed_automatically = serializers.BooleanField(
        help_text="أُقفلت تلقائياً عند تمام 24 ساعة، بلا جرد إقفال."
    )
    currency = serializers.CharField()
    opening_counted = MoneyField()
    opening_difference = MoneyField()
    opening_explanation = serializers.CharField()
    cash_in = MoneyField()
    cash_out = MoneyField()
    expected = MoneyField(
        help_text="الفتح المعدود والداخل ناقص الخارج: ما يجب أن يكون الآن أو عند الإقفال."
    )
    closing_counted = MoneyField(
        allow_null=True, help_text="فارغ لجلسة لم تُقفل، ولجلسة أُقفلت تلقائياً بلا جرد."
    )
    closing_difference = MoneyField(allow_null=True)
    closing_explanation = serializers.CharField()


class CashTotalSerializer(serializers.Serializer[Any]):
    currency = serializers.CharField()
    days = serializers.IntegerField()
    cash_in = MoneyField()
    cash_out = MoneyField()
    differences = serializers.IntegerField(help_text="أيام اختلف فيها جرد الفتح أو الإقفال.")
    difference = MoneyField(help_text="مجموع فروق الفتح والإقفال.")


class CashCountReportSerializer(serializers.Serializer[Any]):
    extracted_at = serializers.DateTimeField()
    since = serializers.DateField()
    until = serializers.DateField()
    differences_only = serializers.BooleanField()
    days = CashDaySerializer(many=True)
    totals = CashTotalSerializer(many=True)


class CashCountsView(APIView):
    """Each day of the cash box in each currency, counted at opening and closing."""

    @extend_schema(
        operation_id="reports_cash_counts",
        parameters=[
            OpenApiParameter("from", date, description="من يوم العمل. دونه: أول الشهر."),
            OpenApiParameter("to", date, description="إلى يوم العمل. دونه: اليوم."),
            OpenApiParameter("differences", str, enum=["1"], description="الأيام التي اختلف جردها"),
        ],
        responses={200: CashCountReportSerializer, 403: ErrorSerializer},
    )
    def get(self, request: Request) -> Response:
        since, until = _month_to_today(request)
        differences_only = request.query_params.get("differences") == "1"
        found = services.cash_counts(
            current_user(request), since=since, until=until, differences_only=differences_only
        )
        report = {
            "extracted_at": timezone.now(),
            "since": since,
            "until": until,
            "differences_only": differences_only,
            **vars(found),
        }
        return Response(CashCountReportSerializer(report).data)


# Paper receipts posted but not settled.


class UnsettledTotalSerializer(serializers.Serializer[Any]):
    outcome = serializers.ChoiceField(choices=EmergencyReceipt.Outcome.choices)
    outcome_label = serializers.SerializerMethodField()
    currency = serializers.CharField()
    papers = serializers.IntegerField()
    amount = MoneyField()
    oldest = serializers.DateField(help_text="يوم قبض أقدم إيصال فيها.")

    def get_outcome_label(self, row: services.UnsettledTotal) -> str:
        return str(EmergencyReceipt.Outcome(row.outcome).label)


class UnsettledPaperSerializer(serializers.ModelSerializer[EmergencyReceipt]):
    currency = serializers.CharField(source="currency_id", read_only=True)
    amount = MoneyField(read_only=True)
    age = serializers.SerializerMethodField(help_text="أيام منذ قُبض النقد.")
    outcome_label = serializers.CharField(source="get_outcome_display", read_only=True)
    reason = serializers.CharField(
        read_only=True, help_text="لماذا لم يُخصَّص للإذن، رمزاً تسمّيه الواجهة."
    )
    student = PermitStudentSerializer(source="enrollment.student", read_only=True, allow_null=True)
    posted_by = serializers.CharField(source="posted_by.full_name", read_only=True)

    class Meta:
        model = EmergencyReceipt
        fields = (
            "id",
            "paper_number",
            "business_date",
            "age",
            "currency",
            "amount",
            "outcome",
            "outcome_label",
            "reason",
            "student",
            "written_student_no",
            "written_name",
            "posted_by",
            "posted_at",
        )
        read_only_fields = fields

    def get_age(self, paper: EmergencyReceipt) -> int:
        today: date = self.context["today"]
        return (today - paper.business_date).days


class UnsettledReceiptReportSerializer(serializers.Serializer[Any]):
    extracted_at = serializers.DateTimeField()
    totals = UnsettledTotalSerializer(many=True)
    papers = UnsettledPaperSerializer(many=True)


class UnsettledReceiptsView(APIView):
    """Paper receipts posted but not settled, with each one's age and who posted it."""

    @extend_schema(
        operation_id="reports_unsettled_receipts",
        responses={200: UnsettledReceiptReportSerializer, 403: ErrorSerializer},
    )
    def get(self, request: Request) -> Response:
        found = services.unsettled_receipts(current_user(request))
        report = {"extracted_at": timezone.now(), **vars(found)}
        context = {"today": timezone.localdate()}
        return Response(UnsettledReceiptReportSerializer(report, context=context).data)


# The monthly budget.


def _month(request: Request) -> date:
    """The month asked for, as YYYY-MM; without one, this month."""
    asked = request.query_params.get("month", "")
    if not asked:
        return timezone.localdate().replace(day=1)
    try:
        return date.fromisoformat(f"{asked}-01")
    except ValueError:
        raise InvalidInput("INVALID_MONTH", "الشهر يُكتب بالسنة والشهر، مثل 2026-12.") from None


class BudgetLineSerializer(serializers.Serializer[Any]):
    key = serializers.CharField(
        help_text="الرسم، أو credited لما زاد رصيداً للطالب، أو نوع المصروف."
    )
    name = serializers.CharField(source="label")
    currency = serializers.CharField()
    amount = MoneyField()
    base_amount = MoneyField(
        allow_null=True,
        help_text="بعملة الأساس، كل مستند بسعر ترحيله. فارغ إن خلا مستند من سعر.",
    )
    unrated = serializers.IntegerField(help_text="مستندات رُحّلت قبل اعتماد أي سعر لعملتها.")


class BudgetTotalSerializer(serializers.Serializer[Any]):
    currency = serializers.CharField()
    revenue = MoneyField()
    spending = MoneyField()
    net = MoneyField()


class BudgetReportSerializer(serializers.Serializer[Any]):
    extracted_at = serializers.DateTimeField()
    since = serializers.DateField()
    until = serializers.DateField()
    base_currency = serializers.CharField()
    revenue = BudgetLineSerializer(many=True)
    spending = BudgetLineSerializer(many=True)
    totals = BudgetTotalSerializer(many=True)
    base_revenue = MoneyField(allow_null=True)
    base_spending = MoneyField(allow_null=True)
    base_net = MoneyField(allow_null=True)


MONTH = OpenApiParameter(
    "month", str, description="الشهر بالسنة والشهر، مثل 2026-12. دونه: هذا الشهر."
)


class BudgetView(APIView):
    """The month's revenue by fee and spending by kind, each currency apart, and in pounds."""

    @extend_schema(
        operation_id="reports_budget",
        parameters=[MONTH],
        responses={200: BudgetReportSerializer, 400: ErrorSerializer, 403: ErrorSerializer},
    )
    def get(self, request: Request) -> Response:
        found = services.budget(current_user(request), month=_month(request))
        return Response(
            BudgetReportSerializer({"extracted_at": timezone.now(), **vars(found)}).data
        )


class BudgetVoucherSerializer(serializers.ModelSerializer[ExpenseVoucher]):
    type_name = serializers.CharField(source="request.type.name", read_only=True)
    purpose = serializers.CharField(source="request.purpose", read_only=True)
    currency = serializers.CharField(source="currency_id", read_only=True)
    amount = MoneyField(read_only=True)

    class Meta:
        model = ExpenseVoucher
        fields = (
            "id",
            "number",
            "business_date",
            "type_name",
            "payee",
            "purpose",
            "currency",
            "amount",
            "approval_reference",
        )
        read_only_fields = fields


class BudgetVouchersView(generics.ListAPIView[ExpenseVoucher]):
    """The month's vouchers behind a number of its spending, in the order they were paid."""

    serializer_class = BudgetVoucherSerializer

    def get_queryset(self) -> QuerySet[ExpenseVoucher]:
        found = services.budget_vouchers(current_user(self.request), month=_month(self.request))
        kind = self.request.query_params.get("type", "")
        if kind.isdecimal():
            found = found.filter(request__type_id=int(kind))
        currency = self.request.query_params.get("currency", "")
        if currency:
            found = found.filter(currency_id=currency)
        return found

    @extend_schema(
        operation_id="reports_budget_vouchers",
        parameters=[
            MONTH,
            OpenApiParameter("type", int, description="نوع المصروف"),
            OpenApiParameter("currency", str, description="العملة"),
        ],
        responses={
            200: BudgetVoucherSerializer(many=True),
            400: ErrorSerializer,
            403: ErrorSerializer,
        },
    )
    def get(self, request: Request, *args: Any, **kwargs: Any) -> Response:
        return super().get(request, *args, **kwargs)


# Clearance and certificate fees.


class ClearanceCountSerializer(serializers.Serializer[Any]):
    kind = serializers.IntegerField(help_text="نوع الشهادة. صفر في المجموع.")
    kind_name = serializers.CharField()
    currency = serializers.CharField()
    cleared = serializers.IntegerField(help_text="مراجعات الأيام التي خلا فيها الطرف.")
    settlement = serializers.IntegerField(help_text="مراجعات الأيام التي وُجدت فيها مستحقات.")
    owed = MoneyField(help_text="ما وُجد على الطلاب في تلك المراجعات.")
    unpaid = serializers.IntegerField(help_text="طلبات لم يُسدَّد رسمها كاملاً اليوم.")
    remaining = MoneyField(help_text="ما بقي من رسومها.")
    unconfirmed = serializers.IntegerField(help_text="طلبات سُدِّد رسمها ولم تؤكده المالية بعد.")
    unconfirmed_amount = MoneyField()
    confirmed = serializers.IntegerField(help_text="طلبات أكّدت المالية سداد رسمها في الأيام.")
    confirmed_amount = MoneyField()


class ClearanceSerializer(serializers.Serializer[Any]):
    extracted_at = serializers.DateTimeField()
    since = serializers.DateField(allow_null=True)
    until = serializers.DateField(allow_null=True)
    department = serializers.IntegerField(allow_null=True)
    rows = ClearanceCountSerializer(many=True)
    totals = ClearanceCountSerializer(many=True)


DAYS_AND_DEPARTMENT = [
    OpenApiParameter("from", date, description="من يوم. دونه ودون «إلى»: اليوم."),
    OpenApiParameter("to", date, description="إلى يوم"),
    OpenApiParameter("department", int, description="القسم"),
]


class ClearanceView(APIView):
    """Finance's dues reviews of the days by outcome, and the certificate fees at each stage."""

    @extend_schema(
        operation_id="reports_clearance",
        parameters=DAYS_AND_DEPARTMENT,
        responses={200: ClearanceSerializer, 403: ErrorSerializer},
    )
    def get(self, request: Request) -> Response:
        since, until = _days(request)
        department = _number(request, "department")
        found = services.clearance(
            current_user(request), since=since, until=until, department_id=department
        )
        report = {
            "extracted_at": timezone.now(),
            "since": since,
            "until": until,
            "department": department,
            **vars(found),
        }
        return Response(ClearanceSerializer(report).data)


class ClearanceRequestSerializer(serializers.ModelSerializer[CertificateRequest]):
    student = PermitStudentSerializer(source="enrollment.student")
    department_name = serializers.CharField(source="enrollment.program.department.name")
    kind_name = serializers.CharField(source="kind.name")

    class Meta:
        model = CertificateRequest
        fields = ("id", "number", "student", "department_name", "kind_name")
        read_only_fields = fields


class ClearanceReviewSerializer(serializers.ModelSerializer[DuesReview]):
    request = ClearanceRequestSerializer()
    outcome_label = serializers.CharField(source="get_outcome_display")
    owed = MoneyField()
    currency = serializers.CharField(source="currency_id")
    reviewed_by = serializers.CharField(source="reviewed_by.full_name")

    class Meta:
        model = DuesReview
        fields = (
            "id",
            "request",
            "outcome",
            "outcome_label",
            "owed",
            "currency",
            "reviewed_by",
            "reviewed_at",
        )
        read_only_fields = fields


OUTCOMES = [str(outcome) for outcome in DuesReview.Outcome.values]


class ClearanceReviewsView(generics.ListAPIView[DuesReview]):
    """The reviews behind one number of the clearance report, in the order they were made."""

    serializer_class = ClearanceReviewSerializer

    def get_queryset(self) -> QuerySet[DuesReview]:
        since, until = _days(self.request)
        outcome = self.request.query_params.get("outcome")
        return services.clearance_reviews(
            current_user(self.request),
            since=since,
            until=until,
            department_id=_number(self.request, "department"),
            kind_id=_number(self.request, "kind"),
            outcome=outcome if outcome in OUTCOMES else None,
            currency=_currency(self.request),
        )

    @extend_schema(
        operation_id="reports_clearance_reviews",
        parameters=[
            *DAYS_AND_DEPARTMENT,
            OpenApiParameter("kind", int, description="نوع الشهادة"),
            OpenApiParameter("outcome", str, enum=OUTCOMES, description="نتيجة المراجعة"),
            OpenApiParameter("currency", str, description="العملة"),
        ],
        responses={200: ClearanceReviewSerializer(many=True), 403: ErrorSerializer},
    )
    def get(self, request: Request, *args: Any, **kwargs: Any) -> Response:
        return super().get(request, *args, **kwargs)


class ClearanceFeeSerializer(serializers.ModelSerializer[CertificateRequest]):
    student = PermitStudentSerializer(source="enrollment.student")
    department_name = serializers.CharField(source="enrollment.program.department.name")
    kind_name = serializers.CharField(source="kind.name")
    currency = serializers.CharField(source="fee_charge.currency_id")
    amount = MoneyField(source="fee_charge.net")
    remaining = MoneyField()
    since = serializers.DateTimeField(help_text="منذ متى ينتظر رسمه، أو متى أكّدت المالية سداده.")

    class Meta:
        model = CertificateRequest
        fields = (
            "id",
            "number",
            "student",
            "department_name",
            "kind_name",
            "currency",
            "amount",
            "remaining",
            "since",
        )
        read_only_fields = fields


class ClearanceFeesView(generics.ListAPIView[CertificateRequest]):
    """The requests behind one fee number of the clearance report, the longest waiting first."""

    serializer_class = ClearanceFeeSerializer

    def get_queryset(self) -> QuerySet[CertificateRequest]:
        stage = self.request.query_params.get("stage", "")
        if stage not in services.CLEARANCE_STAGES:
            raise InvalidInput(
                "INVALID_STAGE", "اختر مرحلة الرسوم: لم يُسدَّد، أو سُدِّد ولم يؤكَّد، أو أُكِّد."
            )
        since, until = _days(self.request)
        return services.clearance_fees(
            current_user(self.request),
            stage,
            since=since,
            until=until,
            department_id=_number(self.request, "department"),
            kind_id=_number(self.request, "kind"),
            currency=_currency(self.request),
        )

    @extend_schema(
        operation_id="reports_clearance_fees",
        parameters=[
            OpenApiParameter(
                "stage",
                str,
                enum=list(services.CLEARANCE_STAGES),
                required=True,
                description="مرحلة الرسم. «أُكِّد» وحدها تتقيد بالأيام.",
            ),
            *DAYS_AND_DEPARTMENT,
            OpenApiParameter("kind", int, description="نوع الشهادة"),
            OpenApiParameter("currency", str, description="العملة"),
        ],
        responses={
            200: ClearanceFeeSerializer(many=True),
            400: ErrorSerializer,
            403: ErrorSerializer,
        },
    )
    def get(self, request: Request, *args: Any, **kwargs: Any) -> Response:
        return super().get(request, *args, **kwargs)


# Reconciliation and transfers.


class AccountLinkSerializer(serializers.Serializer[Any]):
    id = serializers.IntegerField(source="pk")
    bank_name = serializers.CharField()
    account_name = serializers.CharField()
    currency = serializers.CharField(source="currency_id")


class MovedCountSerializer(serializers.Serializer[Any]):
    kind = serializers.ChoiceField(choices=list(services.MOVED_KINDS))
    kind_label = serializers.CharField()
    currency = serializers.CharField()
    count = serializers.IntegerField()
    amount = MoneyField()
    unreconciled = serializers.IntegerField(help_text="منها ما لم يطابقه كشف البنك بعد.")


class AccountStandingSerializer(serializers.Serializer[Any]):
    account = AccountLinkSerializer()
    is_active = serializers.BooleanField(source="account.is_active")
    balance = MoneyField(help_text="رصيد الحساب في الدفتر اليوم.")
    reconciled_through = serializers.DateField(
        allow_null=True, help_text="آخر يوم طوبق فيه بكشف البنك. فارغ إن لم يطابَق قط."
    )
    bank_balance = MoneyField(allow_null=True)
    ledger_balance = MoneyField(allow_null=True)
    difference = MoneyField(allow_null=True, help_text="رصيد البنك ناقص الدفتر يوم المطابقة.")
    explanation = serializers.CharField()
    unreconciled_rows = serializers.IntegerField(help_text="حركات الحساب بعد آخر مطابقة حتى اليوم.")


class TransfersSerializer(serializers.Serializer[Any]):
    extracted_at = serializers.DateTimeField()
    since = serializers.DateField()
    until = serializers.DateField()
    moved = MovedCountSerializer(many=True)
    accounts = AccountStandingSerializer(many=True)


def _month_to_today(request: Request) -> tuple[date, date]:
    """The business days asked for; without them, from the first of the month to today."""
    today = timezone.localdate()
    return _day(request, "from") or today.replace(day=1), _day(request, "to") or today


MONTH_TO_TODAY = [
    OpenApiParameter("from", date, description="من يوم العمل. دونه: أول الشهر."),
    OpenApiParameter("to", date, description="إلى يوم العمل. دونه: اليوم."),
]


class TransfersView(APIView):
    """Money moved between the college's accounts, and each bank account's reconciliation."""

    @extend_schema(
        operation_id="reports_transfers",
        parameters=MONTH_TO_TODAY,
        responses={200: TransfersSerializer, 403: ErrorSerializer},
    )
    def get(self, request: Request) -> Response:
        since, until = _month_to_today(request)
        found = services.transfers(current_user(request), since=since, until=until)
        report = {"extracted_at": timezone.now(), "since": since, "until": until, **vars(found)}
        return Response(TransfersSerializer(report).data)


class MovedMoneySerializer(serializers.Serializer[Any]):
    kind = serializers.ChoiceField(choices=list(services.MOVED_KINDS))
    kind_label = serializers.CharField()
    id = serializers.IntegerField()
    business_date = serializers.DateField()
    bank_date = serializers.DateField(
        allow_null=True, help_text="يوم قيد البنك للإيداع والتحويل بين حسابين."
    )
    session = serializers.IntegerField(allow_null=True, help_text="جلسة الخزينة إن مسّها.")
    from_account = AccountLinkSerializer(allow_null=True, help_text="فارغ للإيداع: من الخزينة.")
    to_account = AccountLinkSerializer(allow_null=True, help_text="فارغ للسحب والعمولة.")
    currency = serializers.CharField()
    amount = MoneyField()
    received_amount = MoneyField(allow_null=True, help_text="ما وصل في التحويل بين حسابين.")
    received_currency = serializers.CharField(allow_null=True)
    reference = serializers.CharField()
    approval_reference = serializers.CharField(help_text="مرجع تصديق السحب. فارغ لغيره.")
    reconciled = serializers.BooleanField()


class MovedMoneyView(generics.ListAPIView[Any]):
    """The documents behind one number of the transfers report, in the order they were made."""

    serializer_class = MovedMoneySerializer

    def get_queryset(self) -> list[services.MovedMoney]:  # type: ignore[override]
        since, until = _month_to_today(self.request)
        kind = self.request.query_params.get("kind")
        return services.moved_money(
            current_user(self.request),
            since=since,
            until=until,
            kind=kind if kind in services.MOVED_KINDS else None,
            currency=_currency(self.request),
            unreconciled=self.request.query_params.get("unreconciled") == "1",
        )

    @extend_schema(
        operation_id="reports_transfers_list",
        parameters=[
            *MONTH_TO_TODAY,
            OpenApiParameter("kind", str, enum=list(services.MOVED_KINDS), description="النوع"),
            OpenApiParameter("currency", str, description="العملة"),
            OpenApiParameter("unreconciled", str, enum=["1"], description="ما لم يطابقه البنك"),
        ],
        responses={200: MovedMoneySerializer(many=True), 403: ErrorSerializer},
    )
    def get(self, request: Request, *args: Any, **kwargs: Any) -> Response:
        return super().get(request, *args, **kwargs)


# Instalments and advance payments.


class DueCountSerializer(serializers.Serializer[Any]):
    window = serializers.ChoiceField(choices=list(services.DUE_WINDOWS))
    window_label = serializers.CharField()
    currency = serializers.CharField()
    permits = serializers.IntegerField()
    amount = MoneyField(help_text="مجموع الأذونات الحية.")
    instalments = serializers.IntegerField(help_text="منها ما يترك من بنوده شيئاً بعده: قسط.")
    left_after = MoneyField(help_text="ما يبقى على بنود الأقساط بعد تحصيلها.")


class AdvanceCountSerializer(serializers.Serializer[Any]):
    term = CountedTermSerializer()
    currency = serializers.CharField()
    students = serializers.IntegerField()
    amount = MoneyField(help_text="ما دُفع على نصيبي الفصل قبل القيد فيه.")


class InstalmentsSerializer(serializers.Serializer[Any]):
    extracted_at = serializers.DateTimeField()
    today = serializers.DateField()
    department = serializers.IntegerField(allow_null=True)
    due = DueCountSerializer(many=True)
    advance = AdvanceCountSerializer(many=True)
    advance_totals = StudentsTotalSerializer(many=True)


class InstalmentsView(APIView):
    """Live permits for a term's shares by how soon they are due, and payments ahead by term."""

    @extend_schema(
        operation_id="reports_instalments",
        parameters=[OpenApiParameter("department", int, description="القسم")],
        responses={200: InstalmentsSerializer, 403: ErrorSerializer},
    )
    def get(self, request: Request) -> Response:
        department = _number(request, "department")
        found = services.instalments(current_user(request), department_id=department)
        report = {
            "extracted_at": timezone.now(),
            "today": timezone.localdate(),
            "department": department,
            **vars(found),
        }
        return Response(InstalmentsSerializer(report).data)


class InstalmentPermitSerializer(serializers.ModelSerializer[Permit]):
    kind_label = serializers.CharField(source="get_kind_display")
    enrollment = serializers.IntegerField(source="enrollment_id")
    student = serializers.IntegerField(source="enrollment.student_id")
    system_no = serializers.CharField(source="enrollment.student.system_no")
    name_ar = serializers.CharField(source="enrollment.student.name_ar")
    department_name = serializers.CharField(source="enrollment.program.department.name")
    currency = serializers.CharField(source="currency_id")
    total = MoneyField()
    remaining = MoneyField(help_text="ما بقي اليوم على البنود التي يسمّيها الإذن.")
    window = serializers.ChoiceField(choices=list(services.DUE_WINDOWS))
    window_label = serializers.SerializerMethodField()

    class Meta:
        model = Permit
        fields = (
            "id",
            "number",
            "kind_label",
            "enrollment",
            "student",
            "system_no",
            "name_ar",
            "department_name",
            "currency",
            "total",
            "remaining",
            "expires_on",
            "window",
            "window_label",
        )

    def get_window_label(self, permit: Permit) -> str:
        return services.DUE_WINDOWS[permit.window]  # type: ignore[attr-defined]


class InstalmentPermitsView(generics.ListAPIView[Permit]):
    """The live permits behind one number of the instalments report, the nearest first."""

    serializer_class = InstalmentPermitSerializer

    def get_queryset(self) -> QuerySet[Permit]:
        window = self.request.query_params.get("window")
        return services.instalment_permits(
            current_user(self.request),
            department_id=_number(self.request, "department"),
            window=window if window in services.DUE_WINDOWS else None,
            currency=_currency(self.request),
            partial=self.request.query_params.get("partial") == "1",
        )

    @extend_schema(
        operation_id="reports_instalments_permits",
        parameters=[
            OpenApiParameter("department", int, description="القسم"),
            OpenApiParameter(
                "window", str, enum=list(services.DUE_WINDOWS), description="موعد آخر يوم"
            ),
            OpenApiParameter("currency", str, description="العملة"),
            OpenApiParameter("partial", str, enum=["1"], description="الأقساط وحدها"),
        ],
        responses={200: InstalmentPermitSerializer(many=True), 403: ErrorSerializer},
    )
    def get(self, request: Request, *args: Any, **kwargs: Any) -> Response:
        return super().get(request, *args, **kwargs)


class AdvancePaidSerializer(serializers.Serializer[Any]):
    enrollment = serializers.IntegerField(source="enrollment.pk")
    student = serializers.IntegerField(source="enrollment.student_id")
    system_no = serializers.CharField(source="enrollment.student.system_no")
    name_ar = serializers.CharField(source="enrollment.student.name_ar")
    department_name = serializers.CharField(source="enrollment.program.department.name")
    term = CountedTermSerializer()
    currency = serializers.CharField()
    registration = MoneyField()
    tuition = MoneyField()
    paid = MoneyField()


class PaidAheadView(generics.ListAPIView[Any]):
    """The students behind one number of advance payments, by term and then by name."""

    serializer_class = AdvancePaidSerializer

    def get_queryset(self) -> list[services.PaidAhead]:  # type: ignore[override]
        return services.paid_ahead(
            current_user(self.request),
            department_id=_number(self.request, "department"),
            term_id=_number(self.request, "term"),
            currency=_currency(self.request),
        )

    @extend_schema(
        operation_id="reports_instalments_advance",
        parameters=[
            OpenApiParameter("department", int, description="القسم"),
            OpenApiParameter("term", int, description="الفصل"),
            OpenApiParameter("currency", str, description="العملة"),
        ],
        responses={200: AdvancePaidSerializer(many=True), 403: ErrorSerializer},
    )
    def get(self, request: Request, *args: Any, **kwargs: Any) -> Response:
        return super().get(request, *args, **kwargs)
