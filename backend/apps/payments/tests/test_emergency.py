"""Paper receipts: cash taken on paper while the system was out of reach, posted later.

Its cash goes into the box of its day once. It collects the permit it names when
that permit could be collected that day for exactly that; otherwise the money is
the student's credit, held for review, or held until the student is known.
"""

import threading
from datetime import timedelta
from decimal import Decimal
from typing import Any

import pytest
from django.db import IntegrityError, connection, transaction
from django.utils import timezone

from apps.access.models import DiscountDelegation
from apps.audit.models import AuditEvent
from apps.college.models import Term
from apps.college.tests.closing import close_directly
from apps.fees import services as fees
from apps.fees.models import Charge, CreditEntry
from apps.identity.models import User
from apps.kernel.errors import Conflict, DomainError, InvalidInput, InvalidState, NotAllowed
from apps.payments import services
from apps.payments.models import EmergencyReceipt, Receipt
from apps.permits import services as permits
from apps.permits.models import Permit
from apps.permits.tests.conftest import issue
from apps.students.models import Enrollment
from apps.treasury import services as treasury
from apps.treasury.models import CashSession, MoneyMovement
from apps.treasury.tests.conftest import counts, open_today, opened_ago, past_day, stand_in

KEY = "paper-attempt-key-0001"
OTHER_KEY = "paper-attempt-key-0002"


def paper(**changes: Any) -> services.Paper:
    values: dict[str, Any] = {
        "paper_number": "B-0001",
        "business_date": timezone.localdate(),
        "currency": "USD",
        "amount": Decimal("350.00"),
    }
    return services.Paper(**{**values, **changes})


def post(actor: User, key: str = KEY, **changes: Any) -> EmergencyReceipt:
    """Post a paper, then run the database's end-of-transaction checks on what it wrote."""
    posted = services.post_emergency_receipt(actor=actor, paper=paper(**changes), attempt_key=key)
    commit_checks()
    return posted


def commit_checks() -> None:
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


def cash_in(session: CashSession) -> list[tuple[str, str, Decimal]]:
    """Each cash row of the box as (document type, currency, amount)."""
    return [
        (row.document_type, row.currency_id, row.amount)
        for row in MoneyMovement.objects.filter(session=session).order_by("id")
    ]


def paid(enrollment: Enrollment) -> Decimal:
    return sum(
        (charge.paid for charge in Charge.objects.filter(enrollment=enrollment)), Decimal("0")
    )


@pytest.fixture
def box(keeper: User) -> CashSession:
    return open_today(keeper)


@pytest.fixture
def permit(registrar: User, registered: Enrollment, first_term: Term) -> Permit:
    """A permit for the first term's 50 registration and 300 tuition, in dollars."""
    return issue(registrar, registered, first_term)


def issued_days_ago(
    monkeypatch: pytest.MonkeyPatch,
    registrar: User,
    enrollment: Enrollment,
    term: Term,
    days: int,
    **changes: Any,
) -> Permit:
    """A permit issued some days ago, as if the registrar had issued it then."""
    then = timezone.now() - timedelta(days=days)
    # The field reads its default once and keeps the function, so the kept one is replaced.
    monkeypatch.setattr(Permit._meta.get_field("created_at"), "_get_default", lambda: then)
    made = issue(registrar, enrollment, term, **changes)
    monkeypatch.undo()
    return made


# Allocated: the paper collects the permit it names.


@pytest.mark.django_db
def test_a_paper_receipt_for_its_permit_collects_it_by_a_receipt_of_its_own(
    accountant: User, permit: Permit, registered: Enrollment, box: CashSession
) -> None:
    posted = post(
        accountant,
        paper_number=" b-0001 ",
        written_permit=permit.number,
        written_name="  منى  خالد ",
        note=" انقطع الاتصال صباحاً ",
    )

    assert (posted.paper_number, posted.outcome, posted.reason) == ("B-0001", "allocated", "")
    assert (posted.permit, posted.enrollment, posted.session) == (permit, registered, box)
    assert (posted.written_name, posted.note, posted.credit) == (
        "منى خالد",
        "انقطع الاتصال صباحاً",
        None,
    )
    receipt = posted.receipt
    assert receipt is not None
    assert (receipt.source, receipt.permit, receipt.total, receipt.currency_id) == (
        "emergency",
        permit,
        Decimal("350.00"),
        "USD",
    )
    assert (receipt.business_date, receipt.session, receipt.received_by) == (
        timezone.localdate(),
        box,
        accountant,
    )
    permit.refresh_from_db()
    assert permit.status == "collected"
    assert paid(registered) == Decimal("350.00")
    # The cash is in the box once: by the receipt, and by nothing of the paper's own.
    assert cash_in(box) == [("payments.receipt", "USD", Decimal("350.00"))]
    event = AuditEvent.objects.get(action="payments.emergency.post")
    assert event.data["outcome"] == "allocated"
    assert event.data["receipt_number"] == receipt.number


