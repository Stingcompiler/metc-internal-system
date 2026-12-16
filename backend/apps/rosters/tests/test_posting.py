"""Posting a list: an incomplete file a line, registered in the first term (2026-12-10)."""

from decimal import Decimal

import pytest

from apps.audit.models import AuditEvent
from apps.college.models import AcademicYear, Program, Term
from apps.fees.models import Charge
from apps.identity.models import User
from apps.kernel.errors import DomainError, InvalidState, NotAllowed
from apps.rosters import services
from apps.rosters.models import Roster, RosterRow
from apps.rosters.tests.conftest import STUDENTS, book, upload
from apps.students.models import Enrollment, Student, TermRegistration
from apps.students.tests.conftest import admit
from conftest import Assign, MakeUser, enroll_directly

D = Decimal


@pytest.mark.django_db
def test_each_line_opens_an_incomplete_file_registered_in_the_first_term_with_nothing_paid(
    registrar: User, program: Program, year: AcademicYear, first_term: Term
) -> None:
    roster = upload(registrar, program, year)

    posted = services.post_roster(actor=registrar, roster_id=roster.pk)

    assert posted.status == Roster.Status.POSTED
    assert (posted.posted_by, posted.posted_at is not None) == (registrar, True)
    students = list(Student.objects.order_by("system_no"))
    assert [(s.system_no, s.name_ar, s.university_no, s.incomplete) for s in students] == [
        ("IT-00001", "منى الطيب إدريس", "U-2026-0041", True),
        ("IT-00002", "خالد بشير حمد", "U-2026-0042", True),
        ("IT-00003", "سلمى عثمان النور", "U-2026-0043", True),
    ]
    for student in students:
        enrollment = Enrollment.objects.get(student=student)
        assert (enrollment.program, enrollment.admission_year) == (program, year)
        assert (enrollment.currency_id, enrollment.tuition_annual_net) == ("SDG", D("450000.00"))
        registration = TermRegistration.objects.get(enrollment=enrollment)
        assert (registration.term, registration.semester_no) == (first_term, 1)
        owed = {
            charge.fee_type: (charge.net, charge.paid)
            for charge in Charge.objects.filter(enrollment=enrollment, term=first_term)
        }
        # Half the typed tuition and half the year's registration fee, and nothing paid.
        assert owed == {
            "tuition": (D("225000.00"), D("0.00")),
            "registration": (D("50000.00"), D("0.00")),
        }
        assert not Charge.objects.filter(enrollment=enrollment).exclude(paid=0).exists()
    rows = list(roster.rows.order_by("row_no"))
    assert [row.outcome for row in rows] == [RosterRow.Outcome.OPENED] * 3
    assert [row.student for row in rows] == students
    assert services.summary(posted).as_json() == {
        "rows": 3,
        "with_problems": 0,
        "with_notes": 0,
        "on_file": 0,
        "opened": 3,
        "refused": 0,
        "left": 0,
    }
    event = AuditEvent.objects.get(action=services.POST)
    assert event.data["opened"] == 3
    # Each file has its own events, as when the registrar opens it by hand.
    assert AuditEvent.objects.filter(action="students.student.admit").count() == 3


@pytest.mark.django_db
def test_a_student_who_has_a_file_is_left_as_they_are(
    registrar: User, program: Program, year: AcademicYear, first_term: Term
) -> None:
    on_file = admit(registrar, program, year, university_no="U-2026-0042")
    roster = upload(registrar, program, year)

    posted = services.post_roster(actor=registrar, roster_id=roster.pk)

    assert posted.status == Roster.Status.POSTED
    row = roster.rows.get(university_no="U-2026-0042")
    assert (row.outcome, row.student) == (RosterRow.Outcome.ON_FILE, on_file)
    on_file.refresh_from_db()
    assert (on_file.incomplete, on_file.name_ar) == (False, "أحمد إبراهيم مصطفى")
    assert not TermRegistration.objects.filter(enrollment__student=on_file).exists()
    counts = services.summary(posted)
    assert (counts.opened, counts.on_file, counts.refused) == (2, 1, 0)
    assert Student.objects.count() == 3


@pytest.mark.django_db
def test_posting_again_is_refused_and_opens_nothing_twice(
    registrar: User, program: Program, year: AcademicYear, first_term: Term
) -> None:
    roster = upload(registrar, program, year)
    services.post_roster(actor=registrar, roster_id=roster.pk)

    with pytest.raises(InvalidState) as caught:
        services.post_roster(actor=registrar, roster_id=roster.pk)

    assert caught.value.code == "ROSTER_POSTED"
    assert Student.objects.count() == len(STUDENTS)
    assert AuditEvent.objects.filter(action=services.POST).count() == 1


@pytest.mark.django_db
def test_the_same_list_uploaded_and_posted_again_finds_every_student_on_file(
    registrar: User, program: Program, year: AcademicYear, first_term: Term
) -> None:
    services.post_roster(actor=registrar, roster_id=upload(registrar, program, year).pk)
    again = upload(registrar, program, year)
    assert services.summary(again).on_file == len(STUDENTS)

    posted = services.post_roster(actor=registrar, roster_id=again.pk)

    counts = services.summary(posted)
    assert (counts.opened, counts.on_file) == (0, len(STUDENTS))
    assert Student.objects.count() == len(STUDENTS)
    assert TermRegistration.objects.count() == len(STUDENTS)


