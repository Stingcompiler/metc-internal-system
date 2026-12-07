"""The external examinee: a student who sits a year's exams without studying its terms.

The plan (§3, «ممتحن من الخارج»): "an optional annual status. Left out of the
batch issue; an individual permit may be issued for exam fees only. The status
ends with the year, and its history is kept." Built here: the status, what it
keeps the student out of, and its end. The exam permit comes next.
"""

from collections.abc import Callable
from typing import Any

import pytest
from django.db import IntegrityError, transaction
from django.utils import timezone

from apps.audit.models import AuditEvent
from apps.college import services as college
from apps.college.models import AcademicYear, Department, Term
from apps.college.tests.closing import close_directly
from apps.fees import services as fees
from apps.fees.models import Charge
from apps.fees.tests.conftest import FEE
from apps.identity.models import User
from apps.kernel.errors import DomainError
from apps.permits import services as permits
from apps.permits.tests.conftest import issue
from apps.students import services as students
from apps.students.models import Enrollment, ExternalExaminee, StatusDecision, TermRegistration
from apps.students.tests.conftest import admit, priced
from conftest import ClientFor

REASON = "رسب في مادتين ويجلس لامتحانهما"
REFERENCE = "طلب الممتحن ٢٠٢٦/١٤"
CLOSE = "محضر إقفال ٢٠٢٦"


def refusal(action: Callable[[], Any]) -> str:
    with pytest.raises(DomainError) as caught:
        action()
    return caught.value.code


def mark(
    actor: User, enrollment: Enrollment, year: AcademicYear, **changes: Any
) -> ExternalExaminee:
    values: dict[str, Any] = {
        "enrollment_id": enrollment.pk,
        "year_id": year.pk,
        "reason": REASON,
        "reference": REFERENCE,
    }
    return students.mark_external_examinee(actor=actor, **{**values, **changes})


def end(actor: User, examinee: ExternalExaminee, reason: str = "سيدرس الفصل") -> ExternalExaminee:
    return students.end_external_examinee(actor=actor, examinee_id=examinee.pk, reason=reason)


def register(actor: User, enrollment: Enrollment, term: Term, semester_no: int = 1) -> None:
    fees.register_for_term(
        actor=actor, enrollment_id=enrollment.pk, term_id=term.pk, semester_no=semester_no
    )


# Marking a year.


@pytest.mark.django_db
def test_a_registrar_marks_an_active_student_for_an_open_year(
    registrar: User, enrollment: Enrollment, year: AcademicYear
) -> None:
    examinee = mark(registrar, enrollment, year, reason="  رسب  في مادتين ", reference=" طلب ١ ")

    assert (examinee.enrollment, examinee.year) == (enrollment, year)
    assert (examinee.reason, examinee.reference) == ("رسب في مادتين", "طلب ١")
    assert (examinee.created_by, examinee.ends_on, examinee.end_reason, examinee.ended_by) == (
        registrar,
        None,
        "",
        None,
    )
    assert students.examinees_in(year.pk) == {enrollment.pk}
    enrollment.refresh_from_db()
    assert enrollment.admin_status == Enrollment.Admin.ACTIVE
    assert not Charge.objects.filter(enrollment=enrollment).exists()
    event = AuditEvent.objects.get(action="students.examinee.mark")
    assert (event.actor, event.object_id) == (registrar, str(examinee.pk))
    assert event.data == {
        "enrollment_id": enrollment.pk,
        "year_id": year.pk,
        "reason": "رسب في مادتين",
        "reference": "طلب ١",
    }


@pytest.mark.django_db
def test_while_it_stands_the_student_is_registered_in_none_of_the_years_terms(
    registrar: User, chief: User, enrollment: Enrollment, year: AcademicYear, first_term: Term
) -> None:
    mark(registrar, enrollment, year)

    code = refusal(lambda: register(registrar, enrollment, first_term))

    assert code == "EXTERNAL_EXAMINEE"
    assert not TermRegistration.objects.filter(enrollment=enrollment).exists()
    assert not Charge.objects.filter(enrollment=enrollment).exists()
    # Nor is an individual permit issued for a term of it: exam fees are its only permit.
    assert refusal(lambda: issue(registrar, enrollment, first_term)) == "NOT_REGISTERED_IN_TERM"


