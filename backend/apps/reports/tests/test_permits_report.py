"""The permits issued and left out (plan §7): each program's permits of a year by the state
each is in today, and who the year's batches left out and why, every number opening the
documents it is made of."""

from datetime import timedelta
from typing import Any
from unittest import mock

import pytest

from apps.college.models import AcademicYear, Department, Program, Term
from apps.fees import services as fees
from apps.identity.models import User
from apps.kernel.errors import NotAllowed
from apps.payments.tests.conftest import box, collect  # noqa: F401 - the day's cash box
from apps.permits import services as permits
from apps.permits.models import Permit
from apps.permits.tests.conftest import issue, next_week
from apps.reports import services
from apps.students.models import Enrollment
from apps.students.tests.conftest import admit
from apps.treasury.tests.conftest import keeper  # noqa: F401 - opens the box
from conftest import ClientFor

REPORT = "/api/v1/reports/permits/"
LIST = "/api/v1/reports/permits/list/"
EXCLUDED = "/api/v1/reports/permits/excluded/"


def student(registrar: User, program: Program, year: AcademicYear, n: int) -> Enrollment:
    return admit(
        registrar,
        program,
        year,
        id_document_no=f"P66000{n:02d}",
        name_ar=f"طالب الأذونات {n}",
        name_en=f"Permits Student {n}",
    ).enrollments.get()


@pytest.fixture
def issued(
    registrar: User,
    chief: User,
    accountant: User,
    box: Any,  # noqa: F811
    program: Program,
    ba_enrollment: Enrollment,
    year: AcademicYear,
    first_term: Term,
) -> dict[str, Any]:
    """Six IT students in the first semester and a business one, then the semester's batch.

    Two IT students frozen and one with admission documents pending are left out; one holds
    an individual permit, cancelled after the batch; one paid the term on an individual
    permit; the last gets the batch's permit, replaced later. The business student gets the
    batch's permit too.
    """
    six = [student(registrar, program, year, n) for n in range(6)]
    for enrollment in [*six, ba_enrollment]:
        fees.register_for_term(
            actor=chief, enrollment_id=enrollment.pk, term_id=first_term.pk, semester_no=1
        )
    frozen, also_frozen, pending, holding, paid, last = six
    Enrollment.objects.filter(pk__in=[frozen.pk, also_frozen.pk]).update(
        admin_status=Enrollment.Admin.FROZEN
    )
    Enrollment.objects.filter(pk=pending.pk).update(docs_status="pending", docs_note="أصل الشهادة")
    held = issue(registrar, holding, first_term, attempt_key="report-permits-key-0001")
    collect(
        accountant,
        issue(registrar, paid, first_term, attempt_key="report-permits-key-0002"),
        attempt_key="report-permits-pay-0002",
    )

    batch = permits.start_batch(
        actor=chief,
        year_id=year.pk,
        semester_no=1,
        expires_on=next_week(),
        attempt_key="report-permits-key-0003",
    )
    permits.run_batch(actor=chief, batch_id=batch.pk)

    permits.cancel_permit(actor=registrar, permit_id=held.pk, reason="عدل عن الدفع الآن")
    original = Permit.objects.get(enrollment=last, status=Permit.Status.ISSUED)
    replacement = permits.replace_permit(
        actor=registrar,
        permit_id=original.pk,
        reason="مهلة أطول",
        expires_on=next_week() + timedelta(days=7),
        attempt_key="report-permits-key-0004",
    )
    return {"held": held, "original": original, "replacement": replacement, "last": last}


def counts(rows: list[services.PermitCount]) -> list[tuple[str, int, int, int, int, int]]:
    return [
        (row.program_name, row.issued, row.expired, row.collected, row.cancelled, row.replaced)
        for row in rows
    ]


def reasons(found: list[services.ExclusionCount]) -> list[tuple[str, str, int]]:
    return [(one.reason, one.reason_label, one.count) for one in found]


