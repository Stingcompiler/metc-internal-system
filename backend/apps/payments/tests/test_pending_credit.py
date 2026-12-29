"""Credit held for review: a paper receipt's money is the student's, and is not spent yet.

The plan, section 3: «الرصيد قيد المراجعة يُخصم بعد حسمه». Money a paper receipt could
not put on its permit becomes the student's credit, held until the finance manager decides
on the paper. Until then no permit, no spending without a permit and no status decision
takes it. Review of 2026-12-29, finding 02.
"""

from decimal import Decimal
from typing import Any

import pytest
from django.db import IntegrityError, connection, transaction
from django.utils import timezone

from apps.audit.models import AuditEvent
from apps.college.models import Term
from apps.fees import services as fees
from apps.fees.models import Charge, CreditEntry, CreditRelease
from apps.identity.models import User
from apps.kernel.errors import Conflict, DomainError, InvalidInput, InvalidState, NotAllowed
from apps.payments import services
from apps.payments.models import EmergencyDecision, EmergencyReceipt
from apps.permits import services as permits
from apps.permits.models import Permit
from apps.permits.tests.conftest import issue
from apps.students.models import Enrollment
from apps.treasury.models import CashSession
from apps.treasury.tests.conftest import open_today
from conftest import ClientFor

D = Decimal
KEY = "decision-attempt-key-0001"
OTHER_KEY = "decision-attempt-key-0002"
THIRD_KEY = "decision-attempt-key-0003"


def commit_checks() -> None:
    """Run the checks the database keeps for the end of the transaction, now."""
    with connection.cursor() as cursor:
        cursor.execute("SET CONSTRAINTS ALL IMMEDIATE")
        cursor.execute("SET CONSTRAINTS ALL DEFERRED")


def db_refuses(action: Any) -> bool:
    """True when the database refuses the action, its end-of-transaction checks included."""
    try:
        with transaction.atomic():
            action()
            commit_checks()
    except IntegrityError:
        return True
    return False


def refused(error: type[DomainError], call: Any) -> DomainError:
    with pytest.raises(error) as caught:
        call()
    return caught.value


def decide(
    actor: User,
    paper: EmergencyReceipt,
    key: str = KEY,
    outcome: str = "released",
    note: str = "طابقت الكعب والطالب",
) -> EmergencyDecision:
    return services.decide_emergency_credit(
        actor=actor, emergency_id=paper.pk, outcome=outcome, note=note, attempt_key=key
    )


@pytest.fixture
def box(keeper: User) -> CashSession:
    return open_today(keeper)


def posted_without_a_permit(
    accountant: User, enrollment: Enrollment, amount: str = "100.00", number: str = "B-0100"
) -> EmergencyReceipt:
    """A paper for a known student that names no permit: the student's credit, held."""
    values: dict[str, Any] = {
        "paper_number": number,
        "business_date": timezone.localdate(),
        "currency": "USD",
        "amount": D(amount),
        "written_student_no": enrollment.student.system_no,
    }
    return services.post_emergency_receipt(
        actor=accountant, paper=services.Paper(**values), attempt_key=f"paper-attempt-key-{number}"
    )


@pytest.mark.django_db
def test_a_permit_issued_before_the_paper_is_decided_asks_for_all_that_is_due(
    accountant: User,
    registrar: User,
    registered: Enrollment,
    first_term: Term,
    box: CashSession,
) -> None:
    """The report's case: 100 dollars on paper, then the term's permit, still 350."""
    paper = posted_without_a_permit(accountant, registered)
    assert (paper.outcome, paper.reason) == ("credited", "NO_PERMIT")

    permit: Permit = issue(registrar, registered, first_term)

    assert permit.total == D("350.00")
    assert fees.credit_balance(registered) == D("100.00")


# What is held, and what may be spent.


@pytest.mark.django_db
def test_credit_from_a_paper_counts_in_the_balance_and_is_held(
    accountant: User, registered: Enrollment, box: CashSession
) -> None:
    posted_without_a_permit(accountant, registered)

    assert fees.credit_balance(registered) == D("100.00")
    assert fees.credit_held(registered) == D("100.00")
    assert fees.credit_available(registered) == D("0.00")
    assert fees.credits_available([registered.pk]) == {}
    statement = fees.statement(accountant, registered.pk)
    assert (statement.credit, statement.credit_held) == (D("100.00"), D("100.00"))


