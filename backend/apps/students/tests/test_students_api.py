"""Student files over HTTP: what each caller lists, finds and reaches."""

from typing import Any

import pytest
from django.db import connection
from django.test.utils import CaptureQueriesContext

from apps.access.models import Role
from apps.college.models import AcademicYear, Department, Program, Term
from apps.identity.models import User
from apps.students.models import Enrollment, PriorCertificateType, Student, TermRegistration
from apps.students.tests.conftest import admit, certificate
from conftest import Assign, ClientFor, MakeUser, enroll_directly

STUDENTS = "/api/v1/students/"


def payload(program: Program, year: AcademicYear, **changes: Any) -> dict[str, Any]:
    values: dict[str, Any] = {
        "program_id": program.pk,
        "admission_year_id": year.pk,
        "name_ar": "أحمد إبراهيم مصطفى",
        "name_en": "Ahmed Ibrahim Mustafa",
        "birth_date": "2006-03-14",
        "nationality": "سوداني",
        "id_document_kind": "national_id",
        "id_document_no": "119-8765-4321",
        "phone": "0912345678",
        "guardian_name": "إبراهيم مصطفى",
        "guardian_phone": "0123456789",
        "prior_certificate_type_id": certificate("foreign").pk,
        "prior_certificate_date": "2025-06-30",
    }
    return {**values, **changes}


def numbers(response: Any) -> list[str]:
    return [row["system_no"] for row in response.json()["results"]]


@pytest.mark.django_db
def test_admitting_over_http_returns_the_file_with_money_as_text(
    client_for: ClientFor, registrar: User, program: Program, year: AcademicYear
) -> None:
    response = client_for(registrar).post(STUDENTS, payload(program, year), format="json")

    assert response.status_code == 201, response.content
    body = response.json()
    assert (body["system_no"], body["id_document_kind_label"]) == ("IT-00001", "الرقم الوطني")
    assert body["prior_certificate_type"] == {
        "id": certificate("foreign").pk,
        "code": "foreign",
        "name": "شهادة غير سودانية",
        "currency": "USD",
    }
    (enrollment,) = body["enrollments"]
    assert (enrollment["currency"], enrollment["tuition_annual_net"]) == ("USD", "600.00")
    assert (enrollment["tuition_annual_base"], enrollment["entry_discount"]) == ("600.00", "0.00")
    assert enrollment["program"]["department"]["code"] == "IT"
    assert (enrollment["docs_status_label"], enrollment["admin_status_label"]) == (
        "مستندات القبول مكتملة",
        "نشط",
    )
    assert enrollment["admission_year"]["name"] == "2026-2027"


@pytest.mark.django_db
def test_a_resend_over_http_is_a_conflict_that_names_the_file(
    client_for: ClientFor, registrar: User, program: Program, year: AcademicYear
) -> None:
    client = client_for(registrar)
    first = client.post(STUDENTS, payload(program, year), format="json").json()

    again = client.post(STUDENTS, payload(program, year), format="json")

    assert again.status_code == 409
    assert again.json()["code"] == "STUDENT_EXISTS"
    assert again.json()["current_state"] == {"student_id": first["id"], "system_no": "IT-00001"}
    assert Student.objects.count() == 1


@pytest.mark.django_db
def test_a_malformed_admission_names_each_field_and_writes_nothing(
    client_for: ClientFor, registrar: User, program: Program, year: AcademicYear
) -> None:
    response = client_for(registrar).post(
        STUDENTS,
        payload(program, year, birth_date="14/03/2006", id_document_kind="card", name_ar=""),
        format="json",
    )

    assert response.status_code == 400
    assert set(response.json()["field_errors"]) == {"birth_date", "id_document_kind", "name_ar"}
    assert not Student.objects.exists()


@pytest.mark.django_db
def test_the_list_holds_the_callers_departments_and_a_file_outside_them_is_not_found(
    client_for: ClientFor,
    registrar: User,
    accountant: User,
    chief: User,
    program: Program,
    ba_program: Program,
    year: AcademicYear,
) -> None:
    inside = enroll_directly(program, year, chief).student
    outside = enroll_directly(ba_program, year, chief).student

    for actor in (registrar, accountant):
        client = client_for(actor)
        assert numbers(client.get(STUDENTS)) == ["IT-00001"]
        assert client.get(f"{STUDENTS}{inside.pk}/").status_code == 200
        assert client.get(f"{STUDENTS}{outside.pk}/").status_code == 404
    assert numbers(client_for(chief).get(STUDENTS)) == ["BA-00001", "IT-00001"]


