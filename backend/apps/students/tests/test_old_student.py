"""An old student's file, opened one at a time by the registrar (2026-12-10).

A student who studied at the college before the system is a new student with a
history: the terms of past years are written closed and raise nothing, and the
next registration follows the last of them with the tuition the registrar typed.
"""

from datetime import date
from decimal import Decimal
from typing import Any

import pytest

from apps.audit.models import AuditEvent
from apps.college.models import AcademicYear, Program, Term
from apps.college.tests.closing import as_closed
from apps.fees import services as fees
from apps.fees.models import Charge
from apps.fees.tests.conftest import fee, first_term  # noqa: F401 - shared with the fees tests
from apps.identity.models import User
from apps.kernel.errors import Conflict, DomainError, InvalidInput, InvalidState, NotAllowed
from apps.students import services
from apps.students.models import Enrollment, Student, TermRegistration
from apps.students.tests.conftest import certificate
from conftest import ClientFor

OLD = "/api/v1/students/old/"
D = Decimal


@pytest.fixture
def past(chief: User) -> dict[int, AcademicYear]:
    """Two years the college closed before the system: 2024-2025 and 2025-2026."""
    years = {}
    for start in (2024, 2025):
        year = AcademicYear.objects.create(start_year=start, opened_by=chief, **as_closed(chief))
        for half in Term.Half:
            Term.objects.create(year=year, half=half)
        years[start] = year
    return years


def terms(past: dict[int, AcademicYear]) -> list[tuple[int, int]]:
    """Four terms in order: semesters 1 to 4 over the two closed years."""
    studied = []
    for index, start in enumerate((2024, 2025)):
        for half in (1, 2):
            studied.append((past[start].terms.get(half=half).pk, index * 2 + half))
    return studied


def values(program: Program, past: dict[int, AcademicYear], **changes: Any) -> dict[str, Any]:
    base: dict[str, Any] = {
        "program_id": program.pk,
        "admission_year_id": past[2024].pk,
        "name_ar": "خالد عمر الأمين",
        "name_en": "Khalid Omar Alamin",
        "birth_date": date(2005, 1, 20),
        "nationality": "سوداني",
        "id_document_kind": "national_id",
        "id_document_no": "120-1122-3344",
        "phone": "0912345678",
        "guardian_name": "عمر الأمين",
        "guardian_phone": "0123456789",
        "prior_certificate_type_id": certificate("sudanese").pk,
        "prior_certificate_date": date(2024, 6, 30),
        "tuition_annual": D("450000.00"),
        "registrations": terms(past),
    }
    return {**base, **changes}


def refused(actor: User, **given: Any) -> DomainError:
    with pytest.raises(DomainError) as caught:
        services.open_old_file(actor=actor, **given)
    assert not Student.objects.exists()
    return caught.value


@pytest.mark.django_db
def test_the_past_terms_are_closed_and_cost_nothing_and_the_tuition_is_the_one_typed(
    registrar: User, program: Program, past: dict[int, AcademicYear]
) -> None:
    student = services.open_old_file(actor=registrar, **values(program, past))

    enrollment = Enrollment.objects.get(student=student)
    assert student.system_no == "IT-00001"
    assert (enrollment.admission_year, enrollment.study_start_year) == (past[2024], past[2024])
    assert (enrollment.tuition_annual_base, enrollment.entry_discount) == (D("450000.00"), D("0"))
    assert enrollment.tuition_annual_net == D("450000.00")
    assert (enrollment.admin_status, enrollment.docs_status) == ("active", "complete")
    history = TermRegistration.objects.filter(enrollment=enrollment).order_by("semester_no")
    assert [(row.term.year.start_year, row.term.half, row.semester_no) for row in history] == [
        (2024, 1, 1),
        (2024, 2, 2),
        (2025, 1, 3),
        (2025, 2, 4),
    ]
    assert {row.kind for row in history} == {TermRegistration.Kind.HISTORICAL}
    assert not Charge.objects.exists()
    event = AuditEvent.objects.get(action="students.student.open_old")
    assert event.actor == registrar
    assert (event.data["tuition_annual"], len(event.data["terms"])) == ("450000.00", 4)
    assert not AuditEvent.objects.filter(action="students.student.import").exists()


