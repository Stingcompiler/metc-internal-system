"""A year the whole college did not study in (2026-12-13): the war closed Sudan's colleges
for years, and their students came back to the semester they had left. Such a year is
recorded closed from the start, with why, so the years before and after follow one
another with nothing missing between them, and no student counts its terms."""

from typing import Any

import pytest
from django.db import IntegrityError, transaction

from apps.audit.models import AuditEvent
from apps.college import services
from apps.college.models import AcademicYear, Term
from apps.college.tests.test_years import open_2026
from apps.identity.models import User
from apps.kernel.errors import Conflict, DomainError, InvalidInput, InvalidState, NotAllowed
from conftest import ClientFor, MakeUser

URL = "/api/v1/college/years/not-studied/"
WHY = "توقف الدراسة بسبب الحرب"
REFERENCE = "قرار مجلس الكلية 4/2026"


def record(actor: User, start_year: int = 2023, **changes: Any) -> AcademicYear:
    given: dict[str, Any] = {"reason": WHY, "reference": REFERENCE, **changes}
    return services.record_year_not_studied(actor=actor, start_year=start_year, **given)


def refused(actor: User, **changes: Any) -> DomainError:
    with pytest.raises(DomainError) as caught:
        record(actor, **changes)
    return caught.value


@pytest.mark.django_db
def test_the_year_is_recorded_closed_with_its_two_terms_and_why(chief: User) -> None:
    open_2026(chief)

    year = record(chief, reason="  توقف الدراسة   بسبب الحرب ")

    assert (year.name, year.status, year.studied) == ("2023-2024", "closed", False)
    assert (year.not_studied_reason, year.close_reference) == (WHY, REFERENCE)
    assert (year.opened_by, year.closed_by) == (chief, chief)
    assert sorted(Term.objects.filter(year=year).values_list("half", flat=True)) == [1, 2]
    event = AuditEvent.objects.get(action="college.year.not_studied")
    assert (event.actor, event.data) == (chief, {"reason": WHY, "reference": REFERENCE})
    # Closed, it is fixed like every closed year.
    with pytest.raises(IntegrityError), transaction.atomic():
        AcademicYear.objects.filter(pk=year.pk).update(not_studied_reason="سبب آخر")


@pytest.mark.django_db
def test_only_the_chief_registrar_records_it(registrar: User, make_user: MakeUser) -> None:
    for user in (registrar, make_user("بلا دور")):
        assert isinstance(refused(user), NotAllowed)
    assert not AcademicYear.objects.exists()


@pytest.mark.django_db
def test_sent_twice_the_second_is_told_the_year_exists_and_nothing_changes(chief: User) -> None:
    first = record(chief)

    again = refused(chief, reason="سبب آخر")

    assert isinstance(again, Conflict)
    assert (again.code, again.state["year_id"], again.state["studied"]) == (
        "YEAR_EXISTS",
        first.pk,
        False,
    )
    assert AcademicYear.objects.get().not_studied_reason == WHY
    assert AuditEvent.objects.filter(action="college.year.not_studied").count() == 1


@pytest.mark.django_db
def test_a_year_that_exists_already_is_not_turned_into_one(chief: User) -> None:
    open_2026(chief)
    error = refused(chief, start_year=2026)
    assert (type(error), error.code, error.state["studied"]) == (Conflict, "YEAR_EXISTS", True)
    assert AcademicYear.objects.get().studied


@pytest.mark.django_db
def test_it_comes_before_the_open_years(chief: User) -> None:
    open_2026(chief)
    error = refused(chief, start_year=2027)
    assert (type(error), error.code) == (InvalidState, "OPEN_YEAR_BEFORE")
    assert "2026-2027" in error.message
    assert AcademicYear.objects.count() == 1


@pytest.mark.django_db
@pytest.mark.parametrize(
    ("changes", "code"),
    [
        ({"reason": "   "}, "REASON_REQUIRED"),
        ({"reason": "س" * 301}, "REASON_TOO_LONG"),
        ({"reference": ""}, "REFERENCE_REQUIRED"),
        ({"reference": "م" * 121}, "REFERENCE_TOO_LONG"),
        ({"start_year": 1999}, "YEAR_OUT_OF_RANGE"),
    ],
)
def test_it_is_not_recorded_without_a_reason_and_a_reference(
    chief: User, changes: dict[str, Any], code: str
) -> None:
    error = refused(chief, **changes)
    assert (type(error), error.code) == (InvalidInput, code)
    assert not AcademicYear.objects.exists()


@pytest.mark.django_db
def test_the_table_keeps_a_year_without_study_closed_and_with_its_reason(chief: User) -> None:
    open_2026(chief)
    for wrong in ({"studied": False, "not_studied_reason": WHY}, {"not_studied_reason": WHY}):
        with pytest.raises(IntegrityError), transaction.atomic():
            AcademicYear.objects.filter(start_year=2026).update(**wrong)
    with pytest.raises(IntegrityError), transaction.atomic():
        record(chief).__class__.objects.create(
            start_year=2020,
            opened_by=chief,
            status="closed",
            close_reference=REFERENCE,
            closed_by=chief,
            closed_at=AcademicYear.objects.get(start_year=2026).opened_at,
            studied=False,
        )


@pytest.mark.django_db
def test_over_http(client_for: ClientFor, chief: User, registrar: User) -> None:
    given = {"start_year": 2024, "reason": WHY, "reference": REFERENCE}
    assert client_for(registrar).post(URL, given, format="json").status_code == 403

    answer = client_for(chief).post(URL, given, format="json")

    assert answer.status_code == 201
    body = answer.json()
    assert (body["name"], body["status"], body["studied"], body["not_studied_reason"]) == (
        "2024-2025",
        "closed",
        False,
        WHY,
    )
    assert len(body["terms"]) == 2
    listed = client_for(registrar).get("/api/v1/college/years/").json()
    assert [(row["name"], row["studied"]) for row in listed] == [("2024-2025", False)]
    again = client_for(chief).post(URL, given, format="json")
    assert (again.status_code, again.json()["code"]) == (409, "YEAR_EXISTS")
    blank = client_for(chief).post(URL, {**given, "start_year": 2023, "reason": ""}, format="json")
    assert blank.status_code == 400
