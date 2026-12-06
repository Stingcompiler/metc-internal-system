"""The plan's money examples, at the plan's own numbers.

Other tests hold the same rules on the fixtures' round permit of 350. These take the
figures of the acceptance table (plan §13) and of §3 as they are written, so that the
sheet the finance office works by hand and the tests say the same thing.
"""

from decimal import Decimal

import pytest

from apps.college.models import Term
from apps.expenses.models import ExpenseRequest, ExpenseVoucher
from apps.fees import services as fees
from apps.fees.models import Charge
from apps.identity.models import User
from apps.kernel.errors import InvalidInput
from apps.payments import services
from apps.payments.models import Allocation, Receipt, ReceiptChange, ReceiptPart
from apps.payments.tests.conftest import OTHER_KEY, collect
from apps.payments.tests.test_collect_by_transfer import (  # noqa: F401 - fixtures
    dollars,
    pounds,
    transfer,
)
from apps.payments.tests.test_collect_other_currency import (  # noqa: F401 - fixtures
    cash,
    checked,
    nothing_written,
    rate,
    receipt_movements,
    stocked,
)
from apps.payments.tests.test_freeze import ahead, freeze, the_permit  # noqa: F401 - fixture
from apps.payments.tests.test_transfer import program_at, shares
from apps.payments.tests.test_transfer import transfer as move
from apps.permits.tests.conftest import issue, lines
from apps.students.models import Enrollment
from apps.treasury import services as treasury
from apps.treasury.models import BankAccount, CashSession, ExchangeRate

D = Decimal
ZERO = D("0.00")


@pytest.fixture
def in_pounds(registrar: User, enrollment: Enrollment, first_term: Term) -> Enrollment:
    """A student who pays in pounds, in their first term: 50,000 registration, 300,000 tuition."""
    fees.register_for_term(
        actor=registrar, enrollment_id=enrollment.pk, term_id=first_term.pk, semester_no=1
    )
    return enrollment


def allocated(receipt: Receipt) -> list[tuple[int, str, Decimal]]:
    """Each allocation as (term half, fee type, amount), in the order collected."""
    return [
        (row.charge.term.half, row.charge.fee_type, row.amount)
        for row in Allocation.objects.filter(receipt=receipt)
        .select_related("charge__term")
        .order_by("id")
    ]


# «إذن ١٠٠ ألف، منه ٤٠ ألف نقداً و٦٠ ألف عبر البنك»


@pytest.mark.django_db
def test_a_permit_of_100_000_is_paid_40_000_in_cash_and_60_000_through_the_bank(
    registrar: User,
    accountant: User,
    in_pounds: Enrollment,
    first_term: Term,
    pounds: BankAccount,  # noqa: F811
    box: CashSession,
) -> None:
    permit = issue(registrar, in_pounds, first_term, amount=D("100000.00"))
    assert lines(permit) == [("registration", D("50000.00")), ("tuition", D("50000.00"))]

    def through_the_bank(amount: str) -> services.Part:
        return services.Part("bank", "SDG", D(amount), pounds.pk, "FT-2612-0040")

    # A piastre short of the permit is refused whole: no receipt, no movement, nothing paid.
    with pytest.raises(InvalidInput) as refusal:
        collect(accountant, permit, parts=[cash("40000.00", "SDG"), through_the_bank("59999.99")])
    assert refusal.value.code == "TOTAL_MISMATCH"
    assert refusal.value.state == {"expected": "100000.00", "given": "99999.99"}
    nothing_written(permit)

    receipt = collect(
        accountant,
        permit,
        parts=[cash("40000.00", "SDG"), through_the_bank("60000.00")],
        attempt_key=OTHER_KEY,
    )
    checked()

    assert (receipt.currency_id, receipt.total, receipt.credited) == ("SDG", D("100000.00"), ZERO)
    assert sorted(
        (part.method, part.amount, part.bank_account_id) for part in receipt.parts.all()
    ) == [("bank", D("60000.00"), pounds.pk), ("cash", D("40000.00"), None)]
    assert sorted(receipt_movements(receipt)) == [
        ("bank", "in", "SDG", D("60000.00")),
        ("cash", "in", "SDG", D("40000.00")),
    ]
    assert allocated(receipt) == [
        (1, "registration", D("50000.00")),
        (1, "tuition", D("50000.00")),
    ]
    assert treasury.cash_on_hand(box, "SDG") == D("40000.00")
    assert treasury.bank_balance(pounds) == D("61000.00")  # it held 1,000 before


