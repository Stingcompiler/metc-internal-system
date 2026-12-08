"""Freeze: requested, paid for, then approved; and lifted on a reference.

The plan (§4.3): "Request, then payment, then approval. The registrar sets the
year and issues a permit for the fees due: before the cutoff what remains of
the annual registration fee, and after it the arrears of earlier terms and the
current term's tuition in full are added. The freeze takes effect once paid in
full, or at once when that was paid before. Tuition paid for a frozen term is
the college's and does not come back as credit. The usual permits stop until
the freeze is lifted by a documented decision." And: "A student whose tuition
is 600 and registration 100 pays 100 to freeze before the cutoff, and 400
after it in the first term. Who paid tuition ahead before the cutoff does not
get it back, and who did not is not asked for it." Acceptance (§13): "before
the cutoff 100 and after it in the first term 400, and the freeze does not
take effect before payment. Paid tuition does not come back as credit."

Unpaid tuition the freeze does not ask for is lifted by a relief document, so
nothing is erased (decision of 2026-12-02).
"""

from collections.abc import Callable
from datetime import timedelta
from decimal import Decimal
from typing import Any

import pytest
from django.db import IntegrityError, connection, transaction
from django.utils import timezone

from apps.audit.models import AuditEvent
from apps.college import services as college
from apps.college.models import AcademicYear, FeeType, Term
from apps.fees import services as fees
from apps.fees.models import Charge, ChargeRelief
from apps.identity.models import User
from apps.kernel.errors import DomainError
from apps.payments.tests.conftest import collect
from apps.payments.tests.paying import pay
from apps.permits import services
from apps.permits.models import Permit, PermitLine
from apps.permits.tests.conftest import issue, next_week
from apps.students import services as students
from apps.students.models import Enrollment, StatusDecision, TermRegistration
from apps.treasury.models import CashSession
from conftest import ClientFor

KEY = "freeze-attempt-key-0001"
OTHER_KEY = "freeze-attempt-key-0002"
D = Decimal


def refusal(action: Callable[[], Any]) -> str:
    with pytest.raises(DomainError) as caught:
        action()
    return caught.value.code


def freeze(actor: User, enrollment: Enrollment, term: Term, **changes: Any) -> StatusDecision:
    values: dict[str, Any] = {
        "enrollment_id": enrollment.pk,
        "term_id": term.pk,
        "expires_on": next_week(),
        "reason": "ظروف صحية",
        "attempt_key": KEY,
    }
    return services.request_freeze(actor=actor, **{**values, **changes})


def unfreeze(actor: User, enrollment: Enrollment, **changes: Any) -> StatusDecision:
    values: dict[str, Any] = {"reason": "عاد للدراسة", "reference": "قرار ٩"}
    return students.unfreeze(actor=actor, enrollment_id=enrollment.pk, **{**values, **changes})


def starts(term: Term, days_from_today: int) -> Term:
    Term.objects.filter(pk=term.pk).update(
        actual_start=timezone.localdate() + timedelta(days=days_from_today)
    )
    return Term.objects.get(pk=term.pk)


def the_permit(decision: StatusDecision) -> Permit:
    return Permit.objects.get(decision=decision, status=Permit.Status.ISSUED)


def lines(permit: Permit) -> list[tuple[str, int, Decimal]]:
    return [
        (line.charge.fee_type, line.charge.term.half, line.amount)
        for line in permit.lines.select_related("charge__term").order_by("id")
    ]


def shares(enrollment: Enrollment) -> list[tuple[str, int, Decimal, Decimal, Decimal]]:
    """Each share as (fee type, half, relief, net, paid)."""
    return [
        (charge.fee_type, charge.term.half, charge.relief, charge.net, charge.paid)
        for charge in Charge.objects.filter(enrollment=enrollment)
        .select_related("term")
        .order_by("term__half", "fee_type")
    ]


