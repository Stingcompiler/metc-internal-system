"""A start-up file posted, then posted again, and what it wrote set beside the file itself.

Phase 7 of docs/05-review-plan.md: "running the import again repeats nothing", and "the
differences report matches what was written". The file's own totals are read here with
openpyxl, apart from the import's reader, and set beside what the tables hold.

    cd backend && DJANGO_DEBUG=1 DATABASE_URL=postgres:///<a database named *_import> \
        uv run python ../docs/review/tools/import_twice.py <file.xlsx>

It writes: it posts the file. So it runs only on a database whose name ends in `_import`.
"""

import os
import sys
import uuid
from collections import Counter
from decimal import Decimal
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / "backend"))
os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings")
os.environ.setdefault("DJANGO_DEBUG", "1")

import django  # noqa: E402

django.setup()

from django.db import connection  # noqa: E402
from openpyxl import load_workbook  # noqa: E402

from apps.access.models import Role, RoleAssignment  # noqa: E402
from apps.identity.models import User  # noqa: E402
from apps.imports import services  # noqa: E402

if not connection.settings_dict["NAME"].endswith("_import"):
    sys.exit("This posts an import. Run it on a database whose name ends in _import.")


def holder(role: str) -> User:
    return (
        RoleAssignment.objects.filter(role=role, revoked_at__isnull=True)
        .order_by("pk")
        .first()
        .user  # type: ignore[union-attr]
    )


def counts() -> Counter[str]:
    """Rows in every table of the system, counted by the database."""
    found: Counter[str] = Counter()
    with connection.cursor() as cursor:
        cursor.execute(
            "select tablename from pg_tables where schemaname = 'public' order by tablename"
        )
        for (table,) in cursor.fetchall():
            cursor.execute(f'select count(*) from "{table}"')
            found[table] = cursor.fetchone()[0]
    return found


def number(value: object) -> Decimal:
    if value in (None, ""):
        return Decimal(0)
    return Decimal(str(value).replace(",", ""))


def file_totals(path: Path) -> tuple[int, Decimal, Decimal]:
    book = load_workbook(path, read_only=True)
    students = sum(1 for row in list(book["الطلاب"].iter_rows(values_only=True))[1:] if row[0])
    lines = list(book["المستحقات"].iter_rows(values_only=True))
    head = list(lines[0])
    due, paid = head.index("المستحق"), head.index("المسدد")
    owed = sum((number(row[due]) for row in lines[1:] if row[0]), Decimal(0))
    settled = sum((number(row[paid]) for row in lines[1:] if row[0]), Decimal(0))
    return students, owed, settled


def post(path: Path, chief: User, finance: User) -> services.Progress:
    batch = services.upload(
        actor=chief, file_name=path.name, content=path.read_bytes(), reference="مرجع اصطناعي"
    )
    print(f"  uploaded: {batch.status}")
    services.try_batch(actor=chief, batch_id=batch.pk)
    services.approve(actor=chief, batch_id=batch.pk, part="registry", attempt_key=str(uuid.uuid4()))
    services.approve(
        actor=finance, batch_id=batch.pk, part="finance", attempt_key=str(uuid.uuid4())
    )
    done = services.post_batch(actor=chief, batch_id=batch.pk)
    print(f"  posted: {done.status}")
    return services.progress(done)


def main() -> None:
    path = Path(sys.argv[1])
    chief, finance = holder(Role.CHIEF_REGISTRAR), holder(Role.FINANCE_MANAGER)
    students, owed, settled = file_totals(path)
    print(f"the file: {students} students, due {owed}, paid {settled}")

    before = counts()
    print("first posting")
    first = post(path, chief, finance)
    print(f"  {first}")
    after_first = counts()
    with connection.cursor() as cursor:
        cursor.execute(
            "select count(distinct e.student_id), coalesce(sum(c.original), 0),"
            " coalesce(sum(c.paid), 0) from imports_importedstudent i"
            " join students_enrollment e on e.id = i.enrollment_id"
            " left join fees_charge c on c.enrollment_id = e.id"
        )
        wrote = cursor.fetchone()
    print(f"the tables: {wrote[0]} students, due {wrote[1]}, paid {wrote[2]}")
    print(
        "file against tables:",
        "equal" if (students, owed, settled) == (wrote[0], wrote[1], wrote[2]) else "DIFFERENT",
    )

    print("second posting of the same file")
    second = post(path, chief, finance)
    print(f"  {second}")
    after_second = counts()
    grew = {
        table: after_second[table] - after_first[table]
        for table in after_second
        if after_second[table] != after_first[table]
    }
    print("tables that grew on the first posting:")
    for table in sorted(after_first):
        if after_first[table] != before[table]:
            print(f"  {table}: +{after_first[table] - before[table]}")
    print("tables that grew on the second posting:")
    for table, by in sorted(grew.items()):
        print(f"  {table}: +{by}")


if __name__ == "__main__":
    main()
