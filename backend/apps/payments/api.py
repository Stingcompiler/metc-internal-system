"""HTTP for collecting permits and reading receipts.

Views translate a request into one command and its result into JSON. They hold
no rules: the role is checked in the command, the scope in the queryset.
"""

from typing import Any

from django.db.models import QuerySet
from drf_spectacular.utils import OpenApiParameter, extend_schema
from rest_framework import generics, serializers, status
from rest_framework.request import Request
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.fees import services as fees
from apps.fees.api import StatementTermSerializer
from apps.identity.api import current_user
from apps.kernel.api import ErrorSerializer, MoneyField
from apps.payments import services
from apps.payments.models import (
    Allocation,
    EmergencyDecision,
    EmergencyReceipt,
    PaperBook,
    PriorPayment,
    Receipt,
    ReceiptChange,
    ReceiptPart,
)
from apps.permits.api import PermitStudentSerializer
from apps.students.api import StudentSerializer, student_file
from apps.treasury.api import RateField
from apps.treasury.models import CashCount

ERRORS = {
    400: ErrorSerializer,
    401: ErrorSerializer,
    403: ErrorSerializer,
    404: ErrorSerializer,
    409: ErrorSerializer,
}


class ReceiptPartSerializer(serializers.ModelSerializer[ReceiptPart]):
    method_label = serializers.CharField(source="get_method_display", read_only=True)
    currency = serializers.CharField(source="currency_id", read_only=True)
    amount = MoneyField(read_only=True)
    bank_account_id = serializers.IntegerField(read_only=True, allow_null=True)
    bank_account = serializers.CharField(
        source="bank_account.label", read_only=True, allow_null=True, default=None
    )
    reference = serializers.CharField(source="bank_reference", read_only=True)
    rate_id = serializers.IntegerField(read_only=True, allow_null=True)
    rate = RateField(
        source="rate_value",
        read_only=True,
        allow_null=True,
        help_text="سعر العملة غير عملة الإيصال بعملة الأساس، كما كان نافذاً.",
    )
    equivalent = MoneyField(
        read_only=True, allow_null=True, help_text="ما يساويه الجزء بعملة الإيصال بذلك السعر."
    )

    class Meta:
        model = ReceiptPart
        fields = (
            "method",
            "method_label",
            "currency",
            "amount",
            "bank_account_id",
            "bank_account",
            "reference",
            "rate_id",
            "rate",
            "equivalent",
        )


class ReceiptChangeSerializer(serializers.ModelSerializer[ReceiptChange]):
    currency = serializers.CharField(source="currency_id", read_only=True)
    amount = MoneyField(read_only=True)
    rate_id = serializers.IntegerField(read_only=True, allow_null=True)
    rate = RateField(source="rate_value", read_only=True, allow_null=True)
    equivalent = MoneyField(read_only=True, help_text="ما يساويه الباقي بعملة الإيصال.")

    class Meta:
        model = ReceiptChange
        fields = ("currency", "amount", "rate_id", "rate", "equivalent")


class AllocationSerializer(serializers.ModelSerializer[Allocation]):
    charge_id = serializers.IntegerField(read_only=True)
    fee_type = serializers.CharField(source="charge.fee_type", read_only=True)
    fee_label = serializers.CharField(source="charge.get_fee_type_display", read_only=True)
    term = StatementTermSerializer(source="charge.term", read_only=True)
    amount = MoneyField(read_only=True)

    class Meta:
        model = Allocation
        fields = ("charge_id", "fee_type", "fee_label", "term", "amount")


class ReceiptSerializer(serializers.ModelSerializer[Receipt]):
    permit_id = serializers.IntegerField(read_only=True)
    permit_number = serializers.IntegerField(source="permit.number", read_only=True)
    enrollment_id = serializers.IntegerField(read_only=True)
    student = PermitStudentSerializer(source="enrollment.student", read_only=True)
    program_name = serializers.CharField(source="enrollment.program.name", read_only=True)
    department_name = serializers.CharField(
        source="enrollment.program.department.name", read_only=True
    )
    currency = serializers.CharField(source="currency_id", read_only=True)
    total = MoneyField(read_only=True)
    credited = MoneyField(
        read_only=True, help_text="ما زاد به التحويل البنكي على الإذن، وصار رصيداً للطالب."
    )
    change = ReceiptChangeSerializer(
        read_only=True,
        allow_null=True,
        help_text="النقد المردود من الخزينة لما زاد على الإذن، إن وُجد.",
    )
    source_label = serializers.CharField(source="get_source_display", read_only=True)
    session_id = serializers.IntegerField(read_only=True, allow_null=True)
    received_by = serializers.CharField(source="received_by.full_name", read_only=True)
    remaining_now = MoneyField(
        read_only=True, help_text="ما بقي على الطالب بعملة التحاقه، مقروءاً لحظة الطلب."
    )
    parts = ReceiptPartSerializer(many=True, read_only=True)
    allocations = AllocationSerializer(many=True, read_only=True)

    class Meta:
        model = Receipt
        fields = (
            "id",
            "number",
            "permit_id",
            "permit_number",
            "enrollment_id",
            "student",
            "program_name",
            "department_name",
            "currency",
            "total",
            "credited",
            "change",
            "business_date",
            "posted_at",
            "source",
            "source_label",
            "session_id",
            "received_by",
            "remaining_now",
            "parts",
            "allocations",
        )