@pytest.fixture
def ahead(first_term: Term) -> Term:
    """The first term starts in ten days: a freeze asked today is before its cutoff."""
    return starts(first_term, 10)


@pytest.fixture
def begun(first_term: Term) -> Term:
    """The first term began five days ago: a freeze asked today is after its cutoff."""
    return starts(first_term, -5)


# The plan's example: tuition 600 a year and registration 100, in dollars.


@pytest.mark.django_db
def test_before_the_cutoff_the_freeze_asks_for_the_year_registration_and_waits_for_it(
    registrar: User, accountant: User, registered: Enrollment, ahead: Term, box: CashSession
) -> None:
    decision = freeze(registrar, registered, ahead)

    assert (decision.kind, decision.state, decision.timing, decision.term_id) == (
        "freeze",
        "awaiting_payment",
        "before",
        ahead.pk,
    )
    permit = the_permit(decision)
    assert (permit.kind, permit.total, permit.currency_id) == ("freeze", D("100.00"), "USD")
    assert lines(permit) == [("registration", 1, D("50.00")), ("registration", 2, D("50.00"))]
    # Not frozen before it is paid.
    registered.refresh_from_db()
    assert registered.admin_status == "active"
    event = AuditEvent.objects.get(action="permits.freeze.request")
    assert (event.data["timing"], event.data["total"]) == ("before", "100.00")

    collect(accountant, permit)

    decision.refresh_from_db()
    registered.refresh_from_db()
    assert (decision.state, registered.admin_status) == ("approved", "frozen")
    # The tuition nobody paid is not asked for: lifted, on record, not erased.
    assert shares(registered) == [
        ("registration", 1, D("0"), D("50.00"), D("50.00")),
        ("tuition", 1, D("300.00"), D("0.00"), D("0.00")),
        ("registration", 2, D("0"), D("50.00"), D("50.00")),
        ("tuition", 2, D("300.00"), D("0.00"), D("0.00")),
    ]
    assert list(
        ChargeRelief.objects.order_by("charge__term__half").values_list(
            "reason", "decision_id", "decided_by_id", "amount"
        )
    ) == [
        ("freeze", decision.pk, accountant.pk, D("300.00")),
        ("freeze", decision.pk, accountant.pk, D("300.00")),
    ]
    # The term's payment status follows its shares, as it always does.
    registration = TermRegistration.objects.get(enrollment=registered, term=ahead)
    assert registration.payment_status == "fully_registered"


@pytest.mark.django_db
def test_after_the_cutoff_in_the_first_term_the_freeze_asks_for_400(
    registrar: User, accountant: User, registered: Enrollment, begun: Term, box: CashSession
) -> None:
    decision = freeze(registrar, registered, begun)

    permit = the_permit(decision)
    assert decision.timing == "after"
    assert permit.total == D("400.00")
    assert lines(permit) == [
        ("registration", 1, D("50.00")),
        ("tuition", 1, D("300.00")),
        ("registration", 2, D("50.00")),
    ]

    collect(accountant, permit)

    registered.refresh_from_db()
    assert registered.admin_status == "frozen"
    # This term's tuition is paid and stays the college's; the next term's is lifted.
    assert shares(registered) == [
        ("registration", 1, D("0"), D("50.00"), D("50.00")),
        ("tuition", 1, D("0"), D("300.00"), D("300.00")),
        ("registration", 2, D("0"), D("50.00"), D("50.00")),
        ("tuition", 2, D("300.00"), D("0.00"), D("0.00")),
    ]


