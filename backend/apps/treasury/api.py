"""HTTP for the treasury: currencies, the cash box day by day, and the ledger.

Views translate a request into one command and its result into JSON. They hold
no rules: the role is checked in the command and in the reading.
"""

import re
from decimal import Decimal
from typing import Any

from django.db.models import Q, QuerySet
from django.http import Http404
from drf_spectacular.types import OpenApiTypes
from drf_spectacular.utils import OpenApiParameter, extend_schema
from rest_framework import generics, serializers, status
from rest_framework.request import Request
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.identity.api import current_user
from apps.kernel.api import ErrorSerializer, MoneyField
from apps.treasury import services
from apps.treasury.models import (
    BANK_DATE_LAG_DAYS,
    RATE_DIGITS,
    RATE_PLACES,
    BankAccount,
    BankFee,
    BankReconciliation,
    BankWithdrawal,
    CashSession,
    Currency,
    ExchangeRate,
    MoneyMovement,
    Transfer,
)

ERRORS = {
    400: ErrorSerializer,
    401: ErrorSerializer,
    403: ErrorSerializer,
    404: ErrorSerializer,
    409: ErrorSerializer,
}


class CurrencySerializer(serializers.ModelSerializer[Currency]):
    class Meta:
        model = Currency
        fields = ("code", "name", "is_base")


class CurrencyListView(generics.ListAPIView[Currency]):
    """The currencies in use. Reference data, the same for everyone signed in."""

    serializer_class = CurrencySerializer
    pagination_class = None
    queryset = Currency.objects.filter(is_active=True)

    @extend_schema(operation_id="currencies_list", responses={200: CurrencySerializer(many=True)})
    def get(self, request: Request, *args: Any, **kwargs: Any) -> Response:
        return super().get(request, *args, **kwargs)


# The cash box.


class CashFlowSerializer(serializers.Serializer[Any]):
    document_type = serializers.CharField(read_only=True, help_text="مثل payments.receipt.")
    direction = serializers.ChoiceField(MoneyMovement.Direction.choices, read_only=True)
    documents = serializers.IntegerField(read_only=True, help_text="عدد المستندات لا الحركات.")
    total = MoneyField(read_only=True)


class CashFiguresSerializer(serializers.Serializer[Any]):
    currency = serializers.CharField(read_only=True)
    opening_expected = MoneyField(read_only=True, help_text="ما أُقفلت عليه الجلسة السابقة.")
    opening_counted = MoneyField(read_only=True)
    opening_difference = MoneyField(read_only=True)
    opening_explanation = serializers.CharField(read_only=True)
    cash_in = MoneyField(read_only=True)
    cash_out = MoneyField(read_only=True)
    flows = CashFlowSerializer(
        many=True, read_only=True, help_text="الداخل ثم الخارج، كل منهما بنوع المستند."
    )
    expected = MoneyField(
        read_only=True, help_text="المعدود عند الفتح + الداخل − الخارج: ما يجب أن يكون الآن."
    )
    closing_counted = MoneyField(read_only=True, allow_null=True)
    closing_difference = MoneyField(read_only=True, allow_null=True)
    closing_explanation = serializers.CharField(read_only=True)


class CashSessionSerializer(serializers.ModelSerializer[CashSession]):
    status_label = serializers.CharField(source="get_status_display", read_only=True)
    opened_by = serializers.CharField(source="opened_by.full_name", read_only=True)
    closed_by = serializers.CharField(
        source="closed_by.full_name",
        read_only=True,
        allow_null=True,
        help_text="من عدّها وأقفلها. فارغ لجلسة مفتوحة، ولجلسة أُقفلت تلقائياً.",
    )
    opened_at = serializers.DateTimeField(read_only=True)
    closes_at = serializers.DateTimeField(
        read_only=True, help_text="متى تُقفل تلقائياً إن لم تُقفل قبله: 24 ساعة بعد فتحها."
    )
    closed_automatically = serializers.BooleanField(
        read_only=True, help_text="أُقفلت تلقائياً عند تمام 24 ساعة، بلا جرد."
    )
    figures = CashFiguresSerializer(many=True, read_only=True, help_text="عملة في كل صف.")

    class Meta:
        model = CashSession
        fields = (
            "id",
            "business_date",
            "status",
            "status_label",
            "opened_by",
            "opened_at",
            "closed_by",
            "closed_at",
            "closes_at",
            "closed_automatically",
            "figures",
        )


