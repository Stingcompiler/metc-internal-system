"""Opening a student file: who may, what is fixed at admission, and what is refused."""

import threading
import time
from collections.abc import Callable
from datetime import date
from decimal import Decimal
from typing import Any

import pytest
from django.db import IntegrityError, connection, transaction
from django.utils import timezone

from apps.audit.models import AuditEvent, DocumentCounter
from apps.college.models import AcademicYear, Department, Program, ProgramTariff
from apps.college.tests.closing import as_closed
from apps.identity.models import User
from apps.kernel.errors import Conflict, DomainError, InvalidInput, InvalidState, NotAllowed
from apps.permits import services as permits
from apps.students.models import Enrollment, Student
from apps.students.tests.conftest import admit, certificate
from conftest import MakeUser, enroll_directly


def nothing_written() -> bool:
    return not (
        Student.objects.exists()
        or Enrollment.objects.exists()
        or DocumentCounter.objects.filter(document_type="student").exists()
        or AuditEvent.objects.filter(action="students.student.admit").exists()
    )


# What admission fixes.


@pytest.mark.django_db
def test_the_registrar_opens_a_file_and_the_enrollment_fixes_currency_and_tuition(
    registrar: User, program: Program, year: AcademicYear
) -> None:
    student = admit(registrar, program, year, email=" Ahmed@Example.com ")

    assert (student.system_no, student.name_ar, student.created_by) == (
        "IT-00001",
        "أحمد إبراهيم مصطفى",
        registrar,
    )
    assert (student.id_document_no, student.phone, student.guardian_phone, student.email) == (
        "119-8765-4321",
        "0912345678",
        "+249123456789",
        "ahmed@example.com",
    )
    assert student.name_search == "احمد ابراهيم مصطفي ahmed ibrahim mustafa"
    enrollment = student.enrollments.get()
    assert (enrollment.program, enrollment.admission_year, enrollment.study_start_year) == (
        program,
        year,
        year,
    )
    assert (enrollment.currency_id, enrollment.admission_path, enrollment.entry_level_no) == (
        "SDG",
        "regular",
        1,
    )
    assert (
        enrollment.tuition_annual_base,
        enrollment.entry_discount,
        enrollment.tuition_annual_net,
    ) == (Decimal("600000.00"), Decimal("0.00"), Decimal("600000.00"))
    assert (enrollment.docs_status, enrollment.docs_note, enrollment.admin_status) == (
        "complete",
        "",
        "active",
    )
    event = AuditEvent.objects.get(action="students.student.admit")
    assert (event.actor, event.object_id) == (registrar, str(student.pk))
    assert event.data["currency"] == "SDG"
    assert event.data["tuition_annual"] == "600000.00"


@pytest.mark.django_db
def test_a_non_sudanese_certificate_is_charged_in_dollars_at_the_dollar_tariff(
    registrar: User, program: Program, year: AcademicYear
) -> None:
    student = admit(registrar, program, year, prior_certificate_type_id=certificate("foreign").pk)

    enrollment = student.enrollments.get()
    assert (enrollment.currency_id, enrollment.tuition_annual_net) == ("USD", Decimal("600.00"))


@pytest.mark.django_db
def test_a_later_tariff_leaves_the_tuition_of_an_admitted_student_as_it_was(
    registrar: User, program: Program, year: AcademicYear
) -> None:
    student = admit(registrar, program, year)

    ProgramTariff.objects.filter(program=program).update(annual_amount=Decimal("900000.00"))
    later = admit(registrar, program, year, id_document_no="P0000002", name_ar="منى خالد")

    assert student.enrollments.get().tuition_annual_net == Decimal("600000.00")
    assert later.enrollments.get().tuition_annual_net == Decimal("900000.00")


