"""Collecting a permit whole, in cash, into today's box."""

import threading
import time
from datetime import timedelta
from decimal import Decimal
from typing import Any

import pytest
from django.db import connection, transaction
from django.utils import timezone

from apps.access.models import Role, RoleAssignment
from apps.audit.models import AuditEvent, DocumentCounter
from apps.college.models import Department, Term
from apps.college.tests.closing import close_directly
from apps.fees import services as fees
from apps.fees.models import Charge
from apps.identity.models import User
from apps.kernel.errors import Conflict, DomainError, InvalidInput, InvalidState, NotAllowed
from apps.payments import services
from apps.payments.models import Allocation, Receipt, ReceiptPart
from apps.payments.tests.conftest import OTHER_KEY, cash, collect
from apps.payments.tests.paying import pay
from apps.permits import services as permits
from apps.permits.models import Permit
from apps.permits.tests.conftest import issue
from apps.students.models import Enrollment, TermRegistration
from apps.treasury import services as treasury
from apps.treasury.models import CashSession, MoneyMovement
from apps.treasury.tests.conftest import counts, opened_ago
from conftest import Assign

pytestmark = pytest.mark.usefixtures("box")


def paid(enrollment: Enrollment) -> list[tuple[str, int, Decimal]]:
    """Each charge as (fee type, term half, paid)."""
    return [
        (charge.fee_type, charge.term.half, charge.paid)
        for charge in Charge.objects.filter(enrollment=enrollment).order_by("term__half", "id")
    ]


def payment_status(enrollment: Enrollment, term: Term) -> str:
    return TermRegistration.objects.get(enrollment=enrollment, term=term).payment_status


def nothing_written(permit: Permit) -> None:
    permit.refresh_from_db()
    assert permit.status == "issued"
    assert not Receipt.objects.exists()
    assert not MoneyMovement.objects.exists()
    assert not Charge.objects.filter(paid__gt=0).exists()


@pytest.mark.django_db
def test_the_plans_example_is_collected_into_a_receipt_that_settles_the_term(
    accountant: User, permit: Permit, registered: Enrollment, first_term: Term, box: CashSession
) -> None:
    receipt = collect(accountant, permit)

    assert (receipt.number, receipt.currency_id, receipt.total) == (1, "USD", Decimal("350.00"))
    assert (receipt.permit, receipt.enrollment, receipt.session) == (permit, registered, box)
    assert (receipt.business_date, receipt.received_by) == (timezone.localdate(), accountant)
    assert [(part.method, part.currency_id, part.amount) for part in receipt.parts.all()] == [
        ("cash", "USD", Decimal("350.00"))
    ]
    assert [
        (allocation.charge.fee_type, allocation.amount)
        for allocation in receipt.allocations.order_by("id")
    ] == [("registration", Decimal("50.00")), ("tuition", Decimal("300.00"))]
    permit.refresh_from_db()
    assert permit.status == "collected"
    # The second term's shares, raised in advance, are untouched.
    assert paid(registered) == [
        ("registration", 1, Decimal("50.00")),
        ("tuition", 1, Decimal("300.00")),
        ("registration", 2, Decimal("0.00")),
        ("tuition", 2, Decimal("0.00")),
    ]
    assert payment_status(registered, first_term) == "fully_registered"


@pytest.mark.django_db
def test_the_cash_goes_into_todays_box_against_the_receipt(
    accountant: User, permit: Permit, box: CashSession
) -> None:
    receipt = collect(accountant, permit)

    movement = MoneyMovement.objects.get()
    assert (movement.document_type, movement.document_id) == ("payments.receipt", receipt.pk)
    assert (movement.direction, movement.currency_id, movement.amount) == (
        "in",
        "USD",
        Decimal("350.00"),
    )
    assert (movement.session, movement.created_by) == (box, accountant)


