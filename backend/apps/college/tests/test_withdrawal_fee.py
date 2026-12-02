"""The flat withdrawal fee of a year: one amount before the term's cutoff, one after."""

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

BEFORE = {"SDG": Decimal("50000.00"), "USD": Decimal("50.00")}
AFTER = {"SDG": Decimal("150000.50"), "USD": Decimal("150.25")}
YEARS = "/api/v1/college/years/"


def set_fee(actor: User, year: AcademicYear, **changes: Any) -> AcademicYear:
    values: dict[str, Any] = {"before": BEFORE, "after": AFTER}
    return services.set_withdrawal_fee(actor=actor, year_id=year.pk, **{**values, **changes})


@pytest.mark.django_db
def test_the_fee_is_set_before_and_after_the_cutoff_in_both_currencies(
    chief: User, year: AcademicYear
) -> None:
    set_fee(chief, year, effective_from=date(2026, 8, 1))

    assert services.withdrawal_fee(year, on=date(2026, 8, 1)) == {"before": BEFORE, "after": AFTER}
    rows = FeeRate.objects.filter(year=year)
    assert sorted((row.timing, row.currency_id) for row in rows) == [
        ("after", "SDG"),
        ("after", "USD"),
        ("before", "SDG"),
        ("before", "USD"),
    ]
    assert {(row.fee_type, row.set_by) for row in rows} == {(FeeType.WITHDRAWAL, chief)}
    event = AuditEvent.objects.get(action="college.withdrawal_fee.set")
    assert (event.actor, event.object_id) == (chief, str(year.pk))
    assert event.data == {
        "effective_from": "2026-08-01",
        "before": {},
        "after": {
            "before": {"SDG": "50000.00", "USD": "50.00"},
            "after": {"SDG": "150000.50", "USD": "150.25"},
        },
    }


@pytest.mark.django_db
def test_a_year_without_one_has_none_and_the_registration_fee_is_another_thing(
    chief: User, year: AcademicYear
) -> None:
    services.set_registration_fee(
        actor=chief, year_id=year.pk, amounts=FEE, effective_from=date(2026, 8, 1)
    )

    assert services.withdrawal_fee(year, on=date(2026, 8, 1)) == {}

    # The registration fee's date does not hold the withdrawal fee back, nor the other way.
    set_fee(chief, year, effective_from=date(2026, 7, 1))
    assert services.registration_fee(year, on=date(2026, 8, 1)) == FEE
    assert services.withdrawal_fee(year, on=date(2026, 8, 1)) == {"before": BEFORE, "after": AFTER}


@pytest.mark.django_db
def test_a_department_registrar_cannot_set_it(registrar: User, year: AcademicYear) -> None:
    with pytest.raises(NotAllowed) as refusal:
        set_fee(registrar, year)

    assert refusal.value.code == "ROLE_REQUIRED"
    assert not FeeRate.objects.exists()


@pytest.mark.django_db
def test_sending_the_same_fee_twice_writes_it_once(chief: User, year: AcademicYear) -> None:
    for _ in range(2):
        set_fee(chief, year, effective_from=date(2026, 8, 1))

    assert FeeRate.objects.filter(year=year).count() == 4
    assert AuditEvent.objects.filter(action="college.withdrawal_fee.set").count() == 1


@pytest.mark.django_db
def test_a_new_fee_applies_from_its_date_and_the_earlier_one_stays_on_record(
    chief: User, year: AcademicYear
) -> None:
    set_fee(chief, year, effective_from=date(2026, 8, 1))
    raised = {"SDG": Decimal("200000.00"), "USD": Decimal("200.00")}

    set_fee(chief, year, after=raised, effective_from=date(2026, 10, 1))

    assert services.withdrawal_fee(year, on=date(2026, 7, 31)) == {}
    assert services.withdrawal_fee(year, on=date(2026, 9, 30)) == {"before": BEFORE, "after": AFTER}
    assert services.withdrawal_fee(year, on=date(2026, 10, 1)) == {
        "before": BEFORE,
        "after": raised,
    }
    assert FeeRate.objects.filter(year=year).count() == 8
    last = AuditEvent.objects.filter(action="college.withdrawal_fee.set").latest("id")
    assert last.data["before"] == {
        "before": {"SDG": "50000.00", "USD": "50.00"},
        "after": {"SDG": "150000.50", "USD": "150.25"},
    }
    assert last.data["after"]["after"] == {"SDG": "200000.00", "USD": "200.00"}


@pytest.mark.django_db
def test_a_fee_corrected_on_its_own_date_keeps_its_rows_and_the_audit_keeps_the_old_value(
    chief: User, year: AcademicYear
) -> None:
    day = date(2026, 8, 1)
    set_fee(chief, year, effective_from=day)
    corrected = {"SDG": Decimal("45000.00"), "USD": Decimal("50.00")}

    set_fee(chief, year, before=corrected, effective_from=day)

    assert services.withdrawal_fee(year, on=day) == {"before": corrected, "after": AFTER}
    assert FeeRate.objects.filter(year=year).count() == 4
    last = AuditEvent.objects.filter(action="college.withdrawal_fee.set").latest("id")
    assert last.data["before"]["before"] == {"SDG": "50000.00", "USD": "50.00"}
    assert last.data["after"]["before"] == {"SDG": "45000.00", "USD": "50.00"}


