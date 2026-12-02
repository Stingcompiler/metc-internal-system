"""HTTP for the treasury: currencies, the cash box day by day, and the ledger.

Views translate a request into one command and its result into JSON. They hold
no rules: the role is checked in the command and in the reading.
"""

from typing import Any

from django.db.models import QuerySet
from django.http import Http404
from drf_spectacular.utils import OpenApiParameter, extend_schema
from rest_framework import generics, serializers, status
from rest_framework.request import Request
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.identity.api import current_user
from apps.kernel.api import ErrorSerializer, MoneyField
from apps.treasury import services
from apps.treasury.models import CashSession, Currency, MoneyMovement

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


class CashFiguresSerializer(serializers.Serializer[Any]):
    currency = serializers.CharField(read_only=True)
    opening_expected = MoneyField(read_only=True, help_text="ما أُقفلت عليه الجلسة السابقة.")
    opening_counted = MoneyField(read_only=True)
    opening_difference = MoneyField(read_only=True)
    opening_explanation = serializers.CharField(read_only=True)
    cash_in = MoneyField(read_only=True)
    cash_out = MoneyField(read_only=True)
    expected = MoneyField(
        read_only=True, help_text="المعدود عند الفتح + الداخل − الخارج: ما يجب أن يكون الآن."
    )
    closing_counted = MoneyField(read_only=True, allow_null=True)
    closing_difference = MoneyField(read_only=True, allow_null=True)
    closing_explanation = serializers.CharField(read_only=True)


class CashSessionSerializer(serializers.ModelSerializer[CashSession]):
    status_label = serializers.CharField(source="get_status_display", read_only=True)
    opened_by = serializers.CharField(source="opened_by.full_name", read_only=True)
    closed_by = serializers.CharField(source="closed_by.full_name", read_only=True, allow_null=True)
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
    """Sessions of the cash box, the latest day first."""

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
        return movements

    @extend_schema(
        operation_id="money_movements_list",
        parameters=[
            OpenApiParameter("session", int, description="حركات جلسة خزينة بعينها"),
            OpenApiParameter("currency", str, description="حركات عملة بعينها"),
        ],
        responses={200: MovementSerializer(many=True), 403: ErrorSerializer},
    )
    def get(self, request: Request, *args: Any, **kwargs: Any) -> Response:
        return super().get(request, *args, **kwargs)
