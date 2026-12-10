"""Files awaiting their admission document (plan §7): every enrollment admitted without
one, the longest admitted first, with the paper still awaited, whatever became of it since."""

from datetime import timedelta
from typing import Any
from unittest import mock

import pytest
from django.utils import timezone

from apps.access.models import RoleAssignment
from apps.college.models import AcademicYear, Department, Program
from apps.identity.models import User
from apps.kernel.errors import NotAllowed
from apps.reports import services
from apps.students import services as students
from apps.students.models import Enrollment
from apps.students.tests.conftest import admit
from conftest import ClientFor

LIST = "/api/v1/reports/pending-documents/"


def student(
    actor: User, program: Program, year: AcademicYear, n: int, days_ago: int = 0, **changes: Any
) -> Enrollment:
    """Admitted today, or with the clock standing some days back: an enrollment keeps the
    moment it was admitted at, so a test that needs an older one admits it then."""
    then = timezone.now() - timedelta(days=days_ago)
    created_at = Enrollment._meta.get_field("created_at")
    with (
        mock.patch("django.utils.timezone.now", return_value=then),
        mock.patch.object(created_at, "_get_default", return_value=then),
    ):
        return admit(
            actor,
            program,
            year,
            id_document_no=f"P88000{n:02d}",
            name_ar=f"طالب المستندات {n}",
            name_en=f"Documents Student {n}",
            **changes,
        ).enrollments.get()


@pytest.fixture
def waiting(
    registrar: User, chief: User, program: Program, ba_program: Program, year: AcademicYear
) -> dict[str, Enrollment]:
    """IT students: 1 admitted twenty days ago without the certificate's original, 2 five days
    ago without the passport and frozen since, 3 without one whose paper came later, 4 with
    every paper. And a business student admitted ten days ago without the certificate."""
    # Both held their roles then too.
    RoleAssignment.objects.filter(user__in=[registrar, chief]).update(
        starts_at=timezone.now() - timedelta(days=30)
    )
    # Admitted out of the order they are listed in.
    first = student(
        registrar, program, year, 1, days_ago=20, docs_complete=False, docs_note="أصل الشهادة"
    )
    second = student(
        registrar, program, year, 2, days_ago=5, docs_complete=False, docs_note="صورة الجواز"
    )
    came = student(registrar, program, year, 3, docs_complete=False, docs_note="شهادة الميلاد")
    student(registrar, program, year, 4)
    business = student(
        chief, ba_program, year, 5, days_ago=10, docs_complete=False, docs_note="أصل الشهادة"
    )
    students.set_docs_status(actor=registrar, enrollment_id=came.pk, complete=True)
    Enrollment.objects.filter(pk=second.pk).update(admin_status=Enrollment.Admin.FROZEN)
    return {"first": first, "second": second, "business": business}


def names(found: Any) -> list[str]:
    return [enrollment.student.name_ar for enrollment in found]


@pytest.mark.django_db
def test_the_files_still_waiting_the_longest_admitted_first(
    registrar: User,
    chief: User,
    business_department: Department,
    waiting: dict[str, Enrollment],
) -> None:
    # The paper that came, and the file that had them all, wait for nothing.
    assert names(services.pending_documents(registrar)) == ["طالب المستندات 1", "طالب المستندات 2"]
    assert names(services.pending_documents(chief)) == [
        "طالب المستندات 1",
        "طالب المستندات 5",
        "طالب المستندات 2",
    ]
    assert names(services.pending_documents(chief, department_id=business_department.pk)) == [
        "طالب المستندات 5"
    ]


@pytest.mark.django_db
def test_no_one_outside_the_student_files_reads_them(academic: User) -> None:
    with pytest.raises(NotAllowed):
        services.pending_documents(academic)


@pytest.mark.django_db
def test_over_http(
    client_for: ClientFor,
    registrar: User,
    chief: User,
    accountant: User,
    academic: User,
    program: Program,
    year: AcademicYear,
    business_department: Department,
    waiting: dict[str, Enrollment],
) -> None:
    page = client_for(registrar).get(LIST).json()
    assert page["count"] == 2
    first, second = page["results"]
    enrollment = waiting["first"]
    assert first == {
        "enrollment": enrollment.pk,
        "student": enrollment.student_id,
        "system_no": enrollment.student.system_no,
        "name_ar": "طالب المستندات 1",
        "department_name": program.department.name,
        "program_name": program.name,
        "admission_year_name": year.name,
        "admission_path": "regular",
        "admission_path_label": "قبول جديد",
        "docs_note": "أصل الشهادة",
        "admin_status": "active",
        "admin_status_label": "نشط",
        "created_at": first["created_at"],
    }
    assert first["created_at"].startswith(str(timezone.localdate() - timedelta(days=20)))
    # Frozen since, and still without the paper.
    assert (second["docs_note"], second["admin_status"]) == ("صورة الجواز", "frozen")
    assert second["admin_status_label"] == "مجمَّد"

    chief_client = client_for(chief)
    assert chief_client.get(LIST).json()["count"] == 3
    assert chief_client.get(LIST, {"department": str(business_department.pk)}).json()["count"] == 1
    # The registry's report, not finance's (plan §7, F-080).
    assert client_for(accountant).get(LIST).status_code == 403
    assert client_for(academic).get(LIST).status_code == 403
