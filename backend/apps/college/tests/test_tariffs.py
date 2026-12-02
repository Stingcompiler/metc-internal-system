"""The annual tuition of a program for the students admitted in one year."""

from decimal import Decimal
from typing import Any

import pytest
from django.db import IntegrityError, connection, transaction

from apps.audit.models import AuditEvent
from apps.college import services
from apps.college.models import AcademicYear, Program, ProgramTariff
from apps.college.tests.closing import as_closed
from apps.college.tests.conftest import TUITION
from apps.identity.models import User
from apps.kernel.errors import InvalidInput, InvalidState, NotAllowed
from conftest import ClientFor

TUITION_ROWS = [{"currency": "SDG", "amount": "600000.00"}, {"currency": "USD", "amount": "600.00"}]


def held(program: Program, cohort: AcademicYear) -> dict[str, Decimal]:
    return {
        tariff.currency_id: tariff.annual_amount
        for tariff in ProgramTariff.objects.filter(program=program, cohort_year=cohort)
    }


@pytest.mark.django_db
def test_the_chief_registrar_sets_the_tariff_in_both_currencies(
    chief: User, program: Program, year: AcademicYear
) -> None:
    tariffs = services.set_tariff(
        actor=chief, program_id=program.pk, cohort_year_id=year.pk, amounts=TUITION
    )

    assert [(tariff.currency_id, tariff.annual_amount) for tariff in tariffs] == [
        ("SDG", Decimal("600000.00")),
        ("USD", Decimal("600.00")),
    ]
    assert {tariff.set_by for tariff in tariffs} == {chief}
    event = AuditEvent.objects.get(action="college.tariff.set")
    assert event.data == {
        "cohort_year": "2026-2027",
        "before": {},
        "after": {"SDG": "600000.00", "USD": "600.00"},
    }


@pytest.mark.django_db
def test_a_department_registrar_cannot_set_a_tariff(
    registrar: User, program: Program, year: AcademicYear
) -> None:
    with pytest.raises(NotAllowed) as refusal:
        services.set_tariff(
            actor=registrar, program_id=program.pk, cohort_year_id=year.pk, amounts=TUITION
        )

    assert refusal.value.code == "ROLE_REQUIRED"
    assert not ProgramTariff.objects.exists()


@pytest.mark.django_db
def test_sending_the_same_tariff_twice_writes_it_once(
    chief: User, program: Program, year: AcademicYear
) -> None:
    first = services.set_tariff(
        actor=chief, program_id=program.pk, cohort_year_id=year.pk, amounts=TUITION
    )
    stamped = [tariff.set_at for tariff in first]

    again = services.set_tariff(
        actor=chief, program_id=program.pk, cohort_year_id=year.pk, amounts=TUITION
    )

    assert [tariff.pk for tariff in again] == [tariff.pk for tariff in first]
    assert [tariff.set_at for tariff in again] == stamped
    assert ProgramTariff.objects.count() == 2
    assert AuditEvent.objects.filter(action="college.tariff.set").count() == 1


@pytest.mark.django_db
def test_changing_a_tariff_replaces_the_value_and_the_audit_keeps_both(
    chief: User, program: Program, year: AcademicYear
) -> None:
    services.set_tariff(actor=chief, program_id=program.pk, cohort_year_id=year.pk, amounts=TUITION)
    raised = {"SDG": Decimal("700000.00"), "USD": Decimal("600.00")}

    services.set_tariff(actor=chief, program_id=program.pk, cohort_year_id=year.pk, amounts=raised)

    assert held(program, year) == raised
    assert ProgramTariff.objects.count() == 2
    last = AuditEvent.objects.filter(action="college.tariff.set").latest("id")
    assert last.data["before"] == {"SDG": "600000.00", "USD": "600.00"}
    assert last.data["after"] == {"SDG": "700000.00", "USD": "600.00"}


@pytest.mark.django_db
def test_each_cohort_has_its_own_tariff(chief: User, program: Program, year: AcademicYear) -> None:
    earlier = AcademicYear.objects.create(start_year=2025, opened_by=chief, **as_closed(chief))
    old = {"SDG": Decimal("400000.00"), "USD": Decimal("500.00")}

    services.set_tariff(actor=chief, program_id=program.pk, cohort_year_id=year.pk, amounts=TUITION)
    # Students admitted in a year that has since closed still need their tariff.
    services.set_tariff(actor=chief, program_id=program.pk, cohort_year_id=earlier.pk, amounts=old)

    assert held(program, year) == TUITION
    assert held(program, earlier) == old


