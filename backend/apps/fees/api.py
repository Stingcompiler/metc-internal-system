"""HTTP for term registration and the statement of what an enrollment owes.

Views translate a request into one command and its result into JSON. They hold
no rules: the role is checked in the command, the scope in the queryset.
"""

from typing import Any

from django.db.models import Prefetch, QuerySet
from django.http import Http404, HttpResponse
from drf_spectacular.types import OpenApiTypes
from drf_spectacular.utils import OpenApiParameter, OpenApiResponse, extend_schema
from rest_framework import generics, serializers, status
from rest_framework.request import Request
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.college.models import Term
from apps.fees import export, services
from apps.fees.models import Charge, Discount
from apps.identity.api import UserBriefSerializer, current_user
from apps.identity.models import User
from apps.kernel.api import ErrorSerializer, MoneyField, PercentField
from apps.students.api import (
    AdmitSerializer,
    OldStudentSerializer,
    StudentBriefSerializer,
    StudentListCreateView,
    StudentSerializer,
    current_registrations,
    student_file,
)
from apps.students.models import LAST_SEMESTER, Enrollment, Student, TermRegistration

ERRORS = {
    400: ErrorSerializer,
    401: ErrorSerializer,
    403: ErrorSerializer,
    404: ErrorSerializer,
    409: ErrorSerializer,
}


class StatementTermSerializer(serializers.ModelSerializer[Term]):
    year_id = serializers.IntegerField(read_only=True)
    year_name = serializers.CharField(source="year.name", read_only=True)
    half_label = serializers.CharField(source="get_half_display", read_only=True)

    class Meta:
        model = Term
        fields = ("id", "year_id", "year_name", "half", "half_label")


class RegistrationSerializer(serializers.ModelSerializer[TermRegistration]):
    kind_label = serializers.CharField(source="get_kind_display", read_only=True)
    academic_decision_label = serializers.CharField(
        source="get_academic_decision_display", read_only=True
    )
    payment_status_label = serializers.CharField(
        source="get_payment_status_display", read_only=True
    )

    class Meta:
        model = TermRegistration
        fields = (
            "id",
            "level_no",
            "semester_no",
            "kind",
            "kind_label",
            "academic_decision",
            "academic_decision_label",
            "payment_status",
            "payment_status_label",
            "created_at",
        )


class DiscountSerializer(serializers.ModelSerializer[Discount]):
    percent = PercentField(read_only=True)
    amount = MoneyField(read_only=True)
    decided_by = UserBriefSerializer(read_only=True)

    class Meta:
        model = Discount
        fields = ("id", "percent", "amount", "reason", "decided_by", "decided_at")


class ChargeSerializer(serializers.ModelSerializer[Charge]):
    fee_label = serializers.CharField(source="get_fee_type_display", read_only=True)
    currency = serializers.CharField(source="currency_id", read_only=True)
    original = MoneyField(read_only=True)
    discount = MoneyField(read_only=True)
    relief = MoneyField(
        read_only=True, help_text="ما رُفع عن الطالب من البند بقرار حالة، وصفر إن لم يُرفع شيء."
    )
    net = MoneyField(read_only=True)
    paid = MoneyField(read_only=True)
    remaining = MoneyField(read_only=True)
    discount_given = DiscountSerializer(
        read_only=True, allow_null=True, help_text="التخفيض الذي أنقص البند، إن وُجد."
    )

    class Meta:
        model = Charge
        fields = (
            "id",
            "fee_type",
            "fee_label",
            "currency",
            "original",
            "discount",
            "discount_given",
            "relief",
            "net",
            "paid",
            "remaining",
        )


class TermStatementSerializer(serializers.Serializer[Any]):
    term = StatementTermSerializer(read_only=True)
    registration = RegistrationSerializer(
        read_only=True, allow_null=True, help_text="فارغ لفصل له مستحقات ولا قيد دراسي فيه."
    )
    charges = ChargeSerializer(many=True, read_only=True)
    net = MoneyField(read_only=True)
    paid = MoneyField(read_only=True)
    remaining = MoneyField(read_only=True)


