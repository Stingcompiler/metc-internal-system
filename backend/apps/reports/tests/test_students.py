"""The registry's student counts (plan §7): who studies a term, by department, program and
semester, and how far each has paid. A student counts once in the total, however many
enrollments they study the term in, and each number opens the registrations behind it."""

from typing import Any

import pytest

from apps.college.models import Department, Program, Term
from apps.fees import services as fees
from apps.identity.models import User
from apps.kernel.errors import NotAllowed
from apps.reports import services
from apps.reports.services import RegistrationCount
from apps.students.models import Enrollment, TermRegistration
from apps.students.tests.conftest import admit
from conftest import ClientFor

REPORT = "/api/v1/reports/students/"
BEHIND = "/api/v1/reports/students/registrations/"
Payment = TermRegistration.Payment


def student(
    registrar: User, program: Program, year: Any, number: str, name: str, **more: Any
) -> Enrollment:
    return admit(
        registrar,
        program,
        year,
        id_document_no=number,
        name_ar=name,
        name_en="Synthetic Student",
        **more,
    ).enrollments.get()


def study(
    registrar: User,
    enrollment: Enrollment,
    term: Term,
    semester: int,
    paid: str = Payment.UNREGISTERED,
) -> TermRegistration:
    registration = fees.register_for_term(
        actor=registrar, enrollment_id=enrollment.pk, term_id=term.pk, semester_no=semester
    )
    # How far a term is paid follows the receipts; here it is set as if they were collected.
    TermRegistration.objects.filter(pk=registration.pk).update(payment_status=paid)
    return registration


@pytest.fixture
def college(
    registrar: User,
    chief: User,
    enrollment: Enrollment,
    ba_enrollment: Enrollment,
    ba_program: Program,
    first_term: Term,
    second_term: Term,
) -> dict[str, Any]:
    """Who studies the first term, in two departments, and one student in two programs."""
    year = enrollment.admission_year
    program = enrollment.program
    paying = student(registrar, program, year, "S3300002", "بدر صالح التجريبي")
    owing = student(registrar, program, year, "S3300003", "جمال نور التجريبي")
    transferred = student(
        registrar,
        program,
        year,
        "S3300004",
        "دعاء حامد التجريبية",
        admission_path=Enrollment.Path.TRANSFER,
        entry_level_no=2,
        prior_qualification="دبلوم تقانة",
        entry_decision_reference="قرار تحويل ٣",
    )
    suspended = student(registrar, program, year, "S3300005", "هاني عمر التجريبي")
    # The first student studies business administration too, the same term.
    second = Enrollment.objects.create(
        student=enrollment.student,
        program=ba_program,
        admission_year=year,
        study_start_year=enrollment.study_start_year,
        admission_path="regular",
        currency_id=enrollment.currency_id,
        tuition_annual_base=enrollment.tuition_annual_base,
        tuition_annual_net=enrollment.tuition_annual_net,
        docs_status=enrollment.docs_status,
        created_by=chief,
    )

    study(registrar, enrollment, first_term, 1, Payment.FULLY_REGISTERED)
    study(registrar, paying, first_term, 1, Payment.REGISTERED)
    study(registrar, owing, first_term, 1)
    study(registrar, transferred, first_term, 3, Payment.REGISTERED)
    # A registration a suspension took back stays on record, and is no term studied.
    cancelled = study(registrar, suspended, first_term, 1)
    TermRegistration.objects.filter(pk=cancelled.pk).update(
        academic_decision=TermRegistration.Academic.CANCELLED
    )
    study(chief, second, first_term, 1)
    study(chief, ba_enrollment, first_term, 1, Payment.FULLY_REGISTERED)
    # The latest term studied: the first student goes on to the second semester.
    study(registrar, enrollment, second_term, 2)
    return {
        "it": program,
        "ba": ba_program,
        "second": second,
        "paying": paying,
        "owing": owing,
        "transferred": transferred,
    }


def count(
    program: Program, semester: int, unregistered: int, registered: int, fully: int
) -> RegistrationCount:
    return RegistrationCount(
        department=program.department_id,
        department_name=program.department.name,
        program=program.pk,
        program_name=program.name,
        level_no=(semester + 1) // 2,
        semester_no=semester,
        unregistered=unregistered,
        registered=registered,
        fully_registered=fully,
    )


