"""A posted list, and what became of each of its lines, are kept as they were (L1-010).

The commands never change either again; the database refuses it too, as it refuses a
change to a closed year, so a direct query cannot make a list post twice or lose the
record of which list opened which file.
"""

from typing import Any

import pytest
from django.db import IntegrityError, connection, transaction

from apps.college.models import AcademicYear, Program, Term
from apps.identity.models import User
from apps.rosters import services
from apps.rosters.models import Roster
from apps.rosters.tests.conftest import upload


def refused(sql: str, *params: Any) -> bool:
    try:
        with transaction.atomic(), connection.cursor() as cursor:
            cursor.execute(sql, params)
    except IntegrityError:
        return True
    return False


@pytest.mark.django_db
def test_the_database_keeps_a_posted_list_and_the_outcome_of_each_line(
    registrar: User, program: Program, year: AcademicYear, first_term: Term
) -> None:
    roster = upload(registrar, program, year)
    posted = services.post_roster(actor=registrar, roster_id=roster.pk)
    assert posted.status == Roster.Status.POSTED
    line = roster.rows.order_by("row_no").first()
    assert line is not None

    assert refused(
        "UPDATE rosters_roster SET status = 'ready', posted_by_id = NULL, posted_at = NULL"
        " WHERE id = %s",
        roster.pk,
    )
    assert refused("UPDATE rosters_roster SET file_name = 'أخرى' WHERE id = %s", roster.pk)
    assert refused("DELETE FROM rosters_rosterrow WHERE id = %s", line.pk)
    assert refused(
        "UPDATE rosters_rosterrow SET outcome = '', student_id = NULL WHERE id = %s", line.pk
    )
    assert refused("DELETE FROM rosters_roster WHERE id = %s", roster.pk)


@pytest.mark.django_db
def test_a_list_not_yet_posted_still_changes_as_posting_goes(
    registrar: User, program: Program, year: AcademicYear, first_term: Term
) -> None:
    roster = upload(registrar, program, year)
    line = roster.rows.order_by("row_no").first()
    assert line is not None

    assert not refused("UPDATE rosters_rosterrow SET name_ar = name_ar WHERE id = %s", line.pk)
    assert not refused("UPDATE rosters_roster SET file_name = file_name WHERE id = %s", roster.pk)
