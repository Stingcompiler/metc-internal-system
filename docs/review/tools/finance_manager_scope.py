"""What the finance manager is shown, route by route, against the plan's list for each office.

Every GET in the contract is called as the seeded finance manager. Each route under
/reports/ is put beside the office the plan (§7) names it for. Then the finance audit log:
what its events are, and, inside a transaction that is rolled back, what reaches it when
the IT department registrar is also given an accountant's role from before the first event.

    createdb -T metc_review_reg_load metc_review_reg_probe
    cd backend && DJANGO_DEBUG=1 DATABASE_URL=postgres:///metc_review_reg_probe \
        uv run python ../docs/review/tools/finance_manager_scope.py

Read only: the one write is undone. Refuses a database whose name has no "review" in it.
"""

import datetime
import os
import re
import sys
from collections import Counter
from pathlib import Path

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

from apps.access import policy  # noqa: E402
from apps.access.models import Role, RoleAssignment  # noqa: E402
from apps.audit.models import AuditEvent  # noqa: E402
from apps.college.models import Department  # noqa: E402
from apps.identity.models import User  # noqa: E402

# The plan, §7: which office each report is asked for. A route not here is a drill-down of
# the report it opens from, and goes with it.
PLAN_OFFICE = {
    "students": "registry",
    "moves": "registry",
    "status-changes": "registry",
    "awaiting-payment": "registry",
    "permits": "registry",
    "pending-documents": "registry",
    "graduates": "registry",
    "certificates": "registry (every office follows the request)",
    "certificate-decisions": "academic affairs",
    "discount-delegations": "academic affairs",
    "collection": "finance",
    "cash-counts": "finance",
    "transfers": "finance",
    "unsettled-receipts": "finance",
    "budget": "finance",
    "clearance": "finance",
    "instalments": "finance",
    "arrears": "finance",
    "credits": "finance",
}

manager = User.objects.get(email="finance@demo.metc")
registrar = User.objects.get(email="registrar.it@demo.metc")


def client_for(user: User) -> APIClient:
    client = APIClient(HTTP_HOST="localhost")
    client.force_authenticate(user)
    return client


def main() -> None:
    spec = yaml.safe_load((ROOT / "docs/openapi.yaml").read_text())
    client = client_for(manager)
    answered: Counter[int] = Counter()
    reports: list[tuple[str, str, int]] = []
    for path in sorted(p for p, ops in spec["paths"].items() if "get" in ops):
        if "{" in path:
            continue
        status = client.get(path).status_code
        answered[status] += 1
        found = re.match(r"/api/v1/reports/([a-z-]+)/", path)
        if found:
            reports.append((path, PLAN_OFFICE.get(found.group(1), "?"), status))
    print("# The finance manager's reports beside the plan\n")
    print(f"GET routes without an id, by answer: {dict(answered)}\n")
    print("| route | the plan asks it of | answer |")
    print("|---|---|---|")
    for path, office, status in reports:
        print(f"| `GET {path}` | {office} | {status} |")

    print("\n# The finance audit log\n")
    log = policy.finance_audit_for(manager)
    print(f"- events: {log.count()}")
    print(f"- by action: {Counter('.'.join(e.action.split('.')[:2]) for e in log).most_common()}")
    first = AuditEvent.objects.order_by("at").values_list("at", flat=True).first()
    start = (first or datetime.datetime.now(datetime.UTC)) - datetime.timedelta(days=1)
    with transaction.atomic():
        before = log.filter(actor=registrar).count()
        RoleAssignment.objects.create(
            user=registrar,
            role=Role.ACCOUNTANT,
            department=Department.objects.get(code="IT"),
            starts_at=start,
        )
        reached = policy.finance_audit_for(manager).filter(actor=registrar)
        after = reached.count()
        kinds = Counter(".".join(e.action.split(".")[:2]) for e in reached).most_common(8)
        sample = [(e.action, e.summary) for e in reached[:3]]
        page = client.get("/api/v1/audit/finance/", {"search": registrar.full_name}).json()
        transaction.set_rollback(True)
    print(
        f"- the IT registrar's events in the finance log: {before} before, {after} after "
        f"(the route answers count {page['count']})"
    )
    print(f"- by action: {kinds}")
    for action, summary in sample:
        print(f"- `{action}`: {summary}")


if __name__ == "__main__":
    main()