@pytest.mark.django_db
def test_each_programs_permits_of_the_year_by_their_state_today(
    registrar: User,
    chief: User,
    business_department: Department,
    year: AcademicYear,
    issued: dict[str, Any],
) -> None:
    # Cancelled, collected, replaced, and the replacement still open.
    assert counts(services.permit_counts(registrar, year)) == [("علوم الحاسوب", 1, 0, 1, 1, 1)]
    assert counts(services.permit_counts(chief, year)) == [
        ("إدارة الأعمال", 1, 0, 0, 0, 0),
        ("علوم الحاسوب", 1, 0, 1, 1, 1),
    ]
    assert counts(services.permit_counts(chief, year, department_id=business_department.pk)) == [
        ("إدارة الأعمال", 1, 0, 0, 0, 0)
    ]
    # The batch's and the replacement in its kind; the individual ones in theirs.
    assert counts(services.permit_counts(registrar, year, kind="batch")) == [
        ("علوم الحاسوب", 1, 0, 0, 0, 1)
    ]
    assert counts(services.permit_counts(registrar, year, kind="individual")) == [
        ("علوم الحاسوب", 0, 0, 1, 1, 0)
    ]

    # Past the replacement's last day, it is expired and no longer open.
    after = issued["replacement"].expires_on + timedelta(days=1)
    with mock.patch("django.utils.timezone.localdate", return_value=after):
        assert counts(services.permit_counts(registrar, year)) == [("علوم الحاسوب", 0, 1, 1, 1, 1)]
    # On its last day it is still open.
    on = issued["replacement"].expires_on
    with mock.patch("django.utils.timezone.localdate", return_value=on):
        assert counts(services.permit_counts(registrar, year)) == [("علوم الحاسوب", 1, 0, 1, 1, 1)]

    later = AcademicYear.objects.create(start_year=2027, opened_by=chief)
    assert services.permit_counts(registrar, later) == []
    assert services.exclusions(registrar, later) == []
    assert services.permit_counts(registrar, None) == []
    # No year studied yet is nothing to list, not a page that is missing.
    assert list(services.permits_behind(registrar, None)) == []
    assert list(services.excluded_behind(registrar, None)) == []


@pytest.mark.django_db
def test_who_the_batches_left_out_by_reason_the_most_first(
    registrar: User,
    ba_registrar: User,
    chief: User,
    business_department: Department,
    year: AcademicYear,
    issued: dict[str, Any],
) -> None:
    expected = [
        ("ENROLLMENT_NOT_ACTIVE", "ليس نشطاً", 2),
        ("DOCS_PENDING", "مستند القبول لم يكتمل", 1),
        ("NOTHING_DUE", "لا متبقٍّ عليه في الفصل", 1),
        ("PERMIT_OPEN", "له إذن قائم أو منتهٍ لم يُلغَ", 1),
    ]
    assert reasons(services.exclusions(registrar, year)) == expected
    assert reasons(services.exclusions(chief, year)) == expected
    assert services.exclusions(chief, year, department_id=business_department.pk) == []
    assert services.exclusions(ba_registrar, year) == []

    behind = services.excluded_behind(registrar, year, reason="ENROLLMENT_NOT_ACTIVE")
    assert [row.registration.enrollment.student.name_ar for row in behind] == [
        "طالب الأذونات 0",
        "طالب الأذونات 1",
    ]
    (open_one,) = services.excluded_behind(registrar, year, reason="PERMIT_OPEN")
    assert str(issued["held"].number) in open_one.note
    assert services.excluded_behind(registrar, year).count() == 5


@pytest.mark.django_db
def test_the_permits_behind_a_number(
    registrar: User, chief: User, program: Program, year: AcademicYear, issued: dict[str, Any]
) -> None:
    def numbers(user: User = registrar, **filters: Any) -> list[int]:
        return [permit.number for permit in services.permits_behind(user, year, **filters)]

    assert numbers(state="replaced") == [issued["original"].number]
    assert numbers(state="issued") == [issued["replacement"].number]
    assert numbers(state="cancelled") == [issued["held"].number]
    assert numbers(state="expired") == []
    # The latest first; the business student's batch permit is another program's.
    assert numbers(chief, program_id=program.pk, kind="batch") == [
        issued["replacement"].number,
        issued["original"].number,
    ]
    assert len(numbers()) == 4
    assert len(numbers(chief)) == 5
    assert len(numbers(chief, kind="batch")) == 3


