"""Call every operation as every department-bound role and look for another department's students.

Phase 4 of the review ("permissions and security"). The matrix test proves who may call a
route. This asks what the caller is then shown or allowed to reach:

1. **What is shown.** Every GET in the contract (docs/openapi.yaml) is called as each actor:
   plain, page after page, and again with each filter the contract declares pointed at the
   other department (its department, a program, an enrollment, a permit, a student's number
   or name in the search box). Every answer is read value by value for a student the actor
   has no part in: file number, identity document, Arabic and English name, and the ids of
   that student's file and enrollments.
2. **What is reached by number.** Every operation with an id in its path, reading or writing,
   is called with ids of the other department's records, with ids of the actor's own, and
   with an id that does not exist. A record outside the actor's departments must answer
   exactly as one that does not exist. A write is sent with an empty body inside a
   transaction that is rolled back, so nothing is kept even where one goes through.

    createdb -T metc_review_load metc_review_scope
    cd backend && DJANGO_DEBUG=1 DATABASE_URL=postgres:///metc_review_scope \
        uv run python ../docs/review/tools/scope.py

It adds two accounts to its database (an accountant of one department with no other role),
so it refuses a database whose name does not end in `_scope`. The API is called in-process,
as recompute.py calls it, without credentials. A college-wide role is run beside the bound
ones as the control: the same reading must find the students there, or it finds nothing.

The exit code is 1 if anything was shown or reached that should not be, 0 otherwise.
"""

import io
import json
import os
import sys
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / "backend"))

if not os.environ.get("DATABASE_URL"):
    sys.stderr.write("DATABASE_URL is required: name the scratch copy to sweep.\n")
    raise SystemExit(2)

os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings")
os.environ.setdefault("DJANGO_DEBUG", "1")

import django  # noqa: E402

django.setup()

import yaml  # noqa: E402
from django.db import connection, transaction  # noqa: E402
from django.utils import timezone  # noqa: E402
from rest_framework.test import APIClient  # noqa: E402

from apps.access.models import Role, RoleAssignment  # noqa: E402
from apps.certificates.models import CertificateRequest  # noqa: E402
from apps.college.models import AcademicYear, Department, Program  # noqa: E402
from apps.fees.models import Charge  # noqa: E402
from apps.identity.models import User  # noqa: E402
from apps.payments.models import EmergencyReceipt, Receipt  # noqa: E402
from apps.permits.models import Permit  # noqa: E402
from apps.students.models import (  # noqa: E402
    Enrollment,
    ExternalExaminee,
    StatusDecision,
    Student,
    TermRegistration,
)

MISSING = 987_654_321
BOUND_ROLES = (Role.REGISTRAR.value, Role.ACCOUNTANT.value)

# The records a path's id names, where they belong to a student. The first match wins.
RESOURCES: list[tuple[str, Any]] = [
    ("/certificates/requests/", CertificateRequest),
    ("/fees/enrollments/", Enrollment),
    ("/students/enrollments/", Enrollment),
    ("/fees/charges/", Charge),
    ("/payments/emergency-receipts/", EmergencyReceipt),
    ("/payments/permits/", Permit),
    ("/payments/receipts/", Receipt),
    ("/payments/registrations/", TermRegistration),
    ("/students/registrations/", TermRegistration),
    ("/students/decisions/", StatusDecision),
    ("/students/external-examinees/", ExternalExaminee),
    ("/permits/batches/", None),
    ("/permits/", Permit),
    ("/students/", Student),
]


def model_of(path: str) -> Any:
    for prefix, model in RESOURCES:
        if f"/api/v1{prefix}" in path:
            return model
    return None


