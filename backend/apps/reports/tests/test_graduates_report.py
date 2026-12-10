"""The graduates (plan §7): each program's graduates of a year, by the term each graduation
closed, and how many of them still owe, since graduation lifts nothing (plan §3, «متخرج»).
Every number opens the graduates it is made of, with what each still owes."""

from decimal import Decimal
from typing import Any

import pytest

from apps.college.models import AcademicYear, Department, Program, Term
from apps.fees import services as fees
from apps.identity.models import User
from apps.kernel.errors import NotAllowed
from apps.payments.tests.conftest import box, collect  # noqa: F401 - the day's cash box
from apps.permits.tests.conftest import issue
from apps.reports import services
from apps.students import services as students
from apps.students.models import Enrollment
from apps.students.tests.conftest import admit, certificate
from apps.treasury.tests.conftest import keeper  # noqa: F401 - opens the box
from conftest import ClientFor

REPORT = "/api/v1/reports/graduates/"
LIST = "/api/v1/reports/graduates/list/"


def student(
    registrar: User, program: Program, year: AcademicYear, n: int, **changes: Any
) -> Enrollment:
    return admit(
        registrar,
        program,
        year,
        id_document_no=f"P99000{n:02d}",
        name_ar=f"طالب التخرج {n}",
        name_en=f"Graduating Student {n}",
        **changes,
    ).enrollments.get()


def graduate(actor: User, enrollment: Enrollment, n: int) -> None:
    students.graduate(
        actor=actor,
        enrollment_id=enrollment.pk,
        reason="أكمل متطلبات البرنامج",
        reference=f"قرار مجلس الشؤون العلمية {n}",
    )


@pytest.fixture
def graduated(
    registrar: User,
    chief: User,
    accountant: User,
    box: Any,  # noqa: F811
    program: Program,
    ba_program: Program,
    ba_enrollment: Enrollment,
    year: AcademicYear,
    first_term: Term,
    second_term: Term,
) -> dict[str, Enrollment]:
    """Two-semester programs. Three IT students and a business one study both terms of the
    year. IT student 1 pays everything and graduates; 2 graduates owing; 3 does not graduate
    and is suspended in the same term instead. The business student graduates owing."""
    Program.objects.filter(pk__in=[program.pk, ba_program.pk]).update(last_semester_no=2)
    paid = student(registrar, program, year, 1)
    # Who still owes, owes in dollars.
    owing = student(
        registrar, program, year, 2, prior_certificate_type_id=certificate("foreign").pk
    )
    staying = student(registrar, program, year, 3)
    for enrollment in (paid, owing, staying, ba_enrollment):
        for term, semester in ((first_term, 1), (second_term, 2)):
            fees.register_for_term(
                actor=chief, enrollment_id=enrollment.pk, term_id=term.pk, semester_no=semester
            )
    for n, term in enumerate((first_term, second_term)):
        permit = issue(registrar, paid, term, attempt_key=f"report-graduates-key-000{n}")
        collect(accountant, permit, attempt_key=f"report-graduates-pay-000{n}")
    assert fees.owed(paid) == Decimal("0")
    graduate(registrar, paid, 1)
    graduate(registrar, owing, 2)
    graduate(chief, ba_enrollment, 5)
    # A decision of another kind in the same term is no graduation.
    students.suspend_for_nonpayment(
        actor=chief, enrollment_ids=[staying.pk], term=second_term, reference="إقفال العام"
    )
    return {"paid": paid, "owing": owing, "business": ba_enrollment}


def counts(rows: list[services.GraduateCount]) -> list[tuple[str, int, int]]:
    return [(row.program_name, row.graduates, row.owing) for row in rows]