class PartSerializer(serializers.Serializer[Any]):
    method = serializers.ChoiceField(choices=ReceiptPart.Method.choices)
    currency = serializers.CharField(max_length=3)
    amount = MoneyField()
    bank_account_id = serializers.IntegerField(
        min_value=1, required=False, allow_null=True, help_text="للتحويل: الحساب الذي وصل إليه."
    )
    reference = serializers.CharField(
        max_length=80,
        required=False,
        allow_blank=True,
        help_text="للتحويل: مرجعه كما في إشعار البنك.",
    )


class CollectSerializer(serializers.Serializer[Any]):
    permit_id = serializers.IntegerField(min_value=1)
    parts = PartSerializer(many=True, help_text="ما قُبض، بكل طريقة وعملة مرة واحدة.")
    attempt_key = serializers.CharField(
        max_length=80,
        help_text="تولّده الواجهة قبل الإرسال وتعيد به الطلب إن ضاع الرد، فلا يُرحَّل إيصالان.",
    )
    rate_id = serializers.IntegerField(
        min_value=1,
        required=False,
        allow_null=True,
        help_text="السعر المعتمد الذي رآه الموظف، إن قُبض أو رُدّ بغير عملة الإذن.",
    )
    change_currency = serializers.CharField(
        max_length=3,
        required=False,
        allow_null=True,
        allow_blank=True,
        help_text="عملة الباقي المردود من النقد الزائد. عملة الأساس إن لم تُذكر.",
    )

    def collected(self) -> dict[str, Any]:
        data = self.validated_data
        return {
            "permit_id": data["permit_id"],
            "attempt_key": data["attempt_key"],
            "parts": [services.Part(**part) for part in data["parts"]],
            "rate_id": data.get("rate_id"),
            "change_currency": data.get("change_currency") or None,
        }


class QuoteSerializer(serializers.Serializer[Any]):
    permit_id = serializers.IntegerField(source="permit.pk", read_only=True)
    permit_currency = serializers.CharField(source="permit.currency_id", read_only=True)
    permit_total = MoneyField(source="permit.total", read_only=True)
    currency = serializers.CharField(read_only=True)
    amount = MoneyField(read_only=True, help_text="أقل مبلغ بهذه العملة يساوي الإذن كاملاً.")
    rate_id = serializers.IntegerField(source="rate.pk", read_only=True, allow_null=True)
    rate = RateField(source="rate.rate", read_only=True, allow_null=True)
    rate_currency = serializers.CharField(
        source="rate.currency_id", read_only=True, allow_null=True
    )
    effective_at = serializers.DateTimeField(
        source="rate.effective_at", read_only=True, allow_null=True
    )


class PermitQuoteView(APIView):
    """What pays a permit in a currency at the rate in force. It writes nothing."""

    @extend_schema(
        operation_id="permits_quote",
        parameters=[
            OpenApiParameter("currency", str, required=True, description="العملة التي سيُقبض بها"),
        ],
        responses={200: QuoteSerializer, **ERRORS},
    )
    def get(self, request: Request, pk: int) -> Response:
        found = services.quote(
            actor=current_user(request),
            permit_id=pk,
            currency=request.query_params.get("currency", ""),
        )
        return Response(QuoteSerializer(found).data)


def _receipt(request: Request, pk: int) -> dict[str, Any]:
    receipt = services.receipts_for(current_user(request)).get(pk=pk)
    return dict(ReceiptSerializer(receipt).data)