class CashCountSerializer(serializers.Serializer[Any]):
    currency = serializers.CharField(max_length=3)
    counted = MoneyField()
    explanation = serializers.CharField(
        max_length=500, required=False, allow_blank=True, help_text="إلزامي إذا اختلف عن المتوقع."
    )


class CashCountsSerializer(serializers.Serializer[Any]):
    counts = CashCountSerializer(many=True, help_text="معدود الخزينة بكل عملة.")

    def counts_given(self) -> list[services.Count]:
        return [
            services.Count(
                currency=row["currency"].strip().upper(),
                counted=row["counted"],
                explanation=row.get("explanation", ""),
            )
            for row in self.validated_data["counts"]
        ]


def _session(request: Request, pk: int) -> dict[str, Any]:
    session = services.sessions_for(current_user(request)).get(pk=pk)
    services.attach_figures([session])
    return dict(CashSessionSerializer(session).data)


class SessionListCreateView(generics.ListAPIView[CashSession]):
    """Sessions of the cash box, the latest opened first."""

    serializer_class = CashSessionSerializer

    def get_queryset(self) -> QuerySet[CashSession]:
        sessions = services.sessions_for(current_user(self.request))
        wanted = self.request.query_params.get("status")
        if wanted in CashSession.Status.values:
            sessions = sessions.filter(status=wanted)
        return sessions

    @extend_schema(
        operation_id="cash_sessions_list",
        parameters=[
            OpenApiParameter(
                "status", str, enum=CashSession.Status.values, description="جلسات في حالة بعينها"
            )
        ],
        responses={200: CashSessionSerializer(many=True), 403: ErrorSerializer},
    )
    def get(self, request: Request, *args: Any, **kwargs: Any) -> Response:
        page = self.paginate_queryset(self.get_queryset())
        assert page is not None  # noqa: S101 - every list here is paged
        services.attach_figures(page)
        return self.get_paginated_response(CashSessionSerializer(page, many=True).data)

    @extend_schema(
        operation_id="cash_sessions_open",
        request=CashCountsSerializer,
        responses={201: CashSessionSerializer, **ERRORS},
    )
    def post(self, request: Request) -> Response:
        serializer = CashCountsSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        session = services.open_session(
            actor=current_user(request), counts=serializer.counts_given()
        )
        return Response(_session(request, session.pk), status=status.HTTP_201_CREATED)


class SessionDetailView(APIView):
    @extend_schema(
        operation_id="cash_sessions_retrieve",
        responses={200: CashSessionSerializer, 403: ErrorSerializer, 404: ErrorSerializer},
    )
    def get(self, request: Request, pk: int) -> Response:
        try:
            return Response(_session(request, pk))
        except CashSession.DoesNotExist:
            raise Http404 from None


class SessionCloseView(APIView):
    @extend_schema(
        operation_id="cash_sessions_close",
        request=CashCountsSerializer,
        responses={200: CashSessionSerializer, **ERRORS},
    )
    def post(self, request: Request, pk: int) -> Response:
        serializer = CashCountsSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        session = services.close_session(
            actor=current_user(request), session_id=pk, counts=serializer.counts_given()
        )
        return Response(_session(request, session.pk))


# The ledger.


class MovementSerializer(serializers.ModelSerializer[MoneyMovement]):
    account_label = serializers.CharField(source="get_account_kind_display", read_only=True)
    direction_label = serializers.CharField(source="get_direction_display", read_only=True)
    currency = serializers.CharField(source="currency_id", read_only=True)
    amount = MoneyField(read_only=True)
    session_id = serializers.IntegerField(read_only=True, allow_null=True)
    bank_account_id = serializers.IntegerField(read_only=True, allow_null=True)
    bank_account = serializers.CharField(
        source="bank_account.label", read_only=True, allow_null=True
    )
    created_by = serializers.CharField(source="created_by.full_name", read_only=True)

    class Meta:
        model = MoneyMovement
        fields = (
            "id",
            "document_type",
            "document_id",
            "account_kind",
            "account_label",
            "direction",
            "direction_label",
            "currency",
            "amount",
            "business_date",
            "session_id",
            "bank_account_id",
            "bank_account",
            "created_by",
            "created_at",
        )