@dataclass
class Actor:
    name: str
    user: User
    departments: set[int] | None
    """Departments of the actor's bound roles. None: the control, bound to none."""
    client: APIClient = field(init=False)
    foreign_students: set[int] = field(default_factory=set)
    foreign_enrollments: set[int] = field(default_factory=set)
    markers: dict[str, str] = field(default_factory=dict)

    def __post_init__(self) -> None:
        self.client = APIClient(HTTP_HOST="localhost")
        self.client.force_authenticate(self.user)

    def outside(self, model: Any) -> list[int]:
        """Ids of this kind of record that belong to no department of the actor."""
        if model is Student:
            return sorted(self.foreign_students)
        if model is Enrollment:
            return sorted(self.foreign_enrollments)
        return list(
            model.objects.filter(enrollment_id__in=self.foreign_enrollments)
            .order_by("pk")
            .values_list("pk", flat=True)
        )

    def inside(self, model: Any) -> list[int]:
        if model is Student:
            return list(
                Student.objects.exclude(pk__in=self.foreign_students)
                .order_by("pk")
                .values_list("pk", flat=True)
            )
        if model is Enrollment:
            return list(
                Enrollment.objects.exclude(pk__in=self.foreign_enrollments)
                .order_by("pk")
                .values_list("pk", flat=True)
            )
        return list(
            model.objects.exclude(enrollment_id__in=self.foreign_enrollments)
            .exclude(enrollment_id__isnull=True)
            .order_by("pk")
            .values_list("pk", flat=True)
        )


def learn(actor: Actor, everyone: bool = False) -> None:
    """Whose students the actor has no part in, and the words that would give them away."""
    mine = actor.departments or set()
    own = Enrollment.objects.filter(program__department_id__in=mine)
    foreign = Student.objects.exclude(pk__in=own.values("student_id"))
    if everyone:
        foreign = Student.objects.all()
        own = Enrollment.objects.none()
    actor.foreign_students = set(foreign.values_list("pk", flat=True))
    actor.foreign_enrollments = set(
        Enrollment.objects.exclude(pk__in=own.values("pk")).values_list("pk", flat=True)
    )
    for student in foreign:
        for what in ("system_no", "id_document_no", "name_ar", "name_en"):
            value = str(getattr(student, what) or "").strip()
            if len(value) >= 5:
                actor.markers[value] = f"{what} of student {student.pk}"


def bound_account(email: str, name: str, department: Department) -> User:
    """An accountant of one department who holds nothing else. The scratch copy only."""
    user, _ = User.objects.get_or_create(
        email=email, defaults={"full_name": name, "is_active": True}
    )
    if not RoleAssignment.objects.active().filter(user=user).exists():
        RoleAssignment.objects.create(
            user=user,
            role=Role.ACCOUNTANT.value,
            department=department,
            starts_at=timezone.now(),
        )
    return user


def seen_in(body: Any, actor: Actor) -> list[str]:
    """Every trace of a student outside the actor's departments in a parsed answer."""
    found: list[str] = []

    def walk(node: Any, key: str = "") -> None:
        if isinstance(node, dict):
            for name, value in node.items():
                walk(value, str(name))
        elif isinstance(node, list):
            for value in node:
                walk(value, key)
        elif isinstance(node, str):
            if node.strip() in actor.markers:
                found.append(actor.markers[node.strip()])
        elif isinstance(node, int) and not isinstance(node, bool):
            if key in ("enrollment_id", "enrollment") and node in actor.foreign_enrollments:
                found.append(f"enrollment {node}")
            if key in ("student_id", "student") and node in actor.foreign_students:
                found.append(f"student {node}")

    walk(body)
    return found


def parsed(response: Any) -> Any:
    kind = response.headers.get("Content-Type", "")
    if "json" in kind:
        try:
            return json.loads(response.content or b"null")
        except ValueError:
            return None
    if "spreadsheet" in kind:
        from openpyxl import load_workbook

        book = load_workbook(io.BytesIO(response.content), read_only=True)
        return [
            [str(cell) for cell in row if cell is not None]
            for sheet in book.worksheets
            for row in sheet.iter_rows(values_only=True)
        ]
    return response.content.decode("utf-8", "replace") if response.content else None


def signature(response: Any) -> tuple[int, str]:
    body = parsed(response)
    code = body.get("code", "") if isinstance(body, dict) else ""
    return response.status_code, str(code)


