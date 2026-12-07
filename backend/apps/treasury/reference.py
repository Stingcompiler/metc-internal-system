"""Rows the system cannot work without. They are restored whenever the tables are rebuilt."""

from typing import Any

from django.db import connection

# The two currencies the college charges in. Any other is added as a row when needed.
BASE_CURRENCIES: tuple[tuple[str, str, bool], ...] = (
    ("SDG", "الجنيه السوداني", True),
    ("USD", "الدولار الأمريكي", False),
)


def ensure_base_currencies(**_: Any) -> None:
    """Runs after every migrate and every flush, so an emptied database is usable again."""
    from apps.treasury.models import Currency

    if Currency._meta.db_table not in connection.introspection.table_names():
        return
    for code, name, is_base in BASE_CURRENCIES:
        Currency.objects.get_or_create(code=code, defaults={"name": name, "is_base": is_base})


# The documents that move the college's money, by their model's label. The ledger takes
# a row for no other kind. A new document adds its kind here and in its own migration.
DOCUMENT_KINDS: tuple[str, ...] = (
    "expenses.expensevoucher",
    "payments.emergencyreceipt",
    "payments.receipt",
    "treasury.bankaccount",
    "treasury.bankfee",
    "treasury.bankwithdrawal",
    "treasury.transfer",
)


def ensure_document_kinds(**_: Any) -> None:
    """Runs after every migrate and every flush, as the currencies do."""
    from apps.treasury.models import DocumentKind

    if DocumentKind._meta.db_table not in connection.introspection.table_names():
        return
    DocumentKind.objects.bulk_create(
        [DocumentKind(code=code) for code in DOCUMENT_KINDS], ignore_conflicts=True
    )
