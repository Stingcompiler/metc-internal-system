"""Opening a year, its registration fee and the dates of its terms."""

import threading
from datetime import date
from decimal import Decimal
from typing import Any

import pytest
from django.db import IntegrityError, connection, transaction
from django.utils import timezone

from apps.access.models import Role
from apps.audit.models import AuditEvent
from apps.college import services
from apps.college.models import AcademicYear, FeeRate, FeeType, Term
from apps.college.tests.conftest import FEE
from apps.identity.models import User
from apps.kernel.errors import Conflict, InvalidInput, InvalidState, NotAllowed
from conftest import Assign, ClientFor, MakeUser

YEARS = "/api/v1/college/years/"
FEE_ROWS = [{"currency": "SDG", "amount": "100000.00"}, {"currency": "USD", "amount": "100.00"}]


def open_2026(actor: User, **changes: Any) -> AcademicYear:
    values: dict[str, Any] = {"start_year": 2026, "registration_fee": FEE}
    return services.open_year(actor=actor, **{**values, **changes})


# Opening.


@pytest.mark.django_db
def test_opening_a_year_creates_its_two_terms_and_its_fee_in_both_currencies(chief: User) -> None:
    year = open_2026(chief, first_term_start=date(2026, 9, 1), second_term_start=date(2027, 2, 1))

    assert (year.name, year.status, year.opened_by) == ("2026-2027", "open", chief)
    assert [(term.half, term.actual_start, term.cutoff_date) for term in year.terms.all()] == [
        (1, date(2026, 9, 1), None),
        (2, date(2027, 2, 1), None),
    ]
    assert services.registration_fee(year) == FEE
    assert {rate.set_by for rate in FeeRate.objects.all()} == {chief}
    event = AuditEvent.objects.get(action="college.year.open")
    assert (event.actor, event.object_id) == (chief, str(year.pk))
    assert event.data["registration_fee"] == {"SDG": "100000.00", "USD": "100.00"}


@pytest.mark.django_db
def test_a_department_registrar_cannot_open_a_year(registrar: User) -> None:
    with pytest.raises(NotAllowed) as refusal:
        open_2026(registrar)

    assert refusal.value.code == "ROLE_REQUIRED"
    assert not AcademicYear.objects.exists()
    assert not FeeRate.objects.exists()


@pytest.mark.django_db
def test_a_chief_registrar_whose_assignment_was_withdrawn_cannot_open_a_year(
    chief: User,
) -> None:
    chief.role_assignments.update(
        revoked_at=timezone.now(), revoked_by=chief, revoke_reason="للاختبار"
    )

    with pytest.raises(NotAllowed):
        open_2026(chief)


@pytest.mark.django_db
def test_opening_the_same_year_again_is_refused_and_changes_nothing(chief: User) -> None:
    first = open_2026(chief)

    with pytest.raises(Conflict) as refusal:
        open_2026(chief, registration_fee={"SDG": Decimal("2.00"), "USD": Decimal("2.00")})

    assert refusal.value.code == "YEAR_EXISTS"
    assert refusal.value.state == {"year_id": first.pk, "status": "open"}
    assert AcademicYear.objects.count() == 1
    assert Term.objects.count() == 2
    assert services.registration_fee(first) == FEE
    assert AuditEvent.objects.filter(action="college.year.open").count() == 1


@pytest.mark.django_db(transaction=True)
def test_two_openings_of_the_same_year_at_once_leave_one_year(
    make_user: MakeUser, assign: Assign
) -> None:
    chief = make_user("كبير المسجلين")
    assign(chief, Role.CHIEF_REGISTRAR)
    outcomes: list[str] = []
    start = threading.Barrier(2)

    def attempt() -> None:
        try:
            start.wait(timeout=5)
            open_2026(chief)
            outcomes.append("opened")
        except Conflict as refusal:
            outcomes.append(refusal.code)
        finally:
            connection.close()

    threads = [threading.Thread(target=attempt) for _ in range(2)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=20)

    assert sorted(outcomes) == ["YEAR_EXISTS", "opened"]
    assert AcademicYear.objects.count() == 1
    assert Term.objects.count() == 2
    assert FeeRate.objects.count() == 2