class StatementStudentSerializer(serializers.ModelSerializer[Student]):
    class Meta:
        model = Student
        fields = ("id", "system_no", "name_ar")


class StatementSerializer(serializers.Serializer[Any]):
    enrollment_id = serializers.IntegerField(source="enrollment.pk", read_only=True)
    student = StatementStudentSerializer(source="enrollment.student", read_only=True)
    currency = serializers.CharField(read_only=True, help_text="عملة كل مبلغ في هذا الكشف.")
    terms = TermStatementSerializer(many=True, read_only=True)
    net = MoneyField(read_only=True)
    paid = MoneyField(read_only=True)
    remaining = MoneyField(read_only=True)
    credit = MoneyField(
        read_only=True,
        help_text="رصيد الالتحاق: ما نُقل إليه من مدفوع ولم يُخصم بعد من بنوده، وصفر إن لم يبقَ شيء.",
    )
    credit_held = MoneyField(
        read_only=True,
        help_text=(
            "ما في الرصيد قيد المراجعة من إيصالات طوارئ لم تحسمها المالية: محسوب في "
            "`credit`، ولا يُخصم من بند ولا من إذن حتى يُجاز."
        ),
    )
    credit_available = MoneyField(
        read_only=True,
        help_text="ما يُخصم من الرصيد الآن: `credit` ناقص `credit_held`.",
    )


class RegisterSerializer(serializers.Serializer[Any]):
    term_id = serializers.IntegerField(min_value=1)
    semester_no = serializers.IntegerField(
        min_value=1, max_value=LAST_SEMESTER, help_text="الفصل الدراسي في البرنامج."
    )


class DiscountRequestSerializer(serializers.Serializer[Any]):
    percent = PercentField(help_text="نسبة من دراسة الفصل، ضمن سقف تفويضك.")
    reason = serializers.CharField(max_length=300)
    attempt_key = serializers.CharField(
        max_length=80,
        help_text="تولّده الواجهة قبل الإرسال وتعيد به الطلب إن ضاع الرد، فلا يُخفَّض البند مرتين.",
    )


def _statement(user: User, enrollment_id: int) -> dict[str, Any]:
    try:
        return dict(StatementSerializer(services.statement(user, enrollment_id)).data)
    except Enrollment.DoesNotExist:
        raise Http404 from None


class AdmitAndRegisterSerializer(AdmitSerializer):
    """An admission that may register the student in a term at once."""

    term_id = serializers.IntegerField(
        min_value=1,
        required=False,
        allow_null=True,
        help_text="الفصل من العام الذي يُقيَّد فيه الطالب عند قبوله، فتُنشأ مستحقاته. "
        "إن لم يُرسل قُبل بلا قيد.",
    )
    semester_no = serializers.IntegerField(
        min_value=1,
        max_value=LAST_SEMESTER,
        required=False,
        allow_null=True,
        help_text="الفصل الدراسي في البرنامج. يُرسل مع الفصل من العام.",
    )


class StudentAdmissionView(StudentListCreateView):
    """The students list, and the admission that may register the student at once.

    The admission lives here because registering raises charges: the fees
    module calls the students module, never the other way.
    """

    @extend_schema(
        operation_id="students_admit",
        request=AdmitAndRegisterSerializer,
        responses={201: StudentSerializer, **ERRORS},
    )
    def post(self, request: Request) -> Response:
        serializer = AdmitAndRegisterSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        student = services.admit_student(actor=current_user(request), **serializer.validated_data)
        return Response(student_file(request, student.pk), status=status.HTTP_201_CREATED)


class OldStudentAndRegisterSerializer(OldStudentSerializer):
    """An old student's file that may register the student in their present term at once."""

    term_id = serializers.IntegerField(
        min_value=1,
        required=False,
        allow_null=True,
        help_text="فصل العام المفتوح الذي يُقيَّد فيه الطالب الآن، فتُنشأ مستحقاته. "
        "إن لم يُرسل فُتح الملف بفصوله السابقة وحدها.",
    )
    semester_no = serializers.IntegerField(
        min_value=1,
        max_value=LAST_SEMESTER,
        required=False,
        allow_null=True,
        help_text="الفصل الدراسي في البرنامج. يُرسل مع الفصل من العام.",
    )