@pytest.mark.django_db
def test_a_paper_receipt_of_an_earlier_day_goes_into_that_days_box_still_open(
    monkeypatch: pytest.MonkeyPatch,
    keeper: User,
    accountant: User,
    registrar: User,
    registered: Enrollment,
    first_term: Term,
) -> None:
    yesterday = past_day(keeper, 1, {"SDG": "0.00", "USD": "0.00"}, left_open=True)
    earlier = issued_days_ago(monkeypatch, registrar, registered, first_term, 3)

    posted = post(accountant, business_date=yesterday.business_date, written_permit=earlier.number)

    assert posted.outcome == "allocated"
    assert posted.session == yesterday
    assert posted.receipt is not None
    assert (posted.receipt.business_date, posted.receipt.session) == (
        yesterday.business_date,
        yesterday,
    )
    assert cash_in(yesterday) == [("payments.receipt", "USD", Decimal("350.00"))]


@pytest.mark.django_db
def test_a_permit_issued_after_the_day_of_the_paper_is_not_collected_by_it(
    keeper: User, accountant: User, permit: Permit, registered: Enrollment
) -> None:
    yesterday = past_day(keeper, 1, {"USD": "0.00"}, left_open=True)

    posted = post(accountant, business_date=yesterday.business_date, written_permit=permit.number)

    assert (posted.outcome, posted.reason) == ("credited", "PERMIT_NOT_ISSUED_YET")
    assert posted.enrollment == registered
    permit.refresh_from_db()
    assert permit.status == "issued"
    assert cash_in(yesterday) == [("payments.emergencyreceipt", "USD", Decimal("350.00"))]


# Credited: the student is known, the permit cannot take it.


@pytest.mark.django_db
@pytest.mark.parametrize(
    ("changes", "reason"),
    [
        ({"amount": Decimal("300.00")}, "AMOUNT_DIFFERS"),
        ({"written_permit": 999999}, "PERMIT_NOT_FOUND"),
        ({"written_permit": None}, "NO_PERMIT"),
    ],
)
def test_money_the_permit_cannot_take_becomes_credit_held_for_review(
    accountant: User,
    permit: Permit,
    registered: Enrollment,
    box: CashSession,
    changes: dict[str, Any],
    reason: str,
) -> None:
    values = {"written_permit": permit.number, "written_student_no": registered.student.system_no}
    posted = post(accountant, **{**values, **changes})

    assert (posted.outcome, posted.reason, posted.enrollment) == ("credited", reason, registered)
    assert posted.receipt is None
    credit = posted.credit
    assert credit is not None
    assert (credit.source, credit.enrollment, credit.currency_id, credit.amount) == (
        "emergency",
        registered,
        "USD",
        posted.amount,
    )
    assert fees.credit_balance(registered) == posted.amount
    permit.refresh_from_db()
    assert permit.status == "issued"
    assert paid(registered) == Decimal("0")
    assert cash_in(box) == [("payments.emergencyreceipt", "USD", posted.amount)]


@pytest.mark.django_db
def test_a_permit_already_collected_leaves_the_second_payment_as_credit(
    accountant: User, permit: Permit, registered: Enrollment, box: CashSession
) -> None:
    services.collect(
        actor=accountant,
        permit_id=permit.pk,
        parts=[services.Part("cash", "USD", Decimal("350.00"))],
        attempt_key=OTHER_KEY,
    )

    posted = post(accountant, written_permit=permit.number)

    assert (posted.outcome, posted.reason) == ("credited", "PERMIT_COLLECTED")
    assert fees.credit_balance(registered) == Decimal("350.00")
    assert [kind for kind, _, _ in cash_in(box)] == [
        "payments.receipt",
        "payments.emergencyreceipt",
    ]


@pytest.mark.django_db
def test_a_student_found_by_university_number_is_credited(
    accountant: User, registered: Enrollment, box: CashSession
) -> None:
    student = registered.student
    student.university_no = "UNI-2026-77"
    student.save(update_fields=["university_no"])

    posted = post(accountant, written_student_no="UNI-2026-77", amount=Decimal("120.00"))

    assert (posted.outcome, posted.reason, posted.enrollment) == (
        "credited",
        "NO_PERMIT",
        registered,
    )