@pytest.mark.django_db
def test_collecting_is_audited_with_what_was_taken_and_settled(
    accountant: User, permit: Permit
) -> None:
    receipt = collect(accountant, permit)

    event = AuditEvent.objects.get(action="payments.collect")
    assert event.actor == accountant
    assert event.data["number"] == receipt.number
    assert event.data["permit_number"] == permit.number
    assert event.data["total"] == "350.00"
    assert event.data["parts"] == [{"method": "cash", "currency": "USD", "amount": "350.00"}]
    assert [row["amount"] for row in event.data["allocations"]] == ["50.00", "300.00"]


@pytest.mark.django_db
def test_a_part_payment_leaves_the_term_registered_until_the_rest_is_collected(
    registrar: User,
    accountant: User,
    registered: Enrollment,
    first_term: Term,
) -> None:
    first = issue(registrar, registered, first_term, amount=Decimal("80.00"))
    collect(accountant, first)

    assert paid(registered)[:2] == [
        ("registration", 1, Decimal("50.00")),
        ("tuition", 1, Decimal("30.00")),
    ]
    assert payment_status(registered, first_term) == "registered"

    rest = issue(registrar, registered, first_term, attempt_key="permit-attempt-key-0009")
    receipt = collect(accountant, rest, attempt_key=OTHER_KEY)

    assert (receipt.number, receipt.total) == (2, Decimal("270.00"))
    assert payment_status(registered, first_term) == "fully_registered"


@pytest.mark.django_db
def test_the_finance_manager_collects_in_any_department(
    finance_manager: User, permit: Permit
) -> None:
    assert collect(finance_manager, permit).received_by == finance_manager


@pytest.mark.django_db
def test_the_same_key_again_answers_with_the_same_receipt_and_takes_nothing_more(
    accountant: User, permit: Permit
) -> None:
    first = collect(accountant, permit)
    again = collect(accountant, permit)

    assert again.pk == first.pk
    assert (Receipt.objects.count(), MoneyMovement.objects.count()) == (1, 1)
    assert Charge.objects.get(fee_type="tuition", term__half=1).paid == Decimal("300.00")
    assert AuditEvent.objects.filter(action="payments.collect").count() == 1


@pytest.mark.django_db
def test_the_same_key_with_other_parts_is_refused(accountant: User, permit: Permit) -> None:
    collect(accountant, permit)

    with pytest.raises(Conflict) as refusal:
        collect(accountant, permit, parts=cash("349.00"))

    assert refusal.value.code == "ATTEMPT_KEY_REUSED"


@pytest.mark.django_db
def test_a_collected_permit_is_not_collected_again_and_names_its_receipt(
    accountant: User, finance_manager: User, permit: Permit
) -> None:
    receipt = collect(accountant, permit)

    with pytest.raises(Conflict) as refusal:
        collect(finance_manager, permit, attempt_key=OTHER_KEY)

    assert refusal.value.code == "PERMIT_COLLECTED"
    assert refusal.value.state == {"receipt_id": receipt.pk, "receipt_number": receipt.number}
    assert (Receipt.objects.count(), MoneyMovement.objects.count()) == (1, 1)


@pytest.mark.django_db
def test_an_accountant_does_not_collect_outside_own_departments(
    ba_accountant: User, permit: Permit
) -> None:
    with pytest.raises(InvalidState) as refusal:
        collect(ba_accountant, permit)

    assert refusal.value.code == "PERMIT_NOT_FOUND"
    nothing_written(permit)


@pytest.mark.django_db
@pytest.mark.parametrize("who", ["registrar", "keeper"])
def test_the_registry_and_the_cash_keeper_do_not_collect(
    who: str, permit: Permit, request: pytest.FixtureRequest
) -> None:
    with pytest.raises(NotAllowed) as refusal:
        collect(request.getfixturevalue(who), permit)

    assert refusal.value.code == "ROLE_REQUIRED"
    nothing_written(permit)


@pytest.mark.django_db
def test_an_answer_is_not_repeated_to_someone_moved_to_another_department(
    accountant: User, permit: Permit, assign: Assign, business_department: Department
) -> None:
    collect(accountant, permit)
    RoleAssignment.objects.filter(user=accountant).update(
        revoked_at=timezone.now(), revoke_reason="نُقل إلى قسم آخر"
    )
    assign(accountant, Role.ACCOUNTANT, business_department)

    with pytest.raises(InvalidState) as refusal:
        collect(accountant, permit)

    assert refusal.value.code == "PERMIT_NOT_FOUND"


