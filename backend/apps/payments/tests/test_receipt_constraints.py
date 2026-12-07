"""What the database refuses on its own about receipts.

Each receipt here is written straight to the tables, as a faulty command
would, to show the database keeps the rule without the application's help.
"""

from collections.abc import Callable
from datetime import timedelta
from decimal import Decimal
from typing import Any

import pytest
from django.db import DataError, IntegrityError, connection, transaction
from django.db.models import F
from django.utils import timezone

from apps.college.models import AcademicYear, Program, Term
from apps.fees import services as fees
from apps.fees.models import Charge, CreditEntry
from apps.identity.models import User
from apps.payments.models import Allocation, Receipt, ReceiptChange, ReceiptPart
from apps.payments.tests.conftest import collect
from apps.permits.models import Permit
from apps.permits.tests.conftest import issue
from apps.students.models import Enrollment
from apps.students.tests.conftest import admit, certificate
from apps.treasury.models import BankAccount, CashSession, ExchangeRate, MoneyMovement
from apps.treasury.tests.conftest import open_today

pytestmark = pytest.mark.usefixtures("box")


def refused(action: Callable[[], Any]) -> bool:
    """True when the database refuses the action, its end-of-transaction checks included."""
    try:
        with transaction.atomic():
            action()
            with connection.cursor() as cursor:
                cursor.execute("SET CONSTRAINTS ALL IMMEDIATE")
                cursor.execute("SET CONSTRAINTS ALL DEFERRED")
    except (IntegrityError, DataError):
        return True
    return False


def write(
    permit: Permit,
    actor: User,
    *,
    receipt: dict[str, Any] | None = None,
    parts: list[dict[str, Any]] | None = None,
    allocations: list[tuple[Charge, str]] | None = None,
    collected: bool = True,
) -> Receipt:
    """A receipt for the whole permit, as collecting writes it, with any of it changed."""
    if collected:
        Permit.objects.filter(pk=permit.pk).update(status="collected")
    values: dict[str, Any] = {
        "number": 1,
        "permit": permit,
        "enrollment_id": permit.enrollment_id,
        "currency_id": permit.currency_id,
        "total": permit.total,
        "business_date": timezone.localdate(),
        "received_by": actor,
    }
    box = CashSession.objects.filter(status=CashSession.Status.OPEN).first()
    written = Receipt.objects.create(**{"session": box, **values, **(receipt or {})})
    for part in parts if parts is not None else [{}]:
        taken = ReceiptPart.objects.create(
            **{
                "receipt": written,
                "method": "cash",
                "currency_id": permit.currency_id,
                "amount": permit.total,
                **part,
            }
        )
        if taken.method == "cash":
            # Its cash is in the box, as collecting writes it: the ledger says what the part says.
            MoneyMovement.objects.create(
                document_type="payments.receipt",
                document_id=written.pk,
                account_kind="cash",
                session=box,
                currency_id=taken.currency_id,
                direction="in",
                amount=taken.amount,
                business_date=written.business_date,
                created_by=actor,
            )
    lines = [(line.charge, str(line.amount)) for line in permit.lines.order_by("id")]
    for charge, amount in allocations if allocations is not None else lines:
        Allocation.objects.create(receipt=written, charge=charge, amount=amount)
        # What it allocates is what the charge has paid, as collecting writes it.
        Charge.objects.filter(pk=charge.pk).update(paid=F("paid") + Decimal(amount))
    return written


@pytest.mark.django_db
def test_a_sound_receipt_written_directly_is_accepted(accountant: User, permit: Permit) -> None:
    assert not refused(lambda: write(permit, accountant))


@pytest.mark.django_db
@pytest.mark.parametrize(
    "receipt",
    [{"total": Decimal("349.00")}, {"currency_id": "SDG"}],
)
def test_a_receipt_says_what_its_permit_says(
    accountant: User, permit: Permit, receipt: dict[str, Any]
) -> None:
    # Parts and allocations follow the changed total, so only the permit rule is broken.
    total = receipt.get("total", permit.total)
    currency = receipt.get("currency_id", permit.currency_id)
    charge = permit.lines.order_by("id").first()
    assert charge is not None

    def faulty() -> Receipt:
        return write(
            permit,
            accountant,
            receipt=receipt,
            parts=[{"currency_id": currency, "amount": total}],
            allocations=[(charge.charge, str(total))],
        )

    assert refused(faulty)


