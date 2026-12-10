"""A closed year as the tests set one up, without going through the close command.

A closed year names its reference, who closed it and when (migration 0003),
so a test that only needs one closed sets all four together.
"""

from typing import Any

from django.utils import timezone

from apps.college.models import AcademicYear, Term
from apps.identity.models import User

REFERENCE = "محضر إقفال تجريبي"


def as_closed(by: User) -> dict[str, Any]:
    """The fields of a closed year, to create one with."""
    return {
        "status": AcademicYear.Status.CLOSED,
        "close_reference": REFERENCE,
        "closed_by": by,
        "closed_at": timezone.now(),
    }


def close_directly(year_id: int) -> None:
    """Mark an open year closed, as closed by whoever opened it."""
    year = AcademicYear.objects.get(pk=year_id)
    AcademicYear.objects.filter(pk=year_id).update(**as_closed(year.opened_by))


def closed_year(by: User, start_year: int) -> AcademicYear:
    """A year the college closed before the system, with its two terms."""
    year = AcademicYear.objects.create(start_year=start_year, opened_by=by, **as_closed(by))
    for half in Term.Half:
        Term.objects.create(year=year, half=half)
    return year