@pytest.mark.django_db
@pytest.mark.parametrize(
    ("amounts", "code"),
    [
        ({"SDG": Decimal(600)}, "BOTH_CURRENCIES_REQUIRED"),
        ({"SDG": Decimal(600), "USD": Decimal(0)}, "AMOUNT_NOT_POSITIVE"),
        ({"SDG": Decimal(600), "USD": Decimal("0.001")}, "AMOUNT_TOO_PRECISE"),
        ({"SDG": Decimal("1e17"), "USD": Decimal(600)}, "AMOUNT_NOT_POSITIVE"),
    ],
)
def test_a_tariff_needs_two_positive_amounts_to_the_cent(
    chief: User, program: Program, year: AcademicYear, amounts: dict[str, Decimal], code: str
) -> None:
    with pytest.raises(InvalidInput) as refusal:
        services.set_tariff(
            actor=chief, program_id=program.pk, cohort_year_id=year.pk, amounts=amounts
        )

    assert refusal.value.code == code
    assert not ProgramTariff.objects.exists()


@pytest.mark.django_db
def test_an_odd_tuition_is_accepted_because_the_split_is_made_per_student(
    chief: User, program: Program, year: AcademicYear
) -> None:
    odd = {"SDG": Decimal("600000.01"), "USD": Decimal("599.99")}

    services.set_tariff(actor=chief, program_id=program.pk, cohort_year_id=year.pk, amounts=odd)

    assert held(program, year) == odd


@pytest.mark.django_db
def test_a_tariff_needs_an_active_program_and_a_year_that_exists(
    chief: User, program: Program, year: AcademicYear
) -> None:
    with pytest.raises(InvalidState) as no_year:
        services.set_tariff(
            actor=chief, program_id=program.pk, cohort_year_id=year.pk + 1000, amounts=TUITION
        )
    with pytest.raises(InvalidState) as no_program:
        services.set_tariff(
            actor=chief, program_id=program.pk + 1000, cohort_year_id=year.pk, amounts=TUITION
        )
    Program.objects.filter(pk=program.pk).update(is_active=False)
    with pytest.raises(InvalidState) as inactive:
        services.set_tariff(
            actor=chief, program_id=program.pk, cohort_year_id=year.pk, amounts=TUITION
        )

    assert (no_year.value.code, no_program.value.code, inactive.value.code) == (
        "YEAR_NOT_FOUND",
        "PROGRAM_NOT_FOUND",
        "PROGRAM_INACTIVE",
    )
    assert not ProgramTariff.objects.exists()


# The table refuses these even when the command is bypassed.


def tariff(program: Program, year: AcademicYear, **changes: Any) -> ProgramTariff:
    values: dict[str, Any] = {
        "program": program,
        "cohort_year": year,
        "currency_id": "SDG",
        "annual_amount": Decimal("600.00"),
        "set_by": year.opened_by,
    }
    created = ProgramTariff.objects.create(**{**values, **changes})
    # A foreign key is checked when the transaction ends; ask for it now.
    connection.check_constraints()
    return created


@pytest.mark.django_db
@pytest.mark.parametrize(
    "changes",
    [
        {"annual_amount": Decimal("0.00")},
        {"annual_amount": Decimal("-1.00")},
        {"currency_id": "EUR"},
    ],
    ids=["zero", "negative", "unknown currency"],
)
def test_the_table_refuses_a_tariff_that_cannot_stand(
    program: Program, year: AcademicYear, changes: dict[str, Any]
) -> None:
    with pytest.raises(IntegrityError), transaction.atomic():
        tariff(program, year, **changes)


@pytest.mark.django_db
def test_the_table_refuses_a_second_tariff_for_the_same_cohort_and_currency(
    program: Program, year: AcademicYear
) -> None:
    tariff(program, year)

    with pytest.raises(IntegrityError), transaction.atomic():
        tariff(program, year, annual_amount=Decimal("700.00"))


# Over HTTP.


@pytest.mark.django_db
def test_the_api_sets_a_tariff_and_lists_it_with_amounts_as_text(
    client_for: ClientFor, chief: User, program: Program, year: AcademicYear
) -> None:
    client = client_for(chief)
    path = f"/api/v1/college/programs/{program.pk}/tariffs/"

    changed = client.post(path, {"cohort_year_id": year.pk, "amounts": TUITION_ROWS}, format="json")
    listed = client.get(path).json()

    assert changed.status_code == 200, changed.content
    assert listed == changed.json()
    assert [(row["currency"], row["annual_amount"]) for row in listed] == [
        ("SDG", "600000.00"),
        ("USD", "600.00"),
    ]
    assert listed[0]["cohort_year"] == {
        "id": year.pk,
        "start_year": 2026,
        "name": "2026-2027",
        "status": "open",
    }
    assert listed[0]["set_by"] == {"id": chief.pk, "full_name": chief.full_name}


@pytest.mark.django_db
def test_the_api_refuses_a_tariff_sent_as_a_number(
    client_for: ClientFor, chief: User, program: Program, year: AcademicYear
) -> None:
    amounts = [{"currency": "SDG", "amount": 600000.0}, {"currency": "USD", "amount": "600.00"}]

    response = client_for(chief).post(
        f"/api/v1/college/programs/{program.pk}/tariffs/",
        {"cohort_year_id": year.pk, "amounts": amounts},
        format="json",
    )

    assert response.status_code == 400
    assert not ProgramTariff.objects.exists()
