"""What the database keeps of a student's file, enrollment and term registration.

The enrollment's currency and tuition price every charge, and the registration's term
and enrollment say what a charge is for. No command writes them after the row is made,
so the table refuses whoever tries. The statuses are written by commands alone, and
the table takes only the words those commands write.
"""

from datetime import date
from decimal import Decimal
from typing import Any

import pytest
from django.db import DataError, IntegrityError, connection, transaction
from django.utils import timezone

from apps.college.models import AcademicYear, Program, Term
from apps.fees import services
from apps.identity.models import User
from apps.students.models import Enrollment, Student, TermRegistration
from apps.students.tests.conftest import admit


def refused(model: Any, pk: int, **values: Any) -> bool:
    """True when the table refuses the change, its end-of-transaction checks included."""
    try:
        with transaction.atomic():
            model.objects.filter(pk=pk).update(**values)
            with connection.cursor() as cursor:
                cursor.execute("SET CONSTRAINTS ALL IMMEDIATE")
                cursor.execute("SET CONSTRAINTS ALL DEFERRED")
    except (IntegrityError, DataError):
        return True
    return False


@pytest.fixture
def other(registrar: User, program: Program, year: AcademicYear) -> Enrollment:
    return admit(
        registrar,
        program,
        year,
        id_document_no="P7700001",
        name_ar="طالب آخر",
        name_en="Another Student",
    ).enrollments.get()


@pytest.fixture
def registration(chief: User, enrollment: Enrollment, first_term: Term) -> TermRegistration:
    services.register_for_term(
        actor=chief, enrollment_id=enrollment.pk, term_id=first_term.pk, semester_no=1
    )
    return TermRegistration.objects.get(enrollment=enrollment, term=first_term)


@pytest.mark.django_db
@pytest.mark.parametrize(
    "values",
    [
        {"currency_id": "USD"},
        {"tuition_annual_base": Decimal("1.00"), "tuition_annual_net": Decimal("1.00")},
        {"entry_discount": Decimal("1.00"), "tuition_annual_net": Decimal("599999.00")},
        {
            "admission_path": "bridging",
            "prior_qualification": "دبلوم",
            "entry_decision_reference": "ق/1",
        },
        {
            "entry_level_no": 2,
            "admission_path": "transfer",
            "prior_qualification": "x",
            "entry_decision_reference": "y",
        },
        {"created_at": timezone.now()},
    ],
)
def test_an_enrollment_keeps_what_its_admission_fixed(
    enrollment: Enrollment, values: dict[str, Any]
) -> None:
    assert refused(Enrollment, enrollment.pk, **values)


@pytest.mark.django_db
def test_an_enrollment_keeps_its_student_program_and_years(
    enrollment: Enrollment, other: Enrollment, ba_program: Program, chief: User
) -> None:
    later = AcademicYear.objects.create(
        start_year=enrollment.admission_year.start_year + 1, opened_by=chief
    )

    assert refused(Enrollment, enrollment.pk, student_id=other.student_id)
    assert refused(Enrollment, enrollment.pk, program_id=ba_program.pk)
    assert refused(Enrollment, enrollment.pk, admission_year_id=later.pk)
    assert refused(Enrollment, enrollment.pk, study_start_year_id=later.pk)
    assert refused(Enrollment, enrollment.pk, created_by_id=chief.pk)
    assert refused(Enrollment, enrollment.pk, transferred_from_id=other.pk)


@pytest.mark.django_db
def test_an_enrollment_still_takes_what_commands_write(enrollment: Enrollment) -> None:
    assert not refused(Enrollment, enrollment.pk, admin_status="frozen")
    assert not refused(
        Enrollment, enrollment.pk, docs_status="pending", docs_note="الشهادة الأصلية"
    )


@pytest.mark.django_db
@pytest.mark.parametrize(
    "values",
    [{"admin_status": "gone"}, {"docs_status": "lost"}],
)
def test_an_enrollment_takes_only_the_statuses_it_has(
    enrollment: Enrollment, values: dict[str, Any]
) -> None:
    assert refused(Enrollment, enrollment.pk, **values)


@pytest.mark.django_db
def test_a_registration_keeps_its_enrollment_and_term(
    registration: TermRegistration, other: Enrollment, second_term: Term, chief: User
) -> None:
    assert refused(TermRegistration, registration.pk, enrollment_id=other.pk)
    assert refused(TermRegistration, registration.pk, term_id=second_term.pk)
    assert refused(TermRegistration, registration.pk, created_at=timezone.now())
    assert refused(TermRegistration, registration.pk, created_by_id=other.created_by_id + 1000)


@pytest.mark.django_db
@pytest.mark.parametrize(
    "values",
    [{"payment_status": "paid"}, {"academic_decision": "maybe"}, {"kind": "guest"}],
)
def test_a_registration_takes_only_the_statuses_it_has(
    registration: TermRegistration, values: dict[str, Any]
) -> None:
    assert refused(TermRegistration, registration.pk, **values)


@pytest.mark.django_db
def test_a_registration_still_takes_what_commands_write(registration: TermRegistration) -> None:
    assert not refused(TermRegistration, registration.pk, academic_decision="pending_review")


@pytest.mark.django_db
def test_a_student_keeps_the_number_and_certificate_the_file_opened_with(
    enrollment: Enrollment, chief: User
) -> None:
    student = enrollment.student

    assert refused(Student, student.pk, system_no="S-999999")
    assert refused(Student, student.pk, prior_certificate_date=date(2020, 1, 1))
    assert refused(Student, student.pk, created_at=timezone.now())
    assert refused(Student, student.pk, id_document_kind="driving_licence")
    # The name and how to reach the student stay the registry's to correct.
    assert not refused(Student, student.pk, phone="0912000111")