@pytest.mark.django_db
def test_posting_stops_at_its_budget_and_goes_on_from_there_when_asked_again(
    registrar: User,
    program: Program,
    year: AcademicYear,
    first_term: Term,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(services, "CHUNK", 2)
    monkeypatch.setattr(services, "BUDGET_SECONDS", 0.0)
    roster = upload(registrar, program, year)

    first = services.post_roster(actor=registrar, roster_id=roster.pk)

    assert first.status == Roster.Status.READY
    assert (Student.objects.count(), services.summary(first).left) == (2, 1)

    second = services.post_roster(actor=registrar, roster_id=roster.pk)
    assert (second.status, Student.objects.count()) == (Roster.Status.READY, 3)
    third = services.post_roster(actor=registrar, roster_id=roster.pk)

    assert third.status == Roster.Status.POSTED
    assert Student.objects.count() == 3
    assert sorted(Student.objects.values_list("system_no", flat=True)) == [
        "IT-00001",
        "IT-00002",
        "IT-00003",
    ]


@pytest.mark.django_db
def test_a_student_the_commands_refuse_is_left_out_with_the_reason(
    registrar: User,
    program: Program,
    year: AcademicYear,
    first_term: Term,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    roster = upload(registrar, program, year)
    opened = services._open

    def refusing(actor: User, listed: Roster, row: RosterRow) -> Student:
        if row.university_no == "U-2026-0042":
            raise InvalidState("REGISTRATION_FEE_NOT_SET", "لم تُحدَّد رسوم التسجيل.")
        return opened(actor, listed, row)

    monkeypatch.setattr(services, "_open", refusing)

    posted = services.post_roster(actor=registrar, roster_id=roster.pk)

    assert posted.status == Roster.Status.POSTED
    row = roster.rows.get(university_no="U-2026-0042")
    assert (row.outcome, row.student) == (RosterRow.Outcome.REFUSED, None)
    assert row.refusal == {
        "code": "REGISTRATION_FEE_NOT_SET",
        "message": "لم تُحدَّد رسوم التسجيل.",
    }
    assert sorted(Student.objects.values_list("university_no", flat=True)) == [
        "U-2026-0041",
        "U-2026-0043",
    ]
    assert [row.row_no for row in services.flagged(posted, registrar)] == [3]


@pytest.mark.django_db
def test_a_registrar_of_another_department_posts_no_list_of_this_one(
    registrar: User,
    program: Program,
    year: AcademicYear,
    first_term: Term,
    make_user: MakeUser,
    assign: Assign,
    business_department: object,
) -> None:
    from apps.access.models import Role

    other = make_user("مسجل إدارة الأعمال")
    assign(other, Role.REGISTRAR, business_department)
    roster = upload(registrar, program, year)

    with pytest.raises(DomainError) as caught:
        services.post_roster(actor=other, roster_id=roster.pk)

    assert (type(caught.value), caught.value.code) == (InvalidState, "ROSTER_NOT_FOUND")
    assert not services.rosters_for(other).exists()
    assert not Student.objects.exists()
    roster.refresh_from_db()
    assert roster.status == Roster.Status.READY


@pytest.mark.django_db
def test_whoever_opens_no_file_posts_and_reads_no_list(
    registrar: User, accountant: User, program: Program, year: AcademicYear, first_term: Term
) -> None:
    roster = upload(registrar, program, year)

    with pytest.raises(NotAllowed):
        services.post_roster(actor=accountant, roster_id=roster.pk)
    with pytest.raises(NotAllowed):
        services.rosters_for(accountant)

    assert not Student.objects.exists()


@pytest.mark.django_db
def test_the_chief_registrar_posts_a_list_a_registrar_uploaded(
    chief: User, registrar: User, program: Program, year: AcademicYear, first_term: Term
) -> None:
    roster = upload(registrar, program, year)

    posted = services.post_roster(actor=chief, roster_id=roster.pk)

    assert (posted.status, posted.posted_by) == (Roster.Status.POSTED, chief)
    assert Student.objects.count() == len(STUDENTS)


@pytest.mark.django_db
def test_a_number_typed_two_ways_is_one_student(
    registrar: User, program: Program, year: AcademicYear, first_term: Term
) -> None:
    admit(registrar, program, year, university_no="U-2026-0042")
    roster = upload(registrar, program, year, book([("خالد بشير حمد", " u-2026-0042 ")]))

    posted = services.post_roster(actor=registrar, roster_id=roster.pk)

    assert services.summary(posted).on_file == 1
    assert Student.objects.count() == 1


@pytest.mark.django_db
def test_a_line_on_the_file_of_another_department_says_so_without_naming_that_file(
    registrar: User,
    chief: User,
    program: Program,
    ba_program: Program,
    year: AcademicYear,
    first_term: Term,
) -> None:
    elsewhere = enroll_directly(ba_program, year, chief).student
    Student.objects.filter(pk=elsewhere.pk).update(university_no="U-2026-0042")
    roster = upload(registrar, program, year)
    posted = services.post_roster(actor=registrar, roster_id=roster.pk)

    [shown] = services.flagged(posted, registrar)
    [seen_by_chief] = services.flagged(posted, chief)

    assert (shown.outcome, shown.student_id, shown.student) == (
        RosterRow.Outcome.ON_FILE,
        None,
        None,
    )
    assert seen_by_chief.student_id == elsewhere.pk
    # What is kept is untouched: only what the registrar is shown leaves the file out.
    assert roster.rows.get(university_no="U-2026-0042").student_id == elsewhere.pk