@pytest.mark.django_db
def test_the_tuition_is_the_tariff_of_the_students_own_admission_year(
    registrar: User, chief: User, program: Program, year: AcademicYear
) -> None:
    for start, amount in ((2025, "450000.00"), (2027, "750000.00")):
        cohort = AcademicYear.objects.create(start_year=start, opened_by=chief)
        ProgramTariff.objects.create(
            program=program,
            cohort_year=cohort,
            currency_id="SDG",
            annual_amount=Decimal(amount),
            set_by=chief,
        )

    student = admit(registrar, program, year)

    assert student.enrollments.get().tuition_annual_base == Decimal("600000.00")


@pytest.mark.django_db
def test_system_numbers_follow_the_sequence_of_each_department(
    chief: User, program: Program, ba_program: Program, year: AcademicYear
) -> None:
    numbers = [
        admit(chief, program, year, id_document_no="A1").system_no,
        admit(chief, ba_program, year, id_document_no="A2").system_no,
        admit(chief, program, year, id_document_no="A3").system_no,
    ]

    assert numbers == ["IT-00001", "BA-00001", "IT-00002"]


@pytest.mark.django_db
def test_a_file_may_open_while_an_admission_document_is_awaited(
    registrar: User, program: Program, year: AcademicYear
) -> None:
    student = admit(registrar, program, year, docs_complete=False, docs_note="  أصل   الشهادة ")

    enrollment = student.enrollments.get()
    assert (enrollment.docs_status, enrollment.docs_note) == ("pending", "أصل الشهادة")


@pytest.mark.django_db
def test_a_transfer_enters_at_a_higher_level_with_its_qualification_and_decision(
    registrar: User, program: Program, year: AcademicYear
) -> None:
    student = admit(
        registrar,
        program,
        year,
        admission_path="transfer",
        entry_level_no=3,
        prior_qualification="دبلوم تقني",
        entry_decision_reference="ق/2026/17",
    )

    enrollment = student.enrollments.get()
    assert (enrollment.admission_path, enrollment.entry_level_no) == ("transfer", 3)
    assert (enrollment.prior_qualification, enrollment.entry_decision_reference) == (
        "دبلوم تقني",
        "ق/2026/17",
    )


# Who may.


@pytest.mark.django_db
def test_finance_and_outsiders_cannot_open_a_file(
    accountant: User, make_user: MakeUser, program: Program, year: AcademicYear
) -> None:
    for actor in (accountant, make_user("بلا دور")):
        with pytest.raises(NotAllowed) as refusal:
            admit(actor, program, year)
        assert refusal.value.code == "ROLE_REQUIRED"

    assert nothing_written()


@pytest.mark.django_db
def test_a_registrar_admits_only_into_programs_of_own_departments(
    registrar: User, chief: User, ba_program: Program, year: AcademicYear
) -> None:
    with pytest.raises(InvalidState) as refusal:
        admit(registrar, ba_program, year)

    assert refusal.value.code == "PROGRAM_NOT_FOUND"
    assert nothing_written()
    assert admit(chief, ba_program, year).system_no == "BA-00001"


@pytest.mark.django_db
def test_a_registrar_whose_assignment_was_withdrawn_cannot_open_a_file(
    registrar: User, chief: User, program: Program, year: AcademicYear
) -> None:
    registrar.role_assignments.update(
        revoked_at=timezone.now(), revoked_by=chief, revoke_reason="نقل"
    )

    with pytest.raises(NotAllowed):
        admit(registrar, program, year)

    assert nothing_written()


@pytest.mark.django_db
def test_a_deactivated_registrar_cannot_open_a_file(
    registrar: User, program: Program, year: AcademicYear
) -> None:
    User.objects.filter(pk=registrar.pk).update(is_active=False)
    registrar.refresh_from_db()

    with pytest.raises(NotAllowed):
        admit(registrar, program, year)

    assert nothing_written()


# Sending it twice.


