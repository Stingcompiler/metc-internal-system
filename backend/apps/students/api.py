"""HTTP for student files.

Views translate a request into one command and its result into JSON. They hold
no rules: the role is checked in the command, the scope in the queryset.
"""

from typing import Any, ClassVar

from django.db.models import Prefetch, QuerySet
from drf_spectacular.utils import OpenApiParameter, extend_schema, extend_schema_field
from rest_framework import generics, serializers, status
from rest_framework.request import Request
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.college.api import ProgramSerializer, YearBriefSerializer
from apps.identity.api import UserBriefSerializer, current_user
from apps.kernel.api import ErrorSerializer, MoneyField
from apps.students import services
from apps.students.models import (
    FIRST_LEVEL,
    LAST_LEVEL,
    Enrollment,
    ExternalExaminee,
    PriorCertificateType,
    RegistrationCorrection,
    Student,
    TermRegistration,
    TuitionCorrection,
)

ERRORS = {
    400: ErrorSerializer,
    401: ErrorSerializer,
    403: ErrorSerializer,
    404: ErrorSerializer,
    409: ErrorSerializer,
}


class CertificateTypeSerializer(serializers.ModelSerializer[PriorCertificateType]):
    currency = serializers.CharField(source="currency_id", read_only=True)

    class Meta:
        model = PriorCertificateType
        fields = ("id", "code", "name", "currency")


class TuitionCorrectionSerializer(serializers.ModelSerializer[TuitionCorrection]):
    """A tuition corrected for the terms not yet charged: what it was and what it became."""

    from_base = MoneyField(read_only=True)
    from_net = MoneyField(read_only=True)
    tuition_annual_base = MoneyField(read_only=True)
    tuition_annual_net = MoneyField(read_only=True)
    corrected_by = UserBriefSerializer(read_only=True)

    class Meta:
        model = TuitionCorrection
        fields = (
            "id",
            "from_base",
            "from_net",
            "tuition_annual_base",
            "tuition_annual_net",
            "reason",
            "reference",
            "corrected_by",
            "corrected_at",
        )
        read_only_fields = fields


class ExternalExamineeSerializer(serializers.ModelSerializer[ExternalExaminee]):
    """A year the student sits its exams without studying its terms.

    The status stands while `ends_on` is empty.
    """

    year = YearBriefSerializer(read_only=True)
    created_by = UserBriefSerializer(read_only=True)
    ended_by = UserBriefSerializer(read_only=True, allow_null=True)

    class Meta:
        model = ExternalExaminee
        fields = (
            "id",
            "year",
            "reason",
            "reference",
            "created_by",
            "created_at",
            "ends_on",
            "end_reason",
            "ended_by",
        )


class EnrollmentSerializer(serializers.ModelSerializer[Enrollment]):
    program = ProgramSerializer(read_only=True)
    admission_year = YearBriefSerializer(read_only=True)
    study_start_year = YearBriefSerializer(read_only=True)
    admission_path_label = serializers.CharField(
        source="get_admission_path_display", read_only=True
    )
    currency = serializers.CharField(source="currency_id", read_only=True)
    tuition_annual_base = MoneyField(read_only=True)
    entry_discount = MoneyField(read_only=True)
    tuition_annual_net = MoneyField(read_only=True)
    tuition_now_base = MoneyField(
        read_only=True,
        help_text="الرسوم السنوية التي تُنشأ عليها البنود الآن: آخر تصحيح، أو ما ثبّته القبول.",
    )
    tuition_now_net = MoneyField(read_only=True, help_text="الرسوم السنوية الآن بعد تخفيض الدخول.")
    tuition_corrections = TuitionCorrectionSerializer(many=True, read_only=True)
    docs_status_label = serializers.CharField(source="get_docs_status_display", read_only=True)
    admin_status_label = serializers.CharField(source="get_admin_status_display", read_only=True)
    examinee_years = ExternalExamineeSerializer(many=True, read_only=True)
    transferred_from = serializers.IntegerField(
        source="transferred_from_id",
        read_only=True,
        allow_null=True,
        help_text="الالتحاق الذي حُوِّل منه هذا الالتحاق، إن كان تحويلاً داخلياً.",
    )
    transferred_to = serializers.SerializerMethodField(
        help_text="الالتحاق الذي حُوِّل إليه هذا الالتحاق، إن كان «محوَّلاً»."
    )

    class Meta:
        model = Enrollment
        fields = (
            "id",
            "program",
            "admission_year",
            "study_start_year",
            "admission_path",
            "admission_path_label",
            "prior_qualification",
            "entry_level_no",
            "entry_decision_reference",
            "currency",
            "tuition_annual_base",
            "entry_discount",
            "tuition_annual_net",
            "tuition_now_base",
            "tuition_now_net",
            "tuition_corrections",
            "docs_status",
            "docs_status_label",
            "docs_note",
            "admin_status",
            "admin_status_label",
            "examinee_years",
            "transferred_from",
            "transferred_to",
            "created_at",
        )

    @extend_schema_field(serializers.IntegerField(allow_null=True))
    def get_transferred_to(self, enrollment: Enrollment) -> int | None:
        moved = getattr(enrollment, "transferred_to", None)
        return moved.pk if moved is not None else None