@pytest.mark.django_db
def test_a_cancelled_permit_is_not_collected(
    registrar: User, accountant: User, permit: Permit
) -> None:
    permits.cancel_permit(actor=registrar, permit_id=permit.pk, reason="مبلغ خاطئ")

    with pytest.raises(InvalidState) as refusal:
        collect(accountant, permit)

    assert refusal.value.code == "PERMIT_CANCELLED"
    assert not Receipt.objects.exists()


@pytest.mark.django_db
def test_a_permit_past_its_last_day_is_not_collected(
    accountant: User, permit: Permit, monkeypatch: pytest.MonkeyPatch
) -> None:
    after = permit.expires_on + timedelta(days=1)
    monkeypatch.setattr(timezone, "localdate", lambda *args, **kwargs: after)

    with pytest.raises(InvalidState) as refusal:
        collect(accountant, permit)

    assert refusal.value.code == "PERMIT_EXPIRED"
    nothing_written(permit)


@pytest.mark.django_db
def test_a_permit_is_collected_on_its_last_day(
    registrar: User, accountant: User, registered: Enrollment, first_term: Term
) -> None:
    today = timezone.localdate()
    permit = issue(registrar, registered, first_term, expires_on=today)

    assert collect(accountant, permit).business_date == today


@pytest.mark.django_db
def test_nothing_is_collected_in_a_closed_year(
    accountant: User, permit: Permit, first_term: Term
) -> None:
    close_directly(first_term.year_id)

    with pytest.raises(InvalidState) as refusal:
        collect(accountant, permit)

    assert refusal.value.code == "YEAR_CLOSED"
    nothing_written(permit)


@pytest.mark.django_db
@pytest.mark.parametrize(
    ("parts", "code"),
    [
        ([], "PARTS_REQUIRED"),
        ([services.Part("cheque", "USD", Decimal("350.00"))], "METHOD_NOT_AVAILABLE"),
        ([services.Part("cash", "USD", Decimal("0.00"))], "PART_INVALID"),
        ([services.Part("cash", "USD", Decimal("350.001"))], "PART_INVALID"),
        (
            [
                services.Part("cash", "USD", Decimal("300.00")),
                services.Part("cash", "usd", Decimal("50.00")),
            ],
            "PART_REPEATED",
        ),
        ([services.Part("cash", "USD", Decimal("349.99"))], "TOTAL_MISMATCH"),
    ],
)
def test_what_was_taken_must_pay_the_permit_whole_in_cash(
    accountant: User, permit: Permit, parts: list[services.Part], code: str
) -> None:
    with pytest.raises(InvalidInput) as refusal:
        collect(accountant, permit, parts=parts)

    assert refusal.value.code == code
    nothing_written(permit)


@pytest.mark.django_db
def test_a_mismatch_names_what_the_permit_expects(accountant: User, permit: Permit) -> None:
    with pytest.raises(InvalidInput) as refusal:
        collect(accountant, permit, parts=cash("300.00"))

    assert refusal.value.state == {"expected": "350.00", "given": "300.00"}


@pytest.mark.django_db
def test_currency_is_read_in_capitals(accountant: User, permit: Permit) -> None:
    receipt = collect(accountant, permit, parts=cash("350.00", " usd "))

    assert ReceiptPart.objects.get(receipt=receipt).currency_id == "USD"


@pytest.mark.django_db
def test_cash_is_collected_in_a_box_opened_the_day_before_and_dated_the_day_it_is_taken(
    accountant: User, keeper: User, permit: Permit, box: CashSession
) -> None:
    treasury.close_session(actor=keeper, session_id=box.pk, counts=counts())
    held = opened_ago(keeper, {"SDG": "0.00", "USD": "0.00"}, hours=23)

    receipt = collect(accountant, permit)

    assert (receipt.session, receipt.business_date) == (held, timezone.localdate())
    assert set(
        MoneyMovement.objects.filter(session=held).values_list("business_date", flat=True)
    ) == {timezone.localdate()}