@pytest.mark.django_db
def test_sending_the_same_admission_twice_names_the_file_and_adds_nothing(
    registrar: User, program: Program, year: AcademicYear
) -> None:
    first = admit(registrar, program, year)

    with pytest.raises(Conflict) as refusal:
        admit(registrar, program, year, id_document_no=" 119-8765-4321 ")

    assert refusal.value.code == "STUDENT_EXISTS"
    assert refusal.value.state == {"student_id": first.pk, "system_no": "IT-00001"}
    assert (Student.objects.count(), Enrollment.objects.count()) == (1, 1)
    assert AuditEvent.objects.filter(action="students.student.admit").count() == 1
    # The refused attempt gave its number back: the next file is the second, not the third.
    assert admit(registrar, program, year, id_document_no="P0000002").system_no == "IT-00002"


@pytest.mark.django_db
def test_a_file_in_another_department_is_refused_without_being_named(
    registrar: User, chief: User, program: Program, ba_program: Program, year: AcademicYear
) -> None:
    admit(chief, ba_program, year)

    with pytest.raises(Conflict) as hidden:
        admit(registrar, program, year)
    with pytest.raises(Conflict) as named:
        admit(chief, program, year)

    assert (hidden.value.code, hidden.value.state) == ("STUDENT_EXISTS", {})
    assert "قسم آخر" in hidden.value.message
    assert named.value.state["system_no"] == "BA-00001"
    assert Student.objects.count() == 1


@pytest.mark.django_db
def test_a_university_number_belongs_to_one_student_and_may_be_left_empty(
    registrar: User, program: Program, year: AcademicYear
) -> None:
    first = admit(registrar, program, year, university_no=" 2026-it-٠٠١ ")
    admit(registrar, program, year, id_document_no="A2")
    admit(registrar, program, year, id_document_no="A3")

    with pytest.raises(Conflict) as refusal:
        admit(registrar, program, year, id_document_no="A4", university_no="2026-IT-001")

    assert first.university_no == "2026-IT-001"
    assert refusal.value.code == "UNIVERSITY_NO_TAKEN"
    assert refusal.value.state["student_id"] == first.pk
    assert Student.objects.count() == 3


@pytest.mark.django_db(transaction=True)
def test_two_registrars_opening_the_same_file_at_once_leave_one_file(
    registrar: User, chief: User, program: Program, year: AcademicYear
) -> None:
    start = threading.Barrier(2)
    outcomes: list[str] = []

    def attempt(actor: User) -> None:
        try:
            start.wait(timeout=10)
            outcomes.append(admit(actor, program, year).system_no)
        except DomainError as error:
            outcomes.append(error.code)
        finally:
            connection.close()

    threads = [threading.Thread(target=attempt, args=(actor,)) for actor in (registrar, chief)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=20)

    assert sorted(outcomes) == ["IT-00001", "STUDENT_EXISTS"]
    assert (Student.objects.count(), Enrollment.objects.count()) == (1, 1)
    assert DocumentCounter.objects.get(document_type="student", scope="IT").last_number == 1


@pytest.mark.django_db(transaction=True)
def test_an_admission_waits_for_a_change_to_its_year_and_then_sees_it(
    registrar: User, chief: User, program: Program, year: AcademicYear
) -> None:
    """Whoever closes a year holds its row; an admission must not slip in beside that."""
    holding = threading.Event()
    outcomes: list[str] = []

    def close_the_year() -> None:
        try:
            with transaction.atomic():
                permits.close_year(actor=chief, year_id=year.pk, reference="محضر الإقفال ١")
                holding.set()
                time.sleep(0.5)
        finally:
            holding.set()
            connection.close()

    def attempt() -> None:
        try:
            holding.wait(timeout=10)
            outcomes.append(admit(registrar, program, year).system_no)
        except DomainError as error:
            outcomes.append(error.code)
        finally:
            connection.close()

    threads = [threading.Thread(target=close_the_year), threading.Thread(target=attempt)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=20)

    assert outcomes == ["YEAR_CLOSED"]
    assert not Student.objects.exists()


