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