@pytest.mark.django_db
def test_tuition_paid_ahead_before_the_cutoff_is_not_given_back(
    registrar: User, accountant: User, registered: Enrollment, ahead: Term, box: CashSession
) -> None:
    collect(accountant, issue(registrar, registered, ahead), attempt_key="paid-ahead-key-01")

    decision = freeze(registrar, registered, ahead)

    # The first term is paid; what is left of the year's registration is asked for.
    assert lines(the_permit(decision)) == [("registration", 2, D("50.00"))]
    collect(accountant, the_permit(decision), attempt_key="paid-ahead-key-02")
    assert shares(registered) == [
        ("registration", 1, D("0"), D("50.00"), D("50.00")),
        ("tuition", 1, D("0"), D("300.00"), D("300.00")),
        ("registration", 2, D("0"), D("50.00"), D("50.00")),
        ("tuition", 2, D("300.00"), D("0.00"), D("0.00")),
    ]


@pytest.mark.django_db
def test_a_freeze_with_nothing_left_to_pay_is_approved_at_once(
    registrar: User, accountant: User, registered: Enrollment, ahead: Term, box: CashSession
) -> None:
    both = issue(registrar, registered, ahead, advance=True, attempt_key="paid-ahead-key-03")
    collect(accountant, both, attempt_key="paid-ahead-key-04")

    decision = freeze(registrar, registered, ahead)

    registered.refresh_from_db()
    assert (decision.state, decision.timing, registered.admin_status) == (
        "approved",
        "before",
        "frozen",
    )
    assert not Permit.objects.filter(decision=decision).exists()
    # All of it was paid, so nothing is lifted and nothing comes back.
    assert not ChargeRelief.objects.exists()
    assert AuditEvent.objects.get(action="permits.freeze.approve").data["relieved"] == []


@pytest.mark.django_db
def test_the_freeze_is_for_its_year_and_leaves_an_earlier_years_debt_as_it_was(
    chief: User,
    registrar: User,
    accountant: User,
    registered: Enrollment,
    begun: Term,
    box: CashSession,
) -> None:
    earlier = AcademicYear.objects.create(start_year=2025, opened_by=chief)
    old_term = Term.objects.create(year=earlier, half=Term.Half.SECOND)
    old = Charge.objects.create(
        enrollment=registered,
        term=old_term,
        fee_type=FeeType.TUITION,
        currency_id="USD",
        original=D("300.00"),
        net=D("300.00"),
        created_by=registrar,
    )

    decision = freeze(registrar, registered, begun)
    assert the_permit(decision).total == D("400.00")
    collect(accountant, the_permit(decision))

    old.refresh_from_db()
    assert (old.relief, old.net, old.paid) == (D("0.00"), D("300.00"), D("0.00"))


@pytest.mark.django_db
def test_approved_at_once_it_still_lifts_the_tuition_nobody_paid(
    registrar: User, registered: Enrollment, ahead: Term
) -> None:
    # The year's registration is paid (the counter is not this test's concern).
    pay(registrar, Charge.objects.filter(enrollment=registered, fee_type=FeeType.REGISTRATION))

    decision = freeze(registrar, registered, ahead)

    assert decision.state == "approved"
    assert [row[:4] for row in shares(registered) if row[0] == "tuition"] == [
        ("tuition", 1, D("300.00"), D("0.00")),
        ("tuition", 2, D("300.00"), D("0.00")),
    ]
    relieved = AuditEvent.objects.get(action="permits.freeze.approve").data["relieved"]
    assert [entry["amount"] for entry in relieved] == ["300.00", "300.00"]


@pytest.mark.django_db
def test_in_the_second_term_the_first_terms_tuition_is_owed_as_it_was_before_the_cutoff(
    registrar: User,
    accountant: User,
    registered: Enrollment,
    first_term: Term,
    second_term: Term,
    box: CashSession,
) -> None:
    fees.register_for_term(
        actor=registrar, enrollment_id=registered.pk, term_id=second_term.pk, semester_no=2
    )
    second = starts(second_term, 10)

    decision = freeze(registrar, registered, second)

    assert lines(the_permit(decision)) == [
        ("registration", 1, D("50.00")),
        ("registration", 2, D("50.00")),
    ]
    collect(accountant, the_permit(decision))
    # The first term's tuition is not asked for, and not lifted either: it stays owed.
    assert shares(registered)[1] == ("tuition", 1, D("0"), D("300.00"), D("0.00"))
    assert shares(registered)[3] == ("tuition", 2, D("300.00"), D("0.00"), D("0.00"))


