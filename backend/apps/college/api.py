"""HTTP for programs, tariffs, years and terms, and the kinds of certificate.

Views translate a request into one command and its result into JSON. They hold
no rules: the role is checked in the command, the scope in the queryset.
"""

from decimal import Decimal
from typing import Any

from django.db.models import QuerySet
from django.http import Http404
from django.shortcuts import get_object_or_404
from drf_spectacular.utils import OpenApiParameter, extend_schema, extend_schema_field
from rest_framework import generics, serializers, status
from rest_framework.request import Request
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.access import api as access_api
from apps.access import policy
from apps.college import services
from apps.college.models import (
    AcademicYear,
    CertificateKind,
    Department,
    Program,
    ProgramTariff,
    Term,
)
from apps.identity.api import UserBriefSerializer, current_user
from apps.kernel.api import ErrorSerializer, MoneyField

ERRORS = {
    400: ErrorSerializer,
    401: ErrorSerializer,
    403: ErrorSerializer,
    404: ErrorSerializer,
    409: ErrorSerializer,
}


class AmountSerializer(serializers.Serializer[Any]):
    """One amount with its currency. An amount never travels without one."""

    currency = serializers.CharField(min_length=3, max_length=3)
    amount = MoneyField()


def _amounts(rows: list[dict[str, Any]], field: str) -> dict[str, Decimal]:
    """Rows of currency and amount as a mapping. A currency given twice is refused, not merged."""
    amounts: dict[str, Decimal] = {}
    for row in rows:
        currency = row["currency"].upper()
        if currency in amounts:
            raise serializers.ValidationError({field: [f"تكررت العملة {currency}."]})
        amounts[currency] = row["amount"]
    return amounts


def _listed(amounts: dict[str, Decimal]) -> list[dict[str, Any]]:
    return [{"currency": currency, "amount": amount} for currency, amount in amounts.items()]


class ProgramDepartmentSerializer(serializers.ModelSerializer[Department]):
    class Meta:
        model = Department
        fields = ("id", "code", "name")


class ProgramSerializer(serializers.ModelSerializer[Program]):
    department = ProgramDepartmentSerializer(read_only=True)
    degree_label = serializers.CharField(source="get_degree_level_display", read_only=True)

    class Meta:
        model = Program
        fields = (
            "id",
            "department",
            "name",
            "degree_level",
            "degree_label",
            "last_semester_no",
            "is_active",
        )


class ProgramCreateSerializer(serializers.Serializer[Any]):
    department_id = serializers.IntegerField(min_value=1)
    name = serializers.CharField(max_length=120)
    degree_level = serializers.ChoiceField(choices=Program.Degree.choices)
    last_semester_no = serializers.IntegerField(min_value=1, max_value=10)


class YearBriefSerializer(serializers.ModelSerializer[AcademicYear]):
    name = serializers.CharField(read_only=True)

    class Meta:
        model = AcademicYear
        fields = ("id", "start_year", "name", "status")


class TariffSerializer(serializers.ModelSerializer[ProgramTariff]):
    cohort_year = YearBriefSerializer(read_only=True)
    currency = serializers.CharField(source="currency_id", read_only=True)
    annual_amount = MoneyField(read_only=True)
    set_by = UserBriefSerializer(read_only=True)

    class Meta:
        model = ProgramTariff
        fields = ("id", "cohort_year", "currency", "annual_amount", "set_by", "set_at")


class TariffSetSerializer(serializers.Serializer[Any]):
    cohort_year_id = serializers.IntegerField(min_value=1)
    amounts = AmountSerializer(many=True, help_text="قيمة بالجنيه وقيمة بالدولار.")


class TermSerializer(serializers.ModelSerializer[Term]):
    half_label = serializers.CharField(source="get_half_display", read_only=True)
    effective_cutoff = serializers.DateField(read_only=True, allow_null=True)

    class Meta:
        model = Term
        fields = ("id", "half", "half_label", "actual_start", "cutoff_date", "effective_cutoff")


class WithdrawalFeeSerializer(serializers.Serializer[Any]):
    """The flat withdrawal fee in force, by when it is asked for. Empty lists: none set."""

    before = AmountSerializer(many=True, help_text="قبل الحد الفاصل، بكل عملة.")
    after = AmountSerializer(many=True, help_text="بعد الحد الفاصل، بكل عملة.")