@pytest.mark.django_db
@pytest.mark.parametrize(
    ("changes", "code"),
    [
        ({"start_year": 1999}, "YEAR_OUT_OF_RANGE"),
        ({"registration_fee": {"SDG": Decimal(100)}}, "BOTH_CURRENCIES_REQUIRED"),
        (
            {"registration_fee": {"SDG": Decimal(100), "EUR": Decimal(100)}},
            "BOTH_CURRENCIES_REQUIRED",
        ),
        ({"registration_fee": {"SDG": Decimal(0), "USD": Decimal(100)}}, "AMOUNT_NOT_POSITIVE"),
        ({"registration_fee": {"SDG": Decimal(-2), "USD": Decimal(100)}}, "AMOUNT_NOT_POSITIVE"),
        (
            {"registration_fee": {"SDG": Decimal("NaN"), "USD": Decimal(100)}},
            "AMOUNT_NOT_POSITIVE",
        ),
        (
            {"registration_fee": {"SDG": Decimal("100.004"), "USD": Decimal(100)}},
            "AMOUNT_TOO_PRECISE",
        ),
        (
            {"registration_fee": {"SDG": Decimal("100.01"), "USD": Decimal(100)}},
            "REGISTRATION_FEE_NOT_EVEN",
        ),
        (
            {"first_term_start": date(2027, 2, 1), "second_term_start": date(2026, 9, 1)},
            "TERMS_OUT_OF_ORDER",
        ),
        (
            {"first_term_start": date(2026, 9, 1), "second_term_start": date(2026, 9, 1)},
            "TERMS_OUT_OF_ORDER",
        ),
    ],
)
def test_a_year_is_not_opened_with_values_that_cannot_stand(
    chief: User, changes: dict[str, Any], code: str
) -> None:
    with pytest.raises(InvalidInput) as refusal:
        open_2026(chief, **changes)

    assert refusal.value.code == code
    assert not AcademicYear.objects.exists()
    assert not FeeRate.objects.exists()


@pytest.mark.django_db
def test_a_fee_that_splits_to_the_cent_is_accepted(chief: User) -> None:
    year = open_2026(chief, registration_fee={"SDG": Decimal("100.02"), "USD": Decimal("0.02")})

    assert services.registration_fee(year) == {"SDG": Decimal("100.02"), "USD": Decimal("0.02")}


# The registration fee after opening.


@pytest.mark.django_db
def test_a_new_fee_applies_from_its_date_and_the_earlier_one_stays_on_record(
    chief: User, year: AcademicYear
) -> None:
    services.set_registration_fee(
        actor=chief, year_id=year.pk, amounts=FEE, effective_from=date(2026, 8, 1)
    )
    raised = {"SDG": Decimal("120000.00"), "USD": Decimal("120.00")}

    services.set_registration_fee(
        actor=chief, year_id=year.pk, amounts=raised, effective_from=date(2026, 10, 1)
    )

    assert services.registration_fee(year, on=date(2026, 9, 30)) == FEE
    assert services.registration_fee(year, on=date(2026, 10, 1)) == raised
    assert services.registration_fee(year, on=date(2026, 7, 31)) == {}
    assert FeeRate.objects.filter(year=year).count() == 4
    last = AuditEvent.objects.filter(action="college.registration_fee.set").latest("id")
    assert last.data == {
        "effective_from": "2026-10-01",
        "before": {"SDG": "100000.00", "USD": "100.00"},
        "after": {"SDG": "120000.00", "USD": "120.00"},
    }


@pytest.mark.django_db
def test_a_department_registrar_cannot_change_the_fee(registrar: User, year: AcademicYear) -> None:
    with pytest.raises(NotAllowed) as refusal:
        services.set_registration_fee(actor=registrar, year_id=year.pk, amounts=FEE)

    assert refusal.value.code == "ROLE_REQUIRED"
    assert not FeeRate.objects.exists()


@pytest.mark.django_db
def test_sending_the_same_fee_twice_writes_it_once(chief: User, year: AcademicYear) -> None:
    for _ in range(2):
        services.set_registration_fee(
            actor=chief, year_id=year.pk, amounts=FEE, effective_from=date(2026, 8, 1)
        )

    assert FeeRate.objects.filter(year=year).count() == 2
    assert AuditEvent.objects.filter(action="college.registration_fee.set").count() == 1