@pytest.mark.django_db
def test_a_fee_cannot_be_dated_before_the_latest_one(chief: User, year: AcademicYear) -> None:
    set_fee(chief, year, effective_from=date(2026, 10, 1))

    with pytest.raises(InvalidInput) as refusal:
        set_fee(chief, year, before=AFTER, effective_from=date(2026, 9, 30))

    assert refusal.value.code == "FEE_DATE_BEFORE_LATEST"
    assert refusal.value.state == {"latest": "2026-10-01"}
    assert FeeRate.objects.filter(year=year).count() == 4


@pytest.mark.django_db
def test_the_fee_of_a_closed_or_missing_year_cannot_be_set(chief: User, year: AcademicYear) -> None:
    close_directly(year.pk)

    with pytest.raises(InvalidState) as closed:
        set_fee(chief, year)
    with pytest.raises(InvalidState) as missing:
        services.set_withdrawal_fee(actor=chief, year_id=year.pk + 1000, before=BEFORE, after=AFTER)

    assert (closed.value.code, missing.value.code) == ("YEAR_CLOSED", "YEAR_NOT_FOUND")
    assert not FeeRate.objects.exists()


@pytest.mark.django_db
@pytest.mark.parametrize(
    ("changes", "code", "what"),
    [
        ({"before": {"SDG": Decimal(100)}}, "BOTH_CURRENCIES_REQUIRED", "قبل"),
        ({"after": {"SDG": Decimal(100), "EUR": Decimal(1)}}, "BOTH_CURRENCIES_REQUIRED", "بعد"),
        ({"after": {"SDG": Decimal(0), "USD": Decimal(100)}}, "AMOUNT_NOT_POSITIVE", "بعد"),
        ({"before": {"SDG": Decimal(-1), "USD": Decimal(100)}}, "AMOUNT_NOT_POSITIVE", "قبل"),
        ({"before": {"SDG": Decimal("1.001"), "USD": Decimal(1)}}, "AMOUNT_TOO_PRECISE", "قبل"),
    ],
)
def test_a_fee_that_cannot_stand_is_refused_and_names_its_timing(
    chief: User, year: AcademicYear, changes: dict[str, Any], code: str, what: str
) -> None:
    with pytest.raises(InvalidInput) as refusal:
        set_fee(chief, year, **changes)

    assert refusal.value.code == code
    assert f"{what} الحد الفاصل" in refusal.value.message
    assert not FeeRate.objects.exists()


# The table refuses these even when a command is bypassed.


def rate(year: AcademicYear, **changes: Any) -> FeeRate:
    values: dict[str, Any] = {
        "fee_type": FeeType.WITHDRAWAL,
        "timing": FeeRate.Timing.BEFORE,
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
@pytest.mark.parametrize(
    "changes",
    [
        {"timing": ""},
        {"timing": "during"},
        {"fee_type": FeeType.REGISTRATION, "amount": Decimal("100.00")},
        {"fee_type": FeeType.EXAM},
    ],
    ids=["withdrawal without a timing", "unknown timing", "registration with one", "exam with one"],
)
def test_the_table_ties_a_timing_to_the_withdrawal_fee_alone(
    year: AcademicYear, changes: dict[str, Any]
) -> None:
    with pytest.raises(IntegrityError), transaction.atomic():
        rate(year, **changes)


@pytest.mark.django_db
def test_the_table_keeps_one_amount_per_timing_currency_and_date(year: AcademicYear) -> None:
    rate(year)
    rate(year, timing=FeeRate.Timing.AFTER)
    rate(year, fee_type=FeeType.EXAM, timing="")

    with pytest.raises(IntegrityError), transaction.atomic():
        rate(year, amount=Decimal("5.00"))


# Over HTTP.


ROWS_BEFORE = [{"currency": "SDG", "amount": "50000.00"}, {"currency": "USD", "amount": "50.00"}]
ROWS_AFTER = [{"currency": "SDG", "amount": "150000.50"}, {"currency": "USD", "amount": "150.25"}]


@pytest.mark.django_db
def test_the_api_sets_the_fee_and_shows_it_with_the_year(
    client_for: ClientFor, chief: User, year: AcademicYear
) -> None:
    client = client_for(chief)
    unset = client.get(YEARS).json()[0]["withdrawal_fee"]

    response = client.post(
        f"{YEARS}{year.pk}/withdrawal-fee/",
        {"before": ROWS_BEFORE, "after": ROWS_AFTER},
        format="json",
    )

    assert unset == {"before": [], "after": []}
    assert response.status_code == 200, response.content
    assert response.json()["withdrawal_fee"] == {"before": ROWS_BEFORE, "after": ROWS_AFTER}
    assert client.get(YEARS).json() == [response.json()]


@pytest.mark.django_db
def test_the_api_refuses_a_currency_given_twice_under_its_timing(
    client_for: ClientFor, chief: User, year: AcademicYear
) -> None:
    after = [*ROWS_AFTER, {"currency": "usd", "amount": "1.00"}]

    response = client_for(chief).post(
        f"{YEARS}{year.pk}/withdrawal-fee/", {"before": ROWS_BEFORE, "after": after}, format="json"
    )

    assert response.status_code == 400
    assert response.json()["field_errors"] == {"after": ["تكررت العملة USD."]}
    assert not FeeRate.objects.exists()


@pytest.mark.django_db
def test_the_api_answers_a_department_registrar_with_403(
    client_for: ClientFor, registrar: User, year: AcademicYear
) -> None:
    response = client_for(registrar).post(
        f"{YEARS}{year.pk}/withdrawal-fee/",
        {"before": ROWS_BEFORE, "after": ROWS_AFTER},
        format="json",
    )

    assert response.status_code == 403
    assert response.json()["code"] == "ROLE_REQUIRED"