class MovementListView(generics.ListAPIView[MoneyMovement]):
    """The ledger, the latest movement first."""

    serializer_class = MovementSerializer

    def get_queryset(self) -> QuerySet[MoneyMovement]:
        movements = services.movements_for(current_user(self.request))
        params = self.request.query_params
        session = params.get("session", "")
        if session.isascii() and session.isdigit():
            movements = movements.filter(session_id=int(session))
        currency = params.get("currency", "").strip().upper()
        if currency:
            movements = movements.filter(currency_id=currency)
        bank = params.get("bank_account", "")
        if bank.isascii() and bank.isdigit():
            movements = movements.filter(bank_account_id=int(bank))
        return movements

    @extend_schema(
        operation_id="money_movements_list",
        parameters=[
            OpenApiParameter("session", int, description="حركات جلسة خزينة بعينها"),
            OpenApiParameter("currency", str, description="حركات عملة بعينها"),
            OpenApiParameter("bank_account", int, description="حركات حساب بنكي بعينه"),
        ],
        responses={200: MovementSerializer(many=True), 403: ErrorSerializer},
    )
    def get(self, request: Request, *args: Any, **kwargs: Any) -> Response:
        return super().get(request, *args, **kwargs)


# The approved rate of each currency.


_PLAIN_RATE = re.compile(rf"[0-9]{{1,{RATE_DIGITS - RATE_PLACES}}}(\.[0-9]{{1,{RATE_PLACES}}})?")


class RateField(serializers.DecimalField):
    """A rate, as text both ways like an amount, so no float ever carries it."""

    default_error_messages = {  # noqa: RUF012 - the name and shape are DRF's
        "not_text": 'اكتب السعر نصاً بين علامتي تنصيص، مثل "2500".',
        "not_plain": "اكتب السعر بأرقام وست خانات عشرية على الأكثر، مثل 2500.50.",
    }

    def __init__(self, **kwargs: Any) -> None:
        kwargs.setdefault("max_digits", RATE_DIGITS)
        kwargs.setdefault("decimal_places", RATE_PLACES)
        super().__init__(coerce_to_string=True, **kwargs)

    def to_internal_value(self, data: Any) -> Decimal:
        if not isinstance(data, str):
            self.fail("not_text")
        if not _PLAIN_RATE.fullmatch(data.strip()):
            self.fail("not_plain")
        value: Decimal = super().to_internal_value(data.strip())
        return value


class ExchangeRateSerializer(serializers.ModelSerializer[ExchangeRate]):
    currency = serializers.CharField(source="currency_id", read_only=True)
    rate = RateField(read_only=True, help_text="قيمة وحدة واحدة من العملة بعملة الأساس.")
    set_by = serializers.CharField(source="set_by.full_name", read_only=True)

    class Meta:
        model = ExchangeRate
        fields = ("id", "currency", "rate", "effective_at", "set_by", "note")
        read_only_fields = fields


class RateBoardRowSerializer(serializers.Serializer[Any]):
    currency = CurrencySerializer(read_only=True)
    current = ExchangeRateSerializer(read_only=True, allow_null=True)
    history = ExchangeRateSerializer(
        many=True, read_only=True, help_text="ما قبل النافذ، الأحدث أولاً."
    )


class RateBoardSerializer(serializers.Serializer[Any]):
    base = CurrencySerializer(read_only=True)
    currencies = RateBoardRowSerializer(many=True, read_only=True)


class SetRateSerializer(serializers.Serializer[Any]):
    currency = serializers.CharField(max_length=3)
    rate = RateField(help_text="قيمة وحدة واحدة من العملة بعملة الأساس.")
    note = serializers.CharField(max_length=500, required=False, allow_blank=True)


def _board(request: Request) -> dict[str, Any]:
    base, boards = services.rate_boards(current_user(request))
    return dict(RateBoardSerializer({"base": base, "currencies": boards}).data)