@pytest.mark.django_db
def test_a_fee_corrected_on_its_own_date_keeps_one_row_and_the_audit_keeps_the_old_value(
    chief: User, year: AcademicYear
) -> None:
    day = date(2026, 8, 1)
    services.set_registration_fee(actor=chief, year_id=year.pk, amounts=FEE, effective_from=day)
    corrected = {"SDG": Decimal("90000.00"), "USD": Decimal("100.00")}

    services.set_registration_fee(
        actor=chief, year_id=year.pk, amounts=corrected, effective_from=day
    )

    assert services.registration_fee(year, on=day) == corrected
    assert FeeRate.objects.filter(year=year).count() == 2
    last = AuditEvent.objects.filter(action="college.registration_fee.set").latest("id")
    assert last.data["before"] == {"SDG": "100000.00", "USD": "100.00"}


@pytest.mark.django_db
def test_a_fee_cannot_be_dated_before_the_latest_one(chief: User, year: AcademicYear) -> None:
    services.set_registration_fee(
        actor=chief, year_id=year.pk, amounts=FEE, effective_from=date(2026, 10, 1)
    )

    with pytest.raises(InvalidInput) as refusal:
        services.set_registration_fee(
            actor=chief,
            year_id=year.pk,
            amounts={"SDG": Decimal(2), "USD": Decimal(2)},
            effective_from=date(2026, 9, 30),
        )

    assert refusal.value.code == "FEE_DATE_BEFORE_LATEST"
    assert services.registration_fee(year, on=date(2026, 10, 1)) == FEE


@pytest.mark.django_db
def test_the_fee_of_a_closed_or_missing_year_cannot_be_changed(
    chief: User, year: AcademicYear
) -> None:
    AcademicYear.objects.filter(pk=year.pk).update(status=AcademicYear.Status.CLOSED)

    with pytest.raises(InvalidState) as closed:
        services.set_registration_fee(actor=chief, year_id=year.pk, amounts=FEE)
    with pytest.raises(InvalidState) as missing:
        services.set_registration_fee(actor=chief, year_id=year.pk + 1000, amounts=FEE)

    assert (closed.value.code, missing.value.code) == ("YEAR_CLOSED", "YEAR_NOT_FOUND")
    assert not FeeRate.objects.exists()


@pytest.mark.django_db
def test_a_fee_that_does_not_halve_is_refused_after_opening_too(
    chief: User, year: AcademicYear
) -> None:
    with pytest.raises(InvalidInput) as refusal:
        services.set_registration_fee(
            actor=chief, year_id=year.pk, amounts={"SDG": Decimal("0.01"), "USD": Decimal(100)}
        )

    assert refusal.value.code == "REGISTRATION_FEE_NOT_EVEN"


# Term dates.


def first_term(year: AcademicYear) -> Term:
    return year.terms.get(half=Term.Half.FIRST)


def second_term(year: AcademicYear) -> Term:
    return year.terms.get(half=Term.Half.SECOND)


@pytest.mark.django_db
def test_the_cutoff_is_the_start_of_the_term_until_a_date_is_chosen(
    chief: User, year: AcademicYear
) -> None:
    term = services.set_term_dates(
        actor=chief, term_id=first_term(year).pk, actual_start=date(2026, 9, 1), cutoff_date=None
    )
    assert term.effective_cutoff == date(2026, 9, 1)

    term = services.set_term_dates(
        actor=chief,
        term_id=term.pk,
        actual_start=date(2026, 9, 1),
        cutoff_date=date(2026, 10, 15),
    )

    assert term.effective_cutoff == date(2026, 10, 15)
    events = AuditEvent.objects.filter(action="college.term.dates").order_by("id")
    assert [event.data["after"]["cutoff_date"] for event in events] == [None, "2026-10-15"]
    assert events[1].data["before"] == {"actual_start": "2026-09-01", "cutoff_date": None}


@pytest.mark.django_db
def test_a_department_registrar_cannot_set_term_dates(registrar: User, year: AcademicYear) -> None:
    with pytest.raises(NotAllowed) as refusal:
        services.set_term_dates(
            actor=registrar,
            term_id=first_term(year).pk,
            actual_start=date(2026, 9, 1),
            cutoff_date=None,
        )

    assert refusal.value.code == "ROLE_REQUIRED"
    assert first_term(year).actual_start is None