@pytest.mark.django_db
def test_after_the_cutoff_in_the_second_term_the_first_terms_arrears_are_asked_for(
    registrar: User, registered: Enrollment, second_term: Term
) -> None:
    fees.register_for_term(
        actor=registrar, enrollment_id=registered.pk, term_id=second_term.pk, semester_no=2
    )
    second = starts(second_term, -1)

    decision = freeze(registrar, registered, second)

    assert the_permit(decision).total == D("700.00")
    assert lines(the_permit(decision)) == [
        ("registration", 1, D("50.00")),
        ("tuition", 1, D("300.00")),
        ("registration", 2, D("50.00")),
        ("tuition", 2, D("300.00")),
    ]


# What it refuses.


@pytest.mark.django_db
def test_sending_the_request_again_with_its_key_answers_with_the_same_decision(
    registrar: User, ba_registrar: User, registered: Enrollment, ahead: Term
) -> None:
    first = freeze(registrar, registered, ahead)

    assert freeze(registrar, registered, ahead).pk == first.pk
    assert StatusDecision.objects.count() == 1
    assert Permit.objects.count() == 1
    assert refusal(lambda: freeze(ba_registrar, registered, ahead)) == "ENROLLMENT_NOT_FOUND"


@pytest.mark.django_db
def test_what_cannot_be_asked_is_refused_and_writes_nothing(
    registrar: User,
    registered: Enrollment,
    first_term: Term,
    second_term: Term,
    enrollment: Enrollment,
) -> None:
    def ask(**changes: Any) -> Callable[[], StatusDecision]:
        return lambda: freeze(registrar, registered, first_term, attempt_key=OTHER_KEY, **changes)

    assert refusal(ask(reason=" ")) == "REASON_REQUIRED"
    assert refusal(ask(term_id=999999)) == "TERM_NOT_FOUND"
    # The term has no start and no cutoff: the fee due cannot be known.
    assert refusal(ask()) == "CUTOFF_NOT_SET"
    starts(first_term, 10)
    assert refusal(ask(expires_on=timezone.localdate() - timedelta(days=1))) == "EXPIRY_IN_PAST"
    assert refusal(ask(term_id=second_term.pk)) == "NOT_REGISTERED_IN_TERM"
    assert refusal(ask(enrollment_id=enrollment.pk)) == "NOT_REGISTERED_IN_TERM"
    assert not StatusDecision.objects.exists()
    assert not Permit.objects.exists()


@pytest.mark.django_db
def test_a_waiting_request_or_an_open_permit_holds_the_freeze_back(
    registrar: User, registered: Enrollment, ahead: Term
) -> None:
    held = issue(registrar, registered, ahead, attempt_key="held-permit-key-01")
    assert refusal(lambda: freeze(registrar, registered, ahead)) == "PERMIT_OPEN"
    services.cancel_permit(actor=registrar, permit_id=held.pk, reason="يُجمَّد بدلاً منه")

    freeze(registrar, registered, ahead)

    assert refusal(lambda: freeze(registrar, registered, ahead, attempt_key=OTHER_KEY)) == (
        "DECISION_PENDING"
    )


@pytest.mark.django_db
def test_a_frozen_student_gets_no_usual_permit_and_is_not_frozen_twice(
    registrar: User, accountant: User, registered: Enrollment, ahead: Term, box: CashSession
) -> None:
    collect(accountant, the_permit(freeze(registrar, registered, ahead)))

    assert refusal(lambda: issue(registrar, registered, ahead)) == "ENROLLMENT_NOT_ACTIVE"
    assert refusal(lambda: freeze(registrar, registered, ahead, attempt_key=OTHER_KEY)) == (
        "ENROLLMENT_NOT_ACTIVE"
    )