class RateBoardView(APIView):
    """The rate that holds now for each currency, with the ones before it."""

    @extend_schema(
        operation_id="exchange_rates_board",
        responses={200: RateBoardSerializer, 401: ErrorSerializer, 403: ErrorSerializer},
    )
    def get(self, request: Request) -> Response:
        return Response(_board(request))

    @extend_schema(
        operation_id="exchange_rates_set",
        request=SetRateSerializer,
        responses={201: ExchangeRateSerializer, **ERRORS},
    )
    def post(self, request: Request) -> Response:
        serializer = SetRateSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data
        approved = services.set_rate(
            actor=current_user(request),
            currency=data["currency"],
            rate=data["rate"],
            note=data.get("note", ""),
        )
        return Response(ExchangeRateSerializer(approved).data, status=status.HTTP_201_CREATED)


# Bank accounts.


class BankAccountSerializer(serializers.ModelSerializer[BankAccount]):
    currency = serializers.CharField(source="currency_id", read_only=True)
    balance = MoneyField(
        read_only=True, help_text="رصيد حركات النظام: مجموع حركات الحساب في الدفتر."
    )
    available = MoneyField(
        read_only=True,
        help_text="ما يتاح للتحويل منه اليوم: حركاته حتى اليوم، بلا ما يقيده البنك بعده.",
    )
    reconciled_through = serializers.DateField(
        read_only=True, allow_null=True, help_text="آخر يوم طوبق فيه الحساب بكشف البنك."
    )
    opened_by = serializers.CharField(source="opened_by.full_name", read_only=True)

    class Meta:
        model = BankAccount
        fields = (
            "id",
            "bank_name",
            "account_name",
            "account_no",
            "currency",
            "is_active",
            "balance",
            "available",
            "reconciled_through",
            "opening_date",
            "opening_reference",
            "opened_by",
            "opened_at",
        )
        read_only_fields = fields


class OpenBankAccountSerializer(serializers.Serializer[Any]):
    bank_name = serializers.CharField(max_length=120)
    account_name = serializers.CharField(max_length=160)
    account_no = serializers.CharField(max_length=40)
    currency = serializers.CharField(max_length=3)
    opening_balance = MoneyField(help_text="رصيد الحساب في تاريخ الرصيد الافتتاحي.")
    opening_date = serializers.DateField()
    opening_reference = serializers.CharField(
        max_length=120,
        required=False,
        allow_blank=True,
        help_text="إلزامي إذا كان الرصيد أكبر من صفر: كشف البنك أو المستند الذي أُخذ منه.",
    )
    attempt_key = serializers.CharField(
        max_length=80,
        help_text="تولّده الواجهة قبل الإرسال وتعيد به الطلب إن ضاع الرد، فلا يُضاف الحساب مرتين.",
    )


class BankAccountListCreateView(APIView):
    """The college's bank accounts, each with what the ledger says it holds."""

    @extend_schema(
        operation_id="bank_accounts_list",
        responses={
            200: BankAccountSerializer(many=True),
            401: ErrorSerializer,
            403: ErrorSerializer,
        },
    )
    def get(self, request: Request) -> Response:
        accounts = services.bank_accounts_for(current_user(request))
        return Response(BankAccountSerializer(accounts, many=True).data)

    @extend_schema(
        operation_id="bank_accounts_open",
        request=OpenBankAccountSerializer,
        responses={201: BankAccountSerializer, **ERRORS},
    )
    def post(self, request: Request) -> Response:
        serializer = OpenBankAccountSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = dict(serializer.validated_data)
        key = data.pop("attempt_key")
        actor = current_user(request)
        account = services.open_bank_account(
            actor=actor, new=services.NewBankAccount(**data), attempt_key=key
        )
        shown = services.bank_accounts_for(actor).get(pk=account.pk)
        return Response(BankAccountSerializer(shown).data, status=status.HTTP_201_CREATED)


