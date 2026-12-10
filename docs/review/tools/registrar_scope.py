"""What a department registrar and the chief registrar are shown, route by route.

The scope sweep (scope.py) asks whether another department's students show. This asks what
kind of data shows: every GET in the contract is called as the IT department registrar, the
chief registrar and the finance manager (the control), and each 200 answer is read for money
fields, for the names of people who work only in finance, and for other departments' names.

Then one experiment on the registry audit log: inside a transaction that is rolled back, the
seeded accountant is given a department registrar's role from before the first event, and the
chief registrar's log is searched for the accountant's name before and after.

    createdb -T metc_review_reg_load metc_review_reg_probe
    cd backend && DJANGO_DEBUG=1 DATABASE_URL=postgres:///metc_review_reg_probe \
        uv run python ../docs/review/tools/registrar_scope.py

Read only: the one write is undone. Refuses a database whose name has no "review" in it.
"""

import datetime
import os
import re
import sys
from collections import Counter
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / "backend"))

if "review" not in os.environ.get("DATABASE_URL", ""):
    sys.stderr.write("DATABASE_URL must name a review scratch copy.\n")
    raise SystemExit(2)

os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings")
os.environ.setdefault("DJANGO_DEBUG", "1")

import django  # noqa: E402

django.setup()

import yaml  # noqa: E402
from django.db import transaction  # noqa: E402
from rest_framework.test import APIClient  # noqa: E402

from apps.access.models import Role, RoleAssignment  # noqa: E402
from apps.audit.models import AuditEvent  # noqa: E402
from apps.certificates.models import CertificateRequest  # noqa: E402
from apps.college.models import AcademicYear, Department, Program, Term  # noqa: E402
from apps.identity.models import User  # noqa: E402
from apps.imports.models import ImportBatch  # noqa: E402
from apps.permits.models import Permit  # noqa: E402
from apps.students.models import Enrollment, Student  # noqa: E402

MONEY = re.compile(
    r"(amount|owed|paid|credit|balance|total|fee|tuition|discount|dues|remaining|collected)",
    re.I,
)
FINANCE = (Role.FINANCE_MANAGER, Role.ACCOUNTANT, Role.TREASURY_OPERATOR)
REGISTRY = (Role.REGISTRAR, Role.CHIEF_REGISTRAR)

registrar = User.objects.get(email="registrar.it@demo.metc")
chief = User.objects.get(email="chief@demo.metc")
manager = User.objects.get(email="finance@demo.metc")
accountant = User.objects.get(email="accountant@demo.metc")

own = set(
    RoleAssignment.objects.active()
    .filter(user=registrar, role=Role.REGISTRAR)
    .values_list("department_id", flat=True)
)
others = Department.objects.exclude(pk__in=own)
other_words = {d.name for d in others} | {d.code for d in others}
finance_only = set(
    User.objects.filter(role_assignments__role__in=FINANCE).values_list("full_name", flat=True)
) - set(
    User.objects.filter(role_assignments__role__in=REGISTRY).values_list("full_name", flat=True)
)

mine = Enrollment.objects.filter(program__department_id__in=own)
RECORDS: list[tuple[str, Any]] = [
    ("/students/enrollments/", mine),
    ("/fees/enrollments/", mine),
    ("/students/", Student.objects.filter(pk__in=mine.values("student_id"))),
    ("/permits/batches/", None),
    ("/permits/", Permit.objects.filter(enrollment__in=mine)),
    ("/certificates/requests/", CertificateRequest.objects.filter(enrollment__in=mine)),
    ("/college/years/", AcademicYear.objects.all()),
    ("/college/terms/", Term.objects.all()),
    ("/college/programs/", Program.objects.filter(department_id__in=own)),
    ("/college/departments/", Department.objects.filter(pk__in=own)),
    ("/imports/", ImportBatch.objects.all()),
]


def url_for(path: str) -> str | None:
    if "{" not in path:
        return path
    for prefix, rows in RECORDS:
        if f"/api/v1{prefix}" in path:
            row = rows.order_by("-pk").first() if rows is not None else None
            return re.sub(r"\{[^}]+\}", str(row.pk), path) if row else None
    return None


def read(body: Any, found: dict[str, set[str]]) -> None:
    if isinstance(body, dict):
        for key, value in body.items():
            if MONEY.search(str(key)) and not isinstance(value, (dict, list)):
                found["money"].add(str(key))
            read(value, found)
    elif isinstance(body, list):
        for value in body:
            read(value, found)
    elif isinstance(body, str):
        if body in finance_only:
            found["finance people"].add(body)
        if body in other_words:
            found["other departments"].add(body)


def call(user: User, url: str) -> str:
    client = APIClient(HTTP_HOST="localhost")
    client.force_authenticate(user)
    response = client.get(url)
    if response.status_code != 200 or "json" not in response.get("Content-Type", ""):
        return str(response.status_code)
    body = response.json()
    found: dict[str, set[str]] = {
        "money": set(),
        "finance people": set(),
        "other departments": set(),
    }
    read(body, found)
    rows = (
        body.get("count")
        if isinstance(body, dict)
        else len(body)
        if isinstance(body, list)
        else None
    )
    parts = [f"rows {rows}"] if rows is not None else []
    parts += [f"{what}: {', '.join(sorted(seen))}" for what, seen in found.items() if seen]
    return "200 " + "; ".join(parts)


def main() -> None:
    spec = yaml.safe_load((ROOT / "docs/openapi.yaml").read_text())
    print("# What the registrars are shown\n")
    print("| route | department registrar | chief registrar | finance manager |")
    print("|---|---|---|---|")
    for path in sorted(p for p, ops in spec["paths"].items() if "get" in ops):
        url = url_for(path)
        if url is None:
            continue
        answers = [call(user, url) for user in (registrar, chief, manager)]
        if answers[0].startswith("200") or answers[1].startswith("200"):
            print(f"| `GET {path}` | {' | '.join(answers)} |")

    print("\n# The registry audit log and a person who holds a finance role too\n")
    first = AuditEvent.objects.order_by("at").values_list("at", flat=True).first()
    client = APIClient(HTTP_HOST="localhost")
    client.force_authenticate(chief)
    url = "/api/v1/audit/registry/"
    with transaction.atomic():
        before = client.get(url, {"search": accountant.full_name}).json()
        RoleAssignment.objects.create(
            user=accountant,
            role=Role.REGISTRAR,
            department=Department.objects.get(code="BA"),
            starts_at=(first or datetime.datetime.now(datetime.UTC)) - datetime.timedelta(days=1),
        )
        after = client.get(url, {"search": accountant.full_name}).json()
        transaction.set_rollback(True)
    rows = after["results"]
    print(
        f"- the accountant's events in the chief registrar's log: {before['count']} before, "
        f"{after['count']} after"
    )
    print(f"- by action: {Counter(row['action'] for row in rows).most_common()}")
    for row in rows[:3]:
        print(f"- `{row['action']}`: {row['summary']}")


if __name__ == "__main__":
    main()