@pytest.mark.django_db
def test_a_receipt_names_its_permits_student(
    accountant: User,
    registrar: User,
    permit: Permit,
    program: Program,
    year: AcademicYear,
    first_term: Term,
) -> None:
    # Another student in dollars, owing the same: the receipt settles that student's
    # own charges, so only naming the wrong student is at fault.
    other = admit(
        registrar,
        program,
        year,
        id_document_no="P7700002",
        name_ar="سارة عمر حسن",
        name_en="Sara Omar Hassan",
        prior_certificate_type_id=certificate("foreign").pk,
    ).enrollments.get()
    fees.register_for_term(
        actor=registrar, enrollment_id=other.pk, term_id=first_term.pk, semester_no=1
    )
    theirs = [
        (charge, str(charge.net))
        for charge in Charge.objects.filter(enrollment=other, term=first_term).order_by("id")
    ]

    assert refused(
        lambda: write(permit, accountant, receipt={"enrollment_id": other.pk}, allocations=theirs)
    )


@pytest.mark.django_db
def test_a_receipt_is_posted_only_against_a_permit_marked_collected(
    accountant: User, permit: Permit
) -> None:
    assert refused(lambda: write(permit, accountant, collected=False))


@pytest.mark.django_db
@pytest.mark.parametrize(
    "parts",
    [
        [{"amount": Decimal("349.00")}],
        [{"amount": Decimal("300.00")}, {"currency_id": "SDG", "amount": Decimal("50.00")}],
        [],
    ],
)
def test_the_parts_of_a_receipt_add_up_to_its_total(
    accountant: User, permit: Permit, parts: list[dict[str, Any]]
) -> None:
    assert refused(lambda: write(permit, accountant, parts=parts))


@pytest.mark.django_db
def test_the_allocations_of_a_receipt_add_up_to_its_total(accountant: User, permit: Permit) -> None:
    first = permit.lines.order_by("id").first()
    assert first is not None

    assert refused(lambda: write(permit, accountant, allocations=[(first.charge, "50.00")]))
    assert refused(lambda: write(permit, accountant, allocations=[]))


@pytest.mark.django_db
def test_a_receipt_settles_only_its_own_students_charges(
    accountant: User, permit: Permit, enrollment: Enrollment, registrar: User, first_term: Any
) -> None:
    fees.register_for_term(
        actor=registrar, enrollment_id=enrollment.pk, term_id=first_term.pk, semester_no=1
    )
    stranger = Charge.objects.filter(enrollment=enrollment).first()
    assert stranger is not None

    assert refused(lambda: write(permit, accountant, allocations=[(stranger, str(permit.total))]))


@pytest.mark.django_db
@pytest.mark.parametrize(
    "part",
    [{"method": "bank"}, {"amount": Decimal("0.00")}, {"amount": Decimal("-350.00")}],
)
def test_a_part_is_a_real_amount_by_a_known_method(
    accountant: User, permit: Permit, part: dict[str, Any]
) -> None:
    assert refused(lambda: write(permit, accountant, parts=[part]))


@pytest.mark.django_db
def test_an_allocation_is_a_real_amount_once_per_charge(accountant: User, permit: Permit) -> None:
    registration, tuition = (line.charge for line in permit.lines.order_by("id"))

    assert refused(
        lambda: write(
            permit,
            accountant,
            allocations=[(registration, "50.00"), (tuition, "300.00"), (tuition, "0.00")],
        )
    )
    assert refused(
        lambda: write(
            permit,
            accountant,
            allocations=[(registration, "50.00"), (tuition, "150.00"), (tuition, "150.00")],
        )
    )