IDENTITY = {
    "birth_date",
    "nationality",
    "id_document_kind",
    "id_document_kind_label",
    "id_document_no",
    "phone",
    "guardian_name",
    "guardian_phone",
    "guardian_address",
    "guardian_occupation",
    "prior_certificate_type",
    "prior_certificate_date",
}


@pytest.mark.django_db
def test_finance_reads_who_the_student_is_but_not_their_identity_or_guardian(
    client_for: ClientFor,
    registrar: User,
    accountant: User,
    make_user: MakeUser,
    assign: Assign,
    chief: User,
    program: Program,
    ba_program: Program,
    year: AcademicYear,
) -> None:
    """F-081: finance reads a file to collect on it, so it is shown the name, both numbers,
    the email for the receipt and the enrollments; the registry is shown all of it."""
    student = enroll_directly(program, year, chief).student
    url = f"{STUDENTS}{student.pk}/"
    finance_manager, ba_registrar = make_user("المدير المالي"), make_user("مسجل إدارة الأعمال")
    assign(finance_manager, Role.FINANCE_MANAGER)
    # A registrar of another department who also collects in this one is finance here.
    assign(ba_registrar, Role.REGISTRAR, department=ba_program.department)
    assign(ba_registrar, Role.ACCOUNTANT, department=program.department)

    for writer in (registrar, chief):
        file = client_for(writer).get(url).json()
        assert file.keys() >= IDENTITY
        assert file["identity_shown"] is True

    for reader in (accountant, finance_manager, ba_registrar):
        file = client_for(reader).get(url).json()
        assert not IDENTITY & file.keys(), reader
        assert file["identity_shown"] is False
        assert {"name_ar", "name_en", "system_no", "university_no", "email"} <= file.keys()
        assert file["enrollments"][0]["program"]["department"]["code"] == "IT"


@pytest.mark.django_db
def test_a_caller_outside_registry_and_finance_is_refused_not_shown_an_empty_list(
    client_for: ClientFor, make_user: MakeUser, assign: Assign, program: Program, year: AcademicYear
) -> None:
    dean, nobody = make_user("العميد"), make_user("بلا دور")
    assign(dean, Role.DEAN)
    student = enroll_directly(program, year, dean).student

    for actor in (dean, nobody):
        client = client_for(actor)
        listed, opened = client.get(STUDENTS), client.get(f"{STUDENTS}{student.pk}/")
        assert (listed.status_code, listed.json()["code"]) == (403, "ROLE_REQUIRED")
        assert (opened.status_code, opened.json()["code"]) == (403, "ROLE_REQUIRED")


@pytest.mark.django_db
def test_a_student_in_two_departments_shows_each_caller_only_their_own_enrollment(
    client_for: ClientFor,
    registrar: User,
    chief: User,
    program: Program,
    ba_program: Program,
    year: AcademicYear,
) -> None:
    first = enroll_directly(program, year, chief)
    Enrollment.objects.create(
        student=first.student,
        program=ba_program,
        admission_year=year,
        study_start_year=year,
        admission_path="regular",
        currency_id="SDG",
        tuition_annual_base="500000.00",
        tuition_annual_net="500000.00",
        created_by=chief,
    )
    url = f"{STUDENTS}{first.student.pk}/"

    def departments(actor: User) -> list[str]:
        file = client_for(actor).get(url).json()
        return sorted(row["program"]["department"]["code"] for row in file["enrollments"])

    listed = client_for(registrar).get(STUDENTS).json()["results"]
    after_a_command = client_for(registrar).post(
        f"{url}contact/",
        {"phone": "0999111222", "guardian_name": "عثمان الطيب", "guardian_phone": "0123456789"},
        format="json",
    )

    assert [
        row["program"]["department"]["code"] for row in after_a_command.json()["enrollments"]
    ] == ["IT"]
    assert departments(registrar) == ["IT"]
    assert departments(chief) == ["BA", "IT"]
    assert [[row["department_code"] for row in student["enrollments"]] for student in listed] == [
        ["IT"]
    ]


