"""The exam permit: what an external examinee pays to sit a term's exams, and nothing else.

The plan (§3, «ممتحن من الخارج»): "an individual permit may be issued for exam
fees only." Built on the recorded assumption (system design §15): one exam fee
per term sat, at the year's fee in force when it is first raised, in the
student's currency.
"""

from collections.abc import Callable
from datetime import date, timedelta
from decimal import Decimal
from typing import Any

import pytest
from django.db import IntegrityError, transaction
from django.utils import timezone

from apps.access.models import Role, RoleAssignment
from apps.audit.models import AuditEvent
from apps.college import services as college
from apps.college.models import AcademicYear, Department, FeeType, Term
from apps.college.tests.closing import close_directly
from apps.fees import services as fees
from apps.fees.models import Charge
from apps.identity.models import User
from apps.kernel.errors import DomainError
from apps.payments.tests.conftest import collect
from apps.permits import services as permits
from apps.permits.models import Permit
from apps.permits.tests.conftest import next_week
from apps.students import services as students
from apps.students.models import Enrollment, ExternalExaminee, TermRegistration
from apps.treasury.models import CashSession
from conftest import Assign, ClientFor

EXAM = {"SDG": Decimal("30000.00"), "USD": Decimal("30.00")}
KEY = "exam-permit-key-0001"
OTHER_KEY = "exam-permit-key-0002"


def refusal(action: Callable[[], Any]) -> str:
    with pytest.raises(DomainError) as caught:
        action()
    return caught.value.code


def issue(actor: User, enrollment: Enrollment, term: Term, **changes: Any) -> Permit:
    values: dict[str, Any] = {
        "enrollment_id": enrollment.pk,
        "term_id": term.pk,
        "expires_on": next_week(),
        "attempt_key": KEY,
    }
    return permits.issue_exam_permit(actor=actor, **{**values, **changes})


def exam_charges(enrollment: Enrollment) -> list[tuple[int, Decimal, Decimal]]:
    return sorted(
        (charge.term.half, charge.net, charge.paid)
        for charge in Charge.objects.filter(enrollment=enrollment, fee_type=FeeType.EXAM)
    )


@pytest.fixture
def exam_fee(chief: User, year: AcademicYear) -> dict[str, Decimal]:
    college.set_exam_fee(actor=chief, year_id=year.pk, amounts=EXAM)
    return EXAM


@pytest.fixture
def examinee(
    registrar: User, enrollment: Enrollment, year: AcademicYear, exam_fee: Any, first_term: Term
) -> Enrollment:
    """An external examinee of the year, in pounds, its exam fee set."""
    students.mark_external_examinee(
        actor=registrar,
        enrollment_id=enrollment.pk,
        year_id=year.pk,
        reason="يجلس لامتحان مادتين",
        reference="طلب ١٤",
    )
    return enrollment


# Issuing.


@pytest.mark.django_db
def test_the_permit_is_for_the_terms_exam_fee_alone(
    registrar: User, examinee: Enrollment, first_term: Term
) -> None:
    permit = issue(registrar, examinee, first_term)

    assert (permit.kind, permit.currency_id, permit.total) == ("exam", "SDG", EXAM["SDG"])
    assert (permit.year_id, permit.decision, permit.status) == (first_term.year_id, None, "issued")
    charge = Charge.objects.get(enrollment=examinee)
    assert (charge.fee_type, charge.term, charge.original, charge.net) == (
        FeeType.EXAM,
        first_term,
        EXAM["SDG"],
        EXAM["SDG"],
    )
    assert (charge.created_by, charge.paid) == (registrar, Decimal("0.00"))
    assert [(line.charge_id, line.amount) for line in permit.lines.all()] == [
        (charge.pk, EXAM["SDG"])
    ]
    assert not TermRegistration.objects.filter(enrollment=examinee).exists()
    event = AuditEvent.objects.get(action="permits.issue_exam")
    assert (event.actor, event.object_id) == (registrar, str(permit.pk))
    assert event.data == {
        "number": permit.number,
        "enrollment_id": examinee.pk,
        "term_id": first_term.pk,
        "currency": "SDG",
        "total": "30000.00",
        "expires_on": next_week().isoformat(),
        "lines": [{"charge_id": charge.pk, "amount": "30000.00"}],
    }