@pytest.mark.django_db
def test_cancelling_a_freeze_request_cancels_its_permit_and_lifts_nothing(
    registrar: User, registered: Enrollment, ahead: Term
) -> None:
    decision = freeze(registrar, registered, ahead)
    before = shares(registered)

    services.cancel_request(actor=registrar, decision_id=decision.pk, reason="عدل عن طلبه")

    decision.refresh_from_db()
    registered.refresh_from_db()
    assert (decision.state, registered.admin_status) == ("cancelled", "active")
    assert Permit.objects.get(decision=decision).status == "cancelled"
    # What the year asks for is owed as it was: a freeze raised nothing to lift.
    assert shares(registered) == before
    assert not ChargeRelief.objects.exists()
    assert AuditEvent.objects.get(action="permits.request.cancel").data["relieved"] == []


@pytest.mark.django_db
def test_the_freeze_permit_is_replaced_for_its_own_request_and_still_approves_it(
    registrar: User, accountant: User, registered: Enrollment, ahead: Term, box: CashSession
) -> None:
    decision = freeze(registrar, registered, ahead)
    replacement = services.replace_permit(
        actor=registrar,
        permit_id=the_permit(decision).pk,
        reason="موعد جديد",
        expires_on=next_week() + timedelta(days=7),
        attempt_key="replace-freeze-key-01",
    )

    assert (replacement.kind, replacement.decision_id, replacement.total) == (
        "freeze",
        decision.pk,
        D("100.00"),
    )
    collect(accountant, replacement)
    registered.refresh_from_db()
    assert registered.admin_status == "frozen"


@pytest.mark.django_db
def test_the_freeze_permit_is_not_replaced_by_a_smaller_one(
    registrar: User, accountant: User, registered: Enrollment, ahead: Term, box: CashSession
) -> None:
    """A smaller replacement, once collected, froze the student for part of what the freeze asks
    (review finding F-021)."""
    decision = freeze(registrar, registered, ahead)
    original = the_permit(decision)

    def smaller() -> Permit:
        return services.replace_permit(
            actor=registrar,
            permit_id=original.pk,
            reason="قسط",
            expires_on=next_week() + timedelta(days=7),
            attempt_key="replace-freeze-key-02",
            amount=D("10.00"),
        )

    assert refusal(smaller) == "REQUEST_PERMIT_IN_FULL"
    # The permit stands as issued, for the 100 the freeze asks, and the request waits for it.
    assert (the_permit(decision), the_permit(decision).total) == (original, D("100.00"))
    decision.refresh_from_db()
    registered.refresh_from_db()
    assert (decision.state, registered.admin_status) == ("awaiting_payment", "active")
    assert not AuditEvent.objects.filter(action="permits.replace").exists()


# Lifting the freeze.


@pytest.mark.django_db
def test_a_frozen_student_is_unfrozen_on_a_reference_and_active_again(
    registrar: User,
    ba_registrar: User,
    accountant: User,
    registered: Enrollment,
    ahead: Term,
    box: CashSession,
) -> None:
    assert refusal(lambda: unfreeze(registrar, registered)) == "NOT_FROZEN"
    collect(accountant, the_permit(freeze(registrar, registered, ahead)))

    assert refusal(lambda: unfreeze(ba_registrar, registered)) == "ENROLLMENT_NOT_FOUND"
    assert refusal(lambda: unfreeze(registrar, registered, reference=" ")) == ("REFERENCE_REQUIRED")
    assert refusal(lambda: unfreeze(registrar, registered, reason="")) == "REASON_REQUIRED"
    decision = unfreeze(registrar, registered)

    registered.refresh_from_db()
    assert (decision.kind, decision.state, decision.reference) == ("unfreeze", "approved", "قرار ٩")
    assert registered.admin_status == "active"
    assert AuditEvent.objects.get(action="students.unfreeze").data["reference"] == "قرار ٩"
    # What was lifted stays lifted: the shares of the frozen year are not asked for again.
    assert refusal(lambda: issue(registrar, registered, ahead)) == "NOTHING_DUE"
    assert refusal(lambda: unfreeze(registrar, registered)) == "NOT_FROZEN"