@pytest.mark.django_db
def test_a_student_registered_in_the_year_is_not_marked(
    registrar: User, registered: Enrollment, year: AcademicYear
) -> None:
    assert refusal(lambda: mark(registrar, registered, year)) == "REGISTERED_IN_YEAR"
    assert not ExternalExaminee.objects.exists()


@pytest.mark.django_db
def test_sending_it_twice_records_the_year_once(
    registrar: User, enrollment: Enrollment, year: AcademicYear
) -> None:
    first = mark(registrar, enrollment, year)

    with pytest.raises(DomainError) as again:
        mark(registrar, enrollment, year)
    end(registrar, first)
    after_end = refusal(lambda: mark(registrar, enrollment, year))

    assert (again.value.code, again.value.state) == ("EXAMINEE_EXISTS", {"examinee_id": first.pk})
    assert after_end == "EXAMINEE_EXISTS"
    assert ExternalExaminee.objects.count() == 1
    assert AuditEvent.objects.filter(action="students.examinee.mark").count() == 1


@pytest.mark.django_db
@pytest.mark.parametrize(
    ("changes", "code"),
    [
        ({"reason": "  "}, "REASON_REQUIRED"),
        ({"reference": ""}, "REFERENCE_REQUIRED"),
    ],
)
def test_it_is_recorded_on_a_reason_and_a_reference(
    registrar: User,
    enrollment: Enrollment,
    year: AcademicYear,
    changes: dict[str, Any],
    code: str,
) -> None:
    assert refusal(lambda: mark(registrar, enrollment, year, **changes)) == code
    assert not ExternalExaminee.objects.exists()


@pytest.mark.django_db
@pytest.mark.parametrize(
    "status",
    [
        Enrollment.Admin.FROZEN,
        Enrollment.Admin.WITHDRAWN,
        Enrollment.Admin.GRADUATED,
        Enrollment.Admin.FINANCIALLY_SUSPENDED,
    ],
)
def test_only_an_active_student_is_marked(
    registrar: User, enrollment: Enrollment, year: AcademicYear, status: str
) -> None:
    Enrollment.objects.filter(pk=enrollment.pk).update(admin_status=status)

    assert refusal(lambda: mark(registrar, enrollment, year)) == "ENROLLMENT_NOT_ACTIVE"
    assert not ExternalExaminee.objects.exists()


@pytest.mark.django_db
def test_a_request_waiting_for_payment_is_decided_first(
    registrar: User, enrollment: Enrollment, year: AcademicYear, first_term: Term
) -> None:
    StatusDecision.objects.create(
        enrollment=enrollment,
        kind=StatusDecision.Kind.WITHDRAWAL,
        cause=StatusDecision.Cause.VOLUNTARY,
        state=StatusDecision.State.AWAITING_PAYMENT,
        term=first_term,
        timing=StatusDecision.Timing.BEFORE,
        reason="ظروف عائلية",
        requested_by=registrar,
    )

    assert refusal(lambda: mark(registrar, enrollment, year)) == "DECISION_PENDING"


@pytest.mark.django_db
def test_a_year_closed_missing_or_before_the_study_began_is_refused(
    registrar: User,
    chief: User,
    it_department: Department,
    enrollment: Enrollment,
    year: AcademicYear,
) -> None:
    later = college.open_year(actor=chief, start_year=year.start_year + 1, registration_fee=FEE)
    # Admitted the year after, so this year is before the study began.
    late_program = priced(it_department, later, chief, name="نظم المعلومات")
    late = admit(registrar, late_program, later, id_document_no="119-0000-2027").enrollments.get()
    before = refusal(lambda: mark(registrar, late, year))
    missing = refusal(lambda: mark(registrar, enrollment, year, year_id=999999))
    close_directly(later.pk)
    closed = refusal(lambda: mark(registrar, late, later))

    assert (before, missing, closed) == ("YEAR_BEFORE_STUDY_START", "YEAR_NOT_FOUND", "YEAR_CLOSED")
    assert not ExternalExaminee.objects.exists()