# «إذنه ٥٥٠ دولاراً، يدفع ٣٠٠ دولار نقداً والباقي بالجنيه بسعر معتمد ٢٬٥٠٠»


@pytest.mark.django_db
def test_a_permit_of_550_dollars_is_paid_300_dollars_and_625_000_pounds_on_one_receipt(
    registrar: User,
    accountant: User,
    registered: Enrollment,
    first_term: Term,
    rate: ExchangeRate,  # noqa: F811
    box: CashSession,
) -> None:
    permit = issue(registrar, registered, first_term, advance=True, amount=D("550.00"))
    assert (permit.currency_id, permit.total) == ("USD", D("550.00"))

    receipt = collect(
        accountant,
        permit,
        parts=[cash("300.00", "USD"), cash("625000.00", "SDG")],
        rate_id=rate.pk,
    )
    checked()

    assert Receipt.objects.count() == 1
    assert (receipt.currency_id, receipt.total, receipt.credited) == ("USD", D("550.00"), ZERO)
    assert {
        part.currency_id: (part.amount, part.rate_value, part.equivalent)
        for part in ReceiptPart.objects.filter(receipt=receipt)
    } == {
        "USD": (D("300.00"), None, None),
        "SDG": (D("625000.00"), D("2500"), D("250.00")),
    }
    assert not ReceiptChange.objects.exists()
    assert allocated(receipt) == [
        (1, "registration", D("50.00")),
        (1, "tuition", D("300.00")),
        (2, "registration", D("50.00")),
        (2, "tuition", D("150.00")),
    ]
    # The statement and what is still owed stay in dollars: 150 of the second term's tuition.
    assert {charge.currency_id for charge in Charge.objects.filter(enrollment=registered)} == {
        "USD"
    }
    assert fees.owed(registered) == D("150.00")
    assert receipt_movements(receipt) == [
        ("cash", "in", "USD", D("300.00")),
        ("cash", "in", "SDG", D("625000.00")),
    ]


# «إذن ٩٨٬٠٠٠ جنيه يُسدد بـ٤٠ دولاراً نقداً بسعر ٢٬٥٠٠»


@pytest.mark.django_db
def test_a_permit_of_98_000_pounds_paid_with_40_dollars_hands_back_2_000_pounds(
    registrar: User,
    accountant: User,
    in_pounds: Enrollment,
    first_term: Term,
    rate: ExchangeRate,  # noqa: F811
    stocked: CashSession,  # noqa: F811
) -> None:
    permit = issue(registrar, in_pounds, first_term, amount=D("98000.00"))
    assert lines(permit) == [("registration", D("50000.00")), ("tuition", D("48000.00"))]

    receipt = collect(accountant, permit, parts=[cash("40.00", "USD")], rate_id=rate.pk)
    checked()

    assert (receipt.currency_id, receipt.total, receipt.credited) == ("SDG", D("98000.00"), ZERO)
    part = ReceiptPart.objects.get(receipt=receipt)
    assert (part.currency_id, part.amount, part.rate_value, part.equivalent) == (
        "USD",
        D("40.00"),
        D("2500"),
        D("100000.00"),
    )
    change = ReceiptChange.objects.get(receipt=receipt)
    assert (change.currency_id, change.amount, change.equivalent) == (
        "SDG",
        D("2000.00"),
        D("2000.00"),
    )
    # 40 dollars in and 2,000 pounds out, on the same receipt.
    assert receipt_movements(receipt) == [
        ("cash", "in", "USD", D("40.00")),
        ("cash", "out", "SDG", D("2000.00")),
    ]
    assert treasury.cash_on_hand(stocked, "USD") == D("40.00")
    assert treasury.cash_on_hand(stocked, "SDG") == D("198000.00")
    # The college's expense is zero, and nothing is kept for the student.
    assert not ExpenseRequest.objects.exists()
    assert not ExpenseVoucher.objects.exists()
    assert fees.credit_balance(in_pounds) == 0