@pytest.mark.django_db
def test_a_permit_has_one_receipt(accountant: User, permit: Permit) -> None:
    write(permit, accountant)

    assert refused(lambda: write(permit, accountant, receipt={"number": 2}))


@pytest.mark.django_db
def test_receipt_numbers_are_unique(
    accountant: User, registrar: User, registered: Enrollment, first_term: Any
) -> None:
    first = issue(registrar, registered, first_term, amount=Decimal("50.00"))
    collect(accountant, first)
    rest = issue(registrar, registered, first_term, attempt_key="permit-attempt-key-0009")

    assert refused(lambda: write(rest, accountant, receipt={"number": 1}))
    assert not refused(lambda: write(rest, accountant, receipt={"number": 2}))


@pytest.mark.django_db
@pytest.mark.parametrize(
    "change",
    [
        lambda receipt: Receipt.objects.filter(pk=receipt.pk).update(total=Decimal("1.00")),
        lambda receipt: Receipt.objects.filter(pk=receipt.pk).update(number=99),
        lambda receipt: Receipt.objects.filter(pk=receipt.pk).delete(),
        lambda receipt: ReceiptPart.objects.filter(receipt=receipt).update(amount=Decimal("1.00")),
        lambda receipt: ReceiptPart.objects.filter(receipt=receipt).delete(),
        lambda receipt: Allocation.objects.filter(receipt=receipt).update(amount=Decimal("1.00")),
        lambda receipt: Allocation.objects.filter(receipt=receipt).delete(),
    ],
)
def test_a_posted_receipt_is_never_changed_or_removed(
    accountant: User, permit: Permit, change: Callable[[Receipt], Any]
) -> None:
    receipt = collect(accountant, permit)
    # Run the receipt's own end-of-transaction checks now, so they cannot refuse the change
    # in place of the rule under test.
    with connection.cursor() as cursor:
        cursor.execute("SET CONSTRAINTS ALL IMMEDIATE")
        cursor.execute("SET CONSTRAINTS ALL DEFERRED")

    assert refused(lambda: change(receipt))
    assert Receipt.objects.get().total == Decimal("350.00")


# Transfers, and what a transfer brought over the permit.


def _account(actor: User, currency: str = "USD", number: str = "7001") -> BankAccount:
    return BankAccount.objects.create(
        bank_name="بنك الخرطوم",
        account_name=f"حساب {currency}",
        account_no=number,
        currency_id=currency,
        opening_date=timezone.localdate(),
        opened_by=actor,
    )


def _into(account: BankAccount, receipt: Receipt, amount: str, actor: User) -> None:
    MoneyMovement.objects.create(
        document_type="payments.receipt",
        document_id=receipt.pk,
        account_kind="bank",
        bank_account=account,
        currency_id=account.currency_id,
        direction="in",
        amount=Decimal(amount),
        business_date=timezone.localdate(),
        created_by=actor,
    )


def by_transfer(
    permit: Permit,
    actor: User,
    *,
    amount: str = "400.00",
    credited: str = "50.00",
    credit: dict[str, Any] | None = None,
    part: dict[str, Any] | None = None,
    moved: list[str] | None = None,
    account: BankAccount | None = None,
    changes: dict[str, Any] | None = None,
) -> Receipt:
    """A receipt paid by one transfer of 400 that credited 50, as collecting writes it."""
    account = account or _account(actor)
    row = None
    if Decimal(credited) > 0 or credit is not None:
        row = CreditEntry.objects.create(
            **{
                "enrollment_id": permit.enrollment_id,
                "currency_id": permit.currency_id,
                "amount": Decimal(credited),
                "source": "overpaid",
                "created_by": actor,
                **(credit or {}),
            }
        )
    receipt = write(
        permit,
        actor,
        receipt={"credited": Decimal(credited), "credit": row, **(changes or {})},
        parts=[
            {
                "method": "bank",
                "amount": Decimal(amount),
                "bank_account": account,
                "bank_reference": "FT-1",
                **(part or {}),
            }
        ],
    )
    for each in moved if moved is not None else [amount]:
        _into(account, receipt, each, actor)
    return receipt


