"""What many enrollments owe, asked at once: the figure beside each row of the student list."""

import pytest
from django.db import connection
from django.test.utils import CaptureQueriesContext

from apps.access.models import Role
from apps.college.models import AcademicYear, Program, Term
from apps.fees.models import Charge
from apps.identity.models import User
from apps.payments.tests.paying import pay
from apps.students.models import Enrollment
from apps.students.tests.conftest import admit
from conftest import Assign, ClientFor, MakeUser

OWED = "/api/v1/fees/owed/"
STUDENTS = "/api/v1/students/"


def register(client, enrollment: Enrollment, term: Term) -> None:  # type: ignore[no-untyped-def]
    answer = client.post(
        f"/api/v1/students/enrollments/{enrollment.pk}/registrations/",
        {"term_id": term.pk, "semester_no": 1},
        format="json",
    )
    assert answer.status_code == 201, answer.content


@pytest.mark.django_db
def test_each_enrollment_asked_about_answers_what_it_owes_in_its_currency(
    client_for: ClientFor,
    registrar: User,
    enrollment: Enrollment,
    dollar_enrollment: Enrollment,
    first_term: Term,
) -> None:
    client = client_for(registrar)
    register(client, dollar_enrollment, first_term)
    pay(registrar, Charge.objects.filter(term=first_term, fee_type="registration"), "20.00")

    answer = client.get(OWED, {"enrollment": [enrollment.pk, dollar_enrollment.pk]})

    assert answer.status_code == 200
    # Never registered: nothing raised, nothing owed. Money travels as text.
    assert answer.json() == [
        {"enrollment": enrollment.pk, "currency": "SDG", "owed": "0.00"},
        {"enrollment": dollar_enrollment.pk, "currency": "USD", "owed": "680.00"},
    ]
    assert client.get(OWED).json() == []


@pytest.mark.django_db
def test_an_enrollment_outside_the_callers_departments_is_left_out(
    client_for: ClientFor,
    make_user: MakeUser,
    assign: Assign,
    registrar: User,
    chief: User,
    ba_program: Program,
    year: AcademicYear,
    dollar_enrollment: Enrollment,
    first_term: Term,
) -> None:
    outside = admit(chief, ba_program, year, id_document_no="B1").enrollments.get()
    register(client_for(chief), outside, first_term)
    asked = {"enrollment": [dollar_enrollment.pk, outside.pk, 999999]}

    mine = client_for(registrar).get(OWED, asked)
    assert [row["enrollment"] for row in mine.json()] == [dollar_enrollment.pk]
    assert str(outside.pk) not in {str(row["enrollment"]) for row in mine.json()}
    assert len(client_for(chief).get(OWED, asked).json()) == 2

    # Whoever reads no student files is refused, not answered an empty list.
    admin = make_user("مدير النظام")
    assign(admin, Role.SYSTEM_ADMIN)
    assert client_for(admin).get(OWED, asked).status_code == 403


@pytest.mark.django_db
def test_asking_about_too_many_at_once_is_refused(client_for: ClientFor, registrar: User) -> None:
    answer = client_for(registrar).get(OWED, {"enrollment": list(range(1, 102))})

    assert answer.status_code == 400
    assert answer.json()["code"] == "TOO_MANY_ENROLLMENTS"


@pytest.mark.django_db
def test_asking_about_many_costs_the_same_few_queries(
    client_for: ClientFor, registrar: User, program: Program, year: AcademicYear, first_term: Term
) -> None:
    client = client_for(registrar)
    ids = []
    for index in range(6):
        one = admit(registrar, program, year, id_document_no=f"Q{index}").enrollments.get()
        register(client, one, first_term)
        ids.append(one.pk)

    with CaptureQueriesContext(connection) as few:
        client.get(OWED, {"enrollment": ids[:1]})
    with CaptureQueriesContext(connection) as many:
        client.get(OWED, {"enrollment": ids})

    assert len(many) == len(few)


@pytest.mark.django_db
def test_the_list_says_where_each_student_stands_now(
    client_for: ClientFor,
    registrar: User,
    enrollment: Enrollment,
    dollar_enrollment: Enrollment,
    first_term: Term,
) -> None:
    client = client_for(registrar)
    register(client, dollar_enrollment, first_term)

    rows = {row["id"]: row for row in client.get(STUDENTS).json()["results"]}

    registered = rows[dollar_enrollment.student_id]["enrollments"][0]["current"]
    assert {key: registered[key] for key in registered if key != "id"} == {
        "year_name": "2026-2027",
        "term_half": 1,
        "level_no": 1,
        "semester_no": 1,
        "payment_status": "unregistered",
    }
    assert rows[enrollment.student_id]["enrollments"][0]["current"] is None