class BankStatementLineSerializer(serializers.Serializer[Any]):
    id = serializers.IntegerField(source="movement.id", help_text="الحركة في الدفتر.")
    business_date = serializers.DateField(source="movement.business_date")
    document_type = serializers.CharField(source="movement.document_type")
    document_id = serializers.IntegerField(source="movement.document_id")
    number = serializers.IntegerField(
        source="described.number", allow_null=True, help_text="رقم المستند إن كان له رقم، كالإيصال."
    )
    reference = serializers.CharField(source="described.reference", help_text="مرجع البنك.")
    counterpart_id = serializers.IntegerField(
        source="described.counterpart_id",
        allow_null=True,
        help_text="الحساب البنكي الآخر للكلية في التحويل. لا يوجد في الإيداع من الخزينة.",
    )
    counterpart = serializers.CharField(source="described.counterpart")
    direction = serializers.CharField(source="movement.direction")
    amount = MoneyField(source="movement.amount")
    balance = MoneyField(help_text="رصيد الحساب بعد هذه الحركة.")
    pending_reconciliation = serializers.BooleanField(
        source="described.pending", help_text="دخل في يوم غير يوم خروجه، فيُطابق لاحقاً."
    )


class BankStatementSerializer(serializers.Serializer[Any]):
    account = BankAccountSerializer()
    start = serializers.DateField()
    end = serializers.DateField()
    opening = MoneyField(help_text="رصيد الحساب في الدفتر قبل أول يوم من الكشف.")
    closing = MoneyField(help_text="رصيده بعد آخر يوم من الكشف.")
    total_in = MoneyField()
    total_out = MoneyField()
    lines = BankStatementLineSerializer(many=True)


class BankStatementPeriodSerializer(serializers.Serializer[Any]):
    start = serializers.DateField(required=False)
    end = serializers.DateField(required=False)


class BankStatementView(APIView):
    """What the ledger says moved in one bank account over a period, row by row."""

    @extend_schema(
        operation_id="bank_accounts_statement",
        parameters=[
            OpenApiParameter(
                "start", OpenApiTypes.DATE, description="أول يوم. أول الشهر إن لم يُذكر."
            ),
            OpenApiParameter("end", OpenApiTypes.DATE, description="آخر يوم. اليوم إن لم يُذكر."),
        ],
        responses={200: BankStatementSerializer, **ERRORS},
    )
    def get(self, request: Request, pk: int) -> Response:
        period = BankStatementPeriodSerializer(data=request.query_params)
        period.is_valid(raise_exception=True)
        statement = services.bank_statement(
            current_user(request), account_id=pk, **period.validated_data
        )
        if statement is None:
            raise Http404
        return Response(BankStatementSerializer(statement).data)


class ReconciliationSerializer(serializers.ModelSerializer[BankReconciliation]):
    bank_account_id = serializers.IntegerField(read_only=True)
    currency = serializers.CharField(source="bank_account.currency_id", read_only=True)
    bank_balance = MoneyField(read_only=True)
    ledger_balance = MoneyField(read_only=True)
    difference = MoneyField(read_only=True, help_text="رصيد البنك ناقص رصيد حركات النظام.")
    created_by = serializers.CharField(source="created_by.full_name", read_only=True)

    class Meta:
        model = BankReconciliation
        fields = (
            "id",
            "bank_account_id",
            "statement_date",
            "currency",
            "bank_balance",
            "ledger_balance",
            "difference",
            "reference",
            "explanation",
            "created_by",
            "created_at",
        )
        read_only_fields = fields


class ReconcileSerializer(serializers.Serializer[Any]):
    statement_date = serializers.DateField(help_text="آخر يوم في كشف البنك، قبل اليوم.")
    bank_balance = MoneyField(help_text="رصيد الحساب في كشف البنك في آخر ذلك اليوم.")
    reference = serializers.CharField(max_length=60, help_text="رقم كشف البنك أو تاريخه.")
    explanation = serializers.CharField(
        required=False, allow_blank=True, help_text="واجب إذا اختلف رصيد البنك عن رصيد النظام."
    )
    attempt_key = serializers.CharField(
        max_length=80,
        help_text="تولّده الواجهة قبل الإرسال وتعيد به الطلب إن ضاع الرد، فلا تُسجَّل المطابقة مرتين.",
    )


