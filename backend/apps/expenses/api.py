"""HTTP for spending. Views translate a request into one command and its result into JSON."""

from typing import Any

from django.db.models import QuerySet
from django.http import Http404
from drf_spectacular.utils import OpenApiParameter, extend_schema, extend_schema_field
from rest_framework import generics, serializers, status
from rest_framework.request import Request
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.expenses import services
from apps.expenses.models import DeanDecision, ExpenseRequest, ExpenseType, ExpenseVoucher
from apps.identity.api import current_user
from apps.kernel.api import ErrorSerializer, MoneyField

ERRORS = {
    400: ErrorSerializer,
    401: ErrorSerializer,
    403: ErrorSerializer,
    409: ErrorSerializer,
    422: ErrorSerializer,
}


class ExpenseTypeSerializer(serializers.ModelSerializer[ExpenseType]):
    created_by = serializers.CharField(source="created_by.full_name", read_only=True)

    class Meta:
        model = ExpenseType
        fields = ("id", "name", "is_active", "created_by", "created_at")
        read_only_fields = fields


class AddExpenseTypeSerializer(serializers.Serializer[Any]):
    name = serializers.CharField(max_length=200)


class ChangeExpenseTypeSerializer(serializers.Serializer[Any]):
    name = serializers.CharField(max_length=200, required=False)
    is_active = serializers.BooleanField(required=False)


class ExpenseTypeListCreateView(APIView):
    """The kinds of expense finance pays, those in use first."""

    @extend_schema(
        operation_id="expense_types_list",
        responses={
            200: ExpenseTypeSerializer(many=True),
            401: ErrorSerializer,
            403: ErrorSerializer,
        },
    )
    def get(self, request: Request) -> Response:
        kinds = services.expense_types_for(current_user(request)).select_related("created_by")
        return Response(ExpenseTypeSerializer(kinds, many=True).data)

    @extend_schema(
        operation_id="expense_types_add",
        request=AddExpenseTypeSerializer,
        responses={201: ExpenseTypeSerializer, **ERRORS},
    )
    def post(self, request: Request) -> Response:
        serializer = AddExpenseTypeSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        kind = services.add_expense_type(actor=current_user(request), **serializer.validated_data)
        return Response(ExpenseTypeSerializer(kind).data, status=status.HTTP_201_CREATED)


class ExpenseTypeDetailView(APIView):
    """One kind of expense: renamed, or put out of use and back."""

    @extend_schema(
        operation_id="expense_types_change",
        request=ChangeExpenseTypeSerializer,
        responses={200: ExpenseTypeSerializer, 404: ErrorSerializer, **ERRORS},
    )
    def patch(self, request: Request, pk: int) -> Response:
        actor = current_user(request)
        if not services.expense_types_for(actor).filter(pk=pk).exists():
            raise Http404
        serializer = ChangeExpenseTypeSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        kind = services.change_expense_type(actor=actor, type_id=pk, **serializer.validated_data)
        return Response(ExpenseTypeSerializer(kind).data)


class DeanDecisionSerializer(serializers.ModelSerializer[DeanDecision]):
    """The dean's decision on one version, and what the dean was shown."""

    reference = serializers.CharField(read_only=True)
    decision_label = serializers.CharField(source="get_decision_display", read_only=True)
    currency = serializers.CharField(source="currency_id", read_only=True)
    amount = MoneyField(read_only=True)
    decided_by = serializers.CharField(source="decided_by.full_name", read_only=True)

    class Meta:
        model = DeanDecision
        fields = (
            "id",
            "number",
            "reference",
            "version",
            "decision",
            "decision_label",
            "reason",
            "payee",
            "purpose",
            "expense_date",
            "currency",
            "amount",
            "decided_by",
            "decided_at",
        )
        read_only_fields = fields


