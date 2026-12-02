"""Rows the student file cannot work without. Restored whenever the tables are rebuilt."""

from typing import Any

from django.db import connection

# The certificate a student was admitted with decides the currency of their fees:
# a non-Sudanese certificate is charged in dollars, any other in pounds.
# More kinds are added as rows, each with its currency.
BASE_CERTIFICATE_TYPES: tuple[tuple[str, str, str], ...] = (
    ("sudanese", "شهادة سودانية", "SDG"),
    ("foreign", "شهادة غير سودانية", "USD"),
)


def ensure_certificate_types(**_: Any) -> None:
    """Runs after every migrate and every flush, so an emptied database is usable again."""
    from apps.students.models import PriorCertificateType
    from apps.treasury.models import Currency

    tables = connection.introspection.table_names()
    if PriorCertificateType._meta.db_table not in tables:
        return
    for code, name, currency in BASE_CERTIFICATE_TYPES:
        if not Currency.objects.filter(code=currency).exists():
            continue
        PriorCertificateType.objects.get_or_create(
            code=code, defaults={"name": name, "currency_id": currency}
        )
