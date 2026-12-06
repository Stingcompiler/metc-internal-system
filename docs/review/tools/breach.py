"""Tries to remove and to rewrite what the financial tables hold, by direct SQL, and says
what PostgreSQL itself let through.

    cd backend
    DATABASE_URL=postgres:///metc_review_e2e uv run python ../docs/review/tools/breach.py [app ...]

Every attempt runs inside a savepoint that is rolled back, and the whole run inside one
transaction that is rolled back at the end: nothing is written. Constraints are made
immediate, since Django declares its foreign keys deferred and a deferred refusal would
never be seen by a transaction that does not commit.

An accepted change is not yet a finding. Some columns are written by the commands (a
charge's paid amount, a permit's status); the reviewer reads the list and judges each.
"""

# ruff: noqa: T201, S608

import os
import sys
from collections import defaultdict
from pathlib import Path

import django

BACKEND = Path(__file__).resolve().parents[3] / "backend"
sys.path.insert(0, str(BACKEND))
os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings")
os.environ.setdefault("DJANGO_DEBUG", "1")
django.setup()

from django.db import connection, transaction  # noqa: E402

# The modules whose tables hold money. Others can be named on the command line instead.
FINANCIAL = ("fees", "payments", "permits", "treasury", "expenses")
APPS = tuple(sys.argv[1:]) or FINANCIAL
ROWS = 25


def tables(cursor) -> list[str]:
    cursor.execute("SELECT tablename FROM pg_tables WHERE schemaname = 'public' ORDER BY tablename")
    return [name for (name,) in cursor.fetchall() if name.split("_")[0] in APPS]


def columns(cursor, table: str) -> list[tuple[str, str]]:
    cursor.execute(
        "SELECT column_name, data_type FROM information_schema.columns"
        " WHERE table_schema = 'public' AND table_name = %s ORDER BY ordinal_position",
        [table],
    )
    return list(cursor.fetchall())


def references(cursor, table: str) -> dict[str, tuple[str, str]]:
    """Each foreign key column, with the table and column it points at."""
    cursor.execute(
        """
        SELECT a.attname, c.confrelid::regclass::text, f.attname
        FROM pg_constraint c
        JOIN pg_attribute a ON a.attrelid = c.conrelid AND a.attnum = c.conkey[1]
        JOIN pg_attribute f ON f.attrelid = c.confrelid AND f.attnum = c.confkey[1]
        WHERE c.contype = 'f' AND c.conrelid = %s::regclass
        """,
        [table],
    )
    return {column: (target, key) for column, target, key in cursor.fetchall()}


def sample(cursor, table: str) -> list[object]:
    """Up to ROWS ids, spread over the table."""
    cursor.execute(f'SELECT id FROM "{table}" ORDER BY id')
    ids = [pk for (pk,) in cursor.fetchall()]
    if len(ids) <= ROWS:
        return ids
    step = len(ids) / ROWS
    return [ids[int(index * step)] for index in range(ROWS)]


def other_values(cursor, table: str, column: str, kind: str, refs: dict) -> list[tuple[str, str]]:
    """SQL expressions that give the column a value it does not hold, each with its name."""
    quoted = f'"{column}"'
    if column in refs:
        target, key = refs[column]
        return [
            (
                "",
                f'(SELECT t."{key}" FROM {target} t'
                f' WHERE t."{key}" IS DISTINCT FROM "{table}".{quoted} ORDER BY 1 LIMIT 1)',
            )
        ]
    if kind in ("numeric", "integer", "bigint", "smallint"):
        return [(" بزيادة 1", f"{quoted} + 1"), (" بنقص 1", f"{quoted} - 1")]
    if kind in ("character varying", "text"):
        # To another value in use, as a status or a kind would be moved, and to a new text.
        return [
            (
                " إلى قيمة مستعملة",
                f'(SELECT o.{quoted} FROM "{table}" o'
                f' WHERE o.{quoted} IS DISTINCT FROM "{table}".{quoted} ORDER BY 1 LIMIT 1)',
            ),
            (" إلى نص جديد", f"left({quoted}, greatest(length({quoted}) - 1, 0)) || '~'"),
        ]
    if kind == "date":
        return [("", f"{quoted} - 1")]
    if kind.startswith("timestamp"):
        return [("", f"{quoted} - interval '1 day'")]
    if kind == "boolean":
        return [("", f"NOT {quoted}")]
    if kind == "uuid":
        return [("", "gen_random_uuid()")]
    if kind == "jsonb":
        return [("", """'{"changed": true}'::jsonb""")]
    return []


def attempt(cursor, sql: str, params: list[object]) -> str | None:
    """Run one change and undo it. The refusal, or None if the database took it."""
    cursor.execute("SAVEPOINT attempt")
    try:
        cursor.execute("SET CONSTRAINTS ALL IMMEDIATE")
        cursor.execute(sql, params)
        changed = cursor.rowcount
        cursor.execute("SET CONSTRAINTS ALL IMMEDIATE")
    except Exception as refusal:
        cursor.execute("ROLLBACK TO SAVEPOINT attempt")
        return str(refusal).splitlines()[0][:110]
    cursor.execute("ROLLBACK TO SAVEPOINT attempt")
    return None if changed else "no row changed (the value was empty, or there is no other)"


def main() -> None:
    print("| الجدول | الصفوف | المحاولة | جُرّبت | قُبلت | مثال الرفض |")
    print("|---|---|---|---|---|---|")
    taken: dict[str, list[str]] = defaultdict(list)
    with transaction.atomic(), connection.cursor() as cursor:
        for table in tables(cursor):
            ids = sample(cursor, table)
            cursor.execute(f'SELECT count(*) FROM "{table}"')
            (total,) = cursor.fetchone()
            if not ids:
                print(f"| `{table}` | 0 | — | 0 | — | لا صفوف: لم يُجرَّب |")
                continue
            refs = references(cursor, table)
            names = ", ".join(f'"{name}"' for name, _ in columns(cursor, table) if name != "id")
            tries = [
                ("حذف", f'DELETE FROM "{table}" WHERE id = %s'),
                # The same document a second time, under a new id.
                (
                    "نسخ الصف",
                    f'INSERT INTO "{table}" ({names}) SELECT {names} FROM "{table}" WHERE id = %s',
                ),
            ]
            for column, kind in columns(cursor, table):
                for how, value in other_values(cursor, table, column, kind, refs):
                    tries.append(
                        (
                            f"تعديل `{column}`{how}",
                            f'UPDATE "{table}" SET "{column}" = {value}'
                            f' WHERE id = %s AND "{column}" IS NOT NULL',
                        )
                    )
            for label, sql in tries:
                accepted, tried, refusal = 0, 0, ""
                for pk in ids:
                    result = attempt(cursor, sql, [pk])
                    if result is not None and result.startswith("no row changed"):
                        continue
                    tried += 1
                    if result is None:
                        accepted += 1
                    else:
                        refusal = result
                if accepted:
                    taken[table].append(label)
                print(f"| `{table}` | {total} | {label} | {tried} | {accepted} | {refusal} |")
        transaction.set_rollback(True)
    print()
    print("## ما قبلته القاعدة")
    print()
    for table, labels in taken.items():
        print(f"- `{table}`: {'، '.join(labels)}")


if __name__ == "__main__":
    main()