class CurrentRegistrationSerializer(serializers.ModelSerializer[TermRegistration]):
    """Where an enrollment stands now: its last term studied."""

    term_half = serializers.IntegerField(source="term.half", read_only=True)
    year_name = serializers.CharField(source="term.year.name", read_only=True)

    class Meta:
        model = TermRegistration
        fields = ("id", "year_name", "term_half", "level_no", "semester_no", "payment_status")
        read_only_fields = fields


def current_registrations() -> Prefetch[Any]:
    """Each enrollment's terms studied, oldest first, read once for a whole page of rows."""
    return Prefetch(
        "registrations",
        queryset=TermRegistration.objects.studied()
        .select_related("term__year")
        .order_by("term__year__start_year", "term__half"),
        to_attr="studied_terms",
    )


class EnrollmentBriefSerializer(serializers.ModelSerializer[Enrollment]):
    """An enrollment as a row of the student list shows it."""

    program_name = serializers.CharField(source="program.name", read_only=True)
    department_code = serializers.CharField(source="program.department.code", read_only=True)
    admission_year_name = serializers.CharField(source="admission_year.name", read_only=True)
    currency = serializers.CharField(source="currency_id", read_only=True)
    current = serializers.SerializerMethodField()

    class Meta:
        model = Enrollment
        fields = (
            "id",
            "program_name",
            "department_code",
            "admission_year_name",
            "currency",
            "docs_status",
            "admin_status",
            "current",
        )

    @extend_schema_field(CurrentRegistrationSerializer(allow_null=True))
    def get_current(self, enrollment: Enrollment) -> dict[str, Any] | None:
        """The last term studied, or nothing for an enrollment never registered in a term."""
        studied = enrollment.studied_terms  # type: ignore[attr-defined]
        return dict(CurrentRegistrationSerializer(studied[-1]).data) if studied else None


class StudentBriefSerializer(serializers.ModelSerializer[Student]):
    enrollments = EnrollmentBriefSerializer(many=True, read_only=True)

    class Meta:
        model = Student
        fields = (
            "id",
            "system_no",
            "university_no",
            "name_ar",
            "name_en",
            "incomplete",
            "enrollments",
        )
        read_only_fields = ("incomplete",)
        # Always in the answer, and empty on a file opened from a list.
        extra_kwargs: ClassVar = {"name_en": {"required": True, "allow_blank": True}}


# What a reader who does not write the file is not shown: the identity document, birth
# and nationality, how to reach the student and their guardian, and the certificate.
# Finance reads a file to collect on it and to send a receipt by mail (plan section 4),
# which the name, the two numbers, the email and the enrollments serve (F-081).
WITHHELD: tuple[str, ...] = (
    "birth_date",
    "nationality",
    "id_document_kind",
    "id_document_kind_label",
    "id_document_no",
    "phone",
    "guardian_name",
    "guardian_phone",
    "guardian_address",
    "guardian_occupation",
    "prior_certificate_type",
    "prior_certificate_date",
)