class OldStudentFileView(APIView):
    """An old student's file, opened and at once registered in the present term if one is named.

    Here for the same reason as the admission: registering raises charges.
    """

    @extend_schema(
        operation_id="students_open_old",
        request=OldStudentAndRegisterSerializer,
        responses={201: StudentSerializer, **ERRORS},
    )
    def post(self, request: Request) -> Response:
        serializer = OldStudentAndRegisterSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        values = dict(serializer.validated_data)
        past = [(line["term_id"], line["semester_no"]) for line in values.pop("registrations")]
        student = services.open_old_file(actor=current_user(request), registrations=past, **values)
        return Response(student_file(request, student.pk), status=status.HTTP_201_CREATED)


class EnrollmentRegistrationView(APIView):
    @extend_schema(
        operation_id="enrollments_register_for_term",
        request=RegisterSerializer,
        responses={201: StatementSerializer, **ERRORS},
    )
    def post(self, request: Request, pk: int) -> Response:
        serializer = RegisterSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        user = current_user(request)
        services.register_for_term(actor=user, enrollment_id=pk, **serializer.validated_data)
        return Response(_statement(user, pk), status=status.HTTP_201_CREATED)


class EnrollmentStatementView(APIView):
    """An enrollment outside the caller's departments answers 404, as if it did not exist."""

    @extend_schema(
        operation_id="enrollments_statement",
        responses={200: StatementSerializer, 403: ErrorSerializer, 404: ErrorSerializer},
    )
    def get(self, request: Request, pk: int) -> Response:
        return Response(_statement(current_user(request), pk))


class OwedSerializer(serializers.Serializer[Any]):
    enrollment = serializers.IntegerField()
    currency = serializers.CharField()
    owed = MoneyField()


class OwedByManyView(APIView):
    """What many enrollments owe, asked at once by the list of students."""

    @extend_schema(
        operation_id="enrollments_owed",
        parameters=[
            OpenApiParameter(
                "enrollment", int, many=True, description="رقم الالتحاق، ويتكرر لكل التحاق"
            )
        ],
        responses={200: OwedSerializer(many=True), 400: ErrorSerializer, 403: ErrorSerializer},
    )
    def get(self, request: Request) -> Response:
        asked = request.query_params.getlist("enrollment")
        ids = [int(value) for value in asked if value.isdecimal()]
        rows = services.owed_by_many(current_user(request), ids)
        return Response(
            OwedSerializer(
                [
                    {"enrollment": enrollment.pk, "currency": enrollment.currency_id, "owed": owed}
                    for enrollment, owed in rows
                ],
                many=True,
            ).data
        )


# The filters of the student list, as `students.listed` reads them, and the two of this list.
_LIST_FILTERS = [
    OpenApiParameter("q", str, description="جزء من الاسم، أو رقم النظام، أو الرقم الجامعي"),
    OpenApiParameter("department", int, description="طلاب قسم بعينه"),
    OpenApiParameter("program", int, description="طلاب برنامج بعينه"),
    OpenApiParameter("year", int, description="طلاب دفعة قبول بعينها: رقم العام"),
    OpenApiParameter(
        "study_year", int, description="من آخر فصل قُيِّدوا فيه في هذا العام الدراسي: رقم العام"
    ),
    OpenApiParameter(
        "semester", int, description="من هم في هذا الفصل الدراسي: رقمه في آخر فصل قُيِّدوا فيه"
    ),
    OpenApiParameter("status", str, enum=Enrollment.Admin.values, description="الحالة الإدارية"),
    OpenApiParameter(
        "registration",
        str,
        enum=["registered", "unregistered", "none"],
        description="موقف آخر فصل قُيِّد فيه",
    ),
    OpenApiParameter(
        "owes",
        str,
        enum=list(services.OWES),
        description="من عليه متبقٍ (yes)، أو من لا شيء عليه (no)",
    ),
]


