"""Freeze and withdrawal requests awaiting payment (plan §7): what the registry asked for
and finance has not collected yet, the longest waiting first, each with the permit it
waits on and whether that permit's last day has passed."""

from datetime import timedelta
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
from apps.students.models import Enrollment, StatusDecision
from apps.students.tests.conftest import admit
from apps.treasury.tests.conftest import keeper  # noqa: F401 - opens the box
from conftest import ClientFor

LIST = "/api/v1/reports/awaiting-payment/"
BEFORE = {"SDG": Decimal("20000.00"), "USD": Decimal("20.00")}
AFTER = {"SDG": Decimal("80000.00"), "USD": Decimal("80.00")}


def student(registrar: User, program: Program, year: AcademicYear, n: int) -> Enrollment:
    return admit(
        registrar,
        program,
        year,
        id_document_no=f"P77000{n:02d}",
        name_ar=f"طالب تجريبي {n}",
        name_en=f"Test Student {n}",
    ).enrollments.get()


def withdraw(actor: User, enrollment: Enrollment, term: Term, key: str) -> StatusDecision:
    return permits.request_withdrawal(
        actor=actor,
        enrollment_id=enrollment.pk,
        cause="voluntary",
        reason="ظروف عائلية",
        term_id=term.pk,
        expires_on=next_week(),
        attempt_key=key,
    )


def the_permit(decision: StatusDecision) -> Permit:
    return Permit.objects.get(decision=decision, status=Permit.Status.ISSUED)