@pytest.mark.django_db
def test_what_is_held_is_not_spent_without_a_permit_and_the_refusal_says_so(
    accountant: User,
    registrar: User,
    registered: Enrollment,
    first_term: Term,
    box: CashSession,
) -> None:
    posted_without_a_permit(accountant, registered, amount="350.00")

    with pytest.raises(InvalidState) as refusal:
        permits.spend_credit(
            actor=registrar,
            enrollment_id=registered.pk,
            term_id=first_term.pk,
            attempt_key="spend-attempt-key-0001",
        )

    assert refusal.value.code == "CREDIT_SHORT"
    assert refusal.value.state == {
        "credit": "0.00",
        "due": "350.00",
        "currency": "USD",
        "held": "350.00",
    }
    assert "قيد المراجعة" in refusal.value.message
    assert fees.credit_balance(registered) == D("350.00")


@pytest.mark.django_db
def test_the_database_refuses_credit_spent_out_of_what_is_held(
    accountant: User, registered: Enrollment, first_term: Term, box: CashSession
) -> None:
    posted_without_a_permit(accountant, registered)
    tuition = Charge.objects.get(enrollment=registered, term=first_term, fee_type="tuition")

    def spend_behind_the_commands() -> None:
        CreditEntry.objects.create(
            enrollment=registered,
            currency_id="USD",
            amount=D("-40.00"),
            source=CreditEntry.Source.APPLIED,
            charge=tuition,
            created_by=accountant,
        )

    assert db_refuses(spend_behind_the_commands)
    assert fees.credit_balance(registered) == D("100.00")


@pytest.mark.django_db
def test_credit_spent_before_the_rule_holds_back_no_more_than_is_left(
    accountant: User, registered: Enrollment, first_term: Term, box: CashSession
) -> None:
    """A paper's credit spent while the system let it: it stands, and nothing more is spent."""
    posted_without_a_permit(accountant, registered)
    tuition = Charge.objects.get(enrollment=registered, term=first_term, fee_type="tuition")
    commit_checks()
    with connection.cursor() as cursor:
        # As the database stood before this rule: the spending was let through.
        cursor.execute("ALTER TABLE fees_creditentry DISABLE TRIGGER fees_credit_not_below_zero")
        CreditEntry.objects.create(
            enrollment=registered,
            currency_id="USD",
            amount=D("-70.00"),
            source=CreditEntry.Source.APPLIED,
            charge=tuition,
            created_by=accountant,
        )
        tuition.paid += D("70.00")
        tuition.save(update_fields=["paid"])
        # The row's other end-of-transaction checks run now: a table with checks waiting
        # is not altered.
        commit_checks()
        cursor.execute("ALTER TABLE fees_creditentry ENABLE TRIGGER fees_credit_not_below_zero")

    assert fees.credit_balance(registered) == D("30.00")
    assert fees.credit_held(registered) == D("30.00")
    assert fees.credit_available(registered) == D("0.00")


# The decision.


@pytest.mark.django_db
def test_released_credit_is_taken_once_by_the_replacement_and_the_first_permit_is_kept(
    accountant: User,
    registrar: User,
    finance_manager: User,
    registered: Enrollment,
    first_term: Term,
    box: CashSession,
) -> None:
    """The report's acceptance: 350 before the decision, 250 by the replacement after it."""
    paper = posted_without_a_permit(accountant, registered)
    first = issue(registrar, registered, first_term)
    assert first.total == D("350.00")

    decision = decide(finance_manager, paper)
    commit_checks()

    assert (decision.outcome, decision.paper, decision.decided_by) == (
        "released",
        paper,
        finance_manager,
    )
    assert decision.release is not None
    assert decision.release.entry == paper.credit
    paper.refresh_from_db()
    assert paper.review == "released"
    assert fees.credit_held(registered) == D("0.00")
    assert fees.credit_available(registered) == D("100.00")

    second = permits.replace_permit(
        actor=registrar,
        permit_id=first.pk,
        reason="أُجيز للطالب رصيد بعد الإصدار",
        expires_on=first.expires_on,
        attempt_key="replace-attempt-key-0001",
    )
    commit_checks()

    assert second.total == D("250.00")
    first.refresh_from_db()
    assert (first.status, first.total) == ("replaced", D("350.00"))
    assert fees.credit_balance(registered) == D("0.00")
    event = AuditEvent.objects.get(action="payments.emergency.release")
    assert event.actor == finance_manager
    assert event.data["paper_number"] == "B-0100"
    assert event.data["amount"] == "100.00"