@pytest.mark.django_db
def test_a_registrar_cannot_mark_a_student_of_another_department(
    ba_registrar: User, accountant: User, enrollment: Enrollment, year: AcademicYear
) -> None:
    outside = refusal(lambda: mark(ba_registrar, enrollment, year))
    reader = refusal(lambda: mark(accountant, enrollment, year))

    assert outside == "ENROLLMENT_NOT_FOUND"
    assert reader in {"ROLE_REQUIRED", "ENROLLMENT_NOT_FOUND"}
    assert not ExternalExaminee.objects.exists()


# Ending it before the close.


@pytest.mark.django_db
def test_ended_early_the_row_stays_and_the_student_may_study_the_year(
    registrar: User,
    chief: User,
    enrollment: Enrollment,
    year: AcademicYear,
    first_term: Term,
) -> None:
    examinee = mark(registrar, enrollment, year)

    # Ended by another than who recorded it: the end names its own author.
    ended = end(chief, examinee, reason="  عدل عن الامتحان  ")
    register(registrar, enrollment, first_term)

    assert (ended.ends_on, ended.end_reason, ended.ended_by) == (
        timezone.localdate(),
        "عدل عن الامتحان",
        chief,
    )
    assert (ended.reason, ended.reference) == (REASON, REFERENCE)
    assert students.examinees_in(year.pk) == set()
    assert TermRegistration.objects.filter(enrollment=enrollment, term=first_term).exists()
    event = AuditEvent.objects.get(action="students.examinee.end")
    assert (event.actor, event.object_id) == (chief, str(examinee.pk))
    assert event.data == {
        "enrollment_id": enrollment.pk,
        "year_id": year.pk,
        "reason": "عدل عن الامتحان",
    }


@pytest.mark.django_db
def test_an_end_is_written_once_on_a_reason_inside_the_departments(
    registrar: User, ba_registrar: User, enrollment: Enrollment, year: AcademicYear
) -> None:
    examinee = mark(registrar, enrollment, year)

    blank = refusal(lambda: end(registrar, examinee, reason=" "))
    outside = refusal(lambda: end(ba_registrar, examinee))
    missing = refusal(
        lambda: students.end_external_examinee(actor=registrar, examinee_id=999999, reason="x")
    )
    end(registrar, examinee)
    with pytest.raises(DomainError) as again:
        end(registrar, examinee, reason="مرة أخرى")

    assert (blank, outside, missing) == (
        "REASON_REQUIRED",
        "EXAMINEE_NOT_FOUND",
        "EXAMINEE_NOT_FOUND",
    )
    assert again.value.code == "EXAMINEE_ENDED"
    assert again.value.state == {"ends_on": timezone.localdate().isoformat()}
    examinee.refresh_from_db()
    assert examinee.end_reason == "سيدرس الفصل"
    assert AuditEvent.objects.filter(action="students.examinee.end").count() == 1


@pytest.mark.django_db
def test_the_status_of_a_closed_year_is_not_ended_again(
    registrar: User, enrollment: Enrollment, year: AcademicYear
) -> None:
    examinee = mark(registrar, enrollment, year)
    close_directly(year.pk)

    assert refusal(lambda: end(registrar, examinee)) == "YEAR_CLOSED"


# The year's close.


@pytest.mark.django_db
def test_the_close_ends_every_standing_status_of_the_year_and_keeps_the_rows(
    registrar: User,
    chief: User,
    enrollment: Enrollment,
    dollar_enrollment: Enrollment,
    year: AcademicYear,
    first_term: Term,
) -> None:
    standing = mark(registrar, enrollment, year)
    earlier = mark(registrar, dollar_enrollment, year)
    end(registrar, earlier, reason="عدل عن الامتحان")

    permits.close_year(actor=chief, year_id=year.pk, reference=CLOSE)

    standing.refresh_from_db()
    earlier.refresh_from_db()
    assert (standing.ends_on, standing.end_reason, standing.ended_by) == (
        timezone.localdate(),
        f"أُقفل العام {year.name} بالمرجع {CLOSE}",
        chief,
    )
    # Ended before the close: the close leaves it as it was.
    assert (earlier.ends_on, earlier.end_reason, earlier.ended_by) == (
        timezone.localdate(),
        "عدل عن الامتحان",
        registrar,
    )
    assert ExternalExaminee.objects.count() == 2
    assert students.examinees_in(year.pk) == set()
    event = AuditEvent.objects.get(action=permits.CLOSE_YEAR)
    assert event.data["examinees_ended"] == [standing.pk]