@pytest.mark.django_db
def test_sending_the_same_dates_twice_records_them_once(chief: User, year: AcademicYear) -> None:
    for _ in range(2):
        services.set_term_dates(
            actor=chief,
            term_id=first_term(year).pk,
            actual_start=date(2026, 9, 1),
            cutoff_date=None,
        )

    assert AuditEvent.objects.filter(action="college.term.dates").count() == 1


@pytest.mark.django_db
def test_the_second_term_cannot_start_before_the_first(chief: User, year: AcademicYear) -> None:
    services.set_term_dates(
        actor=chief, term_id=first_term(year).pk, actual_start=date(2026, 9, 1), cutoff_date=None
    )

    with pytest.raises(InvalidInput) as late_second:
        services.set_term_dates(
            actor=chief,
            term_id=second_term(year).pk,
            actual_start=date(2026, 8, 1),
            cutoff_date=None,
        )
    services.set_term_dates(
        actor=chief, term_id=second_term(year).pk, actual_start=date(2027, 2, 1), cutoff_date=None
    )
    with pytest.raises(InvalidInput) as late_first:
        services.set_term_dates(
            actor=chief,
            term_id=first_term(year).pk,
            actual_start=date(2027, 3, 1),
            cutoff_date=None,
        )

    assert (late_second.value.code, late_first.value.code) == (
        "TERMS_OUT_OF_ORDER",
        "TERMS_OUT_OF_ORDER",
    )
    assert first_term(year).actual_start == date(2026, 9, 1)


@pytest.mark.django_db
def test_the_dates_of_a_closed_year_or_a_missing_term_cannot_be_set(
    chief: User, year: AcademicYear
) -> None:
    AcademicYear.objects.filter(pk=year.pk).update(status=AcademicYear.Status.CLOSED)

    with pytest.raises(InvalidState) as closed:
        services.set_term_dates(
            actor=chief,
            term_id=first_term(year).pk,
            actual_start=date(2026, 9, 1),
            cutoff_date=None,
        )
    with pytest.raises(InvalidState) as missing:
        services.set_term_dates(actor=chief, term_id=987654, actual_start=None, cutoff_date=None)

    assert (closed.value.code, missing.value.code) == ("YEAR_CLOSED", "TERM_NOT_FOUND")
    assert first_term(year).actual_start is None


# The tables refuse these even when a command is bypassed.


@pytest.mark.django_db
def test_the_table_refuses_a_second_year_with_the_same_start(year: AcademicYear) -> None:
    with pytest.raises(IntegrityError), transaction.atomic():
        AcademicYear.objects.create(start_year=year.start_year, opened_by=year.opened_by)


@pytest.mark.django_db
def test_the_table_refuses_a_third_term_or_a_repeated_half(year: AcademicYear) -> None:
    with pytest.raises(IntegrityError), transaction.atomic():
        Term.objects.create(year=year, half=3)
    with pytest.raises(IntegrityError), transaction.atomic():
        Term.objects.create(year=year, half=1)


def rate(year: AcademicYear, **changes: Any) -> FeeRate:
    values: dict[str, Any] = {
        "fee_type": FeeType.REGISTRATION,
        "year": year,
        "currency_id": "SDG",
        "amount": Decimal("100.00"),
        "effective_from": date(2026, 8, 1),
        "set_by": year.opened_by,
    }
    created = FeeRate.objects.create(**{**values, **changes})
    # A foreign key is checked when the transaction ends; ask for it now.
    connection.check_constraints()
    return created


@pytest.mark.django_db
@pytest.mark.parametrize(
    "changes",
    [
        {"amount": Decimal("0.00")},
        {"amount": Decimal("-10.00")},
        {"amount": Decimal("100.01")},
        {"currency_id": "EUR"},
    ],
    ids=["zero", "negative", "registration fee that does not halve", "unknown currency"],
)
def test_the_table_refuses_a_fee_that_cannot_stand(
    year: AcademicYear, changes: dict[str, Any]
) -> None:
    with pytest.raises(IntegrityError), transaction.atomic():
        rate(year, **changes)