class ReceiptListCreateView(generics.ListAPIView[Receipt]):
    """Receipts of the departments the caller collects for, the latest first."""

    serializer_class = ReceiptSerializer

    def get_queryset(self) -> QuerySet[Receipt]:
        receipts = services.receipts_for(current_user(self.request))
        params = self.request.query_params
        for name, field in (("permit", "permit_id"), ("enrollment", "enrollment_id")):
            value = params.get(name, "")
            if value.isascii() and value.isdigit():
                receipts = receipts.filter(**{field: int(value)})
        return services.search(receipts, params.get("q", ""))

    @extend_schema(
        operation_id="receipts_list",
        parameters=[
            OpenApiParameter(
                "q", str, description="رقم الإيصال أو الإذن، أو جزء من اسم الطالب، أو أحد رقميه"
            ),
            OpenApiParameter("permit", int, description="إيصال إذن بعينه"),
            OpenApiParameter("enrollment", int, description="إيصالات التحاق بعينه"),
        ],
        responses={200: ReceiptSerializer(many=True), 403: ErrorSerializer},
    )
    def get(self, request: Request, *args: Any, **kwargs: Any) -> Response:
        return super().get(request, *args, **kwargs)

    @extend_schema(
        operation_id="receipts_collect",
        request=CollectSerializer,
        responses={201: ReceiptSerializer, **ERRORS},
    )
    def post(self, request: Request) -> Response:
        serializer = CollectSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        receipt = services.collect(actor=current_user(request), **serializer.collected())
        return Response(_receipt(request, receipt.pk), status=status.HTTP_201_CREATED)


class ReceiptDetailView(generics.RetrieveAPIView[Receipt]):
    """A receipt outside the caller's departments answers 404, as if it did not exist."""

    serializer_class = ReceiptSerializer

    def get_queryset(self) -> QuerySet[Receipt]:
        return services.receipts_for(current_user(self.request))

    @extend_schema(
        operation_id="receipts_retrieve",
        responses={200: ReceiptSerializer, 403: ErrorSerializer, 404: ErrorSerializer},
    )
    def get(self, request: Request, *args: Any, **kwargs: Any) -> Response:
        return super().get(request, *args, **kwargs)


# Paper receipts posted later.


# Where a paper's credit stands with finance; empty for a paper that brought none.
REVIEWS = [("", "لا رصيد قيد المراجعة"), *EmergencyReceipt.Review.choices]


class EmergencyDecisionSerializer(serializers.ModelSerializer[EmergencyDecision]):
    outcome_label = serializers.CharField(source="get_outcome_display", read_only=True)
    decided_by = serializers.CharField(source="decided_by.full_name", read_only=True)

    class Meta:
        model = EmergencyDecision
        fields = ("id", "outcome", "outcome_label", "note", "decided_by", "decided_at")
        read_only_fields = fields


class PaperCountedInSerializer(serializers.ModelSerializer[CashCount]):
    """The count that found a paper's cash before the paper was posted."""

    session_id = serializers.IntegerField(read_only=True)
    opened_on = serializers.DateField(
        source="session.business_date", read_only=True, help_text="يوم فتح الجلسة التي جُردت."
    )
    kind_label = serializers.CharField(source="get_kind_display", read_only=True)
    difference = MoneyField(read_only=True, help_text="ما وجده الجرد زيادة على المتوقع.")

    class Meta:
        model = CashCount
        fields = ("session_id", "opened_on", "kind", "kind_label", "difference", "explanation")
        read_only_fields = fields