@pytest.mark.django_db
def test_a_dollar_student_pays_the_fee_in_dollars(
    registrar: User,
    chief: User,
    dollar_enrollment: Enrollment,
    year: AcademicYear,
    exam_fee: Any,
    second_term: Term,
) -> None:
    students.mark_external_examinee(
        actor=registrar,
        enrollment_id=dollar_enrollment.pk,
        year_id=year.pk,
        reason="يجلس للامتحان",
        reference="طلب ١٥",
    )

    # Issued by another than who admitted the student: the charge names who raised it.
    permit = issue(chief, dollar_enrollment, second_term)

    assert (permit.currency_id, permit.total) == ("USD", EXAM["USD"])
    assert exam_charges(dollar_enrollment) == [(2, EXAM["USD"], Decimal("0.00"))]
    assert Charge.objects.get(enrollment=dollar_enrollment).created_by == chief


@pytest.mark.django_db
def test_sending_it_again_with_the_same_key_returns_the_first_permit(
    registrar: User, examinee: Enrollment, first_term: Term
) -> None:
    first = issue(registrar, examinee, first_term)

    again = issue(registrar, examinee, first_term)

    assert again == first
    assert Permit.objects.count() == 1
    assert len(exam_charges(examinee)) == 1
    assert AuditEvent.objects.filter(action="permits.issue_exam").count() == 1


@pytest.mark.django_db
def test_the_same_key_for_another_request_is_refused(
    registrar: User, examinee: Enrollment, first_term: Term, second_term: Term
) -> None:
    issue(registrar, examinee, first_term)

    assert refusal(lambda: issue(registrar, examinee, second_term)) == "ATTEMPT_KEY_REUSED"


@pytest.mark.django_db
def test_a_registrar_of_another_department_neither_issues_nor_reads_it_back(
    registrar: User,
    ba_registrar: User,
    examinee: Enrollment,
    first_term: Term,
    assign: Assign,
    business_department: Department,
) -> None:
    outside = refusal(lambda: issue(ba_registrar, examinee, first_term))
    issue(registrar, examinee, first_term)
    # Moved to another department, the registrar sends the same key again.
    RoleAssignment.objects.filter(user=registrar).update(
        revoked_at=timezone.now(), revoke_reason="نُقل إلى قسم آخر"
    )
    assign(registrar, Role.REGISTRAR, business_department)
    replayed = refusal(lambda: issue(registrar, examinee, first_term))

    assert (outside, replayed) == ("ENROLLMENT_NOT_FOUND", "ENROLLMENT_NOT_FOUND")
    assert Permit.objects.count() == 1


@pytest.mark.django_db
def test_only_an_external_examinee_of_the_year_is_issued_one(
    registrar: User,
    registered: Enrollment,
    examinee: Enrollment,
    exam_fee: Any,
    first_term: Term,
) -> None:
    standing = ExternalExaminee.objects.get(enrollment=examinee)
    students.end_external_examinee(actor=registrar, examinee_id=standing.pk, reason="سيدرس")

    ended = refusal(lambda: issue(registrar, examinee, first_term))
    student = refusal(lambda: issue(registrar, registered, first_term, attempt_key=OTHER_KEY))

    assert (ended, student) == ("NOT_EXTERNAL_EXAMINEE", "NOT_EXTERNAL_EXAMINEE")
    assert not Charge.objects.filter(fee_type=FeeType.EXAM).exists()
    assert not Permit.objects.filter(kind="exam").exists()


@pytest.mark.django_db
def test_a_year_without_an_exam_fee_issues_none(
    registrar: User, enrollment: Enrollment, year: AcademicYear, first_term: Term
) -> None:
    students.mark_external_examinee(
        actor=registrar,
        enrollment_id=enrollment.pk,
        year_id=year.pk,
        reason="يجلس للامتحان",
        reference="طلب ١٦",
    )

    with pytest.raises(DomainError) as caught:
        issue(registrar, enrollment, first_term)

    assert (caught.value.code, caught.value.state) == ("EXAM_FEE_NOT_SET", {"currency": "SDG"})
    assert not Charge.objects.exists()
    assert not Permit.objects.exists()


@pytest.mark.django_db
def test_one_live_permit_at_a_time(registrar: User, examinee: Enrollment, first_term: Term) -> None:
    held = issue(registrar, examinee, first_term)

    with pytest.raises(DomainError) as caught:
        issue(registrar, examinee, first_term, attempt_key=OTHER_KEY)

    assert caught.value.code == "PERMIT_OPEN"
    assert caught.value.state["permit_id"] == held.pk
    assert len(exam_charges(examinee)) == 1