@pytest.mark.django_db
def test_nothing_is_collected_in_a_box_past_its_24_hours(
    accountant: User, keeper: User, permit: Permit, box: CashSession
) -> None:
    treasury.close_session(actor=keeper, session_id=box.pk, counts=counts())
    held = opened_ago(keeper, {"SDG": "0.00", "USD": "0.00"}, hours=24, minutes=1)

    with pytest.raises(InvalidState) as refusal:
        collect(accountant, permit)

    assert refusal.value.code == "NO_OPEN_SESSION"
    assert refusal.value.state == {"session_id": held.pk, "ran_out": True}
    nothing_written(permit)


@pytest.mark.django_db
def test_nothing_is_collected_while_the_box_is_not_open(
    accountant: User, keeper: User, permit: Permit, box: CashSession
) -> None:
    treasury.close_session(actor=keeper, session_id=box.pk, counts=counts())

    with pytest.raises(InvalidState) as refusal:
        collect(accountant, permit)

    assert refusal.value.code == "NO_OPEN_SESSION"
    nothing_written(permit)
    assert not DocumentCounter.objects.filter(document_type="receipt").exists()


@pytest.mark.django_db
def test_a_charge_that_changed_after_the_permit_stops_the_collection(
    accountant: User, permit: Permit
) -> None:
    pay(accountant, Charge.objects.filter(fee_type="tuition", term__half=1), "100.00")

    with pytest.raises(InvalidState) as refusal:
        collect(accountant, permit)

    assert refusal.value.code == "CHARGE_CHANGED"
    assert refusal.value.state["remaining"] == "200.00"
    permit.refresh_from_db()
    # The one receipt is the one that paid the 100, not the permit's.
    assert (permit.status, Receipt.objects.filter(permit=permit).count()) == ("issued", 0)
    assert Charge.objects.get(fee_type="registration", term__half=1).paid == Decimal("0.00")


@pytest.mark.django_db
def test_receipts_are_numbered_without_gaps(
    registrar: User, accountant: User, registered: Enrollment, first_term: Term
) -> None:
    first = issue(registrar, registered, first_term, amount=Decimal("50.00"))
    with pytest.raises(InvalidInput):
        collect(accountant, first, parts=cash("49.00"))
    collect(accountant, first)
    rest = issue(registrar, registered, first_term, attempt_key="permit-attempt-key-0009")
    collect(accountant, rest, attempt_key=OTHER_KEY)

    assert list(Receipt.objects.order_by("number").values_list("number", flat=True)) == [1, 2]


# At once.


def _at_once(*attempts: Any) -> list[Any]:
    start = threading.Barrier(len(attempts))
    outcomes: list[Any] = []

    def run(attempt: Any) -> None:
        try:
            start.wait(timeout=10)
            outcomes.append(attempt().number)
        except DomainError as error:
            outcomes.append(error.code)
        finally:
            connection.close()

    threads = [threading.Thread(target=run, args=(attempt,)) for attempt in attempts]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=20)
    return outcomes


@pytest.mark.django_db(transaction=True)
def test_two_clerks_collecting_one_permit_at_once_post_one_receipt(
    accountant: User, finance_manager: User, permit: Permit
) -> None:
    outcomes = _at_once(
        lambda: collect(accountant, permit),
        lambda: collect(finance_manager, permit, attempt_key=OTHER_KEY),
    )

    assert sorted(outcomes, key=str) == [1, "PERMIT_COLLECTED"]
    assert (Receipt.objects.count(), Allocation.objects.count()) == (1, 2)
    assert MoneyMovement.objects.get().amount == Decimal("350.00")
    assert Charge.objects.get(fee_type="tuition", term__half=1).paid == Decimal("300.00")
    assert DocumentCounter.objects.get(document_type="receipt").last_number == 1


@pytest.mark.django_db(transaction=True)
def test_one_key_arriving_twice_at_the_same_moment_posts_one_receipt(
    accountant: User, permit: Permit
) -> None:
    outcomes = _at_once(lambda: collect(accountant, permit), lambda: collect(accountant, permit))

    assert outcomes == [1, 1]
    assert (Receipt.objects.count(), MoneyMovement.objects.count()) == (1, 1)
    assert AuditEvent.objects.filter(action="payments.collect").count() == 1