@pytest.mark.django_db
def test_a_rejection_keeps_the_credit_held_and_a_release_may_follow_it(
    accountant: User,
    registrar: User,
    finance_manager: User,
    registered: Enrollment,
    first_term: Term,
    box: CashSession,
) -> None:
    paper = posted_without_a_permit(accountant, registered)

    rejected = decide(
        finance_manager, paper, outcome="rejected", note="الورقة لطالب آخر بالاسم نفسه"
    )
    commit_checks()

    assert (rejected.outcome, rejected.release) == ("rejected", None)
    paper.refresh_from_db()
    assert paper.review == "rejected"
    assert fees.credit_held(registered) == D("100.00")
    assert issue(registrar, registered, first_term).total == D("350.00")
    assert AuditEvent.objects.filter(action="payments.emergency.reject").count() == 1

    again = refused(
        InvalidState,
        lambda: decide(finance_manager, paper, key=OTHER_KEY, outcome="rejected", note="مرة أخرى"),
    )
    assert again.code == "PAPER_CREDIT_REJECTED"

    decide(finance_manager, paper, key=THIRD_KEY, note="تبيّن بالكعب أنها للطالب نفسه")
    commit_checks()
    paper.refresh_from_db()
    assert paper.review == "released"
    assert fees.credit_available(registered) == D("100.00")


@pytest.mark.django_db
def test_sent_again_with_the_same_key_it_answers_with_the_same_decision(
    accountant: User, finance_manager: User, registered: Enrollment, box: CashSession
) -> None:
    paper = posted_without_a_permit(accountant, registered)
    first = decide(finance_manager, paper)

    again = decide(finance_manager, paper, note="  طابقت   الكعب والطالب ")

    assert again.pk == first.pk
    assert EmergencyDecision.objects.count() == 1
    assert CreditRelease.objects.count() == 1
    corrected = refused(Conflict, lambda: decide(finance_manager, paper, note="سبب آخر"))
    assert corrected.code == "ATTEMPT_KEY_REUSED"


@pytest.mark.django_db
def test_a_released_credit_is_not_decided_again(
    accountant: User, finance_manager: User, registered: Enrollment, box: CashSession
) -> None:
    paper = posted_without_a_permit(accountant, registered)
    decide(finance_manager, paper)

    for outcome in ("released", "rejected"):
        again = refused(
            InvalidState,
            lambda outcome=outcome: decide(finance_manager, paper, key=OTHER_KEY, outcome=outcome),
        )
        assert again.code == "PAPER_CREDIT_RELEASED"
    assert EmergencyDecision.objects.count() == 1


@pytest.mark.django_db
def test_only_the_finance_manager_decides_and_never_on_a_paper_they_posted(
    accountant: User,
    registrar: User,
    keeper: User,
    finance_manager: User,
    registered: Enrollment,
    box: CashSession,
) -> None:
    paper = posted_without_a_permit(accountant, registered)
    own = posted_without_a_permit(finance_manager, registered, number="B-0101")

    for other in (accountant, registrar, keeper):
        assert refused(NotAllowed, lambda other=other: decide(other, paper)).code == "ROLE_REQUIRED"
    assert refused(NotAllowed, lambda: decide(finance_manager, own)).code == "OWN_POSTING"
    assert EmergencyDecision.objects.count() == 0
    assert fees.credit_held(registered) == D("200.00")


@pytest.mark.django_db
def test_only_a_paper_that_became_credit_is_decided_and_for_a_reason(
    accountant: User,
    registrar: User,
    finance_manager: User,
    registered: Enrollment,
    first_term: Term,
    box: CashSession,
) -> None:
    permit = issue(registrar, registered, first_term)
    collected = services.post_emergency_receipt(
        actor=accountant,
        paper=services.Paper(
            paper_number="B-0200",
            business_date=timezone.localdate(),
            currency="USD",
            amount=D("350.00"),
            written_permit=permit.number,
        ),
        attempt_key="paper-attempt-key-B-0200",
    )
    unknown = services.post_emergency_receipt(
        actor=accountant,
        paper=services.Paper(
            paper_number="B-0201",
            business_date=timezone.localdate(),
            currency="USD",
            amount=D("20.00"),
            written_name="منى",
        ),
        attempt_key="paper-attempt-key-B-0201",
    )
    held = posted_without_a_permit(accountant, registered)

    for paper in (collected, unknown):
        assert (
            refused(InvalidState, lambda paper=paper: decide(finance_manager, paper)).code
            == "PAPER_NOT_UNDER_REVIEW"
        )
    assert (
        refused(
            InvalidState,
            lambda: services.decide_emergency_credit(
                actor=finance_manager,
                emergency_id=999999,
                outcome="released",
                note="لا ورقة",
                attempt_key=OTHER_KEY,
            ),
        ).code
        == "PAPER_RECEIPT_NOT_FOUND"
    )
    assert refused(InvalidInput, lambda: decide(finance_manager, held, note="   ")).code == (
        "NOTE_REQUIRED"
    )
    assert (
        refused(InvalidInput, lambda: decide(finance_manager, held, outcome="maybe")).code
        == "OUTCOME_INVALID"
    )
    assert EmergencyDecision.objects.count() == 0