@pytest.mark.django_db
def test_a_year_closed_with_no_examinee_ends_none(
    chief: User, year: AcademicYear, first_term: Term
) -> None:
    permits.close_year(actor=chief, year_id=year.pk, reference=CLOSE)

    event = AuditEvent.objects.get(action=permits.CLOSE_YEAR)
    assert event.data["examinees_ended"] == []


# What the status keeps the student out of.


@pytest.mark.django_db
def test_the_batch_issue_does_not_reach_an_examinee(
    registrar: User,
    chief: User,
    enrollment: Enrollment,
    registered: Enrollment,
    year: AcademicYear,
    first_term: Term,
) -> None:
    mark(registrar, enrollment, year)

    preview = permits.batch_preview(chief, year.pk, 1)

    seen = [c.registration.enrollment_id for c in [*preview.to_issue, *preview.excluded]]
    assert seen == [registered.pk]


@pytest.mark.django_db
def test_the_move_into_a_year_leaves_out_its_examinees_and_says_why(
    registrar: User,
    chief: User,
    registered: Enrollment,
    year: AcademicYear,
    first_term: Term,
) -> None:
    fees.promote_within_year(actor=chief, year_id=year.pk)
    following = college.open_year(actor=chief, start_year=year.start_year + 1, registration_fee=FEE)
    mark(registrar, registered, following)

    preview = fees.between_years_preview(chief, following.pk)
    done = fees.promote_between_years(actor=chief, year_id=following.pk, mode="direct")

    assert [(row.source.enrollment_id, row.excluded) for row in preview.excluded] == [
        (registered.pk, "EXTERNAL_EXAMINEE")
    ]
    assert f"ممتحن من الخارج في العام {following.name}" in preview.excluded[0].reason
    assert preview.moving == []
    assert [row.excluded for row in done.excluded] == ["EXTERNAL_EXAMINEE"]
    assert not TermRegistration.objects.filter(enrollment=registered, term__year=following).exists()


@pytest.mark.django_db
def test_an_ended_status_no_longer_keeps_the_student_out_of_the_move(
    registrar: User, chief: User, registered: Enrollment, year: AcademicYear, first_term: Term
) -> None:
    fees.promote_within_year(actor=chief, year_id=year.pk)
    following = college.open_year(actor=chief, start_year=year.start_year + 1, registration_fee=FEE)
    end(registrar, mark(registrar, registered, following))

    preview = fees.between_years_preview(chief, following.pk)

    assert preview.excluded == []
    assert [row.source.enrollment_id for row in preview.moving] == [registered.pk]


# The table keeps the record even when a command is bypassed.


def row(enrollment: Enrollment, year: AcademicYear, **changes: Any) -> ExternalExaminee:
    values: dict[str, Any] = {
        "enrollment": enrollment,
        "year": year,
        "reason": REASON,
        "reference": REFERENCE,
        "created_by": year.opened_by,
    }
    return ExternalExaminee.objects.create(**{**values, **changes})


@pytest.mark.django_db
@pytest.mark.parametrize(
    "changes",
    [
        {"reason": ""},
        {"reference": ""},
        {"ends_on": "2027-01-01"},
        {"end_reason": "سبب"},
        {"ends_on": "2027-01-01", "end_reason": ""},
    ],
    ids=["no reason", "no reference", "end without who", "reason without end", "end without why"],
)
def test_the_table_refuses_a_row_that_cannot_stand(
    enrollment: Enrollment, year: AcademicYear, changes: dict[str, Any]
) -> None:
    if "ends_on" in changes:
        changes["ended_by"] = year.opened_by
    with pytest.raises(IntegrityError), transaction.atomic():
        row(enrollment, year, **changes)