class DepartmentEntrySerializer(serializers.ModelSerializer[Department]):
    program_count = serializers.IntegerField(read_only=True)
    code_fixed = serializers.SerializerMethodField(
        help_text="صحيح متى أُضيف إلى القسم برنامج: رمزه في أرقام طلابه فلا يتغير."
    )

    class Meta:
        model = Department
        fields = ("id", "code", "name", "is_active", "program_count", "code_fixed")
        read_only_fields = fields

    @extend_schema_field(serializers.BooleanField())
    def get_code_fixed(self, department: Department) -> bool:
        return bool(getattr(department, "program_count", 0))


class AddDepartmentSerializer(serializers.Serializer[Any]):
    code = serializers.CharField(max_length=20)
    name = serializers.CharField(max_length=200)


class ChangeDepartmentSerializer(serializers.Serializer[Any]):
    code = serializers.CharField(max_length=20, required=False)
    name = serializers.CharField(max_length=200, required=False)
    is_active = serializers.BooleanField(required=False)


def _department_entry(actor: Any, department: Department) -> dict[str, Any]:
    entry = services.department_directory(actor).get(pk=department.pk)
    return dict(DepartmentEntrySerializer(entry).data)


class CertificateKindSerializer(serializers.ModelSerializer[CertificateKind]):
    created_by = serializers.CharField(source="created_by.full_name", read_only=True)

    class Meta:
        model = CertificateKind
        fields = ("id", "name", "needs_passport", "is_active", "created_by", "created_at")
        read_only_fields = fields


class AddCertificateKindSerializer(serializers.Serializer[Any]):
    name = serializers.CharField(max_length=200)
    needs_passport = serializers.BooleanField(required=False, default=False)


class ChangeCertificateKindSerializer(serializers.Serializer[Any]):
    name = serializers.CharField(max_length=200, required=False)
    needs_passport = serializers.BooleanField(required=False)
    is_active = serializers.BooleanField(required=False)


class CertificateFeeSerializer(serializers.Serializer[Any]):
    certificate_kind = serializers.IntegerField(read_only=True)
    name = serializers.CharField(read_only=True)
    amounts = AmountSerializer(many=True, read_only=True)


class CertificateFeeSetSerializer(serializers.Serializer[Any]):
    certificate_kind = serializers.IntegerField(min_value=1)
    amounts = AmountSerializer(many=True, help_text="قيمة بالجنيه وقيمة بالدولار.")
    effective_from = serializers.DateField(required=False, allow_null=True)


class YearSerializer(serializers.ModelSerializer[AcademicYear]):
    name = serializers.CharField(read_only=True)
    status_label = serializers.CharField(source="get_status_display", read_only=True)
    terms = TermSerializer(many=True, read_only=True)
    registration_fee = serializers.SerializerMethodField(
        help_text="رسم التسجيل السنوي النافذ اليوم، بكل عملة."
    )
    withdrawal_fee = serializers.SerializerMethodField(
        help_text="رسم الانسحاب المقطوع النافذ اليوم، قبل الحد الفاصل وبعده."
    )
    exam_fee = serializers.SerializerMethodField(
        help_text="رسم الامتحانات النافذ اليوم، بكل عملة. قائمة فارغة: لم يُحدَّد."
    )
    certificate_fees = serializers.SerializerMethodField(
        help_text="رسم كل نوع شهادة له رسم نافذ اليوم في العام، بكل عملة، مرتبة بالاسم."
    )

    class Meta:
        model = AcademicYear
        fields = (
            "id",
            "start_year",
            "name",
            "status",
            "status_label",
            "opened_at",
            "close_reference",
            "closed_at",
            "studied",
            "not_studied_reason",
            "terms",
            "registration_fee",
            "withdrawal_fee",
            "exam_fee",
            "certificate_fees",
        )

    @extend_schema_field(AmountSerializer(many=True))
    def get_registration_fee(self, year: AcademicYear) -> list[dict[str, Any]]:
        return AmountSerializer(_listed(services.registration_fee(year)), many=True).data  # type: ignore[return-value]

    @extend_schema_field(WithdrawalFeeSerializer)
    def get_withdrawal_fee(self, year: AcademicYear) -> dict[str, Any]:
        fee = services.withdrawal_fee(year)
        shown = {timing: _listed(fee.get(timing, {})) for timing in ("before", "after")}
        return WithdrawalFeeSerializer(shown).data

    @extend_schema_field(AmountSerializer(many=True))
    def get_exam_fee(self, year: AcademicYear) -> list[dict[str, Any]]:
        return AmountSerializer(_listed(services.exam_fee(year)), many=True).data  # type: ignore[return-value]

    @extend_schema_field(CertificateFeeSerializer(many=True))
    def get_certificate_fees(self, year: AcademicYear) -> list[dict[str, Any]]:
        rows = [
            {"certificate_kind": kind.pk, "name": kind.name, "amounts": _listed(fee)}
            for kind, fee in services.certificate_fees(year)
        ]
        return CertificateFeeSerializer(rows, many=True).data  # type: ignore[return-value]


