"""The exam fee of a year: one amount in each currency, from a date onward."""

from datetime import date
from decimal import Decimal
from typing import Any

import pytest
from django.db import IntegrityError, connection, transaction

from apps.audit.models import AuditEvent
from apps.college import services
from apps.college.models import AcademicYear, FeeRate, FeeType
from apps.college.tests.closing import close_directly
from apps.college.tests.conftest import FEE
from apps.identity.models import User
from apps.kernel.errors import InvalidInput, InvalidState, NotAllowed
from conftest import ClientFor

EXAM = {"SDG": Decimal("25000.50"), "USD": Decimal("25.25")}
YEARS = "/api/v1/college/years/"


def set_fee(actor: User, year: AcademicYear, **changes: Any) -> AcademicYear:
    values: dict[str, Any] = {"amounts": EXAM}
    return services.set_exam_fee(actor=actor, year_id=year.pk, **{**values, **changes})


@pytest.mark.django_db
def test_the_fee_is_set_in_both_currencies(chief: User, year: AcademicYear) -> None:
    set_fee(chief, year, effective_from=date(2026, 8, 1))

    assert services.exam_fee(year, on=date(2026, 8, 1)) == EXAM
    rows = FeeRate.objects.filter(year=year)
    assert sorted(row.currency_id for row in rows) == ["SDG", "USD"]
    assert {(row.fee_type, row.timing, row.set_by) for row in rows} == {(FeeType.EXAM, "", chief)}
    event = AuditEvent.objects.get(action="college.exam_fee.set")
    assert (event.actor, event.object_id) == (chief, str(year.pk))
    assert event.summary == "حدّد رسوم الامتحانات للعام 2026-2027 اعتباراً من 2026-08-01"
    assert event.data == {
        "effective_from": "2026-08-01",
        "before": {},
        "after": {"SDG": "25000.50", "USD": "25.25"},
    }


@pytest.mark.django_db
def test_it_need_not_halve_evenly_as_the_registration_fee_must(
    chief: User, year: AcademicYear
) -> None:
    odd = {"SDG": Decimal("0.01"), "USD": Decimal("0.03")}

    set_fee(chief, year, amounts=odd)

    assert services.exam_fee(year) == odd


@pytest.mark.django_db
def test_a_year_without_one_has_none_and_the_other_fees_are_other_things(
    chief: User, year: AcademicYear
) -> None:
    services.set_registration_fee(
        actor=chief, year_id=year.pk, amounts=FEE, effective_from=date(2026, 8, 1)
    )

    assert services.exam_fee(year, on=date(2026, 8, 1)) == {}

    # The registration fee's date does not hold the exam fee back, nor the other way.
    set_fee(chief, year, effective_from=date(2026, 7, 1))
    assert services.registration_fee(year, on=date(2026, 8, 1)) == FEE
    assert services.exam_fee(year, on=date(2026, 8, 1)) == EXAM
    assert services.withdrawal_fee(year, on=date(2026, 8, 1)) == {}


@pytest.mark.django_db
def test_a_department_registrar_cannot_set_it(registrar: User, year: AcademicYear) -> None:
    with pytest.raises(NotAllowed) as refusal:
        set_fee(registrar, year)

    assert refusal.value.code == "ROLE_REQUIRED"
    assert not FeeRate.objects.filter(fee_type=FeeType.EXAM).exists()


@pytest.mark.django_db
def test_sending_the_same_fee_twice_writes_it_once(chief: User, year: AcademicYear) -> None:
    for _ in range(2):
        set_fee(chief, year, effective_from=date(2026, 8, 1))

    assert FeeRate.objects.filter(year=year, fee_type=FeeType.EXAM).count() == 2
    assert AuditEvent.objects.filter(action="college.exam_fee.set").count() == 1


@pytest.mark.django_db
def test_a_new_fee_applies_from_its_date_and_the_earlier_one_stays_on_record(
    chief: User, year: AcademicYear
) -> None:
    set_fee(chief, year, effective_from=date(2026, 8, 1))
    raised = {"SDG": Decimal("30000.00"), "USD": Decimal("25.25")}

    set_fee(chief, year, amounts=raised, effective_from=date(2026, 10, 1))

    assert services.exam_fee(year, on=date(2026, 7, 31)) == {}
    assert services.exam_fee(year, on=date(2026, 9, 30)) == EXAM
    assert services.exam_fee(year, on=date(2026, 10, 1)) == raised
    assert FeeRate.objects.filter(year=year, fee_type=FeeType.EXAM).count() == 4
    last = AuditEvent.objects.filter(action="college.exam_fee.set").latest("id")
    assert last.data["before"] == {"SDG": "25000.50", "USD": "25.25"}
    assert last.data["after"] == {"SDG": "30000.00", "USD": "25.25"}


@pytest.mark.django_db
def test_a_fee_corrected_on_its_own_date_keeps_its_rows_and_the_audit_keeps_the_old_value(
    chief: User, year: AcademicYear
) -> None:
    day = date(2026, 8, 1)
    set_fee(chief, year, effective_from=day)
    corrected = {"SDG": Decimal("20000.00"), "USD": Decimal("25.25")}

    set_fee(chief, year, amounts=corrected, effective_from=day)

    assert services.exam_fee(year, on=day) == corrected
    assert FeeRate.objects.filter(year=year, fee_type=FeeType.EXAM).count() == 2
    last = AuditEvent.objects.filter(action="college.exam_fee.set").latest("id")
    assert last.data["before"] == {"SDG": "25000.50", "USD": "25.25"}
    assert last.data["after"] == {"SDG": "20000.00", "USD": "25.25"}