@pytest.mark.django_db
def test_the_plans_case_a_cancelled_permit_then_the_same_paper_twice(
    accountant: User, registrar: User, permit: Permit, registered: Enrollment, box: CashSession
) -> None:
    """The plan's acceptance case: the cash is taken once, as credit held for review, and
    the second entry is told of the first."""
    permits.cancel_permit(actor=registrar, permit_id=permit.pk, reason="مبلغ خاطئ")

    first = post(accountant, written_permit=permit.number)
    error = refused(Conflict, lambda: post(accountant, OTHER_KEY, written_permit=permit.number))

    assert (first.outcome, first.reason) == ("credited", "PERMIT_CANCELLED")
    assert (error.code, error.state["emergency_id"]) == ("PAPER_RECEIPT_POSTED", first.pk)
    assert fees.credit_balance(registered) == Decimal("350.00")
    assert cash_in(box) == [("payments.emergencyreceipt", "USD", Decimal("350.00"))]


@pytest.mark.django_db
def test_a_permit_expired_by_the_day_of_the_paper_is_not_collected_by_it(
    monkeypatch: pytest.MonkeyPatch,
    accountant: User,
    registrar: User,
    registered: Enrollment,
    first_term: Term,
    box: CashSession,
) -> None:
    today = timezone.localdate()
    real = timezone.localdate
    # Issued five days ago, to be collected by two days ago.
    monkeypatch.setattr(
        timezone,
        "localdate",
        lambda value=None, tz=None: real(value) if value else today - timedelta(days=5),
    )
    expired = issued_days_ago(
        monkeypatch, registrar, registered, first_term, 5, expires_on=today - timedelta(days=2)
    )

    posted = post(accountant, written_permit=expired.number)

    assert (posted.outcome, posted.reason) == ("credited", "PERMIT_EXPIRED")


@pytest.mark.django_db
def test_a_permit_of_a_closed_year_is_not_collected_by_a_paper(
    accountant: User, permit: Permit, box: CashSession
) -> None:
    close_directly(permit.year_id)

    posted = post(accountant, written_permit=permit.number)

    assert (posted.outcome, posted.reason) == ("credited", "YEAR_CLOSED")
    permit.refresh_from_db()
    assert permit.status == "issued"


# Held: who paid is not settled, or the money is not in the student's currency.


@pytest.mark.django_db
@pytest.mark.parametrize("by", ["permit", "student number"])
def test_money_in_another_currency_than_the_students_is_held(
    accountant: User, permit: Permit, registered: Enrollment, box: CashSession, by: str
) -> None:
    who = (
        {"written_permit": permit.number}
        if by == "permit"
        else {"written_student_no": registered.student.system_no}
    )
    posted = post(accountant, currency="SDG", amount=Decimal("350.00"), **who)

    assert (posted.outcome, posted.reason) == ("held", "CURRENCY_DIFFERS")
    assert (posted.enrollment, posted.receipt, posted.credit) == (registered, None, None)
    assert not CreditEntry.objects.exists()
    assert cash_in(box) == [("payments.emergencyreceipt", "SDG", Decimal("350.00"))]


@pytest.mark.django_db
@pytest.mark.parametrize("whose", ["another student", "no student"])
def test_a_student_number_that_is_not_the_permits_student_holds_the_money(
    accountant: User,
    permit: Permit,
    registered: Enrollment,
    enrollment: Enrollment,
    box: CashSession,
    whose: str,
) -> None:
    written = enrollment.student.system_no if whose == "another student" else "IT-99999"
    posted = post(accountant, written_permit=permit.number, written_student_no=written)

    assert (posted.outcome, posted.reason, posted.enrollment) == ("held", "STUDENT_MISMATCH", None)
    assert posted.permit == permit
    permit.refresh_from_db()
    assert permit.status == "issued"
    assert not CreditEntry.objects.exists()


@pytest.mark.django_db
def test_a_name_alone_holds_the_money_until_the_student_is_known(
    accountant: User, box: CashSession
) -> None:
    posted = post(accountant, written_name="طالب لا يعرفه النظام", amount=Decimal("75.50"))

    assert (posted.outcome, posted.reason) == ("held", "STUDENT_UNKNOWN")
    assert (posted.enrollment, posted.permit) == (None, None)
    assert cash_in(box) == [("payments.emergencyreceipt", "USD", Decimal("75.50"))]