class EmergencyReceiptSerializer(serializers.ModelSerializer[EmergencyReceipt]):
    session_id = serializers.IntegerField(read_only=True)
    currency = serializers.CharField(source="currency_id", read_only=True)
    amount = MoneyField(read_only=True)
    outcome_label = serializers.CharField(source="get_outcome_display", read_only=True)
    reason = serializers.CharField(
        read_only=True,
        help_text="لماذا لم يُخصَّص للإذن، رمزاً تسمّيه الواجهة. فارغ لما خُصِّص.",
    )
    permit_id = serializers.IntegerField(read_only=True, allow_null=True)
    permit_number = serializers.IntegerField(
        source="permit.number", read_only=True, allow_null=True
    )
    enrollment_id = serializers.IntegerField(read_only=True, allow_null=True)
    student = PermitStudentSerializer(source="enrollment.student", read_only=True, allow_null=True)
    receipt_id = serializers.IntegerField(read_only=True, allow_null=True)
    receipt_number = serializers.IntegerField(
        source="receipt.number", read_only=True, allow_null=True
    )
    credit_id = serializers.IntegerField(read_only=True, allow_null=True)
    review = serializers.ChoiceField(
        choices=REVIEWS,
        read_only=True,
        help_text=(
            "أين يقف الرصيد الذي أدخله الإيصال: قيد المراجعة حتى تحسمه المالية، أو مرفوض "
            "وما زال محتجزاً، أو مُجاز يُخصم كأي رصيد. فارغ لما لم يصر رصيداً."
        ),
    )
    decisions = EmergencyDecisionSerializer(many=True, read_only=True)
    counted_in = PaperCountedInSerializer(
        read_only=True,
        allow_null=True,
        help_text=(
            "لورقة رُحّلت بعد جرد صندوق يومها: الجرد الذي وُجد نقدها زيادةً فيه. لا تدخل بها "
            "الخزينة حركة نقد. فارغ لما دخل نقده الخزينة."
        ),
    )
    posted_by = serializers.CharField(source="posted_by.full_name", read_only=True)

    class Meta:
        model = EmergencyReceipt
        fields = (
            "id",
            "paper_number",
            "business_date",
            "session_id",
            "currency",
            "amount",
            "written_permit",
            "written_student_no",
            "written_name",
            "outcome",
            "outcome_label",
            "reason",
            "permit_id",
            "permit_number",
            "enrollment_id",
            "student",
            "receipt_id",
            "receipt_number",
            "credit_id",
            "review",
            "decisions",
            "counted_in",
            "note",
            "posted_by",
            "posted_at",
        )
        read_only_fields = fields


class PaperSerializer(serializers.Serializer[Any]):
    paper_number = serializers.CharField(
        max_length=60, allow_blank=True, help_text="رقم الإيصال الورقي كما في الدفتر."
    )
    business_date = serializers.DateField(help_text="اليوم الذي قُبض فيه النقد.")
    currency = serializers.CharField(max_length=3)
    amount = MoneyField()
    written_permit = serializers.IntegerField(
        min_value=1, required=False, allow_null=True, help_text="رقم الإذن كما كُتب، إن كُتب."
    )
    written_student_no = serializers.CharField(
        max_length=40, required=False, allow_blank=True, help_text="رقم الطالب كما كُتب."
    )
    written_name = serializers.CharField(
        max_length=160, required=False, allow_blank=True, help_text="اسم الدافع كما كُتب."
    )
    note = serializers.CharField(max_length=500, required=False, allow_blank=True)
    attempt_key = serializers.CharField(
        max_length=80,
        help_text="تولّده الواجهة قبل الإرسال وتعيد به الطلب إن ضاع الرد، فلا يُقبض النقد مرتين.",
    )

    def paper(self) -> services.Paper:
        data = self.validated_data
        return services.Paper(
            paper_number=data["paper_number"],
            business_date=data["business_date"],
            currency=data["currency"],
            amount=data["amount"],
            written_permit=data.get("written_permit"),
            written_student_no=data.get("written_student_no", ""),
            written_name=data.get("written_name", ""),
            note=data.get("note", ""),
        )


class EmergencyReceiptListCreateView(generics.ListAPIView[EmergencyReceipt]):
    """Paper receipts of the caller's departments and of no known student, the latest first."""

    serializer_class = EmergencyReceiptSerializer

    def get_queryset(self) -> QuerySet[EmergencyReceipt]:
        posted = services.emergency_receipts_for(current_user(self.request))
        outcome = self.request.query_params.get("outcome", "")
        if outcome == "unsettled":
            posted = services.unsettled(posted)
        elif outcome:
            posted = posted.filter(outcome=outcome)
        return posted.order_by("-posted_at", "-id")

    @extend_schema(
        operation_id="emergency_receipts_list",
        parameters=[
            OpenApiParameter(
                "outcome",
                str,
                enum=["allocated", "credited", "held", "unsettled"],
                description=(
                    "ما انتهى إليه الإيصال؛ unsettled لما لم يُخصَّص لإذنه ولم تُجز المالية رصيده"
                ),
            ),
        ],
        responses={200: EmergencyReceiptSerializer(many=True), 403: ErrorSerializer},
    )
    def get(self, request: Request, *args: Any, **kwargs: Any) -> Response:
        return super().get(request, *args, **kwargs)

    @extend_schema(
        operation_id="emergency_receipts_post",
        request=PaperSerializer,
        responses={201: EmergencyReceiptSerializer, **ERRORS},
    )
    def post(self, request: Request) -> Response:
        serializer = PaperSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        actor = current_user(request)
        posted = services.post_emergency_receipt(
            actor=actor,
            paper=serializer.paper(),
            attempt_key=serializer.validated_data["attempt_key"],
        )
        found = services.emergency_receipts_for(actor).get(pk=posted.pk)
        return Response(EmergencyReceiptSerializer(found).data, status=status.HTTP_201_CREATED)