# The tables refuse these even when a command is bypassed.


@pytest.mark.django_db
def test_the_permit_table_ties_a_freeze_permit_to_a_request(
    registrar: User, registered: Enrollment, ahead: Term
) -> None:
    decision = freeze(registrar, registered, ahead)
    permit = the_permit(decision)

    with pytest.raises(IntegrityError), transaction.atomic():
        Permit.objects.create(
            number=990002,
            enrollment=registered,
            year=permit.year,
            currency_id=permit.currency_id,
            total=permit.total,
            kind="freeze",
            expires_on=next_week(),
            status="cancelled",
            cancel_reason="س",
            cancelled_by=registrar,
            cancelled_at=timezone.now(),
            created_by=registrar,
        )
    assert PermitLine.objects.filter(permit=permit).count() == 2
    # Relief on a registration share is refused for a freeze: it is for a transfer alone.
    share = Charge.objects.get(enrollment=registered, term=ahead, fee_type=FeeType.REGISTRATION)

    def lifted() -> None:
        ChargeRelief.objects.create(
            charge=share, amount=50, reason="freeze", decision=decision, decided_by=registrar
        )
        Charge.objects.filter(pk=share.pk).update(relief=50, net=0)
        with connection.cursor() as cursor:
            cursor.execute("SET CONSTRAINTS ALL IMMEDIATE")

    with pytest.raises(IntegrityError), transaction.atomic():
        lifted()


# Over HTTP.


@pytest.mark.django_db
def test_the_api_asks_for_a_freeze_and_lifts_it(
    client_for: ClientFor,
    registrar: User,
    accountant: User,
    registered: Enrollment,
    ahead: Term,
    box: CashSession,
) -> None:
    client = client_for(registrar)
    base = f"/api/v1/students/enrollments/{registered.pk}"

    asked = client.post(
        f"{base}/freeze/",
        {
            "term_id": ahead.pk,
            "expires_on": next_week().isoformat(),
            "reason": "ظروف صحية",
            "attempt_key": KEY,
        },
        format="json",
    )

    assert asked.status_code == 201, asked.content
    body = asked.json()
    assert (body["kind"], body["kind_label"], body["state"], body["timing"]) == (
        "freeze",
        "تجميد",
        "awaiting_payment",
        "before",
    )
    assert [(p["total"], p["state"]) for p in body["permits"]] == [("100.00", "issued")]
    missing = client.post(f"{base}/freeze/", {"reason": "س"}, format="json")
    assert missing.status_code == 400
    assert {"term_id", "expires_on", "attempt_key"} <= set(missing.json()["field_errors"])

    collect(accountant, Permit.objects.get(pk=body["permits"][0]["id"]))
    lifted = client.post(f"{base}/unfreeze/", {"reason": "عاد", "reference": "ق ١"}, format="json")
    assert lifted.status_code == 201, lifted.content
    assert (lifted.json()["kind"], lifted.json()["state"]) == ("unfreeze", "approved")
    again = client.post(f"{base}/unfreeze/", {"reason": "عاد", "reference": "ق ١"}, format="json")
    assert (again.status_code, again.json()["code"]) == (409, "NOT_FROZEN")


# Coming back: the student studies the frozen semester again, from its start
# (the developer's decision of 2026-12-02), with that registration's own charges.


def frozen_and_back(
    registrar: User, accountant: User, enrollment: Enrollment, term: Term, key: str = KEY
) -> None:
    collect(accountant, the_permit(freeze(registrar, enrollment, term)), attempt_key=key)
    unfreeze(registrar, enrollment)