@dataclass
class Sweep:
    operations: list[tuple[str, str, dict[str, Any]]]
    shown: list[str] = field(default_factory=list)
    reached: list[str] = field(default_factory=list)
    calls: Counter[tuple[str, int]] = field(default_factory=Counter)
    hits: dict[str, Counter[str]] = field(default_factory=lambda: defaultdict(Counter))
    unread: Counter[str] = field(default_factory=Counter)
    not_students: set[str] = field(default_factory=set)

    def get(self, actor: Actor, path: str, params: dict[str, Any], label: str) -> Any:
        response = actor.client.get(path, params)
        self.calls[actor.name, response.status_code] += 1
        if response.status_code != 200:
            return None
        body = parsed(response)
        if isinstance(body, str):
            self.unread[label] += 1
            for marker, what in actor.markers.items():
                if marker in body:
                    self.note(actor, label, params, [what])
            return body
        traces = seen_in(body, actor)
        if traces:
            self.note(actor, label, params, traces)
        return body

    def note(self, actor: Actor, label: str, params: dict[str, Any], traces: list[str]) -> None:
        self.hits[actor.name][label] += len(traces)
        if actor.departments is not None:
            asked = "&".join(f"{k}={v}" for k, v in params.items() if k not in ("limit", "offset"))
            self.shown.append(
                f"{actor.name}: {label}{'?' + asked if asked else ''} shows "
                f"{len(traces)} traces, first: {traces[0]}"
            )

    def pages(self, actor: Actor, path: str, params: dict[str, Any], label: str) -> None:
        offset = 0
        while offset < 20_000:
            body = self.get(actor, path, {**params, "limit": 200, "offset": offset}, label)
            if not isinstance(body, dict) or not body.get("next"):
                return
            offset += 200

    def lists(self, actor: Actor, away: dict[str, list[Any]]) -> None:
        for method, path, operation in self.operations:
            if method != "get" or "{" in path:
                continue
            declared = {
                p["name"]: p for p in operation.get("parameters", []) if p["in"] == "query"
            }
            base: dict[str, Any] = {}
            for name, parameter in declared.items():
                if parameter.get("required"):
                    base[name] = away["required"].get(name, 1)  # type: ignore[attr-defined]
            label = f"GET {path}"
            self.pages(actor, path, base, label)
            for name in declared:
                for value in away.get(name, []):
                    self.pages(actor, path, {**base, name: value}, label)

    def by_number(self, actor: Actor) -> None:
        for method, path, _operation in self.operations:
            if "{id}" not in path:
                continue
            model = model_of(path)
            label = f"{method.upper()} {path}"
            if model is None:
                self.not_students.add(label)
                continue
            outside, inside = actor.outside(model)[:25], actor.inside(model)[:5]
            missing = self.call(actor, method, path.replace("{id}", str(MISSING)), label)
            for number in outside:
                answer = self.call(actor, method, path.replace("{id}", str(number)), label)
                if answer != missing and actor.departments is not None:
                    self.reached.append(
                        f"{actor.name}: {label} with {model.__name__} {number} of another "
                        f"department answers {answer}, and {missing} for one that does not exist"
                    )
            for number in inside:
                self.call(actor, method, path.replace("{id}", str(number)), label)

    def call(self, actor: Actor, method: str, path: str, label: str) -> tuple[int, str]:
        if method == "get":
            response = actor.client.get(path)
            if response.status_code == 200:
                traces = seen_in(parsed(response), actor)
                if traces:
                    self.note(actor, label, {}, traces)
        else:
            with transaction.atomic():
                response = actor.client.generic(
                    method.upper(), path, data="{}", content_type="application/json"
                )
                transaction.set_rollback(True)
        self.calls[actor.name, response.status_code] += 1
        return signature(response)