class EmergencyReceiptDetailView(generics.RetrieveAPIView[EmergencyReceipt]):
    """A paper receipt outside the caller's reach answers 404, as if it did not exist."""

    serializer_class = EmergencyReceiptSerializer

    def get_queryset(self) -> QuerySet[EmergencyReceipt]:
        return services.emergency_receipts_for(current_user(self.request))

    @extend_schema(
        operation_id="emergency_receipts_retrieve",
        responses={200: EmergencyReceiptSerializer, 403: ErrorSerializer, 404: ErrorSerializer},
    )
    def get(self, request: Request, *args: Any, **kwargs: Any) -> Response:
        return super().get(request, *args, **kwargs)


class DecidePaperSerializer(serializers.Serializer[Any]):
    outcome = serializers.ChoiceField(choices=EmergencyDecision.Outcome.choices)
    note = serializers.CharField(
        max_length=services.DECISION_NOTE_LENGTH, help_text="سبب القرار ومرجعه."
    )
    attempt_key = serializers.CharField(
        max_length=80,
        help_text="تولّده الواجهة قبل الإرسال وتعيد به الطلب إن ضاع الرد، فلا يُقرَّر مرتين.",
    )


class EmergencyReceiptDecisionView(APIView):
    @extend_schema(
        operation_id="emergency_receipts_decide",
        request=DecidePaperSerializer,
        responses={200: EmergencyReceiptSerializer, **ERRORS},
        description=(
            "يحسم المدير المالي رصيداً قيد المراجعة أدخله إيصال ورقي: الإجازة تجعله متاحاً "
            "يُخصم عند الإذن التالي أو استبداله، والرفض يُبقيه محتجزاً بسببه. لا يقرّره من "
            "رحّل الورقة."
        ),
    )
    def post(self, request: Request, pk: int) -> Response:
        serializer = DecidePaperSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        actor = current_user(request)
        services.decide_emergency_credit(actor=actor, emergency_id=pk, **serializer.validated_data)
        found = services.emergency_receipts_for(actor).get(pk=pk)
        return Response(EmergencyReceiptSerializer(found).data)


# Paper books: custody of the numbered emergency receipts.


class PaperBookHolderSerializer(serializers.Serializer[Any]):
    id = serializers.IntegerField(read_only=True)
    name = serializers.CharField(source="full_name", read_only=True)


class PaperBookSerializer(serializers.Serializer[Any]):
    """A book and how its leaves stand. Given a `services.BookState`."""

    id = serializers.IntegerField(source="book.pk", read_only=True)
    first_paper = serializers.CharField(read_only=True, help_text="أول رقم كما هو مطبوع.")
    last_paper = serializers.CharField(read_only=True)
    holder = PaperBookHolderSerializer(source="book.holder", read_only=True)
    handed_by = serializers.CharField(source="book.handed_by.full_name", read_only=True)
    handed_at = serializers.DateTimeField(source="book.handed_at", read_only=True)
    first_day = serializers.DateField(source="book.first_day", read_only=True)
    leaves = serializers.IntegerField(read_only=True, help_text="عدد أوراق الدفتر.")
    posted = serializers.IntegerField(read_only=True, help_text="ما رُحّل من أوراقه.")
    void = serializers.IntegerField(read_only=True, help_text="ما سُجّل ملغى من أوراقه.")
    remaining = serializers.IntegerField(
        read_only=True, help_text="الأوراق بعد آخر ورقة رُحّلت أو أُلغيت."
    )
    reached = serializers.CharField(
        read_only=True, allow_null=True, help_text="آخر ورقة رُحّلت أو أُلغيت، كما هي مطبوعة."
    )
    last_used = serializers.CharField(
        read_only=True,
        allow_null=True,
        help_text="آخر رقم استُعمل في آخر مطابقة للدفتر؛ فارغ إن لم يُطابق أو طوبق بلا استعمال.",
    )
    missing = serializers.ListField(
        child=serializers.CharField(),
        read_only=True,
        help_text="أوراق قبل آخر ما رُحّل أو أُلغي لم تُرحَّل ولم تُسجَّل ملغاة.",
    )
    matched_now = serializers.BooleanField(
        read_only=True,
        help_text="طوبق للخزينة المفتوحة الآن ولم يُرحَّل منه شيء بعد المطابقة.",
    )
    finished = serializers.BooleanField(
        read_only=True, help_text="طوبق حتى آخر ورقة، فلا يُطلب في إقفال."
    )

    def to_representation(self, instance: services.BookState) -> dict[str, Any]:
        book = instance.book
        reached, last_used = instance.reached, instance.last_used
        return {
            "id": book.pk,
            "first_paper": book.paper(book.first_number),
            "last_paper": book.paper(book.last_number),
            "holder": {"id": book.holder_id, "name": book.holder.full_name},
            "handed_by": book.handed_by.full_name,
            "handed_at": self.fields["handed_at"].to_representation(book.handed_at),
            "first_day": book.first_day.isoformat(),
            "leaves": book.last_number - book.first_number + 1,
            "posted": len(instance.posted),
            "void": len(instance.void),
            "remaining": instance.remaining,
            "reached": None if reached is None else book.paper(reached),
            "last_used": None if last_used is None else book.paper(last_used),
            "missing": [book.paper(leaf) for leaf in instance.missing],
            "matched_now": instance.matched_now,
            "finished": instance.finished,
        }