@pytest.mark.django_db
@pytest.mark.parametrize(
    "paid", [{}, {"amount": "350.00", "credited": "0.00"}], ids=["over the permit", "exactly"]
)
def test_a_sound_transfer_receipt_written_directly_is_accepted(
    accountant: User, permit: Permit, paid: dict[str, Any]
) -> None:
    assert not refused(lambda: by_transfer(permit, accountant, **paid))


@pytest.mark.django_db
@pytest.mark.parametrize(
    "faulty",
    [
        {"credited": "40.00"},
        {"credit": {"amount": Decimal("40.00")}},
        {"credit": {"source": "paid_move"}},
        {"credit": {"currency_id": "SDG"}},
    ],
    ids=[
        "parts beyond total and credit",
        "credit row of another amount",
        "row of a move",
        "row in another currency",
    ],
)
def test_what_a_receipt_credited_is_its_own_row_of_credit(
    accountant: User, permit: Permit, faulty: dict[str, Any]
) -> None:
    assert refused(lambda: by_transfer(permit, accountant, **faulty))


@pytest.mark.django_db
@pytest.mark.parametrize(
    "faulty",
    [
        # The credit row is written but the receipt does not name it.
        {"changes": {"credit": None}},
        # Nothing credited, yet a row of credit named.
        {"amount": "350.00", "credited": "0.00", "credit": {"amount": Decimal("50.00")}},
    ],
    ids=["credited without naming its row", "a row named for nothing credited"],
)
def test_a_receipt_that_credited_names_its_row_and_one_that_did_not_names_none(
    accountant: User, permit: Permit, faulty: dict[str, Any]
) -> None:
    assert refused(lambda: by_transfer(permit, accountant, **faulty))


@pytest.mark.django_db
def test_only_a_transfer_is_credited(accountant: User, permit: Permit) -> None:
    def credited_cash() -> Receipt:
        row = CreditEntry.objects.create(
            enrollment_id=permit.enrollment_id,
            currency_id=permit.currency_id,
            amount=Decimal("50.00"),
            source="overpaid",
            created_by=accountant,
        )
        return write(
            permit,
            accountant,
            receipt={"credited": Decimal("50.00"), "credit": row},
            parts=[{"amount": Decimal("400.00")}],
        )

    assert refused(credited_cash)


@pytest.mark.django_db
@pytest.mark.parametrize(
    "moved",
    [[], ["350.00"], ["400.00", "400.00"]],
    ids=["not in the ledger", "in the ledger for less", "in the ledger twice"],
)
def test_a_transfer_is_in_the_ledger_once_for_what_it_brought(
    accountant: User, permit: Permit, moved: list[str]
) -> None:
    assert refused(lambda: by_transfer(permit, accountant, moved=moved))


@pytest.mark.django_db
def test_a_transfer_is_into_an_account_of_its_currency(accountant: User, permit: Permit) -> None:
    # The pounds account holds the transfer in the ledger in its own currency, so only the
    # part's currency is wrong.
    def into_pounds() -> Receipt:
        return by_transfer(permit, accountant, account=_account(accountant, "SDG", "7002"))

    assert refused(into_pounds)


@pytest.mark.django_db
@pytest.mark.parametrize(
    "faulty",
    [
        # The transfer is in the ledger as it was taken; only its reference is missing.
        {"part": {"bank_reference": ""}},
        # Cash for the permit exactly, naming an account and a reference.
        {"part": {"method": "cash"}, "amount": "350.00", "credited": "0.00", "moved": []},
    ],
    ids=["no reference", "cash naming an account"],
)
def test_a_transfer_names_its_reference_and_cash_names_no_account(
    accountant: User, permit: Permit, faulty: dict[str, Any]
) -> None:
    assert refused(lambda: by_transfer(permit, accountant, **faulty))


