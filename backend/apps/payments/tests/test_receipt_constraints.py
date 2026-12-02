"""What the database refuses on its own about receipts.

Each receipt here is written straight to the tables, as a faulty command
would, to show the database keeps the rule without the application's help.
"""

from collections.abc import Callable
from decimal import Decimal
from typing import Any

import pytest
from django.db import DataError, IntegrityError, connection, transaction
from django.utils import timezone

from apps.college.models import AcademicYear, Program, Term
from apps.fees import services as fees
from apps.fees.models import Charge
from apps.identity.models import User
from apps.payments.models import Allocation, Receipt, ReceiptPart
from apps.payments.tests.conftest import collect
from apps.permits.models import Permit
from apps.permits.tests.conftest import issue
from apps.students.models import Enrollment
from apps.students.tests.conftest import admit, certificate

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
    written = Receipt.objects.create(**{**values, **(receipt or {})})
    for part in parts if parts is not None else [{}]:
        ReceiptPart.objects.create(
            **{
                "receipt": written,
                "method": "cash",
                "currency_id": permit.currency_id,
                "amount": permit.total,
                **part,
            }
        )
    lines = [(line.charge, str(line.amount)) for line in permit.lines.order_by("id")]
    for charge, amount in allocations if allocations is not None else lines:
        Allocation.objects.create(receipt=written, charge=charge, amount=amount)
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