@pytest.mark.django_db
def test_search_finds_by_any_spelling_of_the_name_and_by_either_number(
    client_for: ClientFor, chief: User, program: Program, year: AcademicYear
) -> None:
    admit(chief, program, year, university_no="2026-IT-001")
    admit(
        chief,
        program,
        year,
        id_document_no="A2",
        name_ar="منى خالد عبد الله",
        name_en="Mona Khalid Abdalla",
    )
    client = client_for(chief)

    def found(text: str) -> list[str]:
        return numbers(client.get(STUDENTS, {"q": text}))

    assert found("احمد") == ["IT-00001"]
    assert found("أَحمد  مصطفي") == ["IT-00001"]
    assert found("مصطفى أحمد") == ["IT-00001"]
    assert found("MONA") == ["IT-00002"]
    assert found("khalid mona") == ["IT-00002"]
    assert found("it-00002") == ["IT-00002"]
    assert found("٠٠٠٠٢") == ["IT-00002"]
    assert found("2026-it") == ["IT-00001"]
    assert found("أحمد خالد") == []
    assert found("   ") == ["IT-00001", "IT-00002"]


@pytest.mark.django_db
def test_the_list_narrows_to_a_department_or_a_program(
    client_for: ClientFor,
    chief: User,
    program: Program,
    ba_program: Program,
    it_department: Department,
    year: AcademicYear,
) -> None:
    enroll_directly(program, year, chief)
    enroll_directly(ba_program, year, chief)
    client = client_for(chief)

    assert numbers(client.get(STUDENTS, {"department": it_department.pk})) == ["IT-00001"]
    assert numbers(client.get(STUDENTS, {"program": ba_program.pk})) == ["BA-00001"]
    assert numbers(client.get(STUDENTS, {"program": "x"})) == ["BA-00001", "IT-00001"]


@pytest.mark.django_db
def test_the_list_narrows_to_a_state_inside_the_callers_departments(
    client_for: ClientFor,
    chief: User,
    registrar: User,
    program: Program,
    ba_program: Program,
    year: AcademicYear,
) -> None:
    studying = enroll_directly(program, year, chief)
    frozen = enroll_directly(program, year, chief, serial=2)
    outside = enroll_directly(ba_program, year, chief)
    Enrollment.objects.filter(pk__in=[frozen.pk, outside.pk]).update(admin_status="frozen")

    def found(viewer: User, state: str) -> list[int]:
        answer = client_for(viewer).get(STUDENTS, {"status": state})
        assert answer.status_code == 200
        return sorted(row["enrollments"][0]["id"] for row in answer.json()["results"])

    assert found(chief, "frozen") == sorted([frozen.pk, outside.pk])
    assert found(chief, "active") == [studying.pk]
    assert found(chief, "withdrawn") == []
    # The IT registrar asks the same and gets the IT student alone.
    assert found(registrar, "frozen") == [frozen.pk]
    # A state the system does not know narrows nothing.
    assert len(found(chief, "nonsense")) == 3


@pytest.mark.django_db
def test_the_list_narrows_to_a_cohort(
    client_for: ClientFor, chief: User, program: Program, year: AcademicYear
) -> None:
    later = AcademicYear.objects.create(start_year=2027, opened_by=chief)
    enroll_directly(program, year, chief)
    enroll_directly(program, later, chief, serial=2)
    client = client_for(chief)

    assert numbers(client.get(STUDENTS, {"year": year.pk})) == ["IT-00001"]
    assert numbers(client.get(STUDENTS, {"year": later.pk})) == ["IT-00002"]
    assert numbers(client.get(STUDENTS, {"year": "x"})) == ["IT-00001", "IT-00002"]


