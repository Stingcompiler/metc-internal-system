"""The registry's freezes and withdrawals (plan §7): within the days asked for, each
program's approved freezes and their lifting, withdrawals by cause, and returns after a
withdrawal. Each number opens the decisions behind it, with the reason and reference."""

from datetime import date, timedelta
from decimal import Decimal
from typing import Any
from unittest import mock

import pytest
from django.utils import timezone

from apps.access.models import RoleAssignment
from apps.college import services as college
from apps.college.models import AcademicYear, Department, Program, Term
from apps.fees import services as fees
from apps.identity.models import User
from apps.kernel.errors import NotAllowed
from apps.payments.tests.conftest import box, collect  # noqa: F401 - the day's cash box
from apps.permits import services as permits
from apps.permits.models import Permit
from apps.permits.tests.conftest import next_week
from apps.reports import services
from apps.reports.services import StatusChangeCount
from apps.students import services as students
from apps.students.models import Enrollment, StatusDecision
from apps.students.tests.conftest import admit
from apps.treasury.tests.conftest import keeper  # noqa: F401 - opens the box
from conftest import ClientFor

REPORT = "/api/v1/reports/status-changes/"
BEHIND = "/api/v1/reports/status-changes/decisions/"
BEFORE = {"SDG": Decimal("20000.00"), "USD": Decimal("20.00")}
AFTER = {"SDG": Decimal("80000.00"), "USD": Decimal("80.00")}


def student(registrar: User, program: Program, year: AcademicYear, n: int) -> Enrollment:
    return admit(
        registrar,
        program,
        year,
        id_document_no=f"P66000{n:02d}",
        name_ar=f"طالب تجريبي {n}",
        name_en=f"Test Student {n}",
    ).enrollments.get()


def paid(actor: User, decision: StatusDecision, key: str) -> None:
    permit = Permit.objects.get(decision=decision, status=Permit.Status.ISSUED)
    collect(actor, permit, attempt_key=key)


def withdraw(actor: User, enrollment: Enrollment, cause: str, key: str, **more: Any) -> Any:
    values: dict[str, Any] = {"reason": "ظروف عائلية"}
    if cause == "voluntary":
        values["expires_on"] = next_week()
    else:
        values["reference"] = "خطاب الأسرة ١٢"
    return permits.request_withdrawal(
        actor=actor, enrollment_id=enrollment.pk, cause=cause, attempt_key=key, **values, **more
    )


def freeze(
    actor: User, enrollment: Enrollment, term: Term, key: str, expires_on: date | None = None
) -> StatusDecision:
    return permits.request_freeze(
        actor=actor,
        enrollment_id=enrollment.pk,
        term_id=term.pk,
        expires_on=expires_on or next_week(),
        reason="ظروف صحية",
        attempt_key=key,
    )