@pytest.mark.django_db
def test_a_receipt_has_no_bank_movement_beyond_its_transfers(
    accountant: User, permit: Permit
) -> None:
    def with_more() -> Receipt:
        receipt = by_transfer(permit, accountant)
        _into(_account(accountant, number="7009"), receipt, "10.00", accountant)
        return receipt

    assert refused(with_more)


@pytest.mark.django_db
def test_a_reference_is_taken_once_in_an_account(
    accountant: User, registrar: User, registered: Enrollment, first_term: Any
) -> None:
    first = issue(registrar, registered, first_term, amount=Decimal("50.00"))
    taken = by_transfer(first, accountant, amount="50.00", credited="0.00")
    account = taken.parts.get().bank_account
    assert account is not None
    rest = issue(registrar, registered, first_term, attempt_key="permit-attempt-key-0009")

    def again(reference: str) -> Receipt:
        return by_transfer(
            rest,
            accountant,
            amount=str(rest.total),
            credited="0.00",
            account=account,
            part={"bank_reference": reference},
            changes={"number": 2},
        )

    assert refused(lambda: again("FT-1"))
    assert not refused(lambda: again("FT-2"))


@pytest.mark.django_db
def test_credit_from_a_transfer_is_named_by_a_receipt(accountant: User, permit: Permit) -> None:
    def stray() -> CreditEntry:
        return CreditEntry.objects.create(
            enrollment_id=permit.enrollment_id,
            currency_id=permit.currency_id,
            amount=Decimal("50.00"),
            source="overpaid",
            created_by=accountant,
        )

    assert refused(stray)


# Money in the other currency, at the rate in force, and change handed back from the box.


def _rate(actor: User, value: str = "2500", *, ago: timedelta = timedelta(hours=1)) -> ExchangeRate:
    return ExchangeRate.objects.create(
        currency_id="USD",
        rate=Decimal(value),
        set_by=actor,
        effective_at=timezone.now() - ago,
    )


def in_pounds(
    permit: Permit,
    actor: User,
    rate: ExchangeRate,
    *,
    part: dict[str, Any] | None = None,
    dollars: dict[str, Any] | None = None,
) -> Receipt:
    """The 350 dollar permit paid 100 dollars and 625,000 pounds at 2,500, as collected."""
    return write(
        permit,
        actor,
        parts=[
            {"amount": Decimal("100.00"), **(dollars or {})},
            {
                "currency_id": "SDG",
                "amount": Decimal("625000.00"),
                "rate": rate,
                "rate_value": rate.rate,
                "equivalent": Decimal("250.00"),
                **(part or {}),
            },
        ],
    )


@pytest.fixture
def box(keeper: User) -> CashSession:
    """Today's box, opened with pounds in it: change is handed back out of what it holds."""
    return open_today(keeper, sdg="200000.00", why_sdg="عهدة الباقي")


def _out(receipt: Receipt, currency: str, amount: str, actor: User, box: CashSession) -> None:
    MoneyMovement.objects.create(
        document_type="payments.receipt",
        document_id=receipt.pk,
        account_kind="cash",
        session=box,
        currency_id=currency,
        direction="out",
        amount=Decimal(amount),
        business_date=timezone.localdate(),
        created_by=actor,
    )


def with_change(
    permit: Permit,
    actor: User,
    rate: ExchangeRate,
    box: CashSession,
    *,
    change: dict[str, Any] | None = None,
    out: list[tuple[str, str]] | None = None,
    parts: list[dict[str, Any]] | None = None,
) -> Receipt:
    """The 350 dollar permit paid 400 in cash, with 125,000 pounds handed back at 2,500."""
    receipt = write(permit, actor, parts=parts or [{"amount": Decimal("400.00")}])
    values: dict[str, Any] = {
        "receipt": receipt,
        "currency_id": "SDG",
        "amount": Decimal("125000.00"),
        "rate": rate,
        "rate_value": rate.rate,
        "equivalent": Decimal("50.00"),
        **(change or {}),
    }
    ReceiptChange.objects.create(**values)
    for currency, amount in (
        out if out is not None else [(values["currency_id"], str(values["amount"]))]
    ):
        _out(receipt, currency, amount, actor, box)
    return receipt


