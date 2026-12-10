"""The registry's moves (plan §7): in one year, who moved on within it or into it from the
year before, who repeats the level, who waits on the academic review, and who was
suspended. Each number opens the registrations behind it."""

from decimal import Decimal
from typing import Any

import pytest

from apps.college import services as college
from apps.college.models import AcademicYear, Department, Program, Term
from apps.fees import services as fees
from apps.identity.models import User
from apps.kernel.errors import NotAllowed
from apps.payments import services as payments
from apps.reports import services
from apps.reports.services import MoveCount
from apps.students import services as students
from apps.students.models import Enrollment, TermRegistration
from apps.students.tests.conftest import admit, priced
from conftest import ClientFor

REPORT = "/api/v1/reports/moves/"
BEHIND = "/api/v1/reports/students/registrations/"
LIST = "كشف نتائج المستوى الأول ٢٠٢٦"
NEW_FEE = {"SDG": Decimal("200000.00"), "USD": Decimal("200.00")}


def student(registrar: User, program: Program, year: AcademicYear, n: int) -> Enrollment:
    return admit(
        registrar,
        program,
        year,
        id_document_no=f"P55000{n:02d}",
        name_ar=f"طالب تجريبي {n}",
        name_en=f"Test Student {n}",
    ).enrollments.get()


def register(actor: User, enrollment: Enrollment, term: Term, semester_no: int) -> None:
    fees.register_for_term(
        actor=actor, enrollment_id=enrollment.pk, term_id=term.pk, semester_no=semester_no
    )


def placed(enrollment: Enrollment, year: AcademicYear) -> TermRegistration:
    return TermRegistration.objects.get(enrollment=enrollment, term__year=year)


@pytest.fixture
def this_year(chief: User, year: AcademicYear) -> AcademicYear:
    return college.open_year(actor=chief, start_year=year.start_year + 1, registration_fee=NEW_FEE)


@pytest.fixture
def moved(
    registrar: User,
    chief: User,
    program: Program,
    ba_enrollment: Enrollment,
    year: AcademicYear,
    fee: Any,
    this_year: AcademicYear,
    it_department: Department,
) -> dict[str, Any]:
    """Five IT students and one of business studied last year and moved on directly; the
    review then made one repeat, approved one, and suspended one."""
    five = [student(registrar, program, year, n) for n in (1, 2, 3, 4, 5)]
    first = year.terms.get(half=Term.Half.FIRST)
    for enrollment in five:
        register(registrar, enrollment, first, 1)
    register(chief, ba_enrollment, first, 1)
    fees.promote_within_year(actor=chief, year_id=year.pk)
    fees.promote_between_years(actor=chief, year_id=this_year.pk, mode="direct")

    repeater, stopped, approved, *_ = five
    for enrollment, outcome in ((repeater, "repeat"), (approved, "approved")):
        students.correct_registration(
            actor=registrar,
            registration_id=placed(enrollment, this_year).pk,
            outcome=outcome,
            reason="قرار لجنة النتائج",
            reference=LIST,
        )
    payments.suspend_after_promotion(
        actor=registrar,
        registration_id=placed(stopped, this_year).pk,
        reason="قرار لجنة النتائج: تعليق أكاديمي",
        reference=LIST,
        attempt_key="report-moves-suspend-0001",
    )
    # Admitted this year: no move, no decision to count, so its program is left out.
    systems = priced(it_department, this_year, chief, name="نظم المعلومات")
    newcomer = admit(
        registrar,
        systems,
        this_year,
        id_document_no="P5500099",
        name_ar="مقبول جديد",
        name_en="New Student",
    ).enrollments.get()
    register(registrar, newcomer, this_year.terms.get(half=Term.Half.FIRST), 1)
    return {"five": five}


def count(program: Program, **numbers: int) -> MoveCount:
    values = dict.fromkeys(
        ("moved_within", "moved_in", "repeating", "pending_review", "suspended"), 0
    )
    return MoveCount(
        department=program.department_id,
        department_name=program.department.name,
        program=program.pk,
        program_name=program.name,
        **{**values, **numbers},
    )


@pytest.mark.django_db
def test_last_year_counts_who_moved_within_it_and_who_stopped_at_its_end(
    registrar: User,
    chief: User,
    program: Program,
    ba_program: Program,
    year: AcademicYear,
    moved: dict[str, Any],
) -> None:
    assert services.moves(registrar, year) == [count(program, moved_within=5, suspended=1)]
    assert services.moves(chief, year) == [
        count(ba_program, moved_within=1),
        count(program, moved_within=5, suspended=1),
    ]


@pytest.mark.django_db
def test_this_year_counts_who_moved_in_repeats_and_waits_on_the_review(
    registrar: User,
    chief: User,
    program: Program,
    ba_program: Program,
    this_year: AcademicYear,
    business_department: Department,
    moved: dict[str, Any],
) -> None:
    # The suspended student's move was taken back: it counts nowhere this year.
    it = count(program, moved_in=4, repeating=1, pending_review=2)
    assert services.moves(registrar, this_year) == [it]
    assert services.moves(chief, this_year) == [
        count(ba_program, moved_in=1, pending_review=1),
        it,
    ]
    assert services.moves(chief, this_year, department_id=business_department.pk) == [
        count(ba_program, moved_in=1, pending_review=1)
    ]