class PaperBookHoldersView(APIView):
    @extend_schema(
        operation_id="paper_books_holders",
        responses={200: PaperBookHolderSerializer(many=True), 403: ErrorSerializer},
        description="من يحصّل الآن: من يجوز أن يُسلَّم دفتر طوارئ. للمدير المالي.",
    )
    def get(self, request: Request) -> Response:
        found = services.paper_book_holders(current_user(request))
        return Response(PaperBookHolderSerializer(found, many=True).data)


class HandOutBookSerializer(serializers.Serializer[Any]):
    holder_id = serializers.IntegerField(min_value=1, help_text="المحصّل الذي يستلم الدفتر.")
    first_paper = serializers.CharField(max_length=30, help_text="أول رقم كما هو مطبوع.")
    last_paper = serializers.CharField(max_length=30, help_text="آخر رقم كما هو مطبوع.")
    attempt_key = serializers.CharField(max_length=80)


class VoidPaperSerializer(serializers.Serializer[Any]):
    paper_number = serializers.CharField(max_length=30, help_text="رقم الورقة كما هو مطبوع.")
    reason = serializers.CharField(max_length=services.VOID_REASON_LENGTH)
    attempt_key = serializers.CharField(max_length=80)


class MatchBookSerializer(serializers.Serializer[Any]):
    last_used = serializers.CharField(
        max_length=30,
        allow_blank=True,
        help_text="آخر رقم استُعمل من الدفتر كما هو مطبوع؛ فارغ إن لم تُستعمل منه ورقة.",
    )
    attempt_key = serializers.CharField(max_length=80)


def _book(actor: Any, book_id: int) -> dict[str, Any]:
    book = services.paper_books_for(actor).get(pk=book_id)
    (state,) = services.paper_book_states([book])
    shown: dict[str, Any] = PaperBookSerializer(state).data
    return shown


class PaperBookListCreateView(generics.ListAPIView[PaperBook]):
    """The paper books, the latest handed out first, each with how its leaves stand."""

    serializer_class = PaperBookSerializer

    def get_queryset(self) -> QuerySet[PaperBook]:
        return services.paper_books_for(current_user(self.request)).order_by("-id")

    @extend_schema(
        operation_id="paper_books_list",
        responses={200: PaperBookSerializer(many=True), 403: ErrorSerializer},
    )
    def get(self, request: Request, *args: Any, **kwargs: Any) -> Response:
        found = self.get_queryset()
        page = self.paginate_queryset(found)
        states = services.paper_book_states(list(found if page is None else page))
        shown = PaperBookSerializer(states, many=True).data
        return Response(shown) if page is None else self.get_paginated_response(shown)

    @extend_schema(
        operation_id="paper_books_hand_out",
        request=HandOutBookSerializer,
        responses={201: PaperBookSerializer, **ERRORS},
        description=(
            "يسلّم المدير المالي دفتر إيصالات طوارئ مرقّماً لمحصّل. من يومه لا يُرحَّل إيصال "
            "ورقي إلا من دفتر مسلَّم، ولا تُقفل الخزينة باليد قبل مطابقة كل دفتر مستعمل."
        ),
    )
    def post(self, request: Request) -> Response:
        serializer = HandOutBookSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        actor = current_user(request)
        book = services.hand_out_paper_book(actor=actor, **serializer.validated_data)
        return Response(_book(actor, book.pk), status=status.HTTP_201_CREATED)