DOLLARS_BACK: dict[str, Any] = {
    "currency_id": "USD",
    "amount": Decimal("50.00"),
    "rate": None,
    "rate_value": None,
    "equivalent": Decimal("50.00"),
}


CHANGE_FAULTS: list[dict[str, Any]] = [
    {"change": {"rate_value": Decimal("2400")}},
    {"change": {**DOLLARS_BACK, "rate_value": Decimal("2500"), "rate": "same"}},
    {"change": {**DOLLARS_BACK, "amount": Decimal("49.00")}, "out": [("USD", "49.00")]},
    {"change": {"equivalent": Decimal("49.99")}},
]


@pytest.mark.django_db
def test_a_sound_receipt_in_two_currencies_written_directly_is_accepted(
    accountant: User, permit: Permit
) -> None:
    rate = _rate(accountant)
    assert not refused(lambda: in_pounds(permit, accountant, rate))


@pytest.mark.django_db
@pytest.mark.parametrize(
    "change", [{}, DOLLARS_BACK], ids=["in pounds at the rate", "in the receipt's currency"]
)
def test_a_sound_receipt_with_change_written_directly_is_accepted(
    accountant: User, permit: Permit, box: CashSession, change: dict[str, Any]
) -> None:
    rate = _rate(accountant)
    assert not refused(lambda: with_change(permit, accountant, rate, box, change=change))


@pytest.mark.django_db
@pytest.mark.parametrize(
    ("part", "dollars"),
    [
        # Worth what 2,400 says, and the dollars less so the parts still add up.
        (
            {"rate_value": Decimal("2400"), "equivalent": Decimal("260.42")},
            {"amount": Decimal("89.58")},
        ),
        ({"equivalent": Decimal("250.01")}, {"amount": Decimal("99.99")}),
        ({}, {"rate": "same", "rate_value": Decimal("2500"), "equivalent": Decimal("100.00")}),
    ],
    ids=["a value not the rate's", "worth a cent more", "a rate on the receipt's own currency"],
)
def test_a_part_is_worth_what_its_rate_says(
    accountant: User, permit: Permit, part: dict[str, Any], dollars: dict[str, Any]
) -> None:
    rate = _rate(accountant)
    if dollars.get("rate") == "same":
        dollars = {**dollars, "rate": rate}
    assert refused(lambda: in_pounds(permit, accountant, rate, part=part, dollars=dollars))


@pytest.mark.django_db
def test_a_part_is_valued_at_the_rate_in_force_when_posted(
    accountant: User, permit: Permit
) -> None:
    # The same value, approved again since: only which rate was in force is wrong.
    old = _rate(accountant, ago=timedelta(hours=2))
    _rate(accountant)
    early = _rate(accountant, ago=-timedelta(days=1))

    assert refused(lambda: in_pounds(permit, accountant, old))
    assert refused(lambda: in_pounds(permit, accountant, early))


@pytest.mark.django_db
@pytest.mark.parametrize(
    "faulty",
    CHANGE_FAULTS,
    ids=[
        "a value not the rate's",
        "a rate on the receipt's own currency",
        "own currency worth other than itself",
        "worth other than what was over",
    ],
)
def test_change_is_worth_what_was_over_at_its_rate(
    accountant: User, permit: Permit, box: CashSession, faulty: dict[str, Any]
) -> None:
    rate = _rate(accountant)
    change = faulty["change"]
    if change.get("rate") == "same":
        faulty = {**faulty, "change": {**change, "rate": rate}}
    assert refused(lambda: with_change(permit, accountant, rate, box, **faulty))


@pytest.mark.django_db
def test_change_is_handed_back_at_the_rate_in_force(
    accountant: User, permit: Permit, box: CashSession
) -> None:
    old = _rate(accountant, ago=timedelta(hours=2))
    _rate(accountant)

    assert refused(lambda: with_change(permit, accountant, old, box))