@pytest.mark.django_db
def test_a_paper_for_a_permit_whose_tuition_was_reduced_since_still_takes_its_cash(
    accountant: User,
    registrar: User,
    chief: User,
    registered: Enrollment,
    first_term: Term,
    permit: Permit,
    box: CashSession,
) -> None:
    """Review 2026-12-29, finding 01. The plan, section 4: the money was received, so the
    system records it in every case and then allocates it. The permit says 350 (50 and
    300); the registrar reduced the tuition to 270 after the cash was taken on paper. The
    paper cannot be allocated as the permit says, but its 350 must still be in the box."""
    today = timezone.localdate()
    DiscountDelegation.objects.create(
        registrar=registrar,
        max_percent=Decimal("25"),
        valid_from=today,
        valid_to=today + timedelta(days=30),
        reference="قرار تجريبي",
        granted_by=chief,
    )
    tuition = Charge.objects.get(enrollment=registered, term=first_term, fee_type="tuition")
    fees.discount_tuition(
        actor=registrar,
        charge_id=tuition.pk,
        percent=Decimal("10"),
        reason="تفوّق",
        attempt_key="discount-attempt-key-0001",
    )
    paid_before = sorted(Charge.objects.filter(enrollment=registered).values_list("pk", "paid"))

    posted = post(accountant, written_permit=permit.number)

    assert cash_in(box) == [("payments.emergencyreceipt", "USD", Decimal("350.00"))]
    assert posted.outcome != EmergencyReceipt.Outcome.ALLOCATED
    assert posted.reason == "CHARGE_CHANGED"
    assert posted.receipt is None
    assert Receipt.objects.count() == 0
    # Nothing is allocated in part: the charges are as they were.
    assert (
        sorted(Charge.objects.filter(enrollment=registered).values_list("pk", "paid"))
        == paid_before
    )

    # The whole amount is the student's credit, held for review, on the permit it named;
    # the permit still stands for the registrar to replace once finance has decided.
    assert (posted.outcome, posted.permit, posted.enrollment) == ("credited", permit, registered)
    assert posted.credit is not None
    assert posted.credit.amount == Decimal("350.00")
    assert fees.credit_held(registered) == Decimal("350.00")
    permit.refresh_from_db()
    assert permit.status == Permit.Status.ISSUED

    again = post(accountant, written_permit=permit.number)
    assert again.pk == posted.pk
    assert len(cash_in(box)) == 1


@pytest.mark.django_db
def test_sending_the_same_paper_again_with_the_same_key_returns_what_was_posted(
    accountant: User, permit: Permit, box: CashSession
) -> None:
    first = post(accountant, written_permit=permit.number)
    again = post(accountant, written_permit=permit.number)

    assert again.pk == first.pk
    assert EmergencyReceipt.objects.count() == 1
    assert Receipt.objects.count() == 1
    assert len(cash_in(box)) == 1


@pytest.mark.django_db
def test_the_same_key_with_a_corrected_note_is_refused_not_answered_with_the_first(
    accountant: User, permit: Permit, box: CashSession
) -> None:
    """Review 2026-12-29, finding 09: the note is part of what was asked. Sent again with
    another one, the first paper must not come back as if the new note had been kept."""
    first = post(accountant, written_permit=permit.number, note="الكعب ممزق")

    error = refused(
        Conflict,
        lambda: post(accountant, written_permit=permit.number, note="الكعب سليم، الرقم مصحح"),
    )

    assert error.code == "ATTEMPT_KEY_REUSED"
    first.refresh_from_db()
    assert first.note == "الكعب ممزق"
    assert EmergencyReceipt.objects.count() == 1
    assert len(cash_in(box)) == 1


@pytest.mark.django_db
def test_a_paper_number_posted_before_is_refused_under_another_key(
    accountant: User, permit: Permit, box: CashSession
) -> None:
    first = post(accountant, written_name="منى")

    error = refused(
        Conflict,
        lambda: post(accountant, OTHER_KEY, paper_number="b-0001", written_permit=permit.number),
    )

    assert error.code == "PAPER_RECEIPT_POSTED"
    assert error.state == {"emergency_id": first.pk, "outcome": "held"}
    assert EmergencyReceipt.objects.count() == 1
    assert len(cash_in(box)) == 1


@pytest.mark.django_db(transaction=True)
def test_two_clerks_posting_one_paper_at_once_take_its_cash_once(
    accountant: User, permit: Permit, box: CashSession, make_user: Any, assign: Any
) -> None:
    second = make_user("محاسب ثانٍ")
    assign(second, "accountant", permit.enrollment.program.department)
    outcomes: list[str] = []
    barrier = threading.Barrier(2)

    def run(actor: User, key: str) -> None:
        barrier.wait()
        try:
            post(actor, key, written_permit=permit.number)
            outcomes.append("posted")
        except Conflict as error:
            outcomes.append(error.code)
        finally:
            connection.close()

    threads = [
        threading.Thread(target=run, args=(accountant, KEY)),
        threading.Thread(target=run, args=(second, OTHER_KEY)),
    ]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()

    assert sorted(outcomes) == ["PAPER_RECEIPT_POSTED", "posted"]
    assert EmergencyReceipt.objects.count() == 1
    assert MoneyMovement.objects.count() == 1


# What is refused, and leaves nothing behind.