def next_year(chief: User, year: AcademicYear) -> AcademicYear:
    return college.open_year(
        actor=chief,
        start_year=year.start_year + 1,
        registration_fee={"SDG": D("200000.00"), "USD": D("200.00")},
    )


@pytest.mark.django_db
def test_back_from_a_freeze_the_student_studies_the_frozen_semester_again_with_new_charges(
    chief: User,
    registrar: User,
    accountant: User,
    registered: Enrollment,
    ahead: Term,
    second_term: Term,
    box: CashSession,
) -> None:
    collect(accountant, the_permit(freeze(registrar, registered, ahead)))

    def register(term: Term, semester_no: int) -> Callable[[], Any]:
        return lambda: fees.register_for_term(
            actor=registrar, enrollment_id=registered.pk, term_id=term.pk, semester_no=semester_no
        )

    assert refusal(register(second_term, 2)) == "ENROLLMENT_NOT_ACTIVE"
    unfreeze(registrar, registered)
    # Not on to the next semester, in this year or the next.
    assert refusal(register(second_term, 2)) == "FROZEN_SEMESTER_AGAIN"
    later = next_year(chief, ahead.year)
    first_later = Term.objects.get(year=later, half=Term.Half.FIRST)
    assert refusal(register(first_later, 3)) == "FROZEN_SEMESTER_AGAIN"

    register(first_later, 1)()

    again = TermRegistration.objects.get(enrollment=registered, term=first_later)
    assert (again.semester_no, again.level_no, again.kind) == (1, 1, "regular")
    # A new registration with its own charges; the frozen year stays as it was left.
    assert sorted(
        (c.fee_type, c.term.half, c.net)
        for c in Charge.objects.filter(enrollment=registered, term__year=later)
    ) == [
        ("registration", 1, D("100.00")),
        ("registration", 2, D("100.00")),
        ("tuition", 1, D("300.00")),
        ("tuition", 2, D("300.00")),
    ]
    # After that, the usual sequence resumes.
    second_later = Term.objects.get(year=later, half=Term.Half.SECOND)
    register(second_later, 2)()


@pytest.mark.django_db
def test_moving_the_year_on_leaves_a_frozen_term_where_it_was(
    chief: User,
    registrar: User,
    accountant: User,
    registered: Enrollment,
    ahead: Term,
    box: CashSession,
) -> None:
    frozen_and_back(registrar, accountant, registered, ahead)

    shown = fees.promotion_preview(chief, ahead.year_id)
    moved = fees.promote_within_year(actor=chief, year_id=ahead.year_id)

    assert [(row.source.enrollment_id, row.excluded) for row in shown.excluded] == [
        (registered.pk, "FROZEN_TERM")
    ]
    assert not shown.moving
    assert [row.excluded for row in moved.excluded] == ["FROZEN_TERM"]
    assert not TermRegistration.objects.filter(
        enrollment=registered, term__half=Term.Half.SECOND
    ).exists()


@pytest.mark.django_db
def test_moving_into_the_next_year_leaves_a_frozen_second_term_where_it_was(
    chief: User,
    registrar: User,
    accountant: User,
    registered: Enrollment,
    second_term: Term,
    box: CashSession,
) -> None:
    fees.register_for_term(
        actor=registrar, enrollment_id=registered.pk, term_id=second_term.pk, semester_no=2
    )
    frozen_and_back(registrar, accountant, registered, starts(second_term, 10))
    later = next_year(chief, second_term.year)

    shown = fees.between_years_preview(chief, later.pk)

    assert [(row.source.semester_no, row.excluded) for row in shown.excluded] == [
        (2, "FROZEN_TERM")
    ]
    assert not shown.moving
    # The frozen semester is taken again in its own half of the next year.
    fees.register_for_term(
        actor=registrar,
        enrollment_id=registered.pk,
        term_id=Term.objects.get(year=later, half=Term.Half.SECOND).pk,
        semester_no=2,
    )