@pytest.fixture
def waiting(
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
    """IT students registered in the first term, ten days before it starts: 1 asked to
    freeze ten days ago on a permit that has since expired, 2 asked to withdraw today and
    had the permit replaced by one whose last day is today, 3 asked to withdraw and paid,
    4 asked and cancelled. And a business student asked to withdraw."""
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
    four = [student(registrar, program, year, n) for n in range(1, 5)]
    for enrollment in [*four, ba_enrollment]:
        fees.register_for_term(
            actor=chief, enrollment_id=enrollment.pk, term_id=term.pk, semester_no=1
        )
    frozen, leaving, paid, undecided = four

    ten_days_ago = timezone.now() - timedelta(days=10)
    RoleAssignment.objects.filter(user=registrar).update(starts_at=ten_days_ago)
    requested_at = StatusDecision._meta.get_field("requested_at")
    # The clock stands ten days back, the field's own default with it.
    with (
        mock.patch("django.utils.timezone.now", return_value=ten_days_ago),
        mock.patch.object(requested_at, "_get_default", return_value=ten_days_ago),
    ):
        old = permits.request_freeze(
            actor=registrar,
            enrollment_id=frozen.pk,
            term_id=term.pk,
            expires_on=today - timedelta(days=3),
            reason="ظروف صحية",
            attempt_key="report-awaiting-key-0001",
        )
    asked = withdraw(registrar, leaving, term, "report-awaiting-key-0002")
    replacement = permits.replace_permit(
        actor=registrar,
        permit_id=the_permit(asked).pk,
        reason="مهلة أطول",
        expires_on=today,
        attempt_key="report-awaiting-key-0003",
    )
    collect(
        accountant,
        the_permit(withdraw(registrar, paid, term, "report-awaiting-key-0004")),
        attempt_key="report-awaiting-pay-0004",
    )
    cancelled = withdraw(registrar, undecided, term, "report-awaiting-key-0005")
    permits.cancel_request(actor=registrar, decision_id=cancelled.pk, reason="عدل عن الانسحاب")
    business = withdraw(ba_registrar, ba_enrollment, term, "report-awaiting-key-0006")
    return {
        "today": today,
        "term": term,
        "frozen": old,
        "leaving": asked,
        "replacement": replacement,
        "business": business,
    }


def names(decisions: Any) -> list[tuple[str, str]]:
    return [(one.enrollment.student.name_ar, one.kind) for one in decisions]


@pytest.mark.django_db
def test_what_waits_for_payment_the_longest_waiting_first(
    registrar: User,
    chief: User,
    business_department: Department,
    waiting: dict[str, Any],
) -> None:
    # Paid, or cancelled, it waits for nothing.
    assert names(services.awaiting_payment(registrar)) == [
        ("طالب تجريبي 1", "freeze"),
        ("طالب تجريبي 2", "withdrawal"),
    ]
    assert names(services.awaiting_payment(chief)) == [
        ("طالب تجريبي 1", "freeze"),
        ("طالب تجريبي 2", "withdrawal"),
        ("سارة عمر حسن", "withdrawal"),
    ]
    assert names(services.awaiting_payment(chief, department_id=business_department.pk)) == [
        ("سارة عمر حسن", "withdrawal")
    ]
    assert names(services.awaiting_payment(chief, kind="freeze")) == [("طالب تجريبي 1", "freeze")]
    assert names(services.awaiting_payment(chief, kind="withdrawal")) == [
        ("طالب تجريبي 2", "withdrawal"),
        ("سارة عمر حسن", "withdrawal"),
    ]


def waits_on(decision: StatusDecision) -> list[int]:
    """The permits prefetched as the one the request waits on."""
    return [permit.pk for permit in getattr(decision, "open_permits", [])]


@pytest.mark.django_db
def test_each_waits_on_its_issued_permit_the_replacement_not_the_original(
    registrar: User, waiting: dict[str, Any]
) -> None:
    frozen, leaving = services.awaiting_payment(registrar)
    assert waits_on(leaving) == [waiting["replacement"].pk]
    assert waits_on(frozen) == [the_permit(waiting["frozen"]).pk]


@pytest.mark.django_db
def test_no_one_outside_the_student_files_reads_them(academic: User) -> None:
    with pytest.raises(NotAllowed):
        services.awaiting_payment(academic)


@pytest.mark.django_db
def test_over_http_with_the_permit_and_whether_it_expired(
    client_for: ClientFor,
    registrar: User,
    chief: User,
    accountant: User,
    academic: User,
    business_department: Department,
    waiting: dict[str, Any],
) -> None:
    today = waiting["today"]
    term = waiting["term"]
    page = client_for(registrar).get(LIST).json()
    assert page["count"] == 2
    frozen, leaving = page["results"]

    assert frozen["name_ar"] == "طالب تجريبي 1"
    assert (frozen["kind"], frozen["kind_label"]) == ("freeze", "تجميد")
    assert frozen["term"] == {
        "id": term.pk,
        "year_name": term.year.name,
        "half_label": term.get_half_display(),
    }
    assert (frozen["timing"], frozen["timing_label"]) == ("before", "قبل الحد الفاصل")
    assert frozen["reason"] == "ظروف صحية"
    assert frozen["requested_by_name"] == registrar.full_name
    assert frozen["requested_at"].startswith(str(today - timedelta(days=10)))
    permit = the_permit(waiting["frozen"])
    assert frozen["permit"] == {
        "id": permit.pk,
        "number": permit.number,
        "total": str(permit.total),
        "currency": permit.currency_id,
        "expires_on": str(today - timedelta(days=3)),
        "expired": True,
    }

    replacement = waiting["replacement"]
    assert leaving["permit"]["number"] == replacement.number
    # Its last day is today: it can still be collected.
    assert leaving["permit"]["expires_on"] == str(today)
    assert leaving["permit"]["expired"] is False

    chief_client = client_for(chief)
    assert chief_client.get(LIST).json()["count"] == 3
    assert chief_client.get(LIST, {"kind": "freeze"}).json()["count"] == 1
    assert chief_client.get(LIST, {"department": str(business_department.pk)}).json()["count"] == 1
    # What is not a kind filters nothing.
    assert chief_client.get(LIST, {"kind": "graduation"}).json()["count"] == 3

    # The registry's report, not finance's (plan §7, F-080).
    assert client_for(accountant).get(LIST).status_code == 403
    assert client_for(academic).get(LIST).status_code == 403