class StudentsByOwedView(generics.ListAPIView[Student]):
    """The student list narrowed by what is owed, or ordered by it."""

    serializer_class = StudentBriefSerializer

    def get_queryset(self) -> QuerySet[Student]:
        students, enrollments = services.students_by_owed(
            current_user(self.request), self.request.query_params
        )
        return students.prefetch_related(
            Prefetch("enrollments", queryset=enrollments.prefetch_related(current_registrations()))
        )

    @extend_schema(
        operation_id="students_by_owed",
        parameters=[
            *_LIST_FILTERS,
            OpenApiParameter(
                "order",
                str,
                enum=["owed"],
                description="بالمتبقي: عملة بعد عملة، والأكبر أولاً في كل عملة",
            ),
        ],
        responses={200: StudentBriefSerializer(many=True), 403: ErrorSerializer},
    )
    def get(self, request: Request, *args: Any, **kwargs: Any) -> Response:
        return super().get(request, *args, **kwargs)


XLSX = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"


class StudentsExportView(APIView):
    """The whole narrowed list as an Excel file, as the list shows it, every page at once."""

    @extend_schema(
        operation_id="students_export",
        parameters=[
            *_LIST_FILTERS,
            OpenApiParameter(
                "order",
                str,
                enum=["owed"],
                description="بالمتبقي: عملة بعد عملة، والأكبر أولاً في كل عملة",
            ),
        ],
        responses={(200, XLSX): OpenApiResponse(OpenApiTypes.BINARY), 403: ErrorSerializer},
        description=(
            "ورقة بصفوف القائمة كلها بفلاترها، ورأس بالفلاتر ووقت الاستخراج ومن استخرجه، "
            "ومجموع المتبقي بكل عملة. لا هوية ولا اتصال فيها. يُكتب كل تصدير في سجل التدقيق."
        ),
    )
    def get(self, request: Request) -> HttpResponse:
        made = export.export_students(current_user(request), request.query_params)
        answer = HttpResponse(made.content, content_type=XLSX)
        answer["Content-Disposition"] = f'attachment; filename="{made.file_name}"'
        return answer


class PrintedRowSerializer(serializers.Serializer[Any]):
    system_no = serializers.CharField()
    name_ar = serializers.CharField()
    university_no = serializers.CharField()
    department = serializers.CharField()
    program = serializers.CharField()
    admission_year = serializers.CharField()
    admin_status = serializers.ChoiceField(choices=Enrollment.Admin.choices)
    level_no = serializers.IntegerField(allow_null=True)
    semester_no = serializers.IntegerField(allow_null=True)
    term_half_label = serializers.CharField(help_text="فارغ لمن لم يُقيَّد")
    term_year = serializers.CharField(help_text="فارغ لمن لم يُقيَّد")
    payment_status = serializers.ChoiceField(
        choices=TermRegistration.Payment.choices, allow_null=True
    )
    owed = MoneyField()
    currency = serializers.CharField()


class PrintedTotalSerializer(serializers.Serializer[Any]):
    currency = serializers.CharField()
    currency_name = serializers.CharField()
    owed = MoneyField()


class PrintedListSerializer(serializers.Serializer[Any]):
    filters = serializers.ListField(
        child=serializers.CharField(), help_text="ما ضُيِّقت به القائمة، بالكلمات"
    )
    taken_at = serializers.DateTimeField()
    taken_by = serializers.CharField()
    count = serializers.IntegerField(help_text="عدد الصفوف: التحاق في كل صف")
    students = serializers.IntegerField(
        help_text="عدد الطلاب: الطالب ذو الالتحاقين في النطاق يُعدّ مرة واحدة"
    )
    rows = PrintedRowSerializer(many=True)
    totals = PrintedTotalSerializer(many=True)