class ExpenseRequestSerializer(serializers.ModelSerializer[ExpenseRequest]):
    type_name = serializers.CharField(source="type.name", read_only=True)
    currency = serializers.CharField(source="currency_id", read_only=True)
    amount = MoneyField(read_only=True)
    status_label = serializers.CharField(source="get_status_display", read_only=True)
    created_by = serializers.CharField(source="created_by.full_name", read_only=True)
    approval_recorded_by = serializers.CharField(
        source="approval_recorded_by.full_name", read_only=True, allow_null=True, default=None
    )
    cancelled_by = serializers.CharField(
        source="cancelled_by.full_name", read_only=True, allow_null=True, default=None
    )
    voucher_id = serializers.SerializerMethodField()
    voucher_number = serializers.SerializerMethodField()
    decisions = DeanDecisionSerializer(many=True, read_only=True)

    @staticmethod
    def _voucher(request: ExpenseRequest) -> ExpenseVoucher | None:
        return getattr(request, "voucher", None)

    @extend_schema_field(serializers.IntegerField(allow_null=True))
    def get_voucher_id(self, request: ExpenseRequest) -> int | None:
        voucher = self._voucher(request)
        return None if voucher is None else voucher.pk

    @extend_schema_field(serializers.IntegerField(allow_null=True))
    def get_voucher_number(self, request: ExpenseRequest) -> int | None:
        voucher = self._voucher(request)
        return None if voucher is None else voucher.number

    class Meta:
        model = ExpenseRequest
        fields = (
            "id",
            "number",
            "type",
            "type_name",
            "payee",
            "purpose",
            "expense_date",
            "currency",
            "amount",
            "source",
            "status",
            "status_label",
            "version",
            "approval_reference",
            "approval_date",
            "approval_recorded_by",
            "approval_recorded_at",
            "cancel_reason",
            "cancelled_by",
            "cancelled_at",
            "created_by",
            "created_at",
            "voucher_id",
            "voucher_number",
            "decisions",
        )
        read_only_fields = fields


class ExpenseVoucherSerializer(serializers.ModelSerializer[ExpenseVoucher]):
    request_number = serializers.IntegerField(source="request.number", read_only=True)
    type_name = serializers.CharField(source="request.type.name", read_only=True)
    purpose = serializers.CharField(source="request.purpose", read_only=True)
    currency = serializers.CharField(source="currency_id", read_only=True)
    amount = MoneyField(read_only=True)
    session_id = serializers.IntegerField(read_only=True)
    paid_by = serializers.CharField(source="paid_by.full_name", read_only=True)

    class Meta:
        model = ExpenseVoucher
        fields = (
            "id",
            "number",
            "request",
            "request_number",
            "version",
            "type_name",
            "payee",
            "purpose",
            "currency",
            "amount",
            "approval_reference",
            "session_id",
            "business_date",
            "note",
            "paid_by",
            "paid_at",
        )
        read_only_fields = fields


class ExpensePaySerializer(serializers.Serializer[Any]):
    version = serializers.IntegerField(min_value=1, help_text="نسخة الطلب المصدَّقة التي تُصرف.")
    note = serializers.CharField(max_length=1000, required=False, allow_blank=True, default="")
    attempt_key = serializers.CharField(
        max_length=80,
        help_text="تولّده الواجهة قبل الإرسال وتعيد به الطلب إن ضاع الرد، فلا يُصرف مرتين.",
    )


class ExpenseRequestBodySerializer(serializers.Serializer[Any]):
    type = serializers.IntegerField(help_text="نوع المصروف، من الأنواع قيد الاستعمال.")
    payee = serializers.CharField(max_length=300)
    purpose = serializers.CharField(max_length=1000)
    expense_date = serializers.DateField()
    currency = serializers.CharField(max_length=3)
    amount = MoneyField()
    # DRF takes declared fields off the class, so this does not replace Field.source.
    source = serializers.ChoiceField(  # type: ignore[assignment]
        choices=ExpenseRequest.Source.choices, default=ExpenseRequest.Source.CASH
    )
    attempt_key = serializers.CharField(
        max_length=80,
        help_text="تولّده الواجهة قبل الإرسال وتعيد به الطلب إن ضاع الرد، فلا يُكتب مرتين.",
    )

    def new(self) -> services.NewRequest:
        data = self.validated_data
        return services.NewRequest(
            type_id=data["type"],
            payee=data["payee"],
            purpose=data["purpose"],
            expense_date=data["expense_date"],
            currency=data["currency"],
            amount=data["amount"],
            source=data["source"],
        )


class ChangeExpenseRequestSerializer(ExpenseRequestBodySerializer):
    version = serializers.IntegerField(
        min_value=1, help_text="نسخة الطلب التي عُدِّلت. نسخة غير الحالية تُرفض."
    )