@pytest.mark.django_db
def test_a_freeze_asked_for_holds_the_student_until_it_is_cancelled_and_no_longer(
    chief: User, registrar: User, registered: Enrollment, ahead: Term
) -> None:
    # Decided by the developer on 2026-12-08 (review finding F-049): a request that waits
    # for payment keeps the student out of the move until it is paid or cancelled. Before
    # that this test asked for the student in the preview while the request waited.
    decision = freeze(registrar, registered, ahead)
    assert not fees.promotion_preview(chief, ahead.year_id).moving
    services.cancel_request(actor=registrar, decision_id=decision.pk, reason="عدل")
    assert [
        row.source.enrollment_id for row in fees.promotion_preview(chief, ahead.year_id).moving
    ] == [registered.pk]

    moved = fees.promote_within_year(actor=chief, year_id=ahead.year_id)

    assert [row.target.semester_no for row in moved.moving if row.target] == [2]


@pytest.mark.django_db
def test_back_from_a_withdrawal_the_student_goes_on_as_before(
    chief: User, registrar: User, registered: Enrollment, ahead: Term
) -> None:
    # Assumed (design §15): only a freeze sends the student back to its semester.
    StatusDecision.objects.create(
        enrollment=registered,
        kind=StatusDecision.Kind.WITHDRAWAL,
        cause=StatusDecision.Cause.VOLUNTARY,
        state=StatusDecision.State.APPROVED,
        term=ahead,
        timing=StatusDecision.Timing.BEFORE,
        reason="ظروف",
        requested_by=registrar,
        approved_at=timezone.now(),
    )

    moved = fees.promote_within_year(actor=chief, year_id=ahead.year_id)

    assert [row.target.semester_no for row in moved.moving if row.target] == [2]


@pytest.mark.django_db
def test_a_freeze_is_asked_in_the_students_latest_term(
    registrar: User, registered: Enrollment, ahead: Term, second_term: Term
) -> None:
    fees.register_for_term(
        actor=registrar, enrollment_id=registered.pk, term_id=second_term.pk, semester_no=2
    )

    # Moved on to the second term, the student freezes there, not in the first.
    assert refusal(lambda: freeze(registrar, registered, ahead)) == "NOT_LATEST_TERM"
    assert not StatusDecision.objects.exists()
    assert freeze(registrar, registered, starts(second_term, 10)).term_id == second_term.pk


# A request that waits, and a new registration.


@pytest.mark.django_db
def test_a_student_whose_request_waits_for_payment_is_not_registered_in_another_term(
    registrar: User, chief: User, registered: Enrollment, ahead: Term, second_term: Term
) -> None:
    """The freeze was asked for the student's latest term, and is approved when it is paid.

    Registered in the next term meanwhile, the student would be frozen owing it.
    """
    decision = freeze(registrar, registered, ahead)
    assert decision.state == "awaiting_payment"

    assert (
        refusal(
            lambda: fees.register_for_term(
                actor=registrar,
                enrollment_id=registered.pk,
                term_id=second_term.pk,
                semester_no=2,
            )
        )
        == "DECISION_PENDING"
    )
    preview = fees.promotion_preview(chief, ahead.year_id)
    done = fees.promote_within_year(actor=chief, year_id=ahead.year_id)

    for plan in (preview, done):
        assert not plan.moving
        assert [(row.source.enrollment_id, row.excluded) for row in plan.excluded] == [
            (registered.pk, "DECISION_PENDING")
        ]
    assert TermRegistration.objects.filter(enrollment=registered).count() == 1

    services.cancel_request(actor=registrar, decision_id=decision.pk, reason="عدل الطالب عن طلبه")
    moved = fees.promote_within_year(actor=chief, year_id=ahead.year_id)

    assert [row.source.enrollment_id for row in moved.moving] == [registered.pk]
