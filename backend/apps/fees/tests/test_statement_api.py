"""Registration and the statement over HTTP: what is returned, and to whom."""

import pytest
from django.db import connection
from django.test.utils import CaptureQueriesContext

from apps.access.models import Role
from apps.college.models import AcademicYear, Program, Term
from apps.fees.models import Charge
from apps.identity.models import User
from apps.payments.tests.paying import pay
from apps.students.models import Enrollment, TermRegistration
from apps.students.tests.conftest import admit
from conftest import Assign, ClientFor, MakeUser


def register_url(enrollment: Enrollment) -> str:
    return f"/api/v1/students/enrollments/{enrollment.pk}/registrations/"


def statement_url(enrollment: Enrollment) -> str:
    return f"/api/v1/fees/enrollments/{enrollment.pk}/statement/"


@pytest.mark.django_db
def test_registering_over_http_returns_the_statement_with_money_as_text(
    client_for: ClientFor, registrar: User, dollar_enrollment: Enrollment, first_term: Term
) -> None:
    response = client_for(registrar).post(
        register_url(dollar_enrollment), {"term_id": first_term.pk, "semester_no": 1}, format="json"
    )

    assert response.status_code == 201, response.content
    body = response.json()
    assert (body["enrollment_id"], body["currency"]) == (dollar_enrollment.pk, "USD")
    assert body["student"] == {
        "id": dollar_enrollment.student_id,
        "system_no": "IT-00001",
        "name_ar": "منى خالد عبد الله",
    }
    assert (body["net"], body["paid"], body["remaining"]) == ("700.00", "0.00", "700.00")
    first, second = body["terms"]
    assert first["term"] == {
        "id": first_term.pk,
        "year_id": first_term.year_id,
        "year_name": "2026-2027",
        "half": 1,
        "half_label": "الفصل الأول",
    }
    assert first["registration"]["semester_no"] == 1
    assert (
        first["registration"]["payment_status"],
        first["registration"]["payment_status_label"],
        first["registration"]["academic_decision_label"],
    ) == ("unregistered", "غير مسجل", "معتمد")
    assert [
        (row["fee_type"], row["fee_label"], row["currency"], row["net"], row["remaining"])
        for row in first["charges"]
    ] == [
        ("registration", "رسوم التسجيل", "USD", "50.00", "50.00"),
        ("tuition", "رسوم الدراسة", "USD", "300.00", "300.00"),
    ]
    assert (first["net"], first["remaining"]) == ("350.00", "350.00")
    # The paired term is owed and may be paid in advance, yet the student is not registered in it.
    assert second["registration"] is None
    assert (second["term"]["half"], second["remaining"]) == (2, "350.00")


@pytest.mark.django_db
def test_the_statement_shows_what_was_paid_and_what_remains(
    client_for: ClientFor, registrar: User, dollar_enrollment: Enrollment, first_term: Term
) -> None:
    """The plan's example: of a term's 50 registration and 300 tuition, 20 was paid."""
    client = client_for(registrar)
    client.post(
        register_url(dollar_enrollment), {"term_id": first_term.pk, "semester_no": 1}, format="json"
    )
    pay(registrar, Charge.objects.filter(term=first_term, fee_type="registration"), "20.00")

    body = client.get(statement_url(dollar_enrollment)).json()

    first = body["terms"][0]
    assert [(row["paid"], row["remaining"]) for row in first["charges"]] == [
        ("20.00", "30.00"),
        ("0.00", "300.00"),
    ]
    assert (first["net"], first["paid"], first["remaining"]) == ("350.00", "20.00", "330.00")
    assert (body["net"], body["paid"], body["remaining"]) == ("700.00", "20.00", "680.00")