@pytest.mark.django_db
def test_the_year_counted_is_the_one_asked_for_or_the_latest_studied(
    registrar: User,
    year: AcademicYear,
    this_year: AcademicYear,
    moved: dict[str, Any],
) -> None:
    assert services.counted_year(registrar, None) == this_year
    assert services.counted_year(registrar, year.pk) == year
    assert services.counted_year(registrar, 99999) is None
    assert services.moves(registrar, None) == []


@pytest.mark.django_db
def test_a_registrar_with_nothing_studied_counts_no_year(
    ba_registrar: User, registrar: User, enrollment: Enrollment, year: AcademicYear, fee: Any
) -> None:
    register(registrar, enrollment, year.terms.get(half=Term.Half.FIRST), 1)
    assert services.counted_year(ba_registrar, None) is None
    assert services.counted_year(registrar, None) == year


@pytest.mark.django_db
def test_no_one_outside_the_student_files_counts_the_moves(
    academic: User, year: AcademicYear
) -> None:
    with pytest.raises(NotAllowed):
        services.moves(academic, year)
    with pytest.raises(NotAllowed):
        services.moves(academic, None)


def names(registrations: Any) -> list[str]:
    return [one.enrollment.student.name_ar for one in registrations]


@pytest.mark.django_db
def test_each_number_opens_the_registrations_behind_it(
    registrar: User,
    chief: User,
    year: AcademicYear,
    this_year: AcademicYear,
    moved: dict[str, Any],
) -> None:
    def behind(user: User = registrar, **filters: Any) -> list[str]:
        return names(services.registrations_behind(user, None, **filters))

    assert behind(year_id=this_year.pk, moved="between_years") == [
        "طالب تجريبي 1",
        "طالب تجريبي 3",
        "طالب تجريبي 4",
        "طالب تجريبي 5",
    ]
    assert behind(year_id=this_year.pk, decision="pending_review") == [
        "طالب تجريبي 4",
        "طالب تجريبي 5",
    ]
    assert behind(year_id=this_year.pk, decision="repeat") == ["طالب تجريبي 1"]
    assert behind(year_id=year.pk, decision="suspended_academic") == ["طالب تجريبي 2"]
    assert behind(year_id=year.pk, moved="within_year") == [
        f"طالب تجريبي {n}" for n in (1, 2, 3, 4, 5)
    ]
    assert behind(chief, year_id=year.pk, moved="within_year") == [
        "سارة عمر حسن",
        *(f"طالب تجريبي {n}" for n in (1, 2, 3, 4, 5)),
    ]
    # A year alone is both its terms; a term named in it narrows to that one.
    assert len(behind(year_id=year.pk)) == 10
    first = year.terms.get(half=Term.Half.FIRST)
    assert len(names(services.registrations_behind(registrar, first, year_id=year.pk))) == 5
    assert names(services.registrations_behind(registrar, first, year_id=this_year.pk)) == []
    # Never every year at once.
    assert behind() == []


@pytest.mark.django_db
def test_over_http_by_year_and_the_registrations_behind(
    client_for: ClientFor,
    registrar: User,
    chief: User,
    accountant: User,
    academic: User,
    year: AcademicYear,
    this_year: AcademicYear,
    program: Program,
    moved: dict[str, Any],
) -> None:
    client = client_for(registrar)
    latest = client.get(REPORT).json()
    assert latest["year"] == {"id": this_year.pk, "name": this_year.name}
    assert latest["department"] is None
    assert latest["extracted_at"]
    [row] = latest["rows"]
    assert (row["program"], row["program_name"], row["department_name"]) == (
        program.pk,
        "علوم الحاسوب",
        "تقانة المعلومات",
    )
    assert [
        latest[column]
        for column in ("moved_within", "moved_in", "repeating", "pending_review", "suspended")
    ] == [0, 4, 1, 2, 0]

    last = client.get(REPORT, {"year": str(year.pk)}).json()
    assert last["year"]["id"] == year.pk
    assert (last["moved_within"], last["suspended"]) == (5, 1)

    page = client.get(
        BEHIND, {"year": str(this_year.pk), "decision": "repeat", "program": str(program.pk)}
    ).json()
    assert page["count"] == 1
    [repeater] = page["results"]
    assert repeater["name_ar"] == "طالب تجريبي 1"
    assert (repeater["academic_decision"], repeater["academic_label"]) == ("repeat", "معيد")
    assert (repeater["kind"], repeater["semester_no"]) == ("repeat", 1)
    moved_in = client.get(BEHIND, {"year": str(this_year.pk), "moved": "between_years"})
    assert moved_in.json()["count"] == 4
    # Given a year, the latest term is not chosen for it; what is not a value filters nothing.
    assert client.get(BEHIND, {"year": str(year.pk)}).json()["count"] == 10
    assert (
        client.get(BEHIND, {"year": str(year.pk), "decision": "x", "moved": "y"}).json()["count"]
        == 10
    )

    # The totals add up every program's.
    every = client_for(chief).get(REPORT).json()
    assert len(every["rows"]) == 2
    assert (every["moved_in"], every["repeating"], every["pending_review"]) == (5, 1, 3)

    # The registry's report, not finance's (plan §7, F-080).
    assert client_for(accountant).get(REPORT).status_code == 403
    assert client_for(academic).get(REPORT).status_code == 403
