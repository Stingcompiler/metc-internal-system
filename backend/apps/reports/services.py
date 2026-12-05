"""What each office reads of the college's work: queries only, nothing is written.

Every report reads through the owning module's own scope, so an office counts only what
it may open, and each number leads to the documents that make it up.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from datetime import datetime
from typing import Any

from django.db.models import Count, Min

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