@pytest.mark.django_db(transaction=True)
def test_collecting_and_cancelling_one_permit_at_once_leave_it_one_or_the_other(
    accountant: User, registrar: User, permit: Permit
) -> None:
    def cancel() -> Permit:
        return permits.cancel_permit(actor=registrar, permit_id=permit.pk, reason="مبلغ خاطئ")

    outcomes = _at_once(lambda: collect(accountant, permit), cancel)

    permit.refresh_from_db()
    if permit.status == "collected":
        assert sorted(outcomes, key=str) == [1, "PERMIT_NOT_OPEN"]
        assert Receipt.objects.count() == 1
    else:
        assert permit.status == "cancelled"
        assert sorted(outcomes, key=str) == [permit.number, "PERMIT_CANCELLED"]
        assert not Receipt.objects.exists()
        assert not MoneyMovement.objects.exists()


@pytest.mark.django_db
def test_the_books_agree_after_a_day_of_collecting(
    registrar: User,
    accountant: User,
    finance_manager: User,
    registered: Enrollment,
    first_term: Term,
    second_term: Term,
) -> None:
    """The fixed checks of the design: allocations, charges and the ledger tell one story."""
    collect(accountant, issue(registrar, registered, first_term, amount=Decimal("80.00")))
    collect(
        finance_manager,
        issue(registrar, registered, first_term, attempt_key="permit-attempt-key-0009"),
        attempt_key=OTHER_KEY,
    )
    fees.register_for_term(
        actor=registrar, enrollment_id=registered.pk, term_id=second_term.pk, semester_no=2
    )
    refused = issue(registrar, registered, second_term, attempt_key="permit-attempt-key-0010")
    with pytest.raises(InvalidInput):
        collect(accountant, refused, parts=cash("1.00"), attempt_key="receipt-attempt-key-0003")

    receipts = sum((receipt.total for receipt in Receipt.objects.all()), Decimal("0.00"))
    allocated = sum((row.amount for row in Allocation.objects.all()), Decimal("0.00"))
    taken = sum(
        (row.amount for row in MoneyMovement.objects.filter(document_type="payments.receipt")),
        Decimal("0.00"),
    )
    assert receipts == allocated == taken == Decimal("350.00")
    for charge in Charge.objects.all():
        settled = sum(
            (row.amount for row in Allocation.objects.filter(charge=charge)), Decimal("0.00")
        )
        assert charge.paid == settled
    assert payment_status(registered, first_term) == "fully_registered"
    assert payment_status(registered, second_term) == "unregistered"


@pytest.mark.django_db(transaction=True)
def test_collecting_beside_a_cancellation_waits_its_turn_instead_of_deadlocking(
    accountant: User, registrar: User, permit: Permit, registered: Enrollment
) -> None:
    """Both take the enrollment, then the permit. Taken the other way round they deadlock:
    collecting would hold the permit while its receipt waits on the enrollment, and the
    cancellation would hold the enrollment while it waits on the permit."""
    holding = threading.Event()
    outcomes: list[str] = []

    def cancel_slowly() -> None:
        try:
            with transaction.atomic():
                Enrollment.objects.select_for_update().get(pk=registered.pk)
                holding.set()
                time.sleep(0.5)
                permits.cancel_permit(actor=registrar, permit_id=permit.pk, reason="مبلغ خاطئ")
            outcomes.append("cancelled")
        except Exception as error:
            outcomes.append(type(error).__name__)
        finally:
            connection.close()

    def take() -> None:
        try:
            holding.wait(timeout=10)
            collect(accountant, permit)
            outcomes.append("collected")
        except DomainError as error:
            outcomes.append(error.code)
        except Exception as error:
            outcomes.append(type(error).__name__)
        finally:
            connection.close()

    threads = [threading.Thread(target=cancel_slowly), threading.Thread(target=take)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=20)

    assert outcomes == ["cancelled", "PERMIT_CANCELLED"]
    assert not Receipt.objects.exists()