@pytest.mark.django_db
@pytest.mark.parametrize(
    ("changes", "code"),
    [
        ({"paper_number": "   "}, "PAPER_NUMBER_REQUIRED"),
        ({"paper_number": "X" * 31}, "PAPER_NUMBER_INVALID"),
        ({"amount": Decimal("0.00")}, "AMOUNT_INVALID"),
        ({"amount": Decimal("10.005")}, "AMOUNT_INVALID"),
        ({"business_date": timezone.localdate() + timedelta(days=1)}, "BUSINESS_DATE_INVALID"),
        ({"currency": "EUR"}, "CURRENCY_UNKNOWN"),
        ({"written_name": "  ", "written_student_no": " "}, "WHO_PAID_REQUIRED"),
    ],
)
def test_a_paper_that_does_not_read_is_refused(
    accountant: User, box: CashSession, changes: dict[str, Any], code: str
) -> None:
    values = {"written_name": "منى"}
    error = refused(InvalidInput, lambda: post(accountant, **{**values, **changes}))

    assert error.code == code
    assert not EmergencyReceipt.objects.exists()
    assert not MoneyMovement.objects.exists()


@pytest.mark.django_db
def test_a_day_whose_box_was_never_opened_takes_no_paper(
    accountant: User, box: CashSession
) -> None:
    day = timezone.localdate() - timedelta(days=2)

    error = refused(InvalidState, lambda: post(accountant, business_date=day, written_name="منى"))

    assert (error.code, error.state) == ("NO_SESSION_ON_DAY", {"day": day.isoformat()})
    assert not EmergencyReceipt.objects.exists()


@pytest.mark.django_db
def test_a_paper_taken_past_midnight_enters_the_box_opened_the_day_before(
    keeper: User, accountant: User
) -> None:
    held = opened_ago(keeper, {"SDG": "0.00", "USD": "0.00"}, hours=23)
    today = timezone.localdate()

    posted = post(accountant, business_date=today, written_name="منى")

    assert (posted.session, posted.business_date) == (held, today)
    row = MoneyMovement.objects.get(
        document_id=posted.pk, document_type="payments.emergencyreceipt"
    )
    assert (row.session, row.business_date) == (held, today)


# A box that closed on its own was never counted: it takes its papers until the box opens again.


def left_open(keeper: User) -> CashSession:
    """A box opened with nothing in it and left open past its 24 hours."""
    return opened_ago(keeper, {"SDG": "0.00", "USD": "0.00"}, hours=24, minutes=1)


def dollars(session: CashSession) -> Decimal:
    return treasury.cash_on_hand(CashSession.objects.get(pk=session.pk), "USD")


@pytest.mark.django_db
def test_a_box_that_closed_on_its_own_takes_the_papers_of_its_days(
    keeper: User, accountant: User
) -> None:
    ran_out = left_open(keeper)

    first = post(accountant, business_date=ran_out.business_date, written_name="منى")
    # The day after it opened is its day too, up to the hour it closed.
    second = post(
        accountant,
        OTHER_KEY,
        paper_number="B-0002",
        business_date=ran_out.business_date + timedelta(days=1),
        amount=Decimal("20.00"),
        written_name="خالد",
    )

    ran_out.refresh_from_db()
    # Posting found it past its hours and wrote it closed, by no one, then took the papers.
    assert (ran_out.status, ran_out.closed_automatically, ran_out.closed_by) == (
        "closed",
        True,
        None,
    )
    assert (first.session, second.session) == (ran_out, ran_out)
    rows = MoneyMovement.objects.filter(session=ran_out).order_by("id")
    assert [(row.document_id, row.business_date, row.amount) for row in rows] == [
        (first.pk, ran_out.business_date, Decimal("350.00")),
        (second.pk, ran_out.business_date + timedelta(days=1), Decimal("20.00")),
    ]
    assert dollars(ran_out) == Decimal("370.00")
    # Counted once: the next opening expects the box with its papers in it.
    opened = treasury.open_session(actor=keeper, counts=counts("0.00", "370.00"))
    [usd] = [row for row in opened.counts.all() if row.currency_id == "USD"]
    assert (usd.expected, usd.difference) == (Decimal("370.00"), Decimal("0.00"))


@pytest.mark.django_db
def test_a_paper_collects_its_permit_in_the_box_that_closed_on_its_own(
    monkeypatch: pytest.MonkeyPatch,
    keeper: User,
    accountant: User,
    registrar: User,
    registered: Enrollment,
    first_term: Term,
) -> None:
    permit = issued_days_ago(monkeypatch, registrar, registered, first_term, 3)
    ran_out = left_open(keeper)

    posted = post(accountant, business_date=ran_out.business_date, written_permit=permit.number)

    assert (posted.outcome, posted.session) == ("allocated", ran_out)
    receipt = posted.receipt
    assert receipt is not None
    assert (receipt.source, receipt.session, receipt.business_date) == (
        "emergency",
        ran_out,
        ran_out.business_date,
    )
    [row] = MoneyMovement.objects.filter(session=ran_out)
    assert (row.document_type, row.document_id) == ("payments.receipt", receipt.pk)
    permit.refresh_from_db()
    assert permit.status == Permit.Status.COLLECTED
    assert dollars(ran_out) == Decimal("350.00")