@pytest.mark.django_db
def test_the_next_registration_follows_the_last_past_term_and_raises_the_typed_tuition(
    registrar: User,
    program: Program,
    past: dict[int, AcademicYear],
    first_term: Term,  # noqa: F811
) -> None:
    student = services.open_old_file(actor=registrar, **values(program, past))
    enrollment = Enrollment.objects.get(student=student)

    fees.register_for_term(
        actor=registrar, enrollment_id=enrollment.pk, term_id=first_term.pk, semester_no=5
    )

    raised = Charge.objects.filter(enrollment=enrollment)
    assert {charge.term.year.start_year for charge in raised} == {2026}
    tuition = sorted(
        (charge.term.half, charge.original) for charge in raised if charge.fee_type == "tuition"
    )
    assert tuition == [(1, D("225000.00")), (2, D("225000.00"))]
    statement = fees.statement(registrar, enrollment.pk)
    # The years before the system stand on the statement and owe nothing.
    assert statement.remaining == sum(charge.net for charge in raised)


@pytest.mark.django_db
def test_a_missing_document_and_a_later_start_of_study_are_kept(
    registrar: User, program: Program, past: dict[int, AcademicYear]
) -> None:
    later = [(past[2025].terms.get(half=half).pk, half) for half in (1, 2)]
    student = services.open_old_file(
        actor=registrar,
        **values(
            program,
            past,
            study_start_year_id=past[2025].pk,
            registrations=later,
            docs_complete=False,
            docs_note="أصل الشهادة",
        ),
    )

    enrollment = Enrollment.objects.get(student=student)
    assert enrollment.study_start_year == past[2025]
    assert (enrollment.docs_status, enrollment.docs_note) == ("pending", "أصل الشهادة")


@pytest.mark.django_db
def test_only_a_registrar_of_the_department_opens_the_file(
    registrar: User,
    accountant: User,
    program: Program,
    ba_program: Program,
    past: dict[int, AcademicYear],
) -> None:
    outside = refused(registrar, **values(ba_program, past))
    assert isinstance(outside, InvalidState)
    assert outside.code == "PROGRAM_NOT_FOUND"

    reader = refused(accountant, **values(program, past))
    assert isinstance(reader, NotAllowed)
    assert reader.code == "ROLE_REQUIRED"
    assert not AuditEvent.objects.filter(action="students.student.open_old").exists()


@pytest.mark.django_db
def test_sent_again_the_form_is_refused_with_the_file_it_opened(
    registrar: User, program: Program, past: dict[int, AcademicYear]
) -> None:
    student = services.open_old_file(actor=registrar, **values(program, past))

    with pytest.raises(Conflict) as again:
        services.open_old_file(actor=registrar, **values(program, past))

    assert again.value.code == "STUDENT_EXISTS"
    assert again.value.state["student_id"] == student.pk
    assert Student.objects.count() == 1
    assert TermRegistration.objects.count() == 4
    assert AuditEvent.objects.filter(action="students.student.open_old").count() == 1


@pytest.mark.django_db
def test_a_term_of_an_open_year_is_not_history(
    registrar: User, program: Program, year: AcademicYear, past: dict[int, AcademicYear]
) -> None:
    current = year.terms.get(half=1)
    error = refused(
        registrar, **values(program, past, registrations=[*terms(past), (current.pk, 5)])
    )

    assert isinstance(error, InvalidInput)
    assert error.code == "TERM_YEAR_OPEN"
    assert error.state["term_ids"] == [current.pk]


