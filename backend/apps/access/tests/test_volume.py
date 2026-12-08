"""The college-size dataset `make seed` builds, and the timings `make measure` takes on it."""

from io import StringIO
from typing import Any

import pytest
from django.core.management import CommandError, call_command
from django.db import connection

from apps.access import seed, volume
from apps.fees.models import Charge
from apps.payments.models import Receipt
from apps.permits.models import Permit
from apps.students.models import Enrollment, StatusDecision, Student, TermRegistration


@pytest.fixture
def demo(settings: Any) -> None:
    settings.DEBUG = True
    seed.seed()


@pytest.mark.django_db
def test_students_are_made_through_the_offices_commands_and_half_are_collected(
    demo: None,
) -> None:
    filled = volume.fill(10)

    assert (filled.students, filled.permits, filled.receipts) == (10, 10, 5)
    assert Student.objects.count() == Enrollment.objects.count() == 10
    assert TermRegistration.objects.filter(semester_no=1).count() == 10
    # One in five pays in dollars, as a foreign certificate makes them.
    assert Enrollment.objects.filter(currency_id="USD").count() == 2
    collected = Permit.objects.filter(status=Permit.Status.COLLECTED)
    assert collected.count() == Receipt.objects.count() == 5
    # Each receipt settled what its permit asked, through the same commands as the counter.
    for permit in collected:
        assert Receipt.objects.get(permit=permit).total == permit.total
    for currency in ("SDG", "USD"):
        paid = sum(c.paid for c in Charge.objects.filter(currency_id=currency))
        taken = sum(r.total for r in Receipt.objects.filter(currency_id=currency))
        assert paid == taken


@pytest.mark.django_db
def test_some_students_freeze_withdraw_or_move_program_so_special_cases_are_measured_full(
    demo: None,
) -> None:
    filled = volume.fill(60)

    assert filled.frozen >= 1
    assert filled.withdrawn >= 1
    assert filled.transferred >= 1
    waiting = StatusDecision.objects.filter(state="awaiting_payment")
    assert waiting.filter(kind="freeze").count() == filled.frozen
    assert Enrollment.objects.filter(admin_status="withdrawn").count() == filled.withdrawn
    assert Enrollment.objects.filter(admin_status="transferred").count() == filled.transferred


@pytest.mark.django_db
def test_it_runs_on_a_fresh_seed_only_since_the_batch_is_issued_once(demo: None) -> None:
    volume.fill(2)

    with pytest.raises(CommandError, match="make seed"):
        call_command("seed_volume", students=2)


@pytest.mark.django_db
def test_it_refuses_outside_debug_mode(settings: Any) -> None:
    settings.DEBUG = False

    with pytest.raises(CommandError, match="DJANGO_DEBUG"):
        call_command("seed_volume", students=2)
    with pytest.raises(CommandError, match="DJANGO_DEBUG"):
        call_command("measure")


@pytest.mark.django_db
def test_every_request_measured_is_answered(demo: None) -> None:
    volume.fill(4)
    out = StringIO()

    call_command("measure", rounds=1, stdout=out)

    rows = [line for line in out.getvalue().splitlines() if line.count("|") == 4][1:]
    assert len(rows) == 13
    assert all(" | 200 | " in row for row in rows), rows


@pytest.mark.django_db
def test_measuring_leaves_the_connection_as_it_found_it(demo: None) -> None:
    volume.fill(1)
    connection.force_debug_cursor = False

    call_command("measure", rounds=1, stdout=StringIO())

    # Left on, it would log every later query and skew the query counts other tests take.
    assert connection.force_debug_cursor is False