@pytest.mark.django_db
def test_once_the_box_opens_again_the_one_that_closed_on_its_own_takes_no_more_papers(
    keeper: User, accountant: User
) -> None:
    ran_out = left_open(keeper)
    post(accountant, business_date=ran_out.business_date, written_name="منى")
    again = treasury.open_session(actor=keeper, counts=counts("0.00", "350.00"))

    error = refused(
        InvalidState,
        lambda: post(
            accountant,
            OTHER_KEY,
            paper_number="B-0002",
            business_date=ran_out.business_date,
            written_name="خالد",
        ),
    )

    # That opening counted the box without this paper. A paper of today enters the new box.
    assert error.code == "SESSION_CLOSED_ON_DAY"
    assert error.state == {
        "day": ran_out.business_date.isoformat(),
        "session_id": ran_out.pk,
        "closed_automatically": True,
    }
    assert EmergencyReceipt.objects.count() == 1
    assert dollars(ran_out) == Decimal("350.00")
    assert not MoneyMovement.objects.filter(session=again).exists()


@pytest.mark.django_db
def test_a_box_that_closed_on_its_own_takes_no_paper_of_a_day_it_did_not_hold(
    keeper: User, accountant: User
) -> None:
    # Left open three days: it held the day it opened and the one after, and no other.
    ran_out = opened_ago(keeper, {"SDG": "0.00", "USD": "0.00"}, days=3)

    for day in (
        ran_out.business_date - timedelta(days=1),
        ran_out.business_date + timedelta(days=2),
    ):
        error = refused(
            InvalidState, lambda day=day: post(accountant, business_date=day, written_name="منى")
        )
        assert error.code == "NO_SESSION_ON_DAY", day
    assert not EmergencyReceipt.objects.exists()
    assert not MoneyMovement.objects.exists()


@pytest.mark.django_db
def test_the_database_lets_only_paper_cash_into_a_box_that_closed_on_its_own(
    keeper: User, accountant: User
) -> None:
    ran_out = left_open(keeper)
    treasury.close_run_out()
    ran_out.refresh_from_db()

    # A paper's own cash comes in, and nothing goes out.
    assert not db_refuses(lambda: its_cash(accountant, held(accountant, ran_out)))

    def another(direction: str) -> MoneyMovement:
        late = held(accountant, ran_out, paper_number="B-0100")
        return MoneyMovement.objects.create(
            document_type="payments.emergencyreceipt",
            document_id=late.pk,
            account_kind="cash",
            session=ran_out,
            currency_id="USD",
            direction=direction,
            amount=Decimal("10.00"),
            business_date=ran_out.business_date,
            created_by=accountant,
        )

    with pytest.raises(IntegrityError, match="is closed"), transaction.atomic():
        another("out")
    # Not the cash of another kind of document.
    stand_in("treasury.cashsession")
    assert db_refuses(
        lambda: MoneyMovement.objects.create(
            document_type="treasury.cashsession",
            document_id=ran_out.pk,
            account_kind="cash",
            session=ran_out,
            currency_id="USD",
            direction="in",
            amount=Decimal("10.00"),
            business_date=ran_out.business_date,
            created_by=accountant,
        )
    )
    # Nor a paper's, once the box has been opened again.
    treasury.open_session(actor=keeper, counts=counts("0.00", "10.00"))
    with pytest.raises(IntegrityError, match="opened again"), transaction.atomic():
        another("in")


@pytest.mark.django_db
def test_the_database_keeps_a_receipt_of_the_counter_out_of_a_closed_box(
    monkeypatch: pytest.MonkeyPatch,
    keeper: User,
    accountant: User,
    registrar: User,
    registered: Enrollment,
    first_term: Term,
) -> None:
    permit = issued_days_ago(monkeypatch, registrar, registered, first_term, 3)
    ran_out = left_open(keeper)
    treasury.close_run_out()

    def written(source: str) -> Receipt:
        return Receipt.objects.create(
            number=900,
            permit=permit,
            enrollment=registered,
            currency_id=permit.currency_id,
            total=permit.total,
            business_date=ran_out.business_date,
            session=ran_out,
            received_by=accountant,
            source=source,
        )

    with pytest.raises(IntegrityError, match="written at the counter"), transaction.atomic():
        written("direct")
    # The paper's receipt is not stopped by this rule; what it must say is checked elsewhere.
    sid = transaction.savepoint()
    written("emergency")
    transaction.savepoint_rollback(sid)