def main() -> None:
    database = str(connection.settings_dict["NAME"])
    if not database.endswith("_scope"):
        sys.stderr.write(f"Refused: this adds accounts, and «{database}» is not named *_scope.\n")
        raise SystemExit(2)
    contract = yaml.safe_load((ROOT / "docs" / "openapi.yaml").read_text())
    operations = [
        (method, path, operation)
        for path, methods in sorted(contract["paths"].items())
        for method, operation in methods.items()
        if method in ("get", "post", "put", "patch", "delete")
    ]
    sweep = Sweep(operations)

    departments = {d.code: d for d in Department.objects.all()}
    actors: list[Actor] = []
    for user in User.objects.filter(is_active=True).order_by("email"):
        bound = set(
            RoleAssignment.objects.active()
            .filter(user=user, role__in=BOUND_ROLES)
            .values_list("department_id", flat=True)
        )
        if bound and None not in bound:
            actors.append(Actor(user.email.split("@")[0], user, bound))
    for code, department in sorted(departments.items()):
        user = bound_account(
            f"scope.accountant.{code.lower()}@demo.metc", f"محاسب {code} وحده", department
        )
        actors.append(Actor(f"accountant.{code.lower()}.only", user, {department.pk}))
    nobody = User.objects.filter(email="newcomer@demo.metc").first()
    if nobody is not None:
        actors.append(Actor("newcomer (no role)", nobody, set()))
    control = Actor("chief (control)", User.objects.get(email="chief@demo.metc"), None)

    year = AcademicYear.objects.filter(status="open").order_by("pk").first()
    required = {"year": year.pk if year else 1, "semester_no": 1, "currency": "SDG", "stage": ""}
    for actor in [*actors, control]:
        learn(actor, everyone=actor.departments is None)
        mine = actor.departments or set()
        other = Department.objects.exclude(pk__in=mine).order_by("pk")
        if actor.departments is None:
            other = Department.objects.order_by("pk")
        students = list(Student.objects.filter(pk__in=actor.foreign_students).order_by("pk")[:3])
        words = [s.system_no for s in students] + [s.name_ar for s in students[:1]]
        away: dict[str, Any] = {
            "required": required,
            "department": list(other.values_list("pk", flat=True)),
            "program": list(
                Program.objects.filter(department__in=other).values_list("pk", flat=True)[:3]
            ),
            "enrollment": sorted(actor.foreign_enrollments)[:3],
            "permit": actor.outside(Permit)[:3],
            "q": words,
            "search": words,
        }
        sweep.lists(actor, away)
        sweep.by_number(actor)

    print(f"# Scope sweep: database {database}, {len(operations)} operations in the contract\n")
    print("| actor | departments | students outside | calls | by status | traces shown |")
    print("|---|---|---|---|---|---|")
    for actor in [*actors, control]:
        statuses = {s: n for (name, s), n in sorted(sweep.calls.items()) if name == actor.name}
        codes = ", ".join(
            Department.objects.filter(pk__in=actor.departments or []).values_list("code", flat=True)
        )
        print(
            f"| {actor.name} | {codes or '—'} | {len(actor.foreign_students)} | "
            f"{sum(statuses.values())} | {statuses} | {sum(sweep.hits[actor.name].values())} |"
        )
    print("\n## The control: where a college-wide role is shown students\n")
    for label, count in sorted(sweep.hits[control.name].items()):
        print(f"- {label}: {count}")
    print(f"\n## Shown to an actor outside its departments: {len(sweep.shown)}\n")
    for line in sweep.shown[:60]:
        print(f"- {line}")
    print(f"\n## Reached by number outside its departments: {len(sweep.reached)}\n")
    grouped: Counter[str] = Counter(line.split(" with ")[0] for line in sweep.reached)
    for line, count in sorted(grouped.items()):
        example = next(r for r in sweep.reached if r.startswith(line))
        print(f"- {count} × {example}")
    print("\n## Paths with an id that name no student record (not swept by number)\n")
    for label in sorted(sweep.not_students):
        print(f"- {label}")
    if sweep.unread:
        print("\n## Answers that are not JSON or a workbook (searched as text)\n")
        for label, count in sorted(sweep.unread.items()):
            print(f"- {label}: {count}")
    raise SystemExit(1 if sweep.shown or sweep.reached else 0)


if __name__ == "__main__":
    main()