class YearOpenSerializer(serializers.Serializer[Any]):
    start_year = serializers.IntegerField(
        min_value=2000, max_value=2100, help_text="2026 للعام 2026-2027."
    )
    registration_fee = AmountSerializer(many=True, help_text="قيمة بالجنيه وقيمة بالدولار.")
    first_term_start = serializers.DateField(required=False, allow_null=True)
    second_term_start = serializers.DateField(required=False, allow_null=True)


class YearNotStudiedSerializer(serializers.Serializer[Any]):
    start_year = serializers.IntegerField(
        min_value=2000, max_value=2100, help_text="2023 للعام 2023-2024."
    )
    reason = serializers.CharField(
        max_length=services.NOT_STUDIED_REASON_LENGTH, help_text="لماذا توقفت الدراسة."
    )
    reference = serializers.CharField(
        max_length=services.CLOSE_REFERENCE_LENGTH, help_text="مرجع القرار."
    )


class RegistrationFeeSerializer(serializers.Serializer[Any]):
    amounts = AmountSerializer(many=True, help_text="قيمة بالجنيه وقيمة بالدولار.")
    effective_from = serializers.DateField(required=False, allow_null=True)


class WithdrawalFeeSetSerializer(serializers.Serializer[Any]):
    before = AmountSerializer(many=True, help_text="قبل الحد الفاصل: قيمة بالجنيه وقيمة بالدولار.")
    after = AmountSerializer(many=True, help_text="بعد الحد الفاصل: قيمة بالجنيه وقيمة بالدولار.")
    effective_from = serializers.DateField(required=False, allow_null=True)


class TermDatesSerializer(serializers.Serializer[Any]):
    actual_start = serializers.DateField(allow_null=True)
    cutoff_date = serializers.DateField(allow_null=True)


def _year(year: AcademicYear) -> AcademicYear:
    return AcademicYear.objects.prefetch_related("terms").get(pk=year.pk)


class ProgramListCreateView(generics.ListAPIView[Program]):
    """Programs of the departments inside the caller's scope."""

    serializer_class = ProgramSerializer

    def get_queryset(self) -> QuerySet[Program]:
        programs = policy.programs_for(current_user(self.request))
        department = self.request.query_params.get("department")
        if department and department.isdecimal():
            programs = programs.filter(department_id=int(department))
        return programs

    @extend_schema(
        operation_id="programs_list",
        parameters=[OpenApiParameter("department", int, description="برامج قسم بعينه")],
    )
    def get(self, request: Request, *args: Any, **kwargs: Any) -> Response:
        return super().get(request, *args, **kwargs)

    @extend_schema(
        operation_id="programs_create",
        request=ProgramCreateSerializer,
        responses={201: ProgramSerializer, **ERRORS},
    )
    def post(self, request: Request) -> Response:
        serializer = ProgramCreateSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        program = services.create_program(actor=current_user(request), **serializer.validated_data)
        return Response(ProgramSerializer(program).data, status=status.HTTP_201_CREATED)


class ProgramDetailView(generics.RetrieveAPIView[Program]):
    """A program outside the caller's scope answers 404, as if it did not exist."""

    serializer_class = ProgramSerializer

    def get_queryset(self) -> QuerySet[Program]:
        return policy.programs_for(current_user(self.request))

    @extend_schema(
        operation_id="programs_retrieve",
        responses={200: ProgramSerializer, 404: ErrorSerializer},
    )
    def get(self, request: Request, *args: Any, **kwargs: Any) -> Response:
        return super().get(request, *args, **kwargs)