@pytest.mark.django_db
def test_each_statement_holds_its_own_enrollment_and_no_other(
    client_for: ClientFor,
    registrar: User,
    enrollment: Enrollment,
    dollar_enrollment: Enrollment,
    first_term: Term,
) -> None:
    client = client_for(registrar)
    for target in (enrollment, dollar_enrollment):
        client.post(
            register_url(target), {"term_id": first_term.pk, "semester_no": 1}, format="json"
        )

    pounds = client.get(statement_url(enrollment)).json()
    dollars = client.get(statement_url(dollar_enrollment)).json()

    assert (pounds["currency"], pounds["net"]) == ("SDG", "700000.00")
    assert (dollars["currency"], dollars["net"]) == ("USD", "700.00")
    assert [len(term["charges"]) for term in pounds["terms"]] == [2, 2]
    assert {row["currency"] for term in dollars["terms"] for row in term["charges"]} == {"USD"}


@pytest.mark.django_db
def test_a_resend_over_http_is_a_conflict_and_a_bad_request_names_its_fields(
    client_for: ClientFor, registrar: User, enrollment: Enrollment, first_term: Term
) -> None:
    client = client_for(registrar)
    payload = {"term_id": first_term.pk, "semester_no": 1}
    client.post(register_url(enrollment), payload, format="json")

    again = client.post(register_url(enrollment), payload, format="json")
    malformed = client.post(register_url(enrollment), {"semester_no": 12}, format="json")

    assert (again.status_code, again.json()["code"]) == (409, "REGISTRATION_EXISTS")
    assert again.json()["current_state"]["semester_no"] == 1
    assert malformed.status_code == 400
    assert set(malformed.json()["field_errors"]) == {"term_id", "semester_no"}
    assert (TermRegistration.objects.count(), Charge.objects.count()) == (1, 4)


@pytest.mark.django_db
def test_the_statement_is_read_by_registry_and_finance_within_their_departments(
    client_for: ClientFor,
    make_user: MakeUser,
    assign: Assign,
    registrar: User,
    accountant: User,
    chief: User,
    ba_program: Program,
    year: AcademicYear,
    enrollment: Enrollment,
    first_term: Term,
) -> None:
    outside = admit(chief, ba_program, year, id_document_no="B1").enrollments.get()
    dean = make_user("العميد")
    assign(dean, Role.DEAN)

    for reader in (registrar, accountant):
        client = client_for(reader)
        assert client.get(statement_url(enrollment)).status_code == 200
        assert client.get(statement_url(outside)).status_code == 404
    assert client_for(chief).get(statement_url(outside)).status_code == 200
    refused = client_for(dean).get(statement_url(enrollment))
    assert (refused.status_code, refused.json()["code"]) == (403, "ROLE_REQUIRED")
    assert (
        client_for(accountant)
        .post(register_url(enrollment), {"term_id": first_term.pk, "semester_no": 1}, format="json")
        .status_code
        == 403
    )
    assert (
        client_for(registrar).get("/api/v1/fees/enrollments/999999/statement/").status_code == 404
    )


@pytest.mark.django_db
def test_an_enrollment_with_no_registration_has_an_empty_statement(
    client_for: ClientFor, registrar: User, enrollment: Enrollment
) -> None:
    body = client_for(registrar).get(statement_url(enrollment)).json()

    assert body["terms"] == []
    assert (body["net"], body["paid"], body["remaining"]) == ("0.00", "0.00", "0.00")


@pytest.mark.django_db
def test_a_longer_statement_costs_the_same_few_queries(
    client_for: ClientFor,
    registrar: User,
    enrollment: Enrollment,
    program: Program,
    year: AcademicYear,
    first_term: Term,
    second_term: Term,
) -> None:
    """One student with a term on the statement, another like them with two."""
    client = client_for(registrar)
    client.post(
        register_url(enrollment), {"term_id": second_term.pk, "semester_no": 2}, format="json"
    )
    both = admit(
        registrar, program, year, id_document_no="119-8765-4322", name_ar="سارة إبراهيم مصطفى"
    ).enrollments.get()
    client.post(register_url(both), {"term_id": first_term.pk, "semester_no": 1}, format="json")
    client.post(register_url(both), {"term_id": second_term.pk, "semester_no": 2}, format="json")

    with CaptureQueriesContext(connection) as short:
        one = client.get(statement_url(enrollment)).json()
    with CaptureQueriesContext(connection) as longer:
        body = client.get(statement_url(both)).json()

    assert len(one["terms"]) == 1
    assert len(body["terms"]) == 2
    assert len(longer) == len(short)