@pytest.mark.django_db
def test_the_table_lets_other_fees_be_odd_and_refuses_a_repeat_on_the_same_date(
    year: AcademicYear,
) -> None:
    rate(year)
    rate(year, fee_type=FeeType.WITHDRAWAL, amount=Decimal("100.01"))

    with pytest.raises(IntegrityError), transaction.atomic():
        rate(year, amount=Decimal("200.00"))


# Over HTTP.


@pytest.mark.django_db
def test_the_api_opens_a_year_and_shows_amounts_as_text(client_for: ClientFor, chief: User) -> None:
    client = client_for(chief)

    created = client.post(
        YEARS,
        {"start_year": 2026, "registration_fee": FEE_ROWS, "first_term_start": "2026-09-01"},
        format="json",
    )
    listed = client.get(YEARS).json()

    assert created.status_code == 201, created.content
    body = created.json()
    assert (body["name"], body["status"], body["status_label"]) == ("2026-2027", "open", "مفتوح")
    assert body["registration_fee"] == FEE_ROWS
    assert [
        (term["half"], term["half_label"], term["actual_start"], term["effective_cutoff"])
        for term in body["terms"]
    ] == [(1, "الفصل الأول", "2026-09-01", "2026-09-01"), (2, "الفصل الثاني", None, None)]
    assert listed == [body]


@pytest.mark.django_db
@pytest.mark.parametrize(
    "amount",
    [100000, 100000.5, "1e5", "100,000", "100000.001", "-100.00", "", None, "٦٠٠"],
    ids=repr,
)
def test_the_api_takes_an_amount_only_as_plain_text(
    client_for: ClientFor, chief: User, amount: Any
) -> None:
    fee = [{"currency": "SDG", "amount": amount}, {"currency": "USD", "amount": "100.00"}]

    response = client_for(chief).post(
        YEARS, {"start_year": 2026, "registration_fee": fee}, format="json"
    )

    assert response.status_code == 400, response.content
    assert response.json()["code"] == "INVALID_INPUT"
    assert set(response.json()["field_errors"]) == {"registration_fee.0.amount"}
    assert not AcademicYear.objects.exists()


@pytest.mark.django_db
def test_the_api_refuses_a_currency_given_twice(client_for: ClientFor, chief: User) -> None:
    fee = [*FEE_ROWS, {"currency": "sdg", "amount": "2.00"}]

    response = client_for(chief).post(
        YEARS, {"start_year": 2026, "registration_fee": fee}, format="json"
    )

    assert response.status_code == 400
    assert response.json()["field_errors"] == {"registration_fee": ["تكررت العملة SDG."]}
    assert not AcademicYear.objects.exists()


@pytest.mark.django_db
def test_the_api_answers_a_repeated_opening_with_the_year_that_exists(
    client_for: ClientFor, chief: User, year: AcademicYear
) -> None:
    response = client_for(chief).post(
        YEARS, {"start_year": 2026, "registration_fee": FEE_ROWS}, format="json"
    )

    assert response.status_code == 409
    assert response.json()["code"] == "YEAR_EXISTS"
    assert response.json()["current_state"] == {"year_id": year.pk, "status": "open"}


@pytest.mark.django_db
def test_the_api_changes_the_fee_and_the_term_dates(
    client_for: ClientFor, chief: User, year: AcademicYear
) -> None:
    client = client_for(chief)

    fee = client.post(f"{YEARS}{year.pk}/registration-fee/", {"amounts": FEE_ROWS}, format="json")
    dates = client.post(
        f"/api/v1/college/terms/{first_term(year).pk}/dates/",
        {"actual_start": "2026-09-01", "cutoff_date": "2026-10-15"},
        format="json",
    )

    assert fee.status_code == 200, fee.content
    assert fee.json()["registration_fee"] == FEE_ROWS
    assert dates.status_code == 200, dates.content
    assert dates.json() == {
        "id": first_term(year).pk,
        "half": 1,
        "half_label": "الفصل الأول",
        "actual_start": "2026-09-01",
        "cutoff_date": "2026-10-15",
        "effective_cutoff": "2026-10-15",
    }