@pytest.mark.django_db
def test_the_list_narrows_to_how_the_last_term_studied_stands(
    client_for: ClientFor, chief: User, registrar: User, program: Program, year: AcademicYear
) -> None:
    first, second = (Term.objects.get(year=year, half=half) for half in Term.Half)
    paid = enroll_directly(program, year, chief)
    owing = enroll_directly(program, year, chief, serial=2)
    fresh = enroll_directly(program, year, chief, serial=3)
    cancelled = enroll_directly(program, year, chief, serial=4)
    full = enroll_directly(program, year, chief, serial=5)

    def studied(enrollment: Enrollment, term: Term, payment: str, **more: Any) -> None:
        TermRegistration.objects.create(
            enrollment=enrollment,
            term=term,
            level_no=1,
            semester_no=term.half,
            payment_status=payment,
            created_by=chief,
            **more,
        )

    # The last term decides: paid in the first, not yet in the second, is unregistered.
    studied(paid, first, "unregistered")
    studied(paid, second, "registered")
    studied(owing, first, "registered")
    studied(owing, second, "unregistered")
    # A term a suspension took back is no term studied: this one was never registered.
    studied(cancelled, first, "unregistered", academic_decision="cancelled")
    studied(full, first, "fully_registered")

    def found(viewer: User, registration: str) -> list[str]:
        return numbers(client_for(viewer).get(STUDENTS, {"registration": registration}))

    assert found(chief, "registered") == ["IT-00001", "IT-00005"]
    assert found(chief, "unregistered") == ["IT-00002"]
    assert found(chief, "none") == ["IT-00003", "IT-00004"]
    assert len(found(chief, "nonsense")) == 5
    # Inside the caller's departments, as every filter.
    assert found(registrar, "unregistered") == ["IT-00002"]
    assert fresh.registrations.count() == 0


@pytest.mark.django_db
def test_the_list_narrows_to_the_year_and_semester_of_the_last_term_studied(
    client_for: ClientFor,
    chief: User,
    registrar: User,
    program: Program,
    ba_program: Program,
    year: AcademicYear,
) -> None:
    """What the row shows is what narrows it: the last term studied, not the year of admission."""
    later = AcademicYear.objects.create(start_year=2027, opened_by=chief)
    terms = {
        (held.start_year, half): Term.objects.get_or_create(year=held, half=half)[0]
        for held in (year, later)
        for half in Term.Half.values
    }
    behind = enroll_directly(program, year, chief)
    moved = enroll_directly(program, year, chief, serial=2)
    taken_back = enroll_directly(program, year, chief, serial=3)
    enroll_directly(program, year, chief, serial=4)
    outside = enroll_directly(ba_program, year, chief)

    def studied(enrollment: Enrollment, term: Term, semester_no: int, **more: Any) -> None:
        TermRegistration.objects.create(
            enrollment=enrollment,
            term=term,
            level_no=(semester_no + 1) // 2,
            semester_no=semester_no,
            created_by=chief,
            **more,
        )

    first = year.start_year
    studied(behind, terms[first, 1], 1)
    studied(moved, terms[first, 1], 1)
    studied(moved, terms[first, 2], 2)
    studied(moved, terms[first + 1, 1], 3)
    # A term taken back is no term studied: this one still stands in the first.
    studied(taken_back, terms[first, 1], 1)
    studied(taken_back, terms[first + 1, 1], 3, academic_decision="cancelled")
    studied(outside, terms[first + 1, 1], 3)

    def found(viewer: User, **asked: Any) -> list[str]:
        return numbers(client_for(viewer).get(STUDENTS, asked))

    assert found(chief, study_year=year.pk) == ["IT-00001", "IT-00003"]
    assert found(chief, study_year=later.pk) == ["BA-00001", "IT-00002"]
    assert found(chief, semester=1) == ["IT-00001", "IT-00003"]
    assert found(chief, semester=3) == ["BA-00001", "IT-00002"]
    # Passed through on the way to the third is not standing in it.
    assert found(chief, semester=2) == []
    # Together, and beside the year of admission, each narrows further.
    assert found(chief, study_year=later.pk, semester=3, year=year.pk) == ["BA-00001", "IT-00002"]
    assert found(chief, study_year=year.pk, semester=3) == []
    # Inside the caller's departments, as every filter.
    assert found(registrar, semester=3) == ["IT-00002"]
    # A value that is no number narrows nothing, and one no semester has finds no one.
    assert len(found(chief, semester="x", study_year="x")) == 5
    assert found(chief, semester="9" * 25) == []
    assert found(chief, study_year="9" * 25) == []