@pytest.mark.django_db
def test_the_table_keeps_one_row_a_year(enrollment: Enrollment, year: AcademicYear) -> None:
    row(enrollment, year)

    with pytest.raises(IntegrityError), transaction.atomic():
        row(enrollment, year, reason="مرة ثانية")


@pytest.mark.django_db
@pytest.mark.parametrize(
    "change",
    [
        lambda q: q.delete(),
        lambda q: q.update(reason="سبب آخر"),
        lambda q: q.update(reference="مرجع آخر"),
    ],
    ids=["removed", "reason changed", "reference changed"],
)
def test_the_table_never_removes_a_year_nor_changes_what_it_recorded(
    enrollment: Enrollment, year: AcademicYear, change: Callable[[Any], Any]
) -> None:
    examinee = row(enrollment, year)

    with pytest.raises(IntegrityError), transaction.atomic():
        change(ExternalExaminee.objects.filter(pk=examinee.pk))


@pytest.mark.django_db
def test_the_table_ends_a_year_once(enrollment: Enrollment, year: AcademicYear) -> None:
    examinee = row(enrollment, year)
    standing = ExternalExaminee.objects.filter(pk=examinee.pk)

    standing.update(ends_on="2027-01-01", end_reason="انتهى", ended_by=year.opened_by)
    with pytest.raises(IntegrityError), transaction.atomic():
        standing.update(end_reason="سبب آخر")


# Over HTTP.


@pytest.mark.django_db
def test_the_api_marks_and_ends_it_and_the_file_shows_the_year(
    client_for: ClientFor, registrar: User, enrollment: Enrollment, year: AcademicYear
) -> None:
    client = client_for(registrar)

    marked = client.post(
        f"/api/v1/students/enrollments/{enrollment.pk}/external-examinee/",
        {"year_id": year.pk, "reason": REASON, "reference": REFERENCE},
        format="json",
    )
    shown = marked.json()["enrollments"][0]["examinee_years"]
    ended = client.post(
        f"/api/v1/students/external-examinees/{shown[0]['id']}/end/",
        {"reason": "سيدرس الفصل"},
        format="json",
    )
    read = client.get(f"/api/v1/students/{enrollment.student_id}/").json()

    assert marked.status_code == 201, marked.content
    assert [
        (item["year"]["id"], item["reason"], item["reference"], item["ends_on"]) for item in shown
    ] == [(year.pk, REASON, REFERENCE, None)]
    assert shown[0]["created_by"]["id"] == registrar.pk
    assert ended.status_code == 200, ended.content
    years = ended.json()["enrollments"][0]["examinee_years"]
    assert (years[0]["ends_on"], years[0]["end_reason"], years[0]["ended_by"]["id"]) == (
        timezone.localdate().isoformat(),
        "سيدرس الفصل",
        registrar.pk,
    )
    assert read["enrollments"][0]["examinee_years"] == years


@pytest.mark.django_db
def test_the_api_answers_outside_the_departments_with_409_and_a_resend_with_409(
    client_for: ClientFor,
    registrar: User,
    ba_registrar: User,
    enrollment: Enrollment,
    year: AcademicYear,
) -> None:
    body = {"year_id": year.pk, "reason": REASON, "reference": REFERENCE}
    url = f"/api/v1/students/enrollments/{enrollment.pk}/external-examinee/"

    outside = client_for(ba_registrar).post(url, body, format="json")
    first = client_for(registrar).post(url, body, format="json")
    again = client_for(registrar).post(url, body, format="json")

    assert (outside.status_code, outside.json()["code"]) == (409, "ENROLLMENT_NOT_FOUND")
    assert first.status_code == 201
    assert (again.status_code, again.json()["code"]) == (409, "EXAMINEE_EXISTS")
    assert ExternalExaminee.objects.count() == 1