class ReconciliationListCreateView(generics.ListAPIView[BankReconciliation]):
    """An account's reconciliations with the bank's statement, latest first; and a new one."""

    serializer_class = ReconciliationSerializer

    def get_queryset(self) -> QuerySet[BankReconciliation]:
        return services.reconciliations_for(current_user(self.request), self.kwargs["pk"])

    @extend_schema(
        operation_id="bank_reconciliations_list",
        responses={200: ReconciliationSerializer(many=True), 403: ErrorSerializer},
    )
    def get(self, request: Request, *args: Any, **kwargs: Any) -> Response:
        return super().get(request, *args, **kwargs)

    @extend_schema(
        operation_id="bank_reconciliations_create",
        request=ReconcileSerializer,
        responses={201: ReconciliationSerializer, **ERRORS},
    )
    def post(self, request: Request, pk: int) -> Response:
        serializer = ReconcileSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = dict(serializer.validated_data)
        key = data.pop("attempt_key")
        actor = current_user(request)
        reconciliation = services.reconcile(
            actor=actor,
            new=services.NewReconciliation(bank_account_id=pk, **data),
            attempt_key=key,
        )
        shown = services.reconciliations_for(actor, pk).get(pk=reconciliation.pk)
        return Response(ReconciliationSerializer(shown).data, status=status.HTTP_201_CREATED)


# Moving money between the college's own accounts.


class BankFeeSerializer(serializers.ModelSerializer[BankFee]):
    bank_account_id = serializers.IntegerField(read_only=True)
    bank_account = serializers.CharField(source="bank_account.label", read_only=True)
    currency = serializers.CharField(source="currency_id", read_only=True)
    amount = MoneyField(read_only=True)

    class Meta:
        model = BankFee
        fields = ("id", "bank_account_id", "bank_account", "currency", "amount", "business_date")
        read_only_fields = fields


class AccountTransferSerializer(serializers.ModelSerializer[Transfer]):
    kind_label = serializers.CharField(source="get_kind_display", read_only=True)
    session_id = serializers.IntegerField(read_only=True, allow_null=True)
    from_account_id = serializers.IntegerField(
        read_only=True, allow_null=True, help_text="الحساب المحوِّل. لا يوجد في الإيداع من الخزينة."
    )
    from_account = serializers.CharField(
        source="from_account.label", read_only=True, allow_null=True, default=None
    )
    bank_account_id = serializers.IntegerField(source="to_account_id", read_only=True)
    bank_account = serializers.CharField(source="to_account.label", read_only=True)
    currency = serializers.CharField(source="currency_id", read_only=True, help_text="عملة ما خرج.")
    amount = MoneyField(read_only=True, help_text="ما خرج من الخزينة أو من الحساب المحوِّل.")
    received_currency = serializers.CharField(source="to_account.currency_id", read_only=True)
    received_amount = MoneyField(
        source="received", read_only=True, help_text="ما دخل الحساب المستلم بعملته."
    )
    rate = RateField(
        source="rate.rate",
        read_only=True,
        allow_null=True,
        default=None,
        help_text="السعر المعتمد النافذ وقت التحويل بين عملتين.",
    )
    fees = BankFeeSerializer(many=True, read_only=True)
    pending_reconciliation = serializers.BooleanField(
        read_only=True,
        help_text="يقيده البنك في يوم غير يوم خروجه، فيُطابق الطرفان لاحقاً.",
    )
    created_by = serializers.CharField(source="created_by.full_name", read_only=True)

    class Meta:
        model = Transfer
        fields = (
            "id",
            "kind",
            "kind_label",
            "session_id",
            "business_date",
            "from_account_id",
            "from_account",
            "bank_account_id",
            "bank_account",
            "currency",
            "amount",
            "received_currency",
            "received_amount",
            "rate",
            "fees",
            "reference",
            "bank_date",
            "pending_reconciliation",
            "note",
            "created_by",
            "created_at",
        )
        read_only_fields = fields


class DepositSerializer(serializers.Serializer[Any]):
    bank_account_id = serializers.IntegerField(help_text="الحساب المستلم، بعملة الإيداع.")
    currency = serializers.CharField(max_length=3, help_text="عملة النقد المودع.")
    amount = MoneyField()
    reference = serializers.CharField(max_length=60, help_text="رقم إشعار الإيداع من البنك.")
    bank_date = serializers.DateField(
        required=False,
        help_text="اليوم الذي يقيد فيه البنك المبلغ. اليوم إن لم يُذكر، "
        f"وإلى {BANK_DATE_LAG_DAYS} يوماً بعده.",
    )
    note = serializers.CharField(required=False, allow_blank=True)
    attempt_key = serializers.CharField(
        max_length=80,
        help_text="تولّده الواجهة قبل الإرسال وتعيد به الطلب إن ضاع الرد، فلا يُودع المبلغ مرتين.",
    )