@pytest.fixture
def changed(
    registrar: User,
    ba_registrar: User,
    chief: User,
    accountant: User,
    box: Any,  # noqa: F811
    program: Program,
    ba_enrollment: Enrollment,
    year: AcademicYear,
    first_term: Term,
) -> dict[str, Any]:
    """Six IT students registered in the first term, ten days before it starts:
    1 withdrew and paid, 2 died ten days ago, 3 dropped out and came back, 4 froze, paid
    and was let back, 5 asked to freeze and has not paid, 6 asked to withdraw and changed
    their mind. And a business student died."""
    today = timezone.localdate()
    college.set_withdrawal_fee(
        actor=chief,
        year_id=year.pk,
        before=BEFORE,
        after=AFTER,
        effective_from=today - timedelta(days=30),
    )
    Term.objects.filter(pk=first_term.pk).update(actual_start=today + timedelta(days=10))
    term = Term.objects.get(pk=first_term.pk)
    six = [student(registrar, program, year, n) for n in range(1, 7)]
    for enrollment in six:
        fees.register_for_term(
            actor=registrar, enrollment_id=enrollment.pk, term_id=term.pk, semester_no=1
        )
    leaver, died, dropped, frozen, waiting, undecided = six

    paid(
        accountant,
        withdraw(registrar, leaver, "voluntary", "report-changes-key-0001", term_id=term.pk),
        "report-changes-pay-0001",
    )
    ten_days_ago = timezone.now() - timedelta(days=10)
    # The registrar held the role then too.
    RoleAssignment.objects.filter(user=registrar).update(starts_at=ten_days_ago)
    # The clock stands ten days back, the field's own default with it.
    requested_at = StatusDecision._meta.get_field("requested_at")
    with (
        mock.patch("django.utils.timezone.now", return_value=ten_days_ago),
        mock.patch.object(requested_at, "_get_default", return_value=ten_days_ago),
    ):
        withdraw(registrar, died, "death", "report-changes-key-0002")
        # Asked for then, paid for today: it changed nothing until today.
        asked_to_freeze = freeze(
            registrar, frozen, term, "report-changes-key-0004", expires_on=today + timedelta(7)
        )
    withdraw(registrar, dropped, "dropout", "report-changes-key-0003")
    students.return_from_withdrawal(
        actor=registrar, enrollment_id=dropped.pk, reason="عاد للدراسة", reference="قرار ٧"
    )
    paid(accountant, asked_to_freeze, "report-changes-pay-0004")
    students.unfreeze(
        actor=registrar, enrollment_id=frozen.pk, reason="عاد للدراسة", reference="قرار ٩"
    )
    # Asked for and not paid, or cancelled: nothing changed.
    freeze(registrar, waiting, term, "report-changes-key-0005")
    asked = withdraw(registrar, undecided, "voluntary", "report-changes-key-0006", term_id=term.pk)
    permits.cancel_request(actor=registrar, decision_id=asked.pk, reason="عدل عن الانسحاب")

    withdraw(ba_registrar, ba_enrollment, "death", "report-changes-key-0007")
    return {"today": today, "term": term}


def count(program: Program, **numbers: int) -> StatusChangeCount:
    values = dict.fromkeys(services.STATUS_CHANGES, 0)
    return StatusChangeCount(
        department=program.department_id,
        department_name=program.department.name,
        program=program.pk,
        program_name=program.name,
        **{**values, **numbers},
    )


EVERY_ONE = {"frozen": 1, "unfrozen": 1, "voluntary": 1, "death": 1, "dropout": 1, "returned": 1}


@pytest.mark.django_db
def test_each_program_counts_its_approved_freezes_withdrawals_and_returns(
    registrar: User,
    chief: User,
    program: Program,
    ba_program: Program,
    business_department: Department,
    changed: dict[str, Any],
) -> None:
    it = count(program, **EVERY_ONE)
    assert services.status_changes(registrar) == [it]
    assert services.status_changes(chief) == [count(ba_program, death=1), it]
    assert services.status_changes(chief, department_id=business_department.pk) == [
        count(ba_program, death=1)
    ]


@pytest.mark.django_db
def test_they_are_counted_on_the_day_they_were_approved(
    registrar: User, program: Program, changed: dict[str, Any]
) -> None:
    today = changed["today"]
    five_days_ago = today - timedelta(days=5)
    assert services.status_changes(registrar, since=five_days_ago) == [
        count(program, **{**EVERY_ONE, "death": 0})
    ]
    assert services.status_changes(registrar, until=five_days_ago) == [count(program, death=1)]
    assert services.status_changes(
        registrar, since=today - timedelta(days=10), until=today - timedelta(days=10)
    ) == [count(program, death=1)]
    assert services.status_changes(registrar, since=today, until=today) == [
        count(program, **{**EVERY_ONE, "death": 0})
    ]
    assert services.status_changes(registrar, since=today + timedelta(days=1)) == []


@pytest.mark.django_db
def test_no_one_outside_the_student_files_counts_them(academic: User) -> None:
    with pytest.raises(NotAllowed):
        services.status_changes(academic)
    with pytest.raises(NotAllowed):
        services.changes_behind(academic)


def names(decisions: Any) -> list[tuple[str, str]]:
    return [(one.enrollment.student.name_ar, one.kind) for one in decisions]