@pytest.mark.django_db
def test_a_fee_cannot_be_dated_before_the_latest_one(chief: User, year: AcademicYear) -> None:
    set_fee(chief, year, effective_from=date(2026, 10, 1))

    with pytest.raises(InvalidInput) as refusal:
        set_fee(chief, year, amounts=FEE, effective_from=date(2026, 9, 30))

    assert refusal.value.code == "FEE_DATE_BEFORE_LATEST"
    assert refusal.value.state == {"latest": "2026-10-01"}
    assert FeeRate.objects.filter(year=year, fee_type=FeeType.EXAM).count() == 2


@pytest.mark.django_db
def test_the_registration_fee_date_does_not_bar_an_earlier_exam_fee(
    chief: User, year: AcademicYear
) -> None:
    services.set_registration_fee(
        actor=chief, year_id=year.pk, amounts=FEE, effective_from=date(2026, 12, 1)
    )

    set_fee(chief, year, effective_from=date(2026, 9, 1))

    assert services.exam_fee(year, on=date(2026, 9, 1)) == EXAM


@pytest.mark.django_db
def test_the_fee_of_a_closed_or_missing_year_cannot_be_set(chief: User, year: AcademicYear) -> None:
    close_directly(year.pk)

    with pytest.raises(InvalidState) as closed:
        set_fee(chief, year)
    with pytest.raises(InvalidState) as missing:
        services.set_exam_fee(actor=chief, year_id=year.pk + 1000, amounts=EXAM)

    assert (closed.value.code, missing.value.code) == ("YEAR_CLOSED", "YEAR_NOT_FOUND")
    assert not FeeRate.objects.filter(fee_type=FeeType.EXAM).exists()


@pytest.mark.django_db
@pytest.mark.parametrize(
    ("amounts", "code"),
    [
        ({"SDG": Decimal(100)}, "BOTH_CURRENCIES_REQUIRED"),
        ({"SDG": Decimal(100), "EUR": Decimal(1)}, "BOTH_CURRENCIES_REQUIRED"),
        ({"SDG": Decimal(0), "USD": Decimal(100)}, "AMOUNT_NOT_POSITIVE"),
        ({"SDG": Decimal(-1), "USD": Decimal(100)}, "AMOUNT_NOT_POSITIVE"),
        ({"SDG": Decimal("NaN"), "USD": Decimal(100)}, "AMOUNT_NOT_POSITIVE"),
        ({"SDG": Decimal("1.001"), "USD": Decimal(1)}, "AMOUNT_TOO_PRECISE"),
    ],
)
def test_a_fee_that_cannot_stand_is_refused_and_names_the_fee(
    chief: User, year: AcademicYear, amounts: dict[str, Decimal], code: str
) -> None:
    with pytest.raises(InvalidInput) as refusal:
        set_fee(chief, year, amounts=amounts)

    assert refusal.value.code == code
    assert "رسوم الامتحانات" in refusal.value.message
    assert not FeeRate.objects.filter(fee_type=FeeType.EXAM).exists()


# The table refuses these even when a command is bypassed.


def rate(year: AcademicYear, **changes: Any) -> FeeRate:
    values: dict[str, Any] = {
        "fee_type": FeeType.EXAM,
        "year": year,
        "currency_id": "SDG",
        "amount": Decimal("100.01"),
        "effective_from": date(2026, 8, 1),
        "set_by": year.opened_by,
    }
    created = FeeRate.objects.create(**{**values, **changes})
    connection.check_constraints()
    return created


@pytest.mark.django_db
def test_the_table_keeps_one_exam_fee_per_currency_and_date(year: AcademicYear) -> None:
    rate(year)

    with pytest.raises(IntegrityError), transaction.atomic():
        rate(year, amount=Decimal("5.00"))
    with pytest.raises(IntegrityError), transaction.atomic():
        rate(year, amount=Decimal(0), effective_from=date(2026, 9, 1))


# Over HTTP.


ROWS = [{"currency": "SDG", "amount": "25000.50"}, {"currency": "USD", "amount": "25.25"}]


@pytest.mark.django_db
def test_the_api_sets_the_fee_and_shows_it_with_the_year(
    client_for: ClientFor, chief: User, year: AcademicYear
) -> None:
    client = client_for(chief)
    unset = client.get(YEARS).json()[0]["exam_fee"]

    response = client.post(f"{YEARS}{year.pk}/exam-fee/", {"amounts": ROWS}, format="json")

    assert unset == []
    assert response.status_code == 200, response.content
    assert response.json()["exam_fee"] == ROWS
    assert client.get(YEARS).json() == [response.json()]


@pytest.mark.django_db
def test_the_api_refuses_a_currency_given_twice(
    client_for: ClientFor, chief: User, year: AcademicYear
) -> None:
    amounts = [*ROWS, {"currency": "usd", "amount": "1.00"}]

    response = client_for(chief).post(
        f"{YEARS}{year.pk}/exam-fee/", {"amounts": amounts}, format="json"
    )

    assert response.status_code == 400
    assert response.json()["field_errors"] == {"amounts": ["تكررت العملة USD."]}
    assert not FeeRate.objects.filter(fee_type=FeeType.EXAM).exists()


@pytest.mark.django_db
def test_the_api_answers_a_department_registrar_with_403(
    client_for: ClientFor, registrar: User, year: AcademicYear
) -> None:
    response = client_for(registrar).post(
        f"{YEARS}{year.pk}/exam-fee/", {"amounts": ROWS}, format="json"
    )

    assert response.status_code == 403
    assert response.json()["code"] == "ROLE_REQUIRED"
    assert not FeeRate.objects.filter(fee_type=FeeType.EXAM).exists()
