"""What each office reads of the college's work: queries only, nothing is written.

Every report reads through the owning module's own scope, so an office counts only what
it may open, and each number leads to the documents that make it up.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from datetime import date, datetime
from typing import Any

from django.db.models import Count, Min, Q

from apps.certificates import services as certificates
from apps.certificates.models import CertificateRequest, Office
from apps.identity.models import User


@dataclass(frozen=True)
class StatusCount:
    """How many requests stand in one status, who they wait on, and since when the oldest."""

    status: str
    status_label: str
    waits_on: str
    waits_on_label: str
    count: int
    oldest_since: datetime | None


def certificate_tracking(
    user: User, *, kind_id: int | None = None, department_id: int | None = None
) -> list[StatusCount]:
    """Every status of the path, in its order, with the requests the user reads in it."""
    requests = certificates.requests_for(user)
    if kind_id is not None:
        requests = requests.filter(kind_id=kind_id)
    if department_id is not None:
        requests = requests.filter(enrollment__program__department_id=department_id)
    counted = {
        row["status"]: row
        for row in requests.order_by()
        .values("status")
        .annotate(count=Count("id"), oldest_since=Min("waiting_since"))
    }
    rows = []
    for status in CertificateRequest.Status:
        office = certificates.WAITS_ON[status] or ""
        found: Mapping[str, Any] = counted.get(status.value, {})
        rows.append(
            StatusCount(
                status=status.value,
                status_label=status.label,
                waits_on=office,
                waits_on_label=Office(office).label if office else "",
                count=found.get("count", 0),
                oldest_since=found.get("oldest_since"),
            )
        )
    return rows


Status = CertificateRequest.Status

#: The returns listed with their reasons: the latest this many, out of how many there were.
RETURNS_SHOWN = 200


@dataclass(frozen=True)
class DecisionCount:
    """How many requests of one kind, in one department, academic affairs decided each way."""

    kind: int
    kind_name: str
    department: int
    department_name: str
    eligible: int
    incomplete: int
    ineligible: int


@dataclass(frozen=True)
class Return:
    """A request academic affairs sent back to the registrar, with what it asked for and when."""

    request: int
    number: int
    name_ar: str
    kind_name: str
    department_name: str
    reason: str
    at: datetime
    status: str
    status_label: str


@dataclass(frozen=True)
class Decisions:
    counts: list[DecisionCount]
    returns: list[Return]
    returns_total: int


def academic_decisions(
    user: User,
    *,
    kind_id: int | None = None,
    department_id: int | None = None,
    since: date | None = None,
    until: date | None = None,
) -> Decisions:
    """Academic affairs' decisions on the requests the user reads, by kind and department.

    Each count is of requests, so it matches the list it opens: a request returned twice
    is one returned request. Every return is listed with its reason and day, the latest first.
    """
    requests = certificates.requests_for(user).order_by().values("pk")
    steps = certificates.academic_steps(since=since, until=until).filter(request__in=requests)
    if kind_id is not None:
        steps = steps.filter(request__kind_id=kind_id)
    if department_id is not None:
        steps = steps.filter(request__enrollment__program__department_id=department_id)

    def requests_decided(outcome: str) -> Count:
        return Count("request", distinct=True, filter=Q(to_status=certificates.OUTCOMES[outcome]))

    counts = [
        DecisionCount(
            kind=row["request__kind_id"],
            kind_name=row["request__kind__name"],
            department=row["request__enrollment__program__department_id"],
            department_name=row["request__enrollment__program__department__name"],
            eligible=row["eligible"],
            incomplete=row["incomplete"],
            ineligible=row["ineligible"],
        )
        for row in steps.values(
            "request__kind_id",
            "request__kind__name",
            "request__enrollment__program__department_id",
            "request__enrollment__program__department__name",
        )
        .annotate(
            eligible=requests_decided("eligible"),
            incomplete=requests_decided("incomplete"),
            ineligible=requests_decided("ineligible"),
        )
        .order_by("request__kind__name", "request__enrollment__program__department__name")
    ]

    returned = steps.filter(to_status=Status.RETURNED_TO_REGISTRAR)
    returns = [
        Return(
            request=step.request_id,
            number=step.request.number,
            name_ar=step.request.name_ar,
            kind_name=step.request.kind.name,
            department_name=step.request.enrollment.program.department.name,
            reason=step.reason,
            at=step.at,
            status=step.request.status,
            status_label=step.request.get_status_display(),
        )
        for step in returned.select_related(
            "request__kind", "request__enrollment__program__department"
        ).order_by("-at", "-id")[:RETURNS_SHOWN]
    ]
    return Decisions(counts=counts, returns=returns, returns_total=returned.count())