@pytest.mark.django_db
def test_a_registrar_counts_their_departments_by_program_semester_and_payment(
    registrar: User, first_term: Term, college: dict[str, Any]
) -> None:
    counts = services.student_counts(registrar, first_term)

    it = college["it"]
    assert counts.rows == [count(it, 1, 1, 1, 1), count(it, 3, 0, 1, 0)]
    assert (counts.unregistered, counts.registered, counts.fully_registered) == (1, 2, 1)
    assert counts.students == 4


@pytest.mark.django_db
def test_the_chief_counts_every_department_and_each_student_once(
    chief: User, first_term: Term, college: dict[str, Any], business_department: Department
) -> None:
    counts = services.student_counts(chief, first_term)

    ba, it = college["ba"], college["it"]
    assert counts.rows == [count(ba, 1, 1, 0, 1), count(it, 1, 1, 1, 1), count(it, 3, 0, 1, 0)]
    # Six registrations, and five students: one studies the term in two programs.
    assert (counts.unregistered, counts.registered, counts.fully_registered) == (2, 2, 2)
    assert counts.students == 5

    business = services.student_counts(chief, first_term, department_id=business_department.pk)
    assert business.rows == [count(ba, 1, 1, 0, 1)]
    assert (business.unregistered, business.registered, business.fully_registered) == (1, 0, 1)
    assert business.students == 2


@pytest.mark.django_db
def test_the_term_counted_is_the_one_asked_for_or_the_latest_studied(
    registrar: User, chief: User, first_term: Term, second_term: Term, college: dict[str, Any]
) -> None:
    assert services.counted_term(registrar, None) == second_term
    assert services.counted_term(chief, first_term.pk) == first_term
    assert services.counted_term(chief, 99999) is None

    latest = services.student_counts(registrar, second_term)
    assert latest.rows == [count(college["it"], 2, 1, 0, 0)]
    assert latest.students == 1
    nothing = services.student_counts(registrar, None)
    assert (nothing.rows, nothing.students, nothing.unregistered) == ([], 0, 0)


@pytest.mark.django_db
def test_a_registrar_with_nothing_studied_counts_no_term(
    ba_registrar: User, registrar: User, enrollment: Enrollment, first_term: Term
) -> None:
    study(registrar, enrollment, first_term, 1)
    assert services.counted_term(ba_registrar, None) is None
    assert services.counted_term(registrar, None) == first_term


@pytest.mark.django_db
def test_no_one_outside_the_student_files_counts_them(academic: User, first_term: Term) -> None:
    with pytest.raises(NotAllowed):
        services.student_counts(academic, first_term)
    with pytest.raises(NotAllowed):
        services.student_counts(academic, None)
    with pytest.raises(NotAllowed):
        services.registrations_behind(academic, first_term)


def names(registrations: Any) -> list[str]:
    return [one.enrollment.student.name_ar for one in registrations]


@pytest.mark.django_db
def test_each_number_opens_the_registrations_behind_it(
    registrar: User,
    chief: User,
    first_term: Term,
    second_term: Term,
    college: dict[str, Any],
    business_department: Department,
) -> None:
    it, ba = college["it"], college["ba"]
    first = "أحمد إبراهيم مصطفى"

    assert names(
        services.registrations_behind(registrar, first_term, program_id=it.pk, semester_no=1)
    ) == [first, "بدر صالح التجريبي", "جمال نور التجريبي"]
    assert names(
        services.registrations_behind(
            registrar, first_term, program_id=it.pk, semester_no=1, payment=Payment.REGISTERED
        )
    ) == ["بدر صالح التجريبي"]
    assert names(
        services.registrations_behind(registrar, first_term, payment=Payment.REGISTERED)
    ) == ["بدر صالح التجريبي", "دعاء حامد التجريبية"]
    # The registrar reads only their departments' registrations.
    assert names(services.registrations_behind(registrar, first_term)) == [
        first,
        "بدر صالح التجريبي",
        "جمال نور التجريبي",
        "دعاء حامد التجريبية",
    ]
    # The chief, every department: the same student once in each program.
    behind = services.registrations_behind(chief, first_term, payment=Payment.UNREGISTERED)
    assert [(one.enrollment.student.name_ar, one.enrollment.program_id) for one in behind] == [
        (first, ba.pk),
        ("جمال نور التجريبي", it.pk),
    ]
    assert names(
        services.registrations_behind(chief, first_term, department_id=business_department.pk)
    ) == [first, "سارة عمر حسن"]
    assert names(services.registrations_behind(chief, first_term, program_id=ba.pk)) == [
        first,
        "سارة عمر حسن",
    ]
    assert names(services.registrations_behind(chief, first_term, semester_no=3)) == [
        "دعاء حامد التجريبية"
    ]
    assert names(services.registrations_behind(chief, second_term)) == [first]
    assert list(services.registrations_behind(chief, None)) == []