@pytest.mark.django_db
def test_a_term_of_a_year_the_college_did_not_study_in_is_not_history(
    registrar: User, chief: User, program: Program, year: AcademicYear
) -> None:
    from apps.college import services as college

    # Recorded before the two closed years exist, as a year before the open one.
    stopped = college.record_year_not_studied(
        actor=chief, start_year=2023, reason="توقف الدراسة بسبب الحرب", reference="قرار 1"
    )
    past = {
        start: AcademicYear.objects.create(start_year=start, opened_by=chief, **as_closed(chief))
        for start in (2024, 2025)
    }
    for one in past.values():
        for half in Term.Half:
            Term.objects.create(year=one, half=half)
    term = stopped.terms.get(half=1)
    error = refused(
        registrar,
        **values(
            program,
            past,
            study_start_year_id=stopped.pk,
            admission_year_id=stopped.pk,
            registrations=[(term.pk, 1), *[(pk, n + 1) for pk, n in terms(past)]],
        ),
    )

    assert (type(error), error.code, error.state["term_id"]) == (
        InvalidInput,
        "TERM_YEAR_NOT_STUDIED",
        term.pk,
    )
    assert "2023-2024" in error.message
    assert not Student.objects.exists()


@pytest.mark.django_db
@pytest.mark.parametrize(
    ("changes", "code"),
    [
        ({"registrations": []}, "PAST_TERMS_REQUIRED"),
        ({"tuition_annual": D("0")}, "TUITION_NOT_POSITIVE"),
        ({"tuition_annual": D("100.005")}, "TUITION_PLACES"),
        ({"docs_complete": False}, "DOCS_NOTE_REQUIRED"),
    ],
)
def test_what_the_form_must_say_is_asked_for_and_nothing_is_written(
    registrar: User,
    program: Program,
    past: dict[int, AcademicYear],
    changes: dict[str, Any],
    code: str,
) -> None:
    assert refused(registrar, **values(program, past, **changes)).code == code


@pytest.mark.django_db
def test_the_terms_keep_the_rules_of_a_history(
    registrar: User, program: Program, past: dict[int, AcademicYear]
) -> None:
    first, second = (past[2024].terms.get(half=half).pk for half in (1, 2))
    backwards = refused(registrar, **values(program, past, registrations=[(first, 3), (second, 2)]))
    assert backwards.code == "SEMESTERS_GO_BACK"
    twice = refused(registrar, **values(program, past, registrations=[(first, 1), (first, 1)]))
    assert twice.code == "TERMS_INVALID"
    early = refused(
        registrar,
        **values(program, past, study_start_year_id=past[2025].pk, registrations=[(first, 1)]),
    )
    assert early.code == "TERM_BEFORE_STUDY_START"


@pytest.mark.django_db
def test_over_http_the_file_comes_back_and_a_malformed_form_names_its_fields(
    client_for: ClientFor,
    registrar: User,
    accountant: User,
    program: Program,
    past: dict[int, AcademicYear],
) -> None:
    body = values(program, past)
    body.update(
        birth_date="2005-01-20",
        prior_certificate_date="2024-06-30",
        tuition_annual="450000.00",
        registrations=[{"term_id": term, "semester_no": no} for term, no in terms(past)],
    )
    client = client_for(registrar)

    missing = client.post(OLD, {**body, "registrations": [], "tuition_annual": ""}, format="json")
    assert missing.status_code == 400
    assert set(missing.json()["field_errors"]) == {
        "registrations.non_field_errors",
        "tuition_annual",
    }
    endless = client.post(OLD, {**body, "registrations": body["registrations"] * 6}, format="json")
    assert (endless.status_code, set(endless.json()["field_errors"])) == (400, {"registrations"})
    assert client_for(accountant).post(OLD, body, format="json").status_code == 403
    assert not Student.objects.exists()

    opened = client.post(OLD, body, format="json")
    assert opened.status_code == 201, opened.content
    file = opened.json()
    assert (file["system_no"], file["identity_shown"]) == ("IT-00001", True)
    enrollment = file["enrollments"][0]
    assert (enrollment["tuition_annual_net"], enrollment["currency"]) == ("450000.00", "SDG")
    again = client.post(OLD, body, format="json")
    assert (again.status_code, again.json()["code"]) == (409, "STUDENT_EXISTS")