class ProgramTariffView(APIView):
    """The tariffs of one program. A program outside the caller's scope answers 404."""

    @extend_schema(
        operation_id="program_tariffs_list",
        responses={200: TariffSerializer(many=True), 404: ErrorSerializer},
    )
    def get(self, request: Request, pk: int) -> Response:
        program = get_object_or_404(policy.programs_for(current_user(request)), pk=pk)
        tariffs = (
            ProgramTariff.objects.filter(program=program)
            .select_related("cohort_year", "set_by")
            .order_by("-cohort_year__start_year", "currency_id")
        )
        return Response(TariffSerializer(tariffs, many=True).data)

    @extend_schema(
        operation_id="program_tariffs_set",
        request=TariffSetSerializer,
        responses={200: TariffSerializer(many=True), **ERRORS},
    )
    def post(self, request: Request, pk: int) -> Response:
        serializer = TariffSetSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data
        tariffs = services.set_tariff(
            actor=current_user(request),
            program_id=pk,
            cohort_year_id=data["cohort_year_id"],
            amounts=_amounts(data["amounts"], "amounts"),
        )
        return Response(TariffSerializer(tariffs, many=True).data)


class YearListCreateView(generics.ListAPIView[AcademicYear]):
    """Years are shared by every department, so everyone signed in may read them."""

    serializer_class = YearSerializer
    pagination_class = None
    queryset = AcademicYear.objects.prefetch_related("terms")

    @extend_schema(operation_id="years_list", responses={200: YearSerializer(many=True)})
    def get(self, request: Request, *args: Any, **kwargs: Any) -> Response:
        return super().get(request, *args, **kwargs)

    @extend_schema(
        operation_id="years_open",
        request=YearOpenSerializer,
        responses={201: YearSerializer, **ERRORS},
    )
    def post(self, request: Request) -> Response:
        serializer = YearOpenSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data
        year = services.open_year(
            actor=current_user(request),
            start_year=data["start_year"],
            registration_fee=_amounts(data["registration_fee"], "registration_fee"),
            first_term_start=data.get("first_term_start"),
            second_term_start=data.get("second_term_start"),
        )
        return Response(YearSerializer(_year(year)).data, status=status.HTTP_201_CREATED)


class YearNotStudiedView(APIView):
    """A year the whole college did not study in, recorded closed from the start."""

    @extend_schema(
        operation_id="years_record_not_studied",
        request=YearNotStudiedSerializer,
        responses={201: YearSerializer, **ERRORS},
    )
    def post(self, request: Request) -> Response:
        serializer = YearNotStudiedSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data
        year = services.record_year_not_studied(
            actor=current_user(request),
            start_year=data["start_year"],
            reason=data["reason"],
            reference=data["reference"],
        )
        return Response(YearSerializer(_year(year)).data, status=status.HTTP_201_CREATED)


class YearRegistrationFeeView(APIView):
    @extend_schema(
        operation_id="years_set_registration_fee",
        request=RegistrationFeeSerializer,
        responses={200: YearSerializer, **ERRORS},
    )
    def post(self, request: Request, pk: int) -> Response:
        serializer = RegistrationFeeSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data
        year = services.set_registration_fee(
            actor=current_user(request),
            year_id=pk,
            amounts=_amounts(data["amounts"], "amounts"),
            effective_from=data.get("effective_from"),
        )
        return Response(YearSerializer(_year(year)).data)


class YearWithdrawalFeeView(APIView):
    @extend_schema(
        operation_id="years_set_withdrawal_fee",
        request=WithdrawalFeeSetSerializer,
        responses={200: YearSerializer, **ERRORS},
    )
    def post(self, request: Request, pk: int) -> Response:
        serializer = WithdrawalFeeSetSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data
        year = services.set_withdrawal_fee(
            actor=current_user(request),
            year_id=pk,
            before=_amounts(data["before"], "before"),
            after=_amounts(data["after"], "after"),
            effective_from=data.get("effective_from"),
        )
        return Response(YearSerializer(_year(year)).data)


class YearExamFeeView(APIView):
    @extend_schema(
        operation_id="years_set_exam_fee",
        request=RegistrationFeeSerializer,
        responses={200: YearSerializer, **ERRORS},
    )
    def post(self, request: Request, pk: int) -> Response:
        serializer = RegistrationFeeSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data
        year = services.set_exam_fee(
            actor=current_user(request),
            year_id=pk,
            amounts=_amounts(data["amounts"], "amounts"),
            effective_from=data.get("effective_from"),
        )
        return Response(YearSerializer(_year(year)).data)