@pytest.mark.django_db(transaction=True)
def test_files_opened_at_the_same_moment_get_consecutive_numbers(
    registrar: User, chief: User, program: Program, year: AcademicYear
) -> None:
    start = threading.Barrier(4)
    failures: list[BaseException] = []

    def attempt(index: int) -> None:
        try:
            start.wait(timeout=10)
            admit(chief if index % 2 else registrar, program, year, id_document_no=f"A{index}")
        except BaseException as error:  # reported by the assertion below
            failures.append(error)
        finally:
            connection.close()

    threads = [threading.Thread(target=attempt, args=(index,)) for index in range(4)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=20)

    assert failures == []
    assert sorted(Student.objects.values_list("system_no", flat=True)) == [
        "IT-00001",
        "IT-00002",
        "IT-00003",
        "IT-00004",
    ]


# What is refused.


@pytest.mark.django_db
@pytest.mark.parametrize(
    ("changes", "code"),
    [
        ({"name_ar": "   "}, "NAME_REQUIRED"),
        ({"name_en": ""}, "NAME_REQUIRED"),
        ({"nationality": " "}, "NATIONALITY_REQUIRED"),
        ({"id_document_kind": "library_card"}, "UNKNOWN_ID_DOCUMENT"),
        ({"id_document_no": "  "}, "ID_DOCUMENT_REQUIRED"),
        ({"birth_date": date(2999, 1, 1)}, "BIRTH_DATE_NOT_PAST"),
        ({"prior_certificate_date": date(2006, 3, 14)}, "CERTIFICATE_DATE_OUT_OF_RANGE"),
        ({"prior_certificate_date": date(2999, 1, 1)}, "CERTIFICATE_DATE_OUT_OF_RANGE"),
        ({"phone": "12345"}, "PHONE_INVALID"),
        ({"phone": "09123x5678"}, "PHONE_INVALID"),
        ({"guardian_phone": ""}, "PHONE_INVALID"),
        ({"guardian_name": " "}, "GUARDIAN_REQUIRED"),
        ({"email": "not-an-address"}, "EMAIL_INVALID"),
        ({"admission_path": "walk_in"}, "UNKNOWN_ADMISSION_PATH"),
        ({"entry_level_no": 2}, "ENTRY_LEVEL_NEEDS_A_DECISION"),
        ({"admission_path": "transfer"}, "TRANSFER_NOT_DOCUMENTED"),
        (
            {"admission_path": "bridging", "prior_qualification": "دبلوم"},
            "TRANSFER_NOT_DOCUMENTED",
        ),
        (
            {"admission_path": "bridging", "entry_decision_reference": "ق/1"},
            "TRANSFER_NOT_DOCUMENTED",
        ),
        (
            {
                "admission_path": "transfer",
                "prior_qualification": "دبلوم",
                "entry_decision_reference": "ق/1",
                "entry_level_no": 5,
            },
            "ENTRY_LEVEL_OUT_OF_RANGE",
        ),
        ({"docs_complete": False}, "DOCS_NOTE_REQUIRED"),
        ({"docs_complete": False, "docs_note": "   "}, "DOCS_NOTE_REQUIRED"),
    ],
)
def test_an_admission_with_a_missing_or_impossible_value_is_refused(
    registrar: User, program: Program, year: AcademicYear, changes: dict[str, Any], code: str
) -> None:
    with pytest.raises(InvalidInput) as refusal:
        admit(registrar, program, year, **changes)

    assert refusal.value.code == code
    assert nothing_written()


@pytest.mark.django_db
def test_admission_needs_an_open_year_an_active_program_a_tuition_and_a_known_certificate(
    registrar: User, chief: User, program: Program, year: AcademicYear, it_department: Department
) -> None:
    unpriced = Program.objects.create(
        department=it_department, name="نظم المعلومات", degree_level="diploma", last_semester_no=6
    )
    idle = Program.objects.create(
        department=it_department,
        name="برنامج موقوف",
        degree_level="diploma",
        last_semester_no=6,
        is_active=False,
    )
    closed = AcademicYear.objects.create(start_year=2020, opened_by=chief, **as_closed(chief))
    refusals: dict[str, Callable[[], Student]] = {
        "PROGRAM_INACTIVE": lambda: admit(registrar, idle, year),
        "YEAR_CLOSED": lambda: admit(registrar, program, closed),
        "YEAR_NOT_FOUND": lambda: admit(registrar, program, year, admission_year_id=999999),
        "PROGRAM_NOT_FOUND": lambda: admit(registrar, program, year, program_id=999999),
        "CERTIFICATE_TYPE_NOT_FOUND": lambda: admit(
            registrar, program, year, prior_certificate_type_id=999999
        ),
    }

    for code, attempt in refusals.items():
        with pytest.raises(InvalidState) as refusal:
            attempt()
        assert refusal.value.code == code
    # With no tariff to start from, the registrar types the tuition (2026-12-10).
    with pytest.raises(InvalidInput) as untyped:
        admit(registrar, unpriced, year)
    assert untyped.value.code == "TUITION_REQUIRED"

    assert nothing_written()


