"""What a backup holds, so that a restore can be checked against it.

The manifest is read from the database at the moment of the dump, in the same snapshot,
and saved beside it. After a restore it is read again from the restored database and the
two must match: every table of the system with its row count and a digest of every row,
and the figures a person checks by eye, the receipts with their last number and totals by
currency, the expense vouchers, and the last moment the audit trail recorded.
"""

from typing import Any

from django.db import connection
from psycopg import sql

FORMAT = 1


def _tables(cursor: Any) -> list[str]:
    """Every table of the database's own schema: the system's, Django's and its libraries'."""
    cursor.execute(
        "select tablename from pg_tables where schemaname = current_schema() order by tablename"
    )
    return [name for (name,) in cursor.fetchall()]


def _digest(cursor: Any, table: str) -> tuple[int, str]:
    """The row count, and one digest of every row, each row whole as text.

    Rows are taken in the order of their own digests, so a table needs no key, and a
    digest per row keeps 32 characters a row in memory however long the rows are.
    """
    cursor.execute(
        sql.SQL(
            "select count(*), md5(coalesce(string_agg(r.digest, '' order by r.digest), ''))"
            " from (select md5(t::text) as digest from {} t) r"
        ).format(sql.Identifier(table))
    )
    count, digest = cursor.fetchone()
    return int(count), str(digest)


def build() -> dict[str, Any]:
    """The manifest of the database the default connection reads, as JSON-ready values."""
    with connection.cursor() as cursor:
        tables = {
            table: dict(zip(("rows", "digest"), _digest(cursor, table), strict=True))
            for table in _tables(cursor)
        }
        cursor.execute("select coalesce(max(r.number), 0), count(*) from payments_receipt r")
        last_number, receipts = cursor.fetchone()
        cursor.execute("select currency_id, sum(total) from payments_receipt group by 1 order by 1")
        receipt_totals = {code: str(total) for code, total in cursor.fetchall()}
        cursor.execute(
            "select currency_id, count(*), sum(amount) from expenses_expensevoucher"
            " group by 1 order by 1"
        )
        vouchers = {code: {"count": n, "total": str(total)} for code, n, total in cursor.fetchall()}
        cursor.execute("select max(at) from audit_auditevent")
        (last_event,) = cursor.fetchone()
    return {
        "format": FORMAT,
        "receipts": {"count": receipts, "last_number": last_number, "totals": receipt_totals},
        "expense_vouchers": vouchers,
        "last_event_at": last_event.isoformat() if last_event else None,
        "tables": tables,
    }


def differences(expected: dict[str, Any], actual: dict[str, Any]) -> list[str]:
    """Where the restored database differs from what was backed up, one line each."""
    found: list[str] = []
    if expected.get("format") != FORMAT:
        return [f"manifest format {expected.get('format')!r}, this system reads {FORMAT}"]
    for key in ("receipts", "expense_vouchers", "last_event_at"):
        if expected[key] != actual[key]:
            found.append(f"{key}: backed up {expected[key]!r}, restored {actual[key]!r}")
    wanted, restored = expected["tables"], actual["tables"]
    for table in sorted(set(wanted) | set(restored)):
        if table not in restored:
            found.append(f"{table}: in the backup, missing from the restore")
        elif table not in wanted:
            found.append(f"{table}: in the restore, not in the backup")
        elif wanted[table]["rows"] != restored[table]["rows"]:
            found.append(
                f"{table}: {wanted[table]['rows']} rows backed up, "
                f"{restored[table]['rows']} restored"
            )
        elif wanted[table]["digest"] != restored[table]["digest"]:
            found.append(f"{table}: same rows, different contents")
    return found
