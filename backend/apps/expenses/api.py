"""HTTP for spending. Views translate a request into one command and its result into JSON."""

from typing import Any

from django.http import Http404
from drf_spectacular.utils import extend_schema
from rest_framework import serializers, status
from rest_framework.request import Request
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.expenses import services
from apps.expenses.models import ExpenseType
from apps.identity.api import current_user
from apps.kernel.api import ErrorSerializer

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