@pytest.mark.django_db
def test_a_paper_older_than_the_open_box_is_not_taken_into_it(
    keeper: User, accountant: User
) -> None:
    # Its own box was closed yesterday; the one open now was not there when it was taken.
    closed = past_day(keeper, 1, {"USD": "0.00"})
    box = open_today(keeper)

    error = refused(
        InvalidState,
        lambda: post(accountant, business_date=closed.business_date, written_name="منى"),
    )

    assert error.code == "SESSION_CLOSED_ON_DAY"
    assert not MoneyMovement.objects.filter(session=box).exists()


@pytest.mark.django_db
def test_a_day_whose_box_was_closed_takes_no_paper(keeper: User, accountant: User) -> None:
    closed = past_day(keeper, 1, {"USD": "0.00"})

    error = refused(
        InvalidState,
        lambda: post(accountant, business_date=closed.business_date, written_name="منى"),
    )

    assert error.code == "SESSION_CLOSED_ON_DAY"
    assert error.state == {
        "day": closed.business_date.isoformat(),
        "session_id": closed.pk,
        "closed_automatically": False,
    }
    assert not MoneyMovement.objects.exists()


# Who may post, and what each one reaches.


@pytest.mark.django_db
def test_only_who_collects_posts_a_paper_receipt(
    registrar: User, keeper: User, box: CashSession
) -> None:
    for actor in (registrar, keeper):
        error = refused(NotAllowed, lambda actor=actor: post(actor, written_name="منى"))
        assert error.code == "ROLE_REQUIRED"
    assert not EmergencyReceipt.objects.exists()


@pytest.mark.django_db
def test_an_accountant_of_another_department_does_not_reach_the_permit_or_the_student(
    ba_accountant: User, permit: Permit, registered: Enrollment, box: CashSession
) -> None:
    posted = post(
        ba_accountant, written_permit=permit.number, written_student_no=registered.student.system_no
    )

    assert (posted.outcome, posted.reason) == ("held", "STUDENT_UNKNOWN")
    assert (posted.permit, posted.enrollment) == (None, None)
    permit.refresh_from_db()
    assert permit.status == "issued"


@pytest.mark.django_db
def test_each_reads_the_papers_of_their_departments_and_those_of_no_student(
    accountant: User,
    ba_accountant: User,
    finance_manager: User,
    permit: Permit,
    box: CashSession,
) -> None:
    mine = post(accountant, written_permit=permit.number)
    nobody = post(accountant, OTHER_KEY, paper_number="B-0002", written_name="منى")

    assert set(services.emergency_receipts_for(accountant)) == {mine, nobody}
    assert set(services.emergency_receipts_for(finance_manager)) == {mine, nobody}
    assert set(services.emergency_receipts_for(ba_accountant)) == {nobody}


# The database holds the rules on its own.


def held(actor: User, session: CashSession, **changes: Any) -> EmergencyReceipt:
    values: dict[str, Any] = {
        "paper_number": "B-0099",
        "business_date": session.business_date,
        "session": session,
        "currency_id": "USD",
        "amount": Decimal("10.00"),
        "written_name": "منى",
        "outcome": "held",
        "reason": "STUDENT_UNKNOWN",
        "posted_by": actor,
    }
    return EmergencyReceipt.objects.create(**{**values, **changes})


def its_cash(actor: User, posted: EmergencyReceipt, amount: str = "10.00") -> MoneyMovement:
    return MoneyMovement.objects.create(
        document_type="payments.emergencyreceipt",
        document_id=posted.pk,
        account_kind="cash",
        session=posted.session,
        currency_id=posted.currency_id,
        direction="in",
        amount=Decimal(amount),
        business_date=posted.session.business_date,
        created_by=actor,
    )


@pytest.mark.django_db
def test_a_paper_receipt_with_its_cash_in_its_days_box_is_accepted(
    accountant: User, box: CashSession
) -> None:
    assert not db_refuses(lambda: its_cash(accountant, held(accountant, box)))


@pytest.mark.django_db
def test_a_posted_paper_receipt_is_never_changed_or_removed(
    accountant: User, box: CashSession
) -> None:
    posted = post(accountant, written_name="منى")

    assert db_refuses(lambda: EmergencyReceipt.objects.filter(pk=posted.pk).update(note="غيّرته"))
    assert db_refuses(lambda: EmergencyReceipt.objects.filter(pk=posted.pk).delete())