class TermDatesView(APIView):
    @extend_schema(
        operation_id="terms_set_dates",
        request=TermDatesSerializer,
        responses={200: TermSerializer, **ERRORS},
    )
    def post(self, request: Request, pk: int) -> Response:
        serializer = TermDatesSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        term = services.set_term_dates(
            actor=current_user(request), term_id=pk, **serializer.validated_data
        )
        return Response(TermSerializer(term).data)


class CertificateKindListCreateView(APIView):
    """The kinds of certificate the college issues, those in use first."""

    @extend_schema(
        operation_id="certificate_kinds_list",
        responses={200: CertificateKindSerializer(many=True), 401: ErrorSerializer},
    )
    def get(self, request: Request) -> Response:
        kinds = services.certificate_kinds().select_related("created_by")
        return Response(CertificateKindSerializer(kinds, many=True).data)

    @extend_schema(
        operation_id="certificate_kinds_add",
        request=AddCertificateKindSerializer,
        responses={201: CertificateKindSerializer, **ERRORS},
    )
    def post(self, request: Request) -> Response:
        serializer = AddCertificateKindSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        kind = services.add_certificate_kind(
            actor=current_user(request), **serializer.validated_data
        )
        return Response(CertificateKindSerializer(kind).data, status=status.HTTP_201_CREATED)


class CertificateKindDetailView(APIView):
    """One kind of certificate: renamed, its passport need changed, put out of use and back."""

    @extend_schema(
        operation_id="certificate_kinds_change",
        request=ChangeCertificateKindSerializer,
        responses={200: CertificateKindSerializer, 404: ErrorSerializer, **ERRORS},
    )
    def patch(self, request: Request, pk: int) -> Response:
        if not CertificateKind.objects.filter(pk=pk).exists():
            raise Http404
        serializer = ChangeCertificateKindSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        kind = services.change_certificate_kind(
            actor=current_user(request), kind_id=pk, **serializer.validated_data
        )
        return Response(CertificateKindSerializer(kind).data)


class YearCertificateFeeView(APIView):
    @extend_schema(
        operation_id="years_set_certificate_fee",
        request=CertificateFeeSetSerializer,
        responses={200: YearSerializer, **ERRORS},
    )
    def post(self, request: Request, pk: int) -> Response:
        serializer = CertificateFeeSetSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data
        year = services.set_certificate_fee(
            actor=current_user(request),
            year_id=pk,
            certificate_kind_id=data["certificate_kind"],
            amounts=_amounts(data["amounts"], "amounts"),
            effective_from=data.get("effective_from"),
        )
        return Response(YearSerializer(_year(year)).data)


class DepartmentListAddView(access_api.DepartmentListView):
    """The departments in the caller's scope, and a new one added by the chief registrar."""

    @extend_schema(
        operation_id="departments_add",
        request=AddDepartmentSerializer,
        responses={201: DepartmentEntrySerializer, **ERRORS},
    )
    def post(self, request: Request) -> Response:
        serializer = AddDepartmentSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        actor = current_user(request)
        department = services.add_department(actor=actor, **serializer.validated_data)
        return Response(_department_entry(actor, department), status=status.HTTP_201_CREATED)


class DepartmentDetailChangeView(access_api.DepartmentDetailView):
    """One department: renamed, its code corrected while unused, stopped and back."""

    @extend_schema(
        operation_id="departments_change",
        request=ChangeDepartmentSerializer,
        responses={200: DepartmentEntrySerializer, **ERRORS},
    )
    def patch(self, request: Request, pk: int) -> Response:
        if not Department.objects.filter(pk=pk).exists():
            raise Http404
        serializer = ChangeDepartmentSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        actor = current_user(request)
        department = services.change_department(
            actor=actor, department_id=pk, **serializer.validated_data
        )
        return Response(_department_entry(actor, department))


class DepartmentDirectoryView(APIView):
    """Every department, stopped ones too, with its programs counted. For the chief registrar."""

    @extend_schema(
        operation_id="departments_directory",
        responses={
            200: DepartmentEntrySerializer(many=True),
            401: ErrorSerializer,
            403: ErrorSerializer,
        },
    )
    def get(self, request: Request) -> Response:
        departments = services.department_directory(current_user(request))
        return Response(DepartmentEntrySerializer(departments, many=True).data)