class StudentsPrintView(APIView):
    """The whole narrowed list for a page to print, or save as PDF from the browser."""

    @extend_schema(
        operation_id="students_print",
        parameters=[
            *_LIST_FILTERS,
            OpenApiParameter(
                "order",
                str,
                enum=["owed"],
                description="بالمتبقي: عملة بعد عملة، والأكبر أولاً في كل عملة",
            ),
        ],
        responses={200: PrintedListSerializer, 403: ErrorSerializer},
        description=(
            "صفوف القائمة كلها بفلاترها كما في ملف Excel، بسطر الفلاتر ووقت الاستخراج ومن "
            "استخرجه ومجموع المتبقي بكل عملة. لا هوية ولا اتصال فيها. يُكتب كل طلب في سجل "
            "التدقيق."
        ),
    )
    def get(self, request: Request) -> Response:
        made = export.print_students(current_user(request), request.query_params)
        return Response(
            PrintedListSerializer(
                {
                    "filters": made.said,
                    "taken_at": made.taken_at,
                    "taken_by": made.taken_by,
                    "count": len(made.rows),
                    "students": export.students_in(made.rows),
                    "rows": made.rows,
                    "totals": [
                        {"currency": code, "currency_name": name, "owed": owed}
                        for code, name, owed in made.totals
                    ],
                }
            ).data
        )


class OwedTotalSerializer(serializers.Serializer[Any]):
    currency = serializers.CharField()
    owed = MoneyField()


class StudentsOwedTotalView(APIView):
    """What the whole narrowed list owes, currency by currency."""

    @extend_schema(
        operation_id="students_owed_total",
        parameters=_LIST_FILTERS,
        responses={200: OwedTotalSerializer(many=True), 403: ErrorSerializer},
    )
    def get(self, request: Request) -> Response:
        rows = services.owed_total(current_user(request), request.query_params)
        return Response(
            OwedTotalSerializer(
                [{"currency": currency, "owed": owed} for currency, owed in rows], many=True
            ).data
        )


class ChargeDiscountView(APIView):
    @extend_schema(
        operation_id="charges_discount",
        request=DiscountRequestSerializer,
        responses={201: StatementSerializer, **ERRORS},
        description="يخفّض دراسة فصل بتفويض نافذ، ويرد كشف الالتحاق بعد التخفيض.",
    )
    def post(self, request: Request, pk: int) -> Response:
        serializer = DiscountRequestSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        user = current_user(request)
        discount = services.discount_tuition(actor=user, charge_id=pk, **serializer.validated_data)
        return Response(
            _statement(user, discount.charge.enrollment_id), status=status.HTTP_201_CREATED
        )


# Moving the year on.


class PromotionStudentSerializer(serializers.ModelSerializer[Student]):
    class Meta:
        model = Student
        fields = ("id", "system_no", "name_ar")


class PromotionRowSerializer(serializers.Serializer[Any]):
    enrollment_id = serializers.IntegerField(source="source.enrollment_id")
    student = PromotionStudentSerializer(source="source.enrollment.student")
    department = serializers.CharField(source="source.enrollment.program.department.code")
    program = serializers.CharField(source="source.enrollment.program.name")
    from_semester = serializers.IntegerField(source="source.semester_no")
    to_semester = serializers.IntegerField()
    excluded = serializers.CharField(help_text="رمز سبب البقاء، وفارغ لمن يُرحَّل.")
    reason = serializers.CharField()
    registration = RegistrationSerializer(
        source="target", allow_null=True, help_text="القيد الجديد بعد الترحيل، وفارغ في المعاينة."
    )


class PromotionSerializer(serializers.Serializer[Any]):
    year_id = serializers.IntegerField(source="year.pk")
    year_name = serializers.CharField(source="year.name")
    moves = PromotionRowSerializer(
        source="moving", many=True, help_text="من يُرحَّل في المعاينة، ومن رُحِّل بعد التنفيذ."
    )
    excluded = PromotionRowSerializer(many=True)
    already = serializers.IntegerField(help_text="مقيَّدون في الفصل الثاني من قبل، ولا يُمسّون.")


class YearPromotionView(APIView):
    """Moving every active student of the year's first term to the next semester."""

    @extend_schema(
        operation_id="years_promotion_preview",
        responses={200: PromotionSerializer, **ERRORS},
        description="معاينة بالأسماء والوجهات وأسباب الاستبعاد، دون أن يتغير شيء.",
    )
    def get(self, request: Request, pk: int) -> Response:
        preview = services.promotion_preview(current_user(request), pk)
        return Response(PromotionSerializer(preview).data)

    @extend_schema(
        operation_id="years_promote_within_year",
        request=None,
        responses={200: PromotionSerializer, **ERRORS},
        description="يرحّل من في المعاينة، ويرد من رُحِّل ومن استُبعد ولماذا.",
    )
    def post(self, request: Request, pk: int) -> Response:
        done = services.promote_within_year(actor=current_user(request), year_id=pk)
        return Response(PromotionSerializer(done).data)