@pytest.mark.django_db
def test_no_one_outside_the_student_files_reads_them(academic: User, year: AcademicYear) -> None:
    with pytest.raises(NotAllowed):
        services.permit_counts(academic, year)
    with pytest.raises(NotAllowed):
        services.exclusions(academic, year)
    with pytest.raises(NotAllowed):
        services.permits_behind(academic, None)
    with pytest.raises(NotAllowed):
        services.excluded_behind(academic, None)


@pytest.mark.django_db
def test_over_http(
    client_for: ClientFor,
    registrar: User,
    chief: User,
    accountant: User,
    academic: User,
    program: Program,
    year: AcademicYear,
    issued: dict[str, Any],
) -> None:
    report = client_for(registrar).get(REPORT).json()
    # The year studied last is the one counted.
    assert report["year"] == {"id": year.pk, "name": year.name}
    assert (report["department"], report["kind"]) == (None, None)
    assert report["rows"] == [
        {
            "department": program.department_id,
            "department_name": program.department.name,
            "program": program.pk,
            "program_name": "علوم الحاسوب",
            "issued": 1,
            "expired": 0,
            "collected": 1,
            "cancelled": 1,
            "replaced": 1,
        }
    ]
    assert [report[state] for state in services.PERMIT_STATES] == [1, 0, 1, 1, 1]
    assert report["exclusions"][0] == {
        "reason": "ENROLLMENT_NOT_ACTIVE",
        "reason_label": "ليس نشطاً",
        "count": 2,
    }
    assert report["excluded"] == 5
    batch = client_for(chief).get(REPORT, {"kind": "batch"}).json()
    assert batch["kind"] == "batch"
    # The paid individual permit and the cancelled one are of another kind.
    assert [batch[state] for state in services.PERMIT_STATES] == [2, 0, 0, 0, 1]
    # What is not a kind filters nothing.
    assert client_for(chief).get(REPORT, {"kind": "gift"}).json()["kind"] is None

    page = client_for(registrar).get(LIST, {"year": str(year.pk), "state": "replaced"}).json()
    assert page["count"] == 1
    (row,) = page["results"]
    original = issued["original"]
    assert row["number"] == original.number
    assert row["name_ar"] == "طالب الأذونات 5"
    assert row["year_name"] == year.name
    assert (row["kind"], row["kind_label"]) == ("batch", "جماعي")
    assert (row["total"], row["currency"]) == (str(original.total), original.currency_id)
    assert (row["state"], row["state_label"]) == ("replaced", "مستبدل")
    assert client_for(registrar).get(LIST).json()["count"] == 4
    # Past its last day the replacement is read as expired, though stored as issued.
    after = issued["replacement"].expires_on + timedelta(days=1)
    with mock.patch("django.utils.timezone.localdate", return_value=after):
        (row,) = client_for(registrar).get(LIST, {"state": "expired"}).json()["results"]
    assert row["number"] == issued["replacement"].number
    assert (row["state"], row["state_label"]) == ("expired", "منتهي الصلاحية")

    page = client_for(registrar).get(EXCLUDED, {"reason": "DOCS_PENDING"}).json()
    assert page["count"] == 1
    (row,) = page["results"]
    assert row["name_ar"] == "طالب الأذونات 2"
    assert (row["reason"], row["reason_label"]) == ("DOCS_PENDING", "مستند القبول لم يكتمل")
    assert "أصل الشهادة" in row["note"]
    assert row["semester_no"] == 1
    assert row["term"]["year_name"] == year.name
    assert client_for(registrar).get(EXCLUDED).json()["count"] == 5

    # The registry's report, not finance's (plan §7, F-080).
    assert client_for(accountant).get(REPORT).status_code == 403
    assert client_for(academic).get(REPORT).status_code == 403
    assert client_for(academic).get(LIST).status_code == 403
    assert client_for(academic).get(EXCLUDED).status_code == 403