class DepositView(APIView):
    @extend_schema(
        operation_id="deposits_create",
        request=DepositSerializer,
        responses={201: AccountTransferSerializer, **ERRORS},
    )
    def post(self, request: Request) -> Response:
        serializer = DepositSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = dict(serializer.validated_data)
        key = data.pop("attempt_key")
        actor = current_user(request)
        transfer = services.deposit(actor=actor, new=services.NewDeposit(**data), attempt_key=key)
        shown = services.transfers_for(actor).get(pk=transfer.pk)
        return Response(AccountTransferSerializer(shown).data, status=status.HTTP_201_CREATED)


class BetweenAccountsSerializer(serializers.Serializer[Any]):
    from_account_id = serializers.IntegerField(help_text="الحساب الذي يخرج منه المبلغ.")
    to_account_id = serializers.IntegerField(help_text="الحساب الذي يدخله، غير المحوِّل.")
    amount = MoneyField(help_text="ما خرج، بعملة الحساب المحوِّل.")
    received_amount = MoneyField(
        required=False,
        allow_null=True,
        help_text="ما دخل، بعملة الحساب المستلم. واجب بين عملتين، ويُترك في العملة الواحدة.",
    )
    reference = serializers.CharField(max_length=60, help_text="رقم إشعار التحويل من البنك.")
    bank_date = serializers.DateField(
        required=False,
        help_text="اليوم الذي يقيده فيه البنك في الحساب المستلم. اليوم إن لم يُذكر، "
        f"وإلى {BANK_DATE_LAG_DAYS} يوماً بعده.",
    )
    fee_amount = MoneyField(
        required=False, allow_null=True, help_text="عمولة البنك على التحويل، إن خصمها."
    )
    fee_side = serializers.ChoiceField(
        choices=[("from", "الحساب المحوِّل"), ("to", "الحساب المستلم")],
        required=False,
        allow_blank=True,
        help_text="الحساب الذي تحمّل العمولة.",
    )
    note = serializers.CharField(required=False, allow_blank=True)
    attempt_key = serializers.CharField(
        max_length=80,
        help_text="تولّده الواجهة قبل الإرسال وتعيد به الطلب إن ضاع الرد، فلا يُحوَّل المبلغ مرتين.",
    )


class TransferListView(generics.ListAPIView[Transfer]):
    """Transfers between the college's accounts, the latest first; and a new one between two."""

    serializer_class = AccountTransferSerializer

    def get_queryset(self) -> QuerySet[Transfer]:
        transfers = services.transfers_for(current_user(self.request))
        params = self.request.query_params
        session = params.get("session", "")
        if session.isascii() and session.isdigit():
            transfers = transfers.filter(session_id=int(session))
        bank = params.get("bank_account", "")
        if bank.isascii() and bank.isdigit():
            account = int(bank)
            transfers = transfers.filter(Q(to_account_id=account) | Q(from_account_id=account))
        return transfers

    @extend_schema(
        operation_id="transfers_list",
        parameters=[
            OpenApiParameter("session", int, description="تحويلات جلسة خزينة بعينها"),
            OpenApiParameter("bank_account", int, description="تحويلات من حساب بنكي بعينه أو إليه"),
        ],
        responses={200: AccountTransferSerializer(many=True), 403: ErrorSerializer},
    )
    def get(self, request: Request, *args: Any, **kwargs: Any) -> Response:
        return super().get(request, *args, **kwargs)

    @extend_schema(
        operation_id="transfers_create",
        request=BetweenAccountsSerializer,
        responses={201: AccountTransferSerializer, **ERRORS},
    )
    def post(self, request: Request) -> Response:
        serializer = BetweenAccountsSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = dict(serializer.validated_data)
        key = data.pop("attempt_key")
        actor = current_user(request)
        transfer = services.move_between_accounts(
            actor=actor, new=services.NewAccountTransfer(**data), attempt_key=key
        )
        shown = services.transfers_for(actor).get(pk=transfer.pk)
        return Response(AccountTransferSerializer(shown).data, status=status.HTTP_201_CREATED)