# What the database keeps of a decision.


@pytest.mark.django_db
def test_the_database_keeps_a_release_to_its_decision_and_a_decision_as_written(
    accountant: User,
    registrar: User,
    finance_manager: User,
    registered: Enrollment,
    first_term: Term,
    box: CashSession,
) -> None:
    paper = posted_without_a_permit(accountant, registered)
    other = posted_without_a_permit(accountant, registered, number="B-0102")
    assert paper.credit is not None

    # No credit is made spendable without the decision that names its release.
    assert db_refuses(
        lambda: CreditRelease.objects.create(entry=paper.credit, released_by=finance_manager)
    )
    decision = decide(finance_manager, paper)
    commit_checks()
    release = decision.release
    assert release is not None

    # A second release of the same credit, and a decision naming another paper's release.
    assert db_refuses(
        lambda: CreditRelease.objects.create(entry=paper.credit, released_by=finance_manager)
    )
    assert db_refuses(
        lambda: EmergencyDecision.objects.create(
            paper=other, outcome="released", note="ليست له", release=release, decided_by=accountant
        )
    )
    # Written once.
    assert db_refuses(lambda: EmergencyDecision.objects.filter(pk=decision.pk).update(note="غيره"))
    assert db_refuses(lambda: EmergencyDecision.objects.filter(pk=decision.pk).delete())
    assert db_refuses(lambda: CreditRelease.objects.filter(pk=release.pk).delete())
    assert db_refuses(
        lambda: EmergencyDecision.objects.create(
            paper=other, outcome="rejected", note="", decided_by=finance_manager
        )
    )


# The endpoint and the list.


@pytest.mark.django_db
def test_the_finance_manager_decides_through_the_api_and_the_list_follows(
    accountant: User,
    finance_manager: User,
    registered: Enrollment,
    box: CashSession,
    client_for: ClientFor,
) -> None:
    paper = posted_without_a_permit(accountant, registered)
    kept = posted_without_a_permit(accountant, registered, number="B-0103", amount="20.00")
    finance = client_for(finance_manager)
    papers = "/api/v1/payments/emergency-receipts/"

    listed = {row["id"]: row for row in finance.get(papers).json()["results"]}
    assert (listed[paper.pk]["review"], listed[paper.pk]["decisions"]) == ("pending", [])

    refused_them = client_for(accountant).post(
        f"{papers}{paper.pk}/decision/",
        {"outcome": "released", "note": "طابقت الكعب", "attempt_key": KEY},
        format="json",
    )
    assert (refused_them.status_code, refused_them.json()["code"]) == (403, "ROLE_REQUIRED")

    answer = finance.post(
        f"{papers}{paper.pk}/decision/",
        {"outcome": "released", "note": "طابقت الكعب", "attempt_key": KEY},
        format="json",
    )
    assert answer.status_code == 200, answer.content
    body = answer.json()
    assert body["review"] == "released"
    assert [(d["outcome"], d["note"], d["decided_by"]) for d in body["decisions"]] == [
        ("released", "طابقت الكعب", finance_manager.full_name)
    ]
    finance.post(
        f"{papers}{kept.pk}/decision/",
        {"outcome": "rejected", "note": "تنتظر كعب الدفتر", "attempt_key": OTHER_KEY},
        format="json",
    )

    # Released credit is no longer finance's to look at; rejected credit still is.
    unsettled = [row["id"] for row in finance.get(f"{papers}?outcome=unsettled").json()["results"]]
    assert unsettled == [kept.pk]
    statement = finance.get(f"/api/v1/fees/enrollments/{registered.pk}/statement/").json()
    assert (statement["credit"], statement["credit_held"], statement["credit_available"]) == (
        "120.00",
        "20.00",
        "100.00",
    )