@pytest.mark.django_db
def test_a_held_paper_receipt_without_its_cash_in_the_box_is_refused(
    accountant: User, box: CashSession
) -> None:
    assert db_refuses(lambda: held(accountant, box))


@pytest.mark.django_db
def test_cash_other_than_what_the_paper_says_is_refused(accountant: User, box: CashSession) -> None:
    assert db_refuses(lambda: its_cash(accountant, held(accountant, box), "9.99"))


@pytest.mark.django_db
def test_a_second_cash_row_for_a_posted_paper_receipt_is_refused(
    accountant: User, box: CashSession
) -> None:
    posted = post(accountant, written_name="منى", amount=Decimal("10.00"))

    assert db_refuses(lambda: its_cash(accountant, posted))
    assert db_refuses(
        lambda: its_cash(
            accountant, EmergencyReceipt(pk=posted.pk + 1000, session=box, currency_id="USD")
        )
    )


@pytest.mark.django_db
def test_a_paper_receipt_allocated_with_cash_of_its_own_too_is_refused(
    accountant: User, permit: Permit, box: CashSession
) -> None:
    posted = post(accountant, written_permit=permit.number)

    assert db_refuses(lambda: its_cash(accountant, posted, "350.00"))


@pytest.mark.django_db
def test_a_paper_receipt_in_a_box_that_did_not_hold_its_day_is_refused(
    keeper: User, accountant: User
) -> None:
    box = past_day(keeper, 3, {"USD": "0.00"}, left_open=True)
    opened = box.business_date

    # A box holds the day it opened and the one after: not the day before, not two days on.
    for day in (opened - timedelta(days=1), opened + timedelta(days=2)):
        assert db_refuses(
            lambda day=day: its_cash(accountant, held(accountant, box, business_date=day))
        )
    assert not db_refuses(
        lambda: its_cash(
            accountant, held(accountant, box, business_date=opened + timedelta(days=1))
        )
    )


@pytest.mark.django_db
def test_emergency_credit_that_no_paper_names_is_refused(
    accountant: User, registered: Enrollment
) -> None:
    assert db_refuses(
        lambda: fees.add_credit(
            actor=accountant,
            enrollment=registered,
            amount=Decimal("5.00"),
            source=CreditEntry.Source.EMERGENCY,
        )
    )


@pytest.mark.django_db
def test_a_receipt_from_a_paper_that_no_paper_names_is_refused(
    accountant: User, permit: Permit, registered: Enrollment, box: CashSession
) -> None:
    def a_receipt_from_nowhere() -> None:
        lines = list(permit.lines.order_by("id"))
        fees.settle([(line.charge_id, line.amount) for line in lines])
        services._post_receipt(
            actor=accountant,
            permit=permit,
            enrollment=registered,
            lines=lines,
            parts=[services.Part("cash", "USD", Decimal("350.00"))],
            valued=services.Valued([None], [None], Decimal("0"), None),
            session=box,
            accounts={},
            business_date=box.business_date,
            source=Receipt.Source.EMERGENCY,
        )

    assert db_refuses(a_receipt_from_nowhere)
    assert not Receipt.objects.exists()


@pytest.mark.django_db
def test_a_credited_paper_whose_credit_is_not_its_amount_is_refused(
    accountant: User, registered: Enrollment, box: CashSession
) -> None:
    def credit_short() -> None:
        credit = fees.add_credit(
            actor=accountant,
            enrollment=registered,
            amount=Decimal("5.00"),
            source=CreditEntry.Source.EMERGENCY,
        )
        its_cash(
            accountant,
            held(
                accountant,
                box,
                outcome="credited",
                reason="NO_PERMIT",
                enrollment=registered,
                credit=credit,
            ),
        )

    assert db_refuses(credit_short)


@pytest.mark.django_db
def test_a_paper_of_a_day_whose_box_was_counted_and_opened_again_is_not_taken(
    keeper: User, accountant: User
) -> None:
    """Its cash may be in the first box's closing count: the second box would count it twice.

    The paper carries a day and no hour, so the system cannot tell which box held it, and
    since the box opens at any time (#294) one day may have two. Decision of 2026-12-16
    (L1-011): it is refused, as a paper of a day whose box was closed always was.
    """
    first = open_today(keeper)
    treasury.close_session(actor=keeper, session_id=first.pk, counts=counts())
    second = open_today(keeper)

    error = refused(
        InvalidState,
        lambda: post(accountant, business_date=first.business_date, written_name="منى"),
    )

    assert error.code == "SESSION_CLOSED_ON_DAY"
    assert error.state == {
        "day": first.business_date.isoformat(),
        "session_id": first.pk,
        "closed_automatically": False,
    }
    assert not MoneyMovement.objects.filter(session=second).exists()
    assert not EmergencyReceipt.objects.exists()