class TransferDetailView(APIView):
    @extend_schema(
        operation_id="transfers_retrieve",
        responses={200: AccountTransferSerializer, 403: ErrorSerializer, 404: ErrorSerializer},
    )
    def get(self, request: Request, pk: int) -> Response:
        found = services.transfers_for(current_user(request)).filter(pk=pk).first()
        if found is None:
            raise Http404
        return Response(AccountTransferSerializer(found).data)


class BankWithdrawalSerializer(serializers.ModelSerializer[BankWithdrawal]):
    bank_account_id = serializers.IntegerField(source="from_account_id", read_only=True)
    bank_account = serializers.CharField(source="from_account.label", read_only=True)
    session_id = serializers.IntegerField(read_only=True)
    currency = serializers.CharField(source="currency_id", read_only=True)
    amount = MoneyField(read_only=True)
    created_by = serializers.CharField(source="created_by.full_name", read_only=True)

    class Meta:
        model = BankWithdrawal
        fields = (
            "id",
            "bank_account_id",
            "bank_account",
            "session_id",
            "business_date",
            "currency",
            "amount",
            "reference",
            "approval_reference",
            "note",
            "created_by",
            "created_at",
        )
        read_only_fields = fields


class WithdrawSerializer(serializers.Serializer[Any]):
    bank_account_id = serializers.IntegerField(help_text="الحساب الذي سُحب منه النقد، بعملته.")
    amount = MoneyField(help_text="ما استلمته الخزينة، بعملة الحساب.")
    reference = serializers.CharField(
        allow_blank=True, help_text="رقم الشيك أو إشعار السحب من البنك."
    )
    approval_reference = serializers.CharField(
        allow_blank=True, help_text="مرجع التصديق الورقي على السحب. لا يُسجَّل سحب بدونه."
    )
    note = serializers.CharField(required=False, allow_blank=True)
    attempt_key = serializers.CharField(
        max_length=80,
        help_text="تولّده الواجهة قبل الإرسال وتعيد به الطلب إن ضاع الرد، فلا يُسجَّل السحب مرتين.",
    )


class WithdrawalListView(generics.ListAPIView[BankWithdrawal]):
    """Cash drawn from the bank into the box, the latest first; and a new one."""

    serializer_class = BankWithdrawalSerializer

    def get_queryset(self) -> QuerySet[BankWithdrawal]:
        withdrawals = services.withdrawals_for(current_user(self.request))
        params = self.request.query_params
        session = params.get("session", "")
        if session.isascii() and session.isdigit():
            withdrawals = withdrawals.filter(session_id=int(session))
        bank = params.get("bank_account", "")
        if bank.isascii() and bank.isdigit():
            withdrawals = withdrawals.filter(from_account_id=int(bank))
        return withdrawals

    @extend_schema(
        operation_id="withdrawals_list",
        parameters=[
            OpenApiParameter("session", int, description="سحوبات جلسة خزينة بعينها"),
            OpenApiParameter("bank_account", int, description="سحوبات من حساب بنكي بعينه"),
        ],
        responses={200: BankWithdrawalSerializer(many=True), 403: ErrorSerializer},
    )
    def get(self, request: Request, *args: Any, **kwargs: Any) -> Response:
        return super().get(request, *args, **kwargs)

    @extend_schema(
        operation_id="withdrawals_create",
        request=WithdrawSerializer,
        responses={201: BankWithdrawalSerializer, **ERRORS},
    )
    def post(self, request: Request) -> Response:
        serializer = WithdrawSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = dict(serializer.validated_data)
        key = data.pop("attempt_key")
        actor = current_user(request)
        withdrawal = services.withdraw(
            actor=actor, new=services.NewWithdrawal(**data), attempt_key=key
        )
        shown = services.withdrawals_for(actor).get(pk=withdrawal.pk)
        return Response(BankWithdrawalSerializer(shown).data, status=status.HTTP_201_CREATED)


class WithdrawalDetailView(APIView):
    @extend_schema(
        operation_id="withdrawals_retrieve",
        responses={200: BankWithdrawalSerializer, 403: ErrorSerializer, 404: ErrorSerializer},
    )
    def get(self, request: Request, pk: int) -> Response:
        found = services.withdrawals_for(current_user(request)).filter(pk=pk).first()
        if found is None:
            raise Http404
        return Response(BankWithdrawalSerializer(found).data)