class PaperVoidView(APIView):
    @extend_schema(
        operation_id="paper_books_void",
        request=VoidPaperSerializer,
        responses={200: PaperBookSerializer, **ERRORS},
        description="يسجّل حامل الدفتر أو المدير المالي ورقة ملغاة بسببها. الملغاة لا تُرحَّل.",
    )
    def post(self, request: Request) -> Response:
        serializer = VoidPaperSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        actor = current_user(request)
        void = services.void_paper(actor=actor, **serializer.validated_data)
        return Response(_book(actor, void.book_id))


class PaperBookMatchView(APIView):
    @extend_schema(
        operation_id="paper_books_match",
        request=MatchBookSerializer,
        responses={200: PaperBookSerializer, **ERRORS},
        description=(
            "يطابق حامل الدفتر أو المدير المالي الدفتر للخزينة المفتوحة: آخر رقم استُعمل، "
            "وكل ما قبله مرحَّل أو ملغى. شرط الإقفال اليدوي."
        ),
    )
    def post(self, request: Request, pk: int) -> Response:
        serializer = MatchBookSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        actor = current_user(request)
        services.match_paper_book(actor=actor, book_id=pk, **serializer.validated_data)
        return Response(_book(actor, pk))


class PriorPaymentSerializer(serializers.ModelSerializer[PriorPayment]):
    enrollment_id = serializers.IntegerField(read_only=True)
    student = PermitStudentSerializer(source="enrollment.student", read_only=True)
    program = serializers.CharField(source="enrollment.program.name", read_only=True)
    currency = serializers.CharField(source="currency_id", read_only=True)
    amount = MoneyField(read_only=True)
    status_label = serializers.CharField(source="get_status_display", read_only=True)
    recorded_by = serializers.CharField(source="recorded_by.full_name", read_only=True)
    decided_by = serializers.CharField(
        source="decided_by.full_name", read_only=True, allow_null=True
    )
    due_now = serializers.SerializerMethodField(
        help_text="المتبقي الآن على الطالب من رسوم التسجيل والدراسة، لسداد ينتظر القرار. "
        "فارغ لما قُرِّر."
    )

    class Meta:
        model = PriorPayment
        fields = (
            "id",
            "enrollment_id",
            "student",
            "program",
            "currency",
            "amount",
            "reference",
            "status",
            "status_label",
            "recorded_by",
            "recorded_at",
            "decided_by",
            "decided_at",
            "decision_note",
            "due_now",
        )
        read_only_fields = fields

    def get_due_now(self, prior: PriorPayment) -> str | None:
        if prior.status != PriorPayment.Status.AWAITING:
            return None
        return str(fees.prior_due(prior.enrollment))


class RecordPriorSerializer(serializers.Serializer[Any]):
    enrollment_id = serializers.IntegerField(min_value=1)
    amount = MoneyField(help_text="ما سدده الطالب قبل النظام، بعملة التحاقه.")
    reference = serializers.CharField(
        max_length=services.PRIOR_REFERENCE_LENGTH,
        help_text="رقم الإيصال الورقي أو السجل الذي يثبت السداد.",
    )
    attempt_key = serializers.CharField(
        max_length=80,
        help_text="تولّده الواجهة قبل الإرسال وتعيد به الطلب إن ضاع الرد، فلا يُسجَّل مرتين.",
    )


class ApprovePriorSerializer(serializers.Serializer[Any]):
    attempt_key = serializers.CharField(max_length=80)


class RejectPriorSerializer(serializers.Serializer[Any]):
    reason = serializers.CharField(max_length=services.PRIOR_NOTE_LENGTH)


def _prior(request: Request, pk: int) -> dict[str, Any]:
    found = services.prior_payments_for(current_user(request)).get(pk=pk)
    return dict(PriorPaymentSerializer(found).data)


class PriorPaymentListCreateView(generics.ListAPIView[PriorPayment]):
    """What students paid before the system, in the files the caller reads, the latest first."""

    serializer_class = PriorPaymentSerializer

    def get_queryset(self) -> QuerySet[PriorPayment]:
        recorded = services.prior_payments_for(current_user(self.request))
        params = self.request.query_params
        if params.get("status"):
            recorded = recorded.filter(status=params["status"])
        if params.get("enrollment", "").isdecimal():
            recorded = recorded.filter(enrollment_id=int(params["enrollment"]))
        return recorded.order_by("-recorded_at", "-id")

    @extend_schema(
        operation_id="prior_payments_list",
        parameters=[
            OpenApiParameter("status", str, enum=["awaiting", "approved", "rejected"]),
            OpenApiParameter("enrollment", int, description="سدادات التحاق واحد"),
        ],
        responses={200: PriorPaymentSerializer(many=True), 403: ErrorSerializer},
    )
    def get(self, request: Request, *args: Any, **kwargs: Any) -> Response:
        return super().get(request, *args, **kwargs)

    @extend_schema(
        operation_id="prior_payments_record",
        request=RecordPriorSerializer,
        responses={201: PriorPaymentSerializer, **ERRORS},
        description=(
            "يسجّل المسجل ما سدده الطالب على ورق قبل النظام، لمستحقات أنشأها النظام. "
            "لا يُسدَّد به شيء حتى يعتمده المدير المالي."
        ),
    )
    def post(self, request: Request) -> Response:
        serializer = RecordPriorSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        prior = services.record_prior_payment(
            actor=current_user(request), **serializer.validated_data
        )
        return Response(_prior(request, prior.pk), status=status.HTTP_201_CREATED)


