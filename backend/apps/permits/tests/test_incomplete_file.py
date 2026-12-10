"""A student whose file was opened from a list pays as any other (2026-12-10).

The file is incomplete, with a name and a university number. Registration, the
term's charges, the permit and its collection ask nothing of the identity.
"""

from collections.abc import Callable
from decimal import Decimal

import pytest

from apps.college.models import AcademicYear, Program, Term
from apps.fees import services as fees
from apps.fees.models import Charge
from apps.identity.models import User
from apps.permits.models import Permit
from apps.permits.tests.conftest import issue
from apps.students import services as students
from apps.students.models import Enrollment, PriorCertificateType

D = Decimal


@pytest.mark.django_db
def test_a_listed_student_is_registered_charged_permitted_and_collected(
    registrar: User,
    program: Program,
    year: AcademicYear,
    first_term: Term,
    collect_whole: Callable[[Permit], Permit],
) -> None:
    student = students.open_listed_file(
        actor=registrar,
        program_id=program.pk,
        admission_year_id=year.pk,
        name_ar="منى الطيب إدريس",
        university_no="U-2026-0041",
        prior_certificate_type_id=PriorCertificateType.objects.get(code="sudanese").pk,
        tuition_annual=D("450000.00"),
    )
    enrollment = Enrollment.objects.get(student=student)

    fees.register_for_term(
        actor=registrar, enrollment_id=enrollment.pk, term_id=first_term.pk, semester_no=1
    )
    permit = collect_whole(issue(registrar, enrollment, first_term))

    owed = Charge.objects.filter(enrollment=enrollment, term=first_term)
    assert {charge.fee_type: charge.net for charge in owed}["tuition"] == D("225000.00")
    assert permit.status == Permit.Status.COLLECTED
    student.refresh_from_db()
    assert student.incomplete is True