class ExpenseApprovalSerializer(serializers.Serializer[Any]):
    version = serializers.IntegerField(min_value=1, help_text="نسخة الطلب التي صُدِّقت.")
    reference = serializers.CharField(max_length=300, help_text="مرجع التصديق كما على الورقة.")
    approved_on = serializers.DateField(help_text="يوم التصديق على الورقة.")
    attempt_key = serializers.CharField(max_length=80)


class DeanDecisionBodySerializer(serializers.Serializer[Any]):
    version = serializers.IntegerField(min_value=1, help_text="نسخة الطلب المعروضة على العميد.")
    decision = serializers.ChoiceField(choices=DeanDecision.Decision.choices)
    reason = serializers.CharField(
        max_length=1000,
        required=False,
        allow_blank=True,
        default="",
        help_text="سبب الإعادة أو الرفض. لا سبب للتصديق.",
    )
    attempt_key = serializers.CharField(max_length=80)


class ExpenseCancelSerializer(serializers.Serializer[Any]):
    reason = serializers.CharField(max_length=1000)
    attempt_key = serializers.CharField(max_length=80)


def _shown(actor: Any, request: ExpenseRequest) -> Response:
    found = services.expense_requests_for(actor).get(pk=request.pk)
    return Response(ExpenseRequestSerializer(found).data)


class ExpenseRequestListCreateView(generics.ListAPIView[ExpenseRequest]):
    """Requests to pay, the latest first."""

    serializer_class = ExpenseRequestSerializer

    def get_queryset(self) -> QuerySet[ExpenseRequest]:
        requests = services.expense_requests_for(current_user(self.request))
        wanted = self.request.query_params.get("status", "")
        if wanted:
            requests = requests.filter(status=wanted)
        return requests

    @extend_schema(
        operation_id="expense_requests_list",
        parameters=[
            OpenApiParameter(
                "status", str, enum=list(ExpenseRequest.Status.values), description="حالة الطلب"
            )
        ],
        responses={200: ExpenseRequestSerializer(many=True), 403: ErrorSerializer},
    )
    def get(self, request: Request, *args: Any, **kwargs: Any) -> Response:
        return super().get(request, *args, **kwargs)

    @extend_schema(
        operation_id="expense_requests_submit",
        request=ExpenseRequestBodySerializer,
        responses={201: ExpenseRequestSerializer, **ERRORS},
    )
    def post(self, request: Request) -> Response:
        serializer = ExpenseRequestBodySerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        actor = current_user(request)
        written = services.submit_expense_request(
            actor=actor, new=serializer.new(), attempt_key=serializer.validated_data["attempt_key"]
        )
        response = _shown(actor, written)
        response.status_code = status.HTTP_201_CREATED
        return response


class ExpenseRequestDetailView(APIView):
    """One request. Changed while not yet paid, which voids its approval."""

    def _exists(self, request: Request, pk: int) -> Any:
        actor = current_user(request)
        if not services.expense_requests_for(actor).filter(pk=pk).exists():
            raise Http404
        return actor

    @extend_schema(
        operation_id="expense_requests_retrieve",
        responses={200: ExpenseRequestSerializer, 403: ErrorSerializer, 404: ErrorSerializer},
    )
    def get(self, request: Request, pk: int) -> Response:
        actor = self._exists(request, pk)
        return Response(
            ExpenseRequestSerializer(services.expense_requests_for(actor).get(pk=pk)).data
        )

    @extend_schema(
        operation_id="expense_requests_change",
        request=ChangeExpenseRequestSerializer,
        responses={200: ExpenseRequestSerializer, 404: ErrorSerializer, **ERRORS},
    )
    def patch(self, request: Request, pk: int) -> Response:
        actor = self._exists(request, pk)
        serializer = ChangeExpenseRequestSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        changed = services.change_expense_request(
            actor=actor,
            request_id=pk,
            version=serializer.validated_data["version"],
            new=serializer.new(),
            attempt_key=serializer.validated_data["attempt_key"],
        )
        return _shown(actor, changed)