class PriorPaymentApprovalView(APIView):
    @extend_schema(
        operation_id="prior_payments_approve",
        request=ApprovePriorSerializer,
        responses={200: PriorPaymentSerializer, **ERRORS},
        description=(
            "يعتمد المدير المالي السداد: يدخل مبلغه رصيداً افتتاحياً بمرجعه ويُخصم لبنود "
            "التسجيل والدراسة. لا يدخل خزينة ولا بنكاً ولا إيراد يوم."
        ),
    )
    def post(self, request: Request, pk: int) -> Response:
        serializer = ApprovePriorSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        prior = services.approve_prior_payment(
            actor=current_user(request), prior_id=pk, **serializer.validated_data
        )
        return Response(_prior(request, prior.pk))


class PriorPaymentRejectionView(APIView):
    @extend_schema(
        operation_id="prior_payments_reject",
        request=RejectPriorSerializer,
        responses={200: PriorPaymentSerializer, **ERRORS},
    )
    def post(self, request: Request, pk: int) -> Response:
        serializer = RejectPriorSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        prior = services.reject_prior_payment(
            actor=current_user(request), prior_id=pk, **serializer.validated_data
        )
        return Response(_prior(request, prior.pk))


class TransferSerializer(serializers.Serializer[Any]):
    enrollment_id = serializers.IntegerField(min_value=1, help_text="الالتحاق الذي يُحوَّل منه.")
    program_id = serializers.IntegerField(min_value=1, help_text="البرنامج الذي يُحوَّل إليه.")
    term_id = serializers.IntegerField(
        min_value=1, help_text="فصل مقيَّد فيه الطالب من عام مفتوح، يبدأ منه البرنامج الجديد."
    )
    reason = serializers.CharField(max_length=300)
    reference = serializers.CharField(max_length=80, help_text="مرجع قرار التحويل.")
    tuition_annual = MoneyField(
        required=False,
        help_text="الرسوم الدراسية السنوية في البرنامج الجديد يكتبها المسجل بعملة الطالب. "
        "إن لم تُرسل أُخذت من تعرفة البرنامج لدفعته.",
    )
    attempt_key = serializers.CharField(
        max_length=80,
        help_text="تولّده الواجهة قبل الإرسال وتعيد به الطلب إن ضاع الرد، فلا يُنقل المال مرتين.",
    )


class TransferView(APIView):
    @extend_schema(
        operation_id="payments_transfer",
        request=TransferSerializer,
        responses={201: StudentSerializer, **ERRORS},
    )
    def post(self, request: Request) -> Response:
        serializer = TransferSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        moved = services.transfer_program(actor=current_user(request), **serializer.validated_data)
        return Response(student_file(request, moved.student_id), status=status.HTTP_201_CREATED)


class SuspendAfterMoveSerializer(serializers.Serializer[Any]):
    reason = serializers.CharField(max_length=300)
    reference = serializers.CharField(
        max_length=200, help_text="مرجع الكشف الذي صدر به التعليق الأكاديمي."
    )
    attempt_key = serializers.CharField(
        max_length=80,
        help_text="تولّده الواجهة قبل الإرسال وتعيد به الطلب إن ضاع الرد، فلا يُنقل المال مرتين.",
    )


class SuspendAfterMoveView(APIView):
    @extend_schema(
        operation_id="registrations_suspend",
        request=SuspendAfterMoveSerializer,
        responses={200: StudentSerializer, **ERRORS},
    )
    def post(self, request: Request, pk: int) -> Response:
        serializer = SuspendAfterMoveSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        registration = services.suspend_after_promotion(
            actor=current_user(request), registration_id=pk, **serializer.validated_data
        )
        return Response(student_file(request, registration.enrollment.student_id))