@pytest.mark.django_db
@pytest.mark.parametrize(
    "out",
    [[], [("SDG", "120000.00")], [("USD", "50.00")], [("SDG", "125000.00")] * 2],
    ids=["not out of the box", "out for less", "out in another currency", "out twice"],
)
def test_change_is_out_of_the_box_once_as_it_was_handed_back(
    accountant: User, permit: Permit, box: CashSession, out: list[tuple[str, str]]
) -> None:
    rate = _rate(accountant)
    assert refused(lambda: with_change(permit, accountant, rate, box, out=out))


@pytest.mark.django_db
def test_nothing_goes_out_of_the_box_for_a_receipt_without_change(
    accountant: User, permit: Permit, box: CashSession
) -> None:
    def paid_out() -> Receipt:
        receipt = write(permit, accountant)
        _out(receipt, "USD", "10.00", accountant, box)
        return receipt

    assert refused(paid_out)


@pytest.mark.django_db
def test_no_change_is_handed_back_beside_a_transfer(
    accountant: User, permit: Permit, box: CashSession
) -> None:
    # 400 by transfer, in the ledger, and 50 of it handed back instead of credited.
    account = _account(accountant)

    def beside() -> Receipt:
        receipt = with_change(
            permit,
            accountant,
            _rate(accountant),
            box,
            parts=[
                {
                    "method": "bank",
                    "amount": Decimal("400.00"),
                    "bank_account": account,
                    "bank_reference": "FT-1",
                }
            ],
        )
        _into(account, receipt, "400.00", accountant)
        return receipt

    assert refused(beside)


@pytest.mark.django_db
@pytest.mark.parametrize(
    "change",
    [
        {"amount": Decimal("0.00")},
        {"rate": None},
        {"rate_value": None},
    ],
    ids=["nothing handed back", "a value without its rate", "a rate without its value"],
)
def test_change_is_a_real_amount_with_its_rate_and_value_together(
    accountant: User, permit: Permit, box: CashSession, change: dict[str, Any]
) -> None:
    rate = _rate(accountant)
    assert refused(lambda: with_change(permit, accountant, rate, box, change=change))


@pytest.mark.django_db
def test_a_part_in_another_currency_carries_its_rate_value_and_worth_together(
    accountant: User, permit: Permit
) -> None:
    rate = _rate(accountant)
    assert refused(lambda: in_pounds(permit, accountant, rate, part={"equivalent": None}))
    assert refused(lambda: in_pounds(permit, accountant, rate, part={"rate": None}))


@pytest.mark.django_db
@pytest.mark.parametrize(
    "change",
    [
        lambda receipt: ReceiptChange.objects.filter(receipt=receipt).update(
            amount=Decimal("1.00")
        ),
        lambda receipt: ReceiptChange.objects.filter(receipt=receipt).delete(),
    ],
    ids=["changed", "removed"],
)
def test_change_handed_back_is_never_changed_or_removed(
    accountant: User, permit: Permit, box: CashSession, change: Callable[[Receipt], Any]
) -> None:
    receipt = with_change(permit, accountant, _rate(accountant), box)
    with connection.cursor() as cursor:
        cursor.execute("SET CONSTRAINTS ALL IMMEDIATE")
        cursor.execute("SET CONSTRAINTS ALL DEFERRED")

    assert refused(lambda: change(receipt))
    assert ReceiptChange.objects.get().amount == Decimal("125000.00")


@pytest.mark.django_db
def test_no_change_is_added_to_a_posted_receipt(
    accountant: User, permit: Permit, box: CashSession
) -> None:
    receipt = write(permit, accountant)
    with connection.cursor() as cursor:
        cursor.execute("SET CONSTRAINTS ALL IMMEDIATE")
        cursor.execute("SET CONSTRAINTS ALL DEFERRED")

    def handed_back() -> None:
        ReceiptChange.objects.create(
            receipt=receipt, currency_id="USD", amount=Decimal("10.00"), equivalent=Decimal("10.00")
        )
        _out(receipt, "USD", "10.00", accountant, box)

    assert refused(handed_back)