class StudentSerializer(serializers.ModelSerializer[Student]):
    id_document_kind_label = serializers.CharField(
        source="get_id_document_kind_display", read_only=True, required=False
    )
    prior_certificate_type = CertificateTypeSerializer(read_only=True, required=False)
    enrollments = EnrollmentSerializer(many=True, read_only=True)
    identity_shown = serializers.SerializerMethodField(
        help_text="Whether the reader writes this file; if not, the identity fields are left out."
    )

    def get_identity_shown(self, student: Student) -> bool:
        request = self.context.get("request")
        return request is None or services.writes_file_of(current_user(request), student)

    def to_representation(self, instance: Student) -> dict[str, Any]:
        data = dict(super().to_representation(instance))
        if not data["identity_shown"]:
            for name in WITHHELD:
                data.pop(name, None)
        return data

    class Meta:
        model = Student
        fields = (
            "id",
            "system_no",
            "university_no",
            "name_ar",
            "name_en",
            "birth_date",
            "nationality",
            "id_document_kind",
            "id_document_kind_label",
            "id_document_no",
            "phone",
            "email",
            "guardian_name",
            "guardian_phone",
            "guardian_address",
            "guardian_occupation",
            "prior_certificate_type",
            "prior_certificate_date",
            "incomplete",
            "enrollments",
            "identity_shown",
            "created_at",
        )
        extra_kwargs: ClassVar = {
            **{name: {"required": False} for name in WITHHELD},
            "incomplete": {"read_only": True},
            "name_en": {"required": True, "allow_blank": True},
        }


class ContactSerializer(serializers.Serializer[Any]):
    phone = serializers.CharField(max_length=20)
    email = serializers.EmailField(required=False, allow_blank=True, max_length=254)
    guardian_name = serializers.CharField(max_length=150)
    guardian_phone = serializers.CharField(max_length=20)
    guardian_address = serializers.CharField(required=False, allow_blank=True, max_length=200)
    guardian_occupation = serializers.CharField(required=False, allow_blank=True, max_length=100)


class IdentitySerializer(serializers.Serializer[Any]):
    name_ar = serializers.CharField(max_length=150)
    name_en = serializers.CharField(max_length=150)
    birth_date = serializers.DateField()
    nationality = serializers.CharField(max_length=60)
    id_document_kind = serializers.ChoiceField(choices=Student.IdDocument.choices)
    id_document_no = serializers.CharField(max_length=40)
    university_no = serializers.CharField(required=False, allow_blank=True, max_length=30)


class AdmitSerializer(IdentitySerializer, ContactSerializer):
    program_id = serializers.IntegerField(min_value=1)
    admission_year_id = serializers.IntegerField(min_value=1)
    prior_certificate_type_id = serializers.IntegerField(min_value=1)
    prior_certificate_date = serializers.DateField()
    admission_path = serializers.ChoiceField(
        choices=Enrollment.Path.choices, default=Enrollment.Path.REGULAR
    )
    prior_qualification = serializers.CharField(required=False, allow_blank=True, max_length=150)
    entry_level_no = serializers.IntegerField(
        min_value=FIRST_LEVEL, max_value=LAST_LEVEL, default=FIRST_LEVEL
    )
    entry_decision_reference = serializers.CharField(
        required=False, allow_blank=True, max_length=80
    )
    docs_complete = serializers.BooleanField(default=True)
    docs_note = serializers.CharField(required=False, allow_blank=True, max_length=200)
    tuition_annual = MoneyField(
        required=False,
        help_text="الرسوم الدراسية السنوية التي يحددها المسجل للطالب بعملة شهادته. "
        "إن لم تُرسل أُخذت من تعرفة البرنامج للدفعة.",
    )


class PastTermSerializer(serializers.Serializer[Any]):
    term_id = serializers.IntegerField(min_value=1)
    semester_no = serializers.IntegerField(min_value=1, max_value=LAST_LEVEL * 2)


