"""HTTP for the treasury. Only the list of currencies so far."""

from typing import Any

from drf_spectacular.utils import extend_schema
from rest_framework import generics, serializers
from rest_framework.request import Request
from rest_framework.response import Response

from apps.treasury.models import Currency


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