@pytest.mark.django_db
def test_a_certificate_kind_that_was_retired_is_no_longer_offered(
    registrar: User, program: Program, year: AcademicYear
) -> None:
    kind = certificate("foreign")
    kind.is_active = False
    kind.save(update_fields=["is_active"])

    with pytest.raises(InvalidState) as refusal:
        admit(registrar, program, year, prior_certificate_type_id=kind.pk)

    assert refusal.value.code == "CERTIFICATE_TYPE_NOT_FOUND"


# What the tables themselves refuse.


def _refused_by_the_table(model: Any, pk: int, **values: Any) -> bool:
    try:
        with transaction.atomic():
            model.objects.filter(pk=pk).update(**values)
            connection.check_constraints()
    except IntegrityError:
        return True
    return False


@pytest.mark.django_db
@pytest.mark.parametrize(
    "values",
    [
        {"tuition_annual_net": Decimal("599999.99")},
        {"entry_discount": Decimal("-1.00"), "tuition_annual_net": Decimal("600001.00")},
        {"tuition_annual_base": Decimal("0.00"), "tuition_annual_net": Decimal("0.00")},
        {"entry_discount": Decimal("700000.00"), "tuition_annual_net": Decimal("-100000.00")},
        {"docs_status": "pending"},
        {"docs_note": "أصل الشهادة"},
        {"admission_path": "transfer"},
        {"entry_level_no": 2},
        {"entry_level_no": 0},
        {"currency_id": "EUR"},
    ],
)
def test_the_enrollment_table_refuses_what_the_command_would(
    chief: User, program: Program, year: AcademicYear, values: dict[str, Any]
) -> None:
    from apps.treasury.models import Currency

    Currency.objects.get_or_create(code="EUR", defaults={"name": "اليورو"})
    enrollment = enroll_directly(program, year, chief)

    assert _refused_by_the_table(Enrollment, enrollment.pk, **values)


@pytest.mark.django_db
@pytest.mark.parametrize(
    "values",
    [
        {"name_ar": ""},
        {"name_search": ""},
        {"phone": ""},
        {"guardian_name": ""},
        {"id_document_no": "p123"},
        {"university_no": "it-1"},
        {"system_no": "IT-00002"},
        {"id_document_no": "IT000000002"},
        {"university_no": "U-2"},
    ],
)
def test_the_student_table_refuses_blanks_lower_case_numbers_and_duplicates(
    chief: User, program: Program, year: AcademicYear, values: dict[str, Any]
) -> None:
    student = enroll_directly(program, year, chief).student
    other = enroll_directly(program, year, chief, serial=2).student
    Student.objects.filter(pk=other.pk).update(university_no="U-2")

    assert _refused_by_the_table(Student, student.pk, **values)


@pytest.mark.django_db
def test_one_enrollment_per_student_program_and_admission_year(
    chief: User, program: Program, year: AcademicYear
) -> None:
    enrollment = enroll_directly(program, year, chief)

    with pytest.raises(IntegrityError), transaction.atomic():
        Enrollment.objects.create(
            student=enrollment.student,
            program=program,
            admission_year=year,
            study_start_year=year,
            admission_path="regular",
            currency_id="SDG",
            tuition_annual_base="600000.00",
            tuition_annual_net="600000.00",
            created_by=chief,
        )