@pytest.mark.django_db
def test_over_http_with_the_term_and_the_registrations_a_page_at_a_time(
    client_for: ClientFor,
    registrar: User,
    accountant: User,
    academic: User,
    first_term: Term,
    second_term: Term,
    college: dict[str, Any],
) -> None:
    client = client_for(registrar)
    report = client.get(REPORT, {"term": first_term.pk}).json()
    assert report["term"] == {
        "id": first_term.pk,
        "year_name": first_term.year.name,
        "half_label": "الفصل الأول",
    }
    assert report["department"] is None
    assert report["extracted_at"]
    assert [
        (
            row["program_name"],
            row["level_no"],
            row["semester_no"],
            row["unregistered"],
            row["registered"],
            row["fully_registered"],
        )
        for row in report["rows"]
    ] == [("علوم الحاسوب", 1, 1, 1, 1, 1), ("علوم الحاسوب", 2, 3, 0, 1, 0)]
    assert report["rows"][0]["department_name"] == "تقانة المعلومات"
    assert (
        report["unregistered"],
        report["registered"],
        report["fully_registered"],
        report["students"],
    ) == (1, 2, 1, 4)

    # Without a term, the latest studied.
    latest = client.get(REPORT).json()
    assert latest["term"]["id"] == second_term.pk
    assert latest["students"] == 1

    page = client.get(
        BEHIND,
        {
            "term": first_term.pk,
            "program": college["it"].pk,
            "semester": "1",
            "payment": "registered",
        },
    ).json()
    assert page["count"] == 1
    [row] = page["results"]
    paying = college["paying"]
    assert row["student"] == paying.student_id
    assert row["enrollment"] == paying.pk
    assert row["system_no"] == paying.student.system_no
    assert row["name_ar"] == "بدر صالح التجريبي"
    assert (row["department_name"], row["program_name"]) == ("تقانة المعلومات", "علوم الحاسوب")
    assert (row["level_no"], row["semester_no"]) == (1, 1)
    assert (row["kind"], row["kind_label"]) == ("regular", "عادي")
    assert (row["payment_status"], row["payment_label"]) == ("registered", "مسجل")
    # A status that is none is no filter.
    assert client.get(BEHIND, {"term": str(first_term.pk), "payment": "paid"}).json()["count"] == 4
    assert client.get(BEHIND).json()["count"] == 1

    # The registry's report: finance does not read it (plan §7, F-080), nor academic affairs.
    assert client_for(accountant).get(REPORT, {"term": first_term.pk}).status_code == 403
    assert client_for(academic).get(REPORT).status_code == 403
    assert client_for(academic).get(BEHIND).status_code == 403


@pytest.mark.django_db
def test_names_come_in_the_order_of_their_letters_whatever_the_hamza(
    registrar: User, enrollment: Enrollment, first_term: Term
) -> None:
    year, program = enrollment.admission_year, enrollment.program
    for number, name in [
        ("S3300011", "إسماعيل الطيب"),
        ("S3300012", "آدم يوسف"),
        ("S3300013", "ابتسام علي"),
        ("S3300014", "إبتسام علي"),
    ]:
        study(registrar, student(registrar, program, year, number, name), first_term, 1)

    # Alef with or without its hamza is one letter; two spellings of one name sit together.
    assert names(services.registrations_behind(registrar, first_term)) == [
        "إبتسام علي",
        "ابتسام علي",
        "آدم يوسف",
        "إسماعيل الطيب",
    ]