@pytest.mark.django_db
def test_each_programs_graduates_of_the_year_and_who_still_owes(
    registrar: User,
    chief: User,
    ba_registrar: User,
    business_department: Department,
    year: AcademicYear,
    graduated: dict[str, Enrollment],
) -> None:
    # The student who did not graduate is not counted; the one who paid owes nothing.
    assert counts(services.graduate_counts(registrar, year)) == [("علوم الحاسوب", 2, 1)]
    assert counts(services.graduate_counts(chief, year)) == [
        ("إدارة الأعمال", 1, 1),
        ("علوم الحاسوب", 2, 1),
    ]
    assert counts(services.graduate_counts(chief, year, department_id=business_department.pk)) == [
        ("إدارة الأعمال", 1, 1)
    ]
    assert counts(services.graduate_counts(ba_registrar, year)) == [("إدارة الأعمال", 1, 1)]

    later = AcademicYear.objects.create(start_year=2027, opened_by=chief)
    assert services.graduate_counts(registrar, later) == []
    assert services.graduate_counts(registrar, None) == []
    assert list(services.graduates_behind(registrar, None)) == []


@pytest.mark.django_db
def test_the_graduates_behind_a_number(
    registrar: User,
    chief: User,
    program: Program,
    year: AcademicYear,
    graduated: dict[str, Enrollment],
) -> None:
    def names(user: User = registrar, **filters: Any) -> list[str]:
        found = services.graduates_behind(user, year, **filters)
        return [decision.enrollment.student.name_ar for decision in found]

    assert names() == ["طالب التخرج 1", "طالب التخرج 2"]
    assert names(owing=True) == ["طالب التخرج 2"]
    # By name, whichever department.
    assert names(chief) == ["سارة عمر حسن", "طالب التخرج 1", "طالب التخرج 2"]
    assert names(chief, program_id=program.pk, owing=True) == ["طالب التخرج 2"]
    (owing,) = services.graduates_behind(registrar, year, owing=True)
    assert owing.owed == fees.owed(graduated["owing"]) > 0  # type: ignore[attr-defined]


@pytest.mark.django_db
def test_no_one_outside_the_student_files_reads_them(academic: User, year: AcademicYear) -> None:
    with pytest.raises(NotAllowed):
        services.graduate_counts(academic, year)
    with pytest.raises(NotAllowed):
        services.graduates_behind(academic, None)


@pytest.mark.django_db
def test_over_http(
    client_for: ClientFor,
    registrar: User,
    chief: User,
    accountant: User,
    academic: User,
    program: Program,
    year: AcademicYear,
    second_term: Term,
    graduated: dict[str, Enrollment],
) -> None:
    report = client_for(registrar).get(REPORT).json()
    # The year studied last is the one counted.
    assert report["year"] == {"id": year.pk, "name": year.name}
    assert report["department"] is None
    assert report["rows"] == [
        {
            "department": program.department_id,
            "department_name": program.department.name,
            "program": program.pk,
            "program_name": "علوم الحاسوب",
            "graduates": 2,
            "owing": 1,
        }
    ]
    assert (report["graduates"], report["owing"]) == (2, 1)
    assert (client_for(chief).get(REPORT).json()["graduates"]) == 3

    page = client_for(registrar).get(LIST, {"year": str(year.pk), "owing": "1"}).json()
    assert page["count"] == 1
    (row,) = page["results"]
    owing = graduated["owing"]
    assert row == {
        "id": row["id"],
        "enrollment": owing.pk,
        "student": owing.student_id,
        "system_no": owing.student.system_no,
        "university_no": owing.student.university_no,
        "name_ar": "طالب التخرج 2",
        "department_name": program.department.name,
        "program_name": "علوم الحاسوب",
        "term": {"id": second_term.pk, "year_name": year.name, "half_label": "الفصل الثاني"},
        "reference": "قرار مجلس الشؤون العلمية 2",
        "approved_at": row["approved_at"],
        "owed": str(fees.owed(owing)),
        "currency": "USD",
    }
    assert row["approved_at"] is not None
    (paid,) = [
        one
        for one in client_for(registrar).get(LIST).json()["results"]
        if one["name_ar"] == "طالب التخرج 1"
    ]
    assert paid["owed"] == "0.00"
    # Anything but "1" lists them all.
    assert client_for(registrar).get(LIST, {"owing": "yes"}).json()["count"] == 2

    # The registry's report, not finance's (plan §7, F-080).
    assert client_for(accountant).get(REPORT).status_code == 403
    assert client_for(academic).get(REPORT).status_code == 403
    assert client_for(academic).get(LIST).status_code == 403