@pytest.mark.django_db
def test_the_same_40_dollars_by_transfer_leave_2_000_credit_taken_from_the_next_permit_once(
    registrar: User,
    accountant: User,
    in_pounds: Enrollment,
    first_term: Term,
    rate: ExchangeRate,  # noqa: F811
    dollars: BankAccount,  # noqa: F811
) -> None:
    permit = issue(registrar, in_pounds, first_term, amount=D("98000.00"))

    receipt = collect(accountant, permit, parts=[transfer(dollars, "40.00")], rate_id=rate.pk)
    checked()

    assert (receipt.total, receipt.credited) == (D("98000.00"), D("2000.00"))
    assert not ReceiptChange.objects.exists()
    assert receipt_movements(receipt) == [("bank", "in", "USD", D("40.00"))]
    assert fees.credit_balance(in_pounds) == D("2000.00")

    # 252,000 of tuition is left; the next permit asks for it less the 2,000, and spends them.
    following = issue(registrar, in_pounds, first_term, attempt_key="permit-attempt-key-0003")
    assert following.total == D("250000.00")
    assert fees.credit_balance(in_pounds) == 0
    assert Charge.objects.get(enrollment=in_pounds, term=first_term, fee_type="tuition").paid == D(
        "50000.00"
    )


# «تحويل داخلي لطالب دفع ٢٠٠ من دراسة فصل قيمتها ٣٠٠»


@pytest.fixture
def paid_200_of_tuition(
    registrar: User, accountant: User, registered: Enrollment, first_term: Term, box: CashSession
) -> Enrollment:
    """The term's registration of 50 and 200 of its 300 tuition, paid."""
    collect(accountant, issue(registrar, registered, first_term, amount=D("250.00")))
    return registered


@pytest.mark.django_db
def test_moved_to_a_term_of_400_the_student_owes_200(
    registrar: User, chief: User, paid_200_of_tuition: Enrollment, first_term: Term
) -> None:
    dearer = program_at(
        paid_200_of_tuition.program.department, paid_200_of_tuition, chief, "800.00"
    )

    moved = move(registrar, paid_200_of_tuition, dearer, first_term)
    checked()

    # (half, fee type, net, paid, relief)
    assert shares(moved)[:2] == [
        (1, "registration", D("50.00"), D("50.00"), ZERO),
        (1, "tuition", D("400.00"), D("200.00"), ZERO),
    ]
    assert fees.credit_balance(moved) == 0
    assert issue(registrar, moved, first_term, attempt_key=OTHER_KEY).total == D("200.00")


@pytest.mark.django_db
def test_moved_to_a_term_of_150_the_student_is_50_ahead(
    registrar: User, chief: User, paid_200_of_tuition: Enrollment, first_term: Term
) -> None:
    cheaper = program_at(
        paid_200_of_tuition.program.department, paid_200_of_tuition, chief, "300.00"
    )

    moved = move(registrar, paid_200_of_tuition, cheaper, first_term)
    checked()

    # The term is paid whole, and the 50 over is counted once: it pays the second term's
    # registration, which was raised with the first, and no credit is left idle.
    assert shares(moved) == [
        (1, "registration", D("50.00"), D("50.00"), ZERO),
        (1, "tuition", D("150.00"), D("150.00"), ZERO),
        (2, "registration", D("50.00"), D("50.00"), ZERO),
        (2, "tuition", D("150.00"), ZERO, ZERO),
    ]
    assert fees.credit_balance(moved) == 0
    assert sum(row[3] for row in shares(moved)) == D("250.00")


# «الدراسة المدفوعة لا تعود رصيداً»


@pytest.mark.django_db
def test_tuition_paid_before_a_freeze_does_not_come_back_as_credit(
    registrar: User,
    accountant: User,
    registered: Enrollment,
    ahead: Term,  # noqa: F811
    box: CashSession,
) -> None:
    collect(accountant, issue(registrar, registered, ahead), attempt_key="paid-ahead-key-01")

    decision = freeze(registrar, registered, ahead)
    collect(accountant, the_permit(decision), attempt_key="paid-ahead-key-02")

    registered.refresh_from_db()
    assert registered.admin_status == "frozen"
    assert Charge.objects.get(enrollment=registered, term=ahead, fee_type="tuition").paid == D(
        "300.00"
    )
    assert fees.credit_balance(registered) == 0