class OldStudentSerializer(AdmitSerializer):
    """An old student's file: an admission with the terms studied before the system."""

    tuition_annual = MoneyField(
        help_text="الرسوم الدراسية السنوية التي يحددها المسجل للطالب بعملة شهادته."
    )
    study_start_year_id = serializers.IntegerField(
        min_value=1,
        required=False,
        allow_null=True,
        help_text="العام الذي بدأ فيه الدراسة. إن لم يُرسل فهو عام القبول.",
    )
    registrations = PastTermSerializer(
        many=True,
        allow_empty=False,
        help_text="الفصول التي درسها قبل النظام، من أعوام مغلقة. تُسجَّل مغلقة بلا رسوم.",
    )

    def validate_registrations(self, value: list[dict[str, int]]) -> list[dict[str, int]]:
        if len(value) > LAST_LEVEL * 2:
            raise serializers.ValidationError("الفصول السابقة أكثر من فصول أي برنامج.")
        return value


class CorrectionSerializer(IdentitySerializer):
    reason = serializers.CharField(max_length=300, help_text="سبب التصحيح، يُحفظ في سجل التدقيق.")


class CompletionSerializer(IdentitySerializer, ContactSerializer):
    """All the admission form asks about the student, for a file opened from a list."""

    university_no = serializers.CharField(max_length=30)
    prior_certificate_date = serializers.DateField()


class DocsStatusSerializer(serializers.Serializer[Any]):
    complete = serializers.BooleanField()
    note = serializers.CharField(
        required=False, allow_blank=True, max_length=200, help_text="المستند الناقص."
    )


def _enrollments(user: Any) -> Prefetch[Any]:
    """The enrollments a file shows its reader: only those inside their departments."""
    return Prefetch(
        "enrollments",
        # Each enrollment names where it was transferred to: joined, not fetched one by one.
        queryset=services.enrollments_for(user)
        .select_related("transferred_to")
        .prefetch_related(
            Prefetch(
                "examinee_years",
                queryset=ExternalExaminee.objects.select_related(
                    "year", "created_by", "ended_by"
                ).order_by("year__start_year"),
            ),
            Prefetch(
                "tuition_corrections",
                queryset=TuitionCorrection.objects.select_related("corrected_by").order_by("id"),
            ),
        ),
    )


def student_file(request: Request, student_id: int) -> dict[str, Any]:
    """The whole file as the caller may see it: only enrollments inside their departments."""
    user = current_user(request)
    student = services.students_for(user).prefetch_related(_enrollments(user)).get(pk=student_id)
    return dict(StudentSerializer(student, context={"request": request}).data)


class CertificateTypeListView(generics.ListAPIView[PriorCertificateType]):
    """Kinds of prior certificate and the currency each one is charged in."""

    serializer_class = CertificateTypeSerializer
    pagination_class = None
    queryset = PriorCertificateType.objects.filter(is_active=True)

    @extend_schema(
        operation_id="certificate_types_list",
        responses={200: CertificateTypeSerializer(many=True)},
    )
    def get(self, request: Request, *args: Any, **kwargs: Any) -> Response:
        return super().get(request, *args, **kwargs)