@pytest.mark.django_db
def test_what_any_permit_refuses_is_refused(
    registrar: User, examinee: Enrollment, first_term: Term
) -> None:
    past = refusal(
        lambda: issue(registrar, examinee, first_term, expires_on=date.today() - timedelta(1))
    )
    missing = refusal(
        lambda: permits.issue_exam_permit(
            actor=registrar,
            enrollment_id=examinee.pk,
            term_id=999999,
            expires_on=next_week(),
            attempt_key=OTHER_KEY,
        )
    )
    Enrollment.objects.filter(pk=examinee.pk).update(docs_status="pending", docs_note="الشهادة")
    docs = refusal(
        lambda: issue(registrar, examinee, first_term, attempt_key="exam-permit-key-0003")
    )
    Enrollment.objects.filter(pk=examinee.pk).update(
        docs_status="complete", docs_note="", admin_status="frozen"
    )
    frozen = refusal(
        lambda: issue(registrar, examinee, first_term, attempt_key="exam-permit-key-0004")
    )

    assert (past, missing, docs, frozen) == (
        "EXPIRY_IN_PAST",
        "TERM_NOT_FOUND",
        "DOCS_PENDING",
        "ENROLLMENT_NOT_ACTIVE",
    )
    assert not Charge.objects.exists()


@pytest.mark.django_db
def test_a_closed_year_issues_none(registrar: User, examinee: Enrollment, first_term: Term) -> None:
    close_directly(first_term.year_id)

    assert refusal(lambda: issue(registrar, examinee, first_term)) == "YEAR_CLOSED"


@pytest.mark.django_db
def test_each_term_has_its_own_exam_fee(
    registrar: User,
    accountant: User,
    box: CashSession,
    examinee: Enrollment,
    first_term: Term,
    second_term: Term,
) -> None:
    collect(accountant, issue(registrar, examinee, first_term))

    second = issue(registrar, examinee, second_term, attempt_key=OTHER_KEY)

    assert second.total == EXAM["SDG"]
    assert exam_charges(examinee) == [(1, EXAM["SDG"], EXAM["SDG"]), (2, EXAM["SDG"], Decimal(0))]


# After it is issued.


@pytest.mark.django_db
def test_a_cancelled_permit_leaves_the_charge_and_the_next_one_is_for_it_at_its_amount(
    registrar: User, chief: User, examinee: Enrollment, year: AcademicYear, first_term: Term
) -> None:
    first = issue(registrar, examinee, first_term)
    permits.cancel_permit(actor=registrar, permit_id=first.pk, reason="خطأ في التاريخ")
    college.set_exam_fee(
        actor=chief,
        year_id=year.pk,
        amounts={"SDG": Decimal("45000.00"), "USD": Decimal("45.00")},
        effective_from=date.today(),
    )

    second = issue(registrar, examinee, first_term, attempt_key=OTHER_KEY)

    assert second.total == EXAM["SDG"]
    assert exam_charges(examinee) == [(1, EXAM["SDG"], Decimal(0))]
    assert second.lines.get().charge == first.lines.get().charge


@pytest.mark.django_db
def test_collected_it_pays_the_exam_fee_and_nothing_is_left_to_issue(
    registrar: User, accountant: User, box: CashSession, examinee: Enrollment, first_term: Term
) -> None:
    receipt = collect(accountant, issue(registrar, examinee, first_term))

    assert receipt.permit.status == "collected"
    assert exam_charges(examinee) == [(1, EXAM["SDG"], EXAM["SDG"])]
    assert refusal(lambda: issue(registrar, examinee, first_term, attempt_key=OTHER_KEY)) == (
        "NOTHING_DUE"
    )


@pytest.mark.django_db
def test_replaced_for_an_instalment_it_stays_on_the_exam_fee(
    registrar: User, accountant: User, box: CashSession, examinee: Enrollment, first_term: Term
) -> None:
    original = issue(registrar, examinee, first_term)

    part = permits.replace_permit(
        actor=registrar,
        permit_id=original.pk,
        reason="تقسيط",
        expires_on=next_week(),
        attempt_key=OTHER_KEY,
        amount=Decimal("10000.00"),
    )
    collect(accountant, part)
    rest = permits.replace_permit(
        actor=registrar,
        permit_id=permits.issue_exam_permit(
            actor=registrar,
            enrollment_id=examinee.pk,
            term_id=first_term.pk,
            expires_on=next_week(),
            attempt_key="exam-permit-key-0005",
        ).pk,
        reason="تمديد",
        expires_on=next_week() + timedelta(days=7),
        attempt_key="exam-permit-key-0006",
    )

    assert (part.kind, part.total, part.replaces) == ("exam", Decimal("10000.00"), original)
    assert (rest.kind, rest.total) == ("exam", Decimal("20000.00"))
    charge = Charge.objects.get(enrollment=examinee)
    assert {line.charge_id for p in (part, rest) for line in p.lines.all()} == {charge.pk}


