"""Paying charges in a test, with everything a receipt leaves behind it.

Tests that were not about collecting used to say a charge had paid by writing the
column. The database now holds the column to its documents (review finding F-004), so
they write the documents instead: a collected permit, its receipt in cash in today's
box, the row in the ledger and the allocations, straight to the tables and whoever the
user is. Where collecting itself is what a test tries, it calls the command.
"""

from collections import defaultdict
from collections.abc import Iterable
from decimal import Decimal

from django.db import transaction
from django.db.models import F
from django.utils import timezone

from apps.audit.numbering import next_number
from apps.fees.models import Charge
from apps.identity.models import User
from apps.payments import services
from apps.payments.models import Allocation, Receipt, ReceiptPart
from apps.permits import services as permits
from apps.permits.models import Permit, PermitLine
from apps.treasury.models import CashCount, CashSession, MoneyMovement


def _box(by: User) -> CashSession:
    """Today's box, opened with nothing in it if no one has opened it."""
    session, opened = CashSession.objects.get_or_create(
        business_date=timezone.localdate(), defaults={"opened_by": by}
    )
    if opened:
        for currency in ("SDG", "USD"):
            CashCount.objects.create(
                session=session,
                currency_id=currency,
                kind="opening",
                counted="0.00",
                expected="0.00",
                difference="0.00",
            )
    return session


def pay(by: User, charges: Iterable[Charge], amount: Decimal | str | None = None) -> list[Receipt]:
    """Pay what is left of each charge, or `amount` of each, a receipt to an enrollment's year."""
    shares: dict[tuple[int, int, str], list[tuple[Charge, Decimal]]] = defaultdict(list)
    for charge in charges:
        charge.refresh_from_db()
        share = charge.remaining if amount is None else Decimal(amount)
        if share > 0:
            shares[(charge.enrollment_id, charge.term.year_id, charge.currency_id)].append(
                (charge, share)
            )
    receipts = []
    # A document's number is taken inside the transaction that uses it.
    with transaction.atomic():
        for (enrollment_id, year_id, currency), lines in shares.items():
            total = sum((share for _, share in lines), Decimal("0.00"))
            permit = Permit.objects.create(
                number=next_number(permits.DOCUMENT),
                enrollment_id=enrollment_id,
                year_id=year_id,
                currency_id=currency,
                total=total,
                kind=Permit.Kind.INDIVIDUAL,
                status=Permit.Status.COLLECTED,
                expires_on=timezone.localdate(),
                created_by=by,
            )
            receipt = Receipt.objects.create(
                number=next_number(services.DOCUMENT),
                permit=permit,
                enrollment_id=enrollment_id,
                currency_id=currency,
                total=total,
                business_date=timezone.localdate(),
                session=_box(by),
                received_by=by,
            )
            ReceiptPart.objects.create(
                receipt=receipt, method="cash", currency_id=currency, amount=total
            )
            MoneyMovement.objects.create(
                document_type="payments.receipt",
                document_id=receipt.pk,
                account_kind="cash",
                currency_id=currency,
                direction="in",
                amount=total,
                business_date=receipt.business_date,
                session=receipt.session,
                created_by=by,
            )
            for charge, share in lines:
                PermitLine.objects.create(permit=permit, charge=charge, amount=share)
                Allocation.objects.create(receipt=receipt, charge=charge, amount=share)
                Charge.objects.filter(pk=charge.pk).update(paid=F("paid") + share)
            receipts.append(receipt)
    return receipts
