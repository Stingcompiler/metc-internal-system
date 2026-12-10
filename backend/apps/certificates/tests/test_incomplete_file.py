"""No certificate is asked for a student whose file does not yet say who they are."""

from datetime import date

import pytest

from apps.certificates.models import CertificateRequest
from apps.certificates.tests.test_requests import submit
from apps.college.models import AcademicYear, CertificateKind, Program
from apps.identity.models import User
from apps.kernel.errors import InvalidState
from apps.students import services as students
from apps.students.models import Enrollment, PriorCertificateType


@pytest.mark.django_db
def test_a_certificate_waits_for_the_listed_file_to_be_completed(
    registrar: User, program: Program, year: AcademicYear, transcript: CertificateKind
) -> None:
    student = students.open_listed_file(
        actor=registrar,
        program_id=program.pk,
        admission_year_id=year.pk,
        name_ar="منى الطيب إدريس",
        university_no="U-2026-0041",
        prior_certificate_type_id=PriorCertificateType.objects.get(code="sudanese").pk,
    )
    enrollment = Enrollment.objects.get(student=student)

    with pytest.raises(InvalidState) as refused:
        submit(registrar, enrollment, transcript)

    assert refused.value.code == "FILE_INCOMPLETE"
    assert not CertificateRequest.objects.exists()

    students.complete_file(
        actor=registrar,
        student_id=student.pk,
        name_ar="منى الطيب إدريس",
        name_en="Mona Eltayeb Idris",
        birth_date=date(2007, 2, 11),
        nationality="سودانية",
        id_document_kind="national_id",
        id_document_no="120-7788-9900",
        university_no="U-2026-0041",
        phone="0912000777",
        guardian_name="الطيب إدريس",
        guardian_phone="0123000777",
        prior_certificate_date=date(2025, 6, 30),
    )
    request = submit(registrar, enrollment, transcript)

    assert request.enrollment_id == enrollment.pk