@pytest.mark.django_db
def test_the_statement_shows_the_exam_fee_in_its_term_without_a_registration(
    registrar: User, examinee: Enrollment, first_term: Term
) -> None:
    issue(registrar, examinee, first_term)

    terms = fees.statement(registrar, examinee.pk).terms

    assert [(t.term, t.registration, [c.fee_type for c in t.charges]) for t in terms] == [
        (first_term, None, ["exam"])
    ]


@pytest.mark.django_db
def test_at_the_close_a_paid_exam_fee_is_not_a_payment_ahead_and_an_open_one_stops_it(
    registrar: User,
    accountant: User,
    chief: User,
    box: CashSession,
    examinee: Enrollment,
    first_term: Term,
    second_term: Term,
) -> None:
    collect(accountant, issue(registrar, examinee, first_term))
    held = issue(registrar, examinee, second_term, attempt_key=OTHER_KEY)

    seen = permits.year_close_preview(chief, first_term.year_id)
    stopped = refusal(
        lambda: permits.close_year(actor=chief, year_id=first_term.year_id, reference="محضر")
    )

    assert seen.paid_ahead == []
    assert [permit.pk for permit in seen.open_permits] == [held.pk]
    assert stopped == "OPEN_PERMITS"


# The tables refuse these even when a command is bypassed.


@pytest.mark.django_db
def test_the_table_keeps_one_exam_fee_per_term(
    registrar: User, examinee: Enrollment, first_term: Term
) -> None:
    issue(registrar, examinee, first_term)
    held = Charge.objects.get(enrollment=examinee)

    with pytest.raises(IntegrityError), transaction.atomic():
        Charge.objects.create(
            enrollment=examinee,
            term=first_term,
            fee_type=FeeType.EXAM,
            currency_id="SDG",
            original=held.original,
            net=held.net,
            created_by=registrar,
        )


@pytest.mark.django_db
def test_the_table_does_not_tie_an_exam_permit_to_a_status_decision(
    registrar: User, examinee: Enrollment, first_term: Term, registered: Enrollment
) -> None:
    permit = issue(registrar, examinee, first_term)
    decision = students.decide_at_once(
        actor=registrar,
        enrollment=registered,
        kind="withdrawal",
        cause="death",
        reason="وفاة",
        reference="شهادة وفاة",
    )

    with pytest.raises(IntegrityError), transaction.atomic():
        Permit.objects.filter(pk=permit.pk).update(decision=decision)


# Over HTTP.


@pytest.mark.django_db
def test_the_api_issues_it_and_answers_a_resend_with_the_same_permit(
    client_for: ClientFor, registrar: User, examinee: Enrollment, first_term: Term
) -> None:
    body = {
        "enrollment_id": examinee.pk,
        "term_id": first_term.pk,
        "expires_on": next_week().isoformat(),
        "attempt_key": KEY,
    }
    client = client_for(registrar)

    first = client.post("/api/v1/permits/exam/", body, format="json")
    again = client.post("/api/v1/permits/exam/", body, format="json")

    assert first.status_code == 201, first.content
    assert (first.json()["kind"], first.json()["total"]) == ("exam", "30000.00")
    assert again.status_code == 201
    assert again.json()["id"] == first.json()["id"]


@pytest.mark.django_db
def test_the_api_answers_another_department_and_a_student_with_409(
    client_for: ClientFor,
    ba_registrar: User,
    registrar: User,
    examinee: Enrollment,
    registered: Enrollment,
    first_term: Term,
) -> None:
    def post(actor: User, enrollment: Enrollment, key: str) -> Any:
        return client_for(actor).post(
            "/api/v1/permits/exam/",
            {
                "enrollment_id": enrollment.pk,
                "term_id": first_term.pk,
                "expires_on": next_week().isoformat(),
                "attempt_key": key,
            },
            format="json",
        )

    outside = post(ba_registrar, examinee, KEY)
    student = post(registrar, registered, OTHER_KEY)

    assert (outside.status_code, outside.json()["code"]) == (409, "ENROLLMENT_NOT_FOUND")
    assert (student.status_code, student.json()["code"]) == (409, "NOT_EXTERNAL_EXAMINEE")
    assert not Permit.objects.filter(kind="exam").exists()