@pytest.mark.django_db
def test_filters_narrow_the_rows_of_a_student_to_the_enrollments_that_match(
    client_for: ClientFor, chief: User, program: Program, ba_program: Program, year: AcademicYear
) -> None:
    later = AcademicYear.objects.create(start_year=2027, opened_by=chief)
    first = enroll_directly(program, year, chief)
    second = Enrollment.objects.create(
        student=first.student,
        program=ba_program,
        admission_year=later,
        study_start_year=later,
        admission_path="regular",
        currency_id="SDG",
        tuition_annual_base="600000.00",
        tuition_annual_net="600000.00",
        created_by=chief,
    )

    answer = client_for(chief).get(STUDENTS, {"year": later.pk}).json()["results"]

    assert [[row["id"] for row in student["enrollments"]] for student in answer] == [[second.pk]]


@pytest.mark.django_db
def test_listing_many_students_costs_the_same_few_queries(
    client_for: ClientFor, chief: User, program: Program, year: AcademicYear
) -> None:
    client = client_for(chief)
    enroll_directly(program, year, chief)
    with CaptureQueriesContext(connection) as few:
        client.get(STUDENTS)
    for serial in range(2, 12):
        enroll_directly(program, year, chief, serial=serial)

    with CaptureQueriesContext(connection) as many:
        response = client.get(STUDENTS)

    assert response.json()["count"] == 11
    assert len(many) == len(few)


@pytest.mark.django_db
def test_contact_correction_and_documents_over_http_return_the_updated_file(
    client_for: ClientFor, registrar: User, program: Program, year: AcademicYear
) -> None:
    client = client_for(registrar)
    file = client.post(STUDENTS, payload(program, year), format="json").json()
    student, enrollment = file["id"], file["enrollments"][0]["id"]

    contact = client.post(
        f"{STUDENTS}{student}/contact/",
        {"phone": "0999111222", "guardian_name": "إبراهيم مصطفى", "guardian_phone": "0123456789"},
        format="json",
    )
    correction = client.post(
        f"{STUDENTS}{student}/correction/",
        {
            **{name: file[name] for name in ("name_en", "birth_date", "nationality")},
            "name_ar": "أحمد إبراهيم المصطفى",
            "id_document_kind": "passport",
            "id_document_no": "p1234567",
            "reason": "خطأ في الإدخال",
        },
        format="json",
    )
    docs = client.post(
        f"{STUDENTS}enrollments/{enrollment}/docs-status/",
        {"complete": False, "note": "أصل الشهادة"},
        format="json",
    )
    unreasoned = client.post(
        f"{STUDENTS}{student}/correction/",
        {name: file[name] for name in ("name_ar", "name_en", "birth_date", "nationality")}
        | {"id_document_kind": "passport", "id_document_no": "P1"},
        format="json",
    )

    assert (contact.status_code, contact.json()["phone"]) == (200, "0999111222")
    assert (correction.status_code, correction.json()["id_document_no"]) == (200, "P1234567")
    assert correction.json()["name_ar"] == "أحمد إبراهيم المصطفى"
    assert docs.status_code == 200
    assert docs.json()["enrollments"][0]["docs_status"] == "pending"
    assert docs.json()["enrollments"][0]["docs_note"] == "أصل الشهادة"
    assert (unreasoned.status_code, set(unreasoned.json()["field_errors"])) == (400, {"reason"})


@pytest.mark.django_db
def test_certificate_kinds_are_listed_with_the_currency_each_is_charged_in(
    client_for: ClientFor, make_user: MakeUser
) -> None:
    client = client_for(make_user("بلا دور"))

    def listed() -> list[tuple[str, str]]:
        rows = client.get(f"{STUDENTS}certificate-types/").json()
        return [(row["code"], row["currency"]) for row in rows]

    everything = listed()
    PriorCertificateType.objects.filter(code="foreign").update(is_active=False)

    assert everything == [("sudanese", "SDG"), ("foreign", "USD")]
    assert listed() == [("sudanese", "SDG")]