class StudentListCreateView(generics.ListAPIView[Student]):
    """Students with an enrollment in the caller's departments."""

    serializer_class = StudentBriefSerializer

    def get_queryset(self) -> QuerySet[Student]:
        students, enrollments = services.listed(
            current_user(self.request), self.request.query_params
        )
        return students.prefetch_related(
            Prefetch("enrollments", queryset=enrollments.prefetch_related(current_registrations()))
        )

    @extend_schema(
        operation_id="students_list",
        parameters=[
            OpenApiParameter("q", str, description="جزء من الاسم، أو رقم النظام، أو الرقم الجامعي"),
            OpenApiParameter("department", int, description="طلاب قسم بعينه"),
            OpenApiParameter("program", int, description="طلاب برنامج بعينه"),
            OpenApiParameter("year", int, description="طلاب دفعة قبول بعينها: رقم العام"),
            OpenApiParameter(
                "study_year",
                int,
                description="من آخر فصل قُيِّدوا فيه في هذا العام الدراسي: رقم العام",
            ),
            OpenApiParameter(
                "semester", int, description="من هم في هذا الفصل الدراسي: رقمه في آخر فصل قُيِّدوا فيه"
            ),
            OpenApiParameter(
                "registration",
                str,
                enum=list(services.REGISTRATIONS),
                description="موقف آخر فصل قُيِّد فيه: مسجل (أو تم التسجيل)، غير مسجل، أو لم يُقيَّد",
            ),
            OpenApiParameter(
                "status",
                str,
                enum=Enrollment.Admin.values,
                description="من التحاقهم في هذه الحالة: نشط، مجمَّد، منسحب…",
            ),
        ],
        responses={200: StudentBriefSerializer(many=True), 403: ErrorSerializer},
    )
    def get(self, request: Request, *args: Any, **kwargs: Any) -> Response:
        return super().get(request, *args, **kwargs)

    @extend_schema(
        operation_id="students_admit",
        request=AdmitSerializer,
        responses={201: StudentSerializer, **ERRORS},
    )
    def post(self, request: Request) -> Response:
        serializer = AdmitSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        student = services.admit_student(actor=current_user(request), **serializer.validated_data)
        return Response(student_file(request, student.pk), status=status.HTTP_201_CREATED)


class StudentDetailView(generics.RetrieveAPIView[Student]):
    """A file outside the caller's departments answers 404, as if it did not exist."""

    serializer_class = StudentSerializer

    def get_queryset(self) -> QuerySet[Student]:
        user = current_user(self.request)
        return services.students_for(user).prefetch_related(_enrollments(user))

    @extend_schema(
        operation_id="students_retrieve",
        responses={200: StudentSerializer, 403: ErrorSerializer, 404: ErrorSerializer},
    )
    def get(self, request: Request, *args: Any, **kwargs: Any) -> Response:
        return super().get(request, *args, **kwargs)


class StudentContactView(APIView):
    @extend_schema(
        operation_id="students_update_contact",
        request=ContactSerializer,
        responses={200: StudentSerializer, **ERRORS},
    )
    def post(self, request: Request, pk: int) -> Response:
        serializer = ContactSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        student = services.update_contact(
            actor=current_user(request), student_id=pk, **serializer.validated_data
        )
        return Response(student_file(request, student.pk))


class StudentCorrectionView(APIView):
    @extend_schema(
        operation_id="students_correct",
        request=CorrectionSerializer,
        responses={200: StudentSerializer, **ERRORS},
    )
    def post(self, request: Request, pk: int) -> Response:
        serializer = CorrectionSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        student = services.correct_student(
            actor=current_user(request), student_id=pk, **serializer.validated_data
        )
        return Response(student_file(request, student.pk))


class StudentCompletionView(APIView):
    @extend_schema(
        operation_id="students_complete",
        request=CompletionSerializer,
        responses={200: StudentSerializer, **ERRORS},
    )
    def post(self, request: Request, pk: int) -> Response:
        serializer = CompletionSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        student = services.complete_file(
            actor=current_user(request), student_id=pk, **serializer.validated_data
        )
        return Response(student_file(request, student.pk))


class EnrollmentDocsView(APIView):
    @extend_schema(
        operation_id="enrollments_set_docs_status",
        request=DocsStatusSerializer,
        responses={200: StudentSerializer, **ERRORS},
    )
    def post(self, request: Request, pk: int) -> Response:
        serializer = DocsStatusSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        enrollment = services.set_docs_status(
            actor=current_user(request), enrollment_id=pk, **serializer.validated_data
        )
        return Response(student_file(request, enrollment.student_id))


class ExamineeMarkSerializer(serializers.Serializer[Any]):
    year_id = serializers.IntegerField(min_value=1, help_text="عام مفتوح لا قيد للطالب في فصوله.")
    reason = serializers.CharField(max_length=300)
    reference = serializers.CharField(max_length=200)