# Moving students on from one year to the next.


class ArrivalRowSerializer(serializers.Serializer[Any]):
    enrollment_id = serializers.IntegerField(source="source.enrollment_id")
    student = PromotionStudentSerializer(source="source.enrollment.student")
    department = serializers.CharField(source="source.enrollment.program.department.code")
    program = serializers.CharField(source="source.enrollment.program.name")
    from_semester = serializers.IntegerField(source="source.semester_no")
    to_semester = serializers.IntegerField(help_text="الفصل الدراسي التالي لمن يُرحَّل.")
    repeat_semester = serializers.IntegerField(help_text="أول فصل في المستوى نفسه لمن يعيده.")
    excluded = serializers.CharField(help_text="رمز سبب البقاء، وفارغ لمن يُرحَّل.")
    reason = serializers.CharField()
    registration = RegistrationSerializer(
        source="target", allow_null=True, help_text="القيد الجديد بعد التنفيذ، وفارغ في المعاينة."
    )


class BetweenYearsSerializer(serializers.Serializer[Any]):
    year_id = serializers.IntegerField(source="year.pk")
    year_name = serializers.CharField(source="year.name")
    source_year_name = serializers.CharField(source="source_year.name")
    mode = serializers.CharField(help_text="direct أو review_first بعد التنفيذ، وفارغ في المعاينة.")
    moves = ArrivalRowSerializer(
        source="moving", many=True, help_text="من يمكن ترحيله في المعاينة، ومن رُحِّل بعد التنفيذ."
    )
    repeats = ArrivalRowSerializer(source="repeating", many=True)
    suspended = ArrivalRowSerializer(many=True)
    excluded = ArrivalRowSerializer(many=True)
    already = serializers.IntegerField(help_text="مقيَّدون في العام من قبل، ولا يُمسّون.")


class PromoteBetweenSerializer(serializers.Serializer[Any]):
    mode = serializers.ChoiceField(
        choices=services.MODES,
        help_text="direct: الجميع بانتظار المراجعة. review_first: المعيدون والمعلّقون من كشف.",
    )
    reference = serializers.CharField(
        max_length=services.REFERENCE_LENGTH,
        required=False,
        allow_blank=True,
        default="",
        help_text="مرجع الكشف الأكاديمي. إلزامي في المراجعة أولاً.",
    )
    repeat = serializers.ListField(
        child=serializers.IntegerField(min_value=1), required=False, default=list
    )
    suspended = serializers.ListField(
        child=serializers.IntegerField(min_value=1), required=False, default=list
    )


class YearPromotionBetweenView(APIView):
    """Moving last year's students into this year: on, back to repeat, or stopped."""

    @extend_schema(
        operation_id="years_promotion_between_preview",
        responses={200: BetweenYearsSerializer, **ERRORS},
        description="معاينة بالأسماء والوجهتين وأسباب الاستبعاد، دون أن يتغير شيء.",
    )
    def get(self, request: Request, pk: int) -> Response:
        preview = services.between_years_preview(current_user(request), pk)
        return Response(BetweenYearsSerializer(preview).data)

    @extend_schema(
        operation_id="years_promote_between_years",
        request=PromoteBetweenSerializer,
        responses={200: BetweenYearsSerializer, **ERRORS},
        description="يرحّل إلى الفصل الأول من العام، ويرد من رُحِّل ومن أُعيد ومن عُلِّق ومن استُبعد.",
    )
    def post(self, request: Request, pk: int) -> Response:
        serializer = PromoteBetweenSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        done = services.promote_between_years(
            actor=current_user(request), year_id=pk, **serializer.validated_data
        )
        return Response(BetweenYearsSerializer(done).data)