class ExpenseRequestApprovalView(APIView):
    """The dean's approval on paper, written for the version it was given to."""

    @extend_schema(
        operation_id="expense_requests_record_approval",
        request=ExpenseApprovalSerializer,
        responses={200: ExpenseRequestSerializer, 404: ErrorSerializer, **ERRORS},
    )
    def post(self, request: Request, pk: int) -> Response:
        actor = current_user(request)
        if not services.expense_requests_for(actor).filter(pk=pk).exists():
            raise Http404
        serializer = ExpenseApprovalSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data
        approved = services.record_paper_approval(
            actor=actor,
            request_id=pk,
            version=data["version"],
            reference=data["reference"],
            approved_on=data["approved_on"],
            attempt_key=data["attempt_key"],
        )
        return _shown(actor, approved)


class ExpenseRequestDecisionView(APIView):
    """The dean's decision on the version in front of them (the dean's account, an add-on)."""

    @extend_schema(
        operation_id="expense_requests_decide",
        request=DeanDecisionBodySerializer,
        responses={200: ExpenseRequestSerializer, 404: ErrorSerializer, **ERRORS},
    )
    def post(self, request: Request, pk: int) -> Response:
        actor = current_user(request)
        if not services.expense_requests_for(actor).filter(pk=pk).exists():
            raise Http404
        serializer = DeanDecisionBodySerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data
        made = services.decide_as_dean(
            actor=actor,
            request_id=pk,
            version=data["version"],
            decision=data["decision"],
            reason=data["reason"],
            attempt_key=data["attempt_key"],
        )
        return _shown(actor, made.request)


class ExpenseRequestCancelView(APIView):
    """A request that will not be paid, closed with why."""

    @extend_schema(
        operation_id="expense_requests_cancel",
        request=ExpenseCancelSerializer,
        responses={200: ExpenseRequestSerializer, 404: ErrorSerializer, **ERRORS},
    )
    def post(self, request: Request, pk: int) -> Response:
        actor = current_user(request)
        if not services.expense_requests_for(actor).filter(pk=pk).exists():
            raise Http404
        serializer = ExpenseCancelSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        cancelled = services.cancel_expense_request(
            actor=actor,
            request_id=pk,
            reason=serializer.validated_data["reason"],
            attempt_key=serializer.validated_data["attempt_key"],
        )
        return _shown(actor, cancelled)


class ExpenseRequestPayView(APIView):
    """Pay an approved request in cash out of today's box, with its voucher."""

    @extend_schema(
        operation_id="expense_requests_pay",
        request=ExpensePaySerializer,
        responses={201: ExpenseVoucherSerializer, 404: ErrorSerializer, **ERRORS},
    )
    def post(self, request: Request, pk: int) -> Response:
        actor = current_user(request)
        if not services.expense_requests_for(actor).filter(pk=pk).exists():
            raise Http404
        serializer = ExpensePaySerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data
        voucher = services.pay_expense_request(
            actor=actor,
            request_id=pk,
            version=data["version"],
            note=data["note"],
            attempt_key=data["attempt_key"],
        )
        found = services.expense_vouchers_for(actor).get(pk=voucher.pk)
        return Response(ExpenseVoucherSerializer(found).data, status=status.HTTP_201_CREATED)


class ExpenseVoucherListView(generics.ListAPIView[ExpenseVoucher]):
    """Vouchers paid out of the box, the latest first."""

    serializer_class = ExpenseVoucherSerializer

    def get_queryset(self) -> QuerySet[ExpenseVoucher]:
        return services.expense_vouchers_for(current_user(self.request))

    @extend_schema(
        operation_id="expense_vouchers_list",
        responses={200: ExpenseVoucherSerializer(many=True), 403: ErrorSerializer},
    )
    def get(self, request: Request, *args: Any, **kwargs: Any) -> Response:
        return super().get(request, *args, **kwargs)


class ExpenseVoucherDetailView(APIView):
    """One voucher, as it was paid."""

    @extend_schema(
        operation_id="expense_vouchers_retrieve",
        responses={200: ExpenseVoucherSerializer, 403: ErrorSerializer, 404: ErrorSerializer},
    )
    def get(self, request: Request, pk: int) -> Response:
        found = services.expense_vouchers_for(current_user(request)).filter(pk=pk).first()
        if found is None:
            raise Http404
        return Response(ExpenseVoucherSerializer(found).data)