class ExamineeEndSerializer(serializers.Serializer[Any]):
    reason = serializers.CharField(max_length=300)


class EnrollmentExamineeView(APIView):
    @extend_schema(
        operation_id="enrollments_mark_external_examinee",
        request=ExamineeMarkSerializer,
        responses={201: StudentSerializer, **ERRORS},
    )
    def post(self, request: Request, pk: int) -> Response:
        serializer = ExamineeMarkSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        examinee = services.mark_external_examinee(
            actor=current_user(request), enrollment_id=pk, **serializer.validated_data
        )
        return Response(
            student_file(request, examinee.enrollment.student_id), status=status.HTTP_201_CREATED
        )


class RegistrationCorrectSerializer(serializers.Serializer[Any]):
    outcome = serializers.ChoiceField(
        choices=[
            (value, label)
            for value, label in RegistrationCorrection.Outcome.choices
            if value in services.CORRECTIONS
        ],
        help_text="اعتماد الترحيل كما فُتح، أو إعادة مستوى القيد الذي قبله من أوله.",
    )
    reason = serializers.CharField(max_length=300)
    reference = serializers.CharField(max_length=200, help_text="مرجع الكشف الذي صدر به القرار.")


class PastTermsCorrectSerializer(serializers.Serializer[Any]):
    current_semester = serializers.IntegerField(
        min_value=1, max_value=10, help_text="الفصل الدراسي الذي يدرسه الطالب الآن."
    )
    reason = serializers.CharField(max_length=300)
    reference = serializers.CharField(max_length=200, help_text="مرجع التصحيح.")


class TuitionCorrectSerializer(serializers.Serializer[Any]):
    tuition_annual = MoneyField(
        help_text="الرسوم الدراسية السنوية الصحيحة بعملة الطالب، قبل تخفيض الدخول. "
        "تُنشأ عليها البنود التي لم تُنشأ بعد."
    )
    reason = serializers.CharField(max_length=300)
    reference = serializers.CharField(
        max_length=200, required=False, allow_blank=True, help_text="مرجع التصحيح إن وُجد."
    )


class TuitionCorrectView(APIView):
    @extend_schema(
        operation_id="enrollments_tuition_correct",
        request=TuitionCorrectSerializer,
        responses={200: StudentSerializer, **ERRORS},
    )
    def post(self, request: Request, pk: int) -> Response:
        serializer = TuitionCorrectSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        correction = services.correct_tuition(
            actor=current_user(request), enrollment_id=pk, **serializer.validated_data
        )
        return Response(student_file(request, correction.enrollment.student_id))


class PastTermsCorrectView(APIView):
    """Take back the past terms an old student did not study."""

    @extend_schema(
        operation_id="enrollments_past_terms_correct",
        request=PastTermsCorrectSerializer,
        responses={200: StudentSerializer, **ERRORS},
    )
    def post(self, request: Request, pk: int) -> Response:
        serializer = PastTermsCorrectSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        enrollment = services.correct_past_terms(
            actor=current_user(request), enrollment_id=pk, **serializer.validated_data
        )
        return Response(student_file(request, enrollment.student_id))


class RegistrationCorrectView(APIView):
    @extend_schema(
        operation_id="registrations_correct",
        request=RegistrationCorrectSerializer,
        responses={200: StudentSerializer, **ERRORS},
    )
    def post(self, request: Request, pk: int) -> Response:
        serializer = RegistrationCorrectSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        registration = services.correct_registration(
            actor=current_user(request), registration_id=pk, **serializer.validated_data
        )
        return Response(student_file(request, registration.enrollment.student_id))


class ExamineeEndView(APIView):
    @extend_schema(
        operation_id="external_examinees_end",
        request=ExamineeEndSerializer,
        responses={200: StudentSerializer, **ERRORS},
    )
    def post(self, request: Request, pk: int) -> Response:
        serializer = ExamineeEndSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        examinee = services.end_external_examinee(
            actor=current_user(request), examinee_id=pk, **serializer.validated_data
        )
        return Response(student_file(request, examinee.enrollment.student_id))