@pytest.mark.django_db
def test_each_number_opens_the_decisions_behind_it_the_latest_first(
    registrar: User, chief: User, ba_program: Program, changed: dict[str, Any]
) -> None:
    assert names(services.changes_behind(registrar)) == [
        ("طالب تجريبي 4", "unfreeze"),
        ("طالب تجريبي 4", "freeze"),
        ("طالب تجريبي 3", "return"),
        ("طالب تجريبي 3", "withdrawal"),
        ("طالب تجريبي 1", "withdrawal"),
        ("طالب تجريبي 2", "withdrawal"),
    ]
    for change, who in (
        ("frozen", "طالب تجريبي 4"),
        ("unfrozen", "طالب تجريبي 4"),
        ("voluntary", "طالب تجريبي 1"),
        ("death", "طالب تجريبي 2"),
        ("dropout", "طالب تجريبي 3"),
        ("returned", "طالب تجريبي 3"),
    ):
        assert [name for name, _ in names(services.changes_behind(registrar, change=change))] == [
            who
        ]
    assert names(services.changes_behind(chief, change="death", program_id=ba_program.pk)) == [
        ("سارة عمر حسن", "withdrawal")
    ]
    today = changed["today"]
    assert (
        names(services.changes_behind(registrar, change="death", since=today - timedelta(days=5)))
        == []
    )
    assert names(
        services.changes_behind(registrar, change="death", until=today - timedelta(days=5))
    ) == [("طالب تجريبي 2", "withdrawal")]


@pytest.mark.django_db
def test_over_http_with_the_days_and_the_decisions_behind(
    client_for: ClientFor,
    registrar: User,
    chief: User,
    accountant: User,
    academic: User,
    program: Program,
    changed: dict[str, Any],
) -> None:
    today = changed["today"]
    client = client_for(registrar)
    every = client.get(REPORT).json()
    assert (every["since"], every["until"], every["department"]) == (None, None, None)
    assert every["extracted_at"]
    [row] = every["rows"]
    assert (row["program"], row["program_name"], row["department_name"]) == (
        program.pk,
        "علوم الحاسوب",
        "تقانة المعلومات",
    )
    assert [every[column] for column in services.STATUS_CHANGES] == [1, 1, 1, 1, 1, 1]

    lately = client.get(REPORT, {"from": str(today - timedelta(days=5)), "to": str(today)}).json()
    assert (lately["since"], lately["until"]) == (str(today - timedelta(days=5)), str(today))
    assert lately["death"] == 0
    # What is not a day filters nothing.
    assert client.get(REPORT, {"from": "yesterday"}).json()["death"] == 1

    # The totals add up every program's.
    both = client_for(chief).get(REPORT).json()
    assert len(both["rows"]) == 2
    assert (both["death"], both["voluntary"]) == (2, 1)

    page = client.get(BEHIND, {"change": "voluntary", "program": str(program.pk)}).json()
    assert page["count"] == 1
    [leaver] = page["results"]
    term = changed["term"]
    assert leaver["name_ar"] == "طالب تجريبي 1"
    assert (leaver["kind"], leaver["kind_label"]) == ("withdrawal", "انسحاب")
    assert (leaver["cause"], leaver["cause_label"]) == ("voluntary", "انسحاب اختياري")
    assert leaver["term"] == {
        "id": term.pk,
        "year_name": term.year.name,
        "half_label": term.get_half_display(),
    }
    assert (leaver["timing"], leaver["timing_label"]) == ("before", "قبل الحد الفاصل")
    assert (leaver["reason"], leaver["approved_at"] is not None) == ("ظروف عائلية", True)
    [died] = client.get(BEHIND, {"change": "death"}).json()["results"]
    assert (died["term"], died["reference"]) == (None, "خطاب الأسرة ١٢")
    assert client.get(BEHIND, {"change": "x"}).json()["count"] == 6
    deaths = {"change": "death", "program": str(program.pk)}
    assert client_for(chief).get(BEHIND, deaths).json()["count"] == 1
    assert client.get(BEHIND, {"to": str(today - timedelta(days=5))}).json()["count"] == 1

    # The registry's report, not finance's (plan §7, F-080).
    assert client_for(accountant).get(REPORT).status_code == 403
    assert client_for(academic).get(REPORT).status_code == 403
    assert client_for(academic).get(BEHIND).status_code == 403
