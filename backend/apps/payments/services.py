"""Collecting a permit, and reading the receipts that came of it.

Collecting creates a financial document, so the command takes an attempt key:
sent twice with one key, it answers with the receipt the first arrival posted.
Two clerks collecting the same permit at once each wait for the other's lock,
and the second finds the permit collected.

Locks are taken in one order: the enrollment, the permit, the charges, the
day's cash session, the bank accounts transfers came into, then the number
counter. Cancelling a permit takes the
enrollment and the permit in the same order, so the two never deadlock.
"""

from dataclasses import dataclass
from decimal import Decimal

from django.db import transaction
from django.db.models import (
    Case,
    DecimalField,
    F,
    OuterRef,
    Q,
    QuerySet,
    Subquery,
    Sum,
    Value,
    When,
)
from django.db.models.functions import Coalesce
from django.utils import timezone

from apps.access import policy
from apps.audit import attempts
from apps.audit.numbering import next_number
from apps.audit.services import record
from apps.college.models import AcademicYear, FeeType, Term
from apps.fees import services as fees
from apps.fees.models import Charge, ChargeRelief, CreditEntry
from apps.identity.models import User
from apps.kernel.errors import Conflict, InvalidInput, InvalidState
from apps.kernel.money import MONEY_DIGITS, MONEY_PLACES
from apps.payments.models import Allocation, PaidMove, PaidMoveLine, Receipt, ReceiptPart
from apps.permits import services as permits
from apps.permits.models import Permit
from apps.students import services as students
from apps.students.models import Enrollment, StatusDecision, Student, TermRegistration
from apps.treasury import services as treasury
from apps.treasury.models import BankAccount

COLLECT = "payments.collect"
DOCUMENT = "receipt"
ZERO = Decimal("0.00")
_CENT = Decimal("0.01")


@dataclass(frozen=True)
class Part:
    """How part of the money came in. A transfer names its account and the bank's reference."""

    method: str
    currency: str
    amount: Decimal
    bank_account_id: int | None = None
    reference: str = ""


_TAKEN_AS: dict[str, str] = {ReceiptPart.Method.CASH: "نقداً", ReceiptPart.Method.BANK: "بتحويل"}


# Reading within scope.


def _owed_now() -> Subquery:
    owed = (
        Charge.objects.filter(enrollment=OuterRef("enrollment"))
        .values("enrollment")
        .annotate(total=Sum(F("net") - F("paid")))
        .values("total")
    )
    return Subquery(
        owed, output_field=DecimalField(max_digits=MONEY_DIGITS, decimal_places=MONEY_PLACES)
    )


def receipts_for(user: User) -> QuerySet[Receipt]:
    """Receipts of the departments the user collects for. Use it instead of Receipt.objects.

    Each carries `remaining_now`: what the student still owes, read now.
    """
    within = students.enrollments_within(policy.collection_scope(user))
    return (
        Receipt.objects.filter(enrollment__in=within)
        .select_related(
            "permit", "enrollment__student", "enrollment__program__department", "received_by"
        )
        .prefetch_related("parts__bank_account", "allocations__charge__term__year")
        .annotate(remaining_now=Coalesce(_owed_now(), Value(ZERO)))
    )


def search(receipts: QuerySet[Receipt], text: str) -> QuerySet[Receipt]:
    """Narrow to a receipt or permit by its number, or to the receipts of the students found.

    Digits may be a receipt's number, a permit's, or part of a student's: the
    receipt with that very number comes first, then the receipt of the permit
    with it, since those are what a clerk reads off the paper.
    """
    text = text.strip()
    if not text:
        return receipts
    found = Q(enrollment__student__in=students.search(Student.objects.all(), text))
    if not (text.isascii() and text.isdigit()):
        return receipts.filter(found)
    number = int(text)
    return (
        receipts.filter(found | Q(number=number) | Q(permit__number=number))
        .annotate(
            rank=Case(When(number=number, then=0), When(permit__number=number, then=1), default=2)
        )
        .order_by("rank", "-number")
    )


# Collecting.


def _checked(parts: list[Part]) -> list[Part]:
    if not parts:
        raise InvalidInput("PARTS_REQUIRED", "اكتب المبلغ المقبوض.")
    seen: set[tuple[str, str]] = set()
    checked: list[Part] = []
    for part in parts:
        if part.method not in ReceiptPart.Method.values:
            raise InvalidInput(
                "METHOD_NOT_AVAILABLE", "يُحصَّل نقداً أو بتحويل بنكي.", method=part.method
            )
        if part.amount <= 0 or part.amount != part.amount.quantize(_CENT):
            raise InvalidInput(
                "PART_INVALID", "المبلغ المقبوض أكبر من صفر وبخانتين عشريتين على الأكثر."
            )
        currency = part.currency.strip().upper()
        if (part.method, currency) in seen:
            raise InvalidInput(
                "PART_REPEATED",
                f"اكتب المقبوض {_TAKEN_AS[part.method]} بعملة {currency} مرة واحدة.",
            )
        seen.add((part.method, currency))
        # A reference is read as the bank prints it, whatever spaces or case it was typed with.
        reference = "".join(part.reference.split()).upper()
        if part.method == ReceiptPart.Method.CASH:
            if part.bank_account_id is not None or reference:
                raise InvalidInput("PART_INVALID", "النقد لا يُسمّى له حساب بنكي ولا مرجع تحويل.")
        elif part.bank_account_id is None:
            raise InvalidInput("BANK_ACCOUNT_REQUIRED", "اختر الحساب البنكي الذي وصل إليه التحويل.")
        elif not reference:
            raise InvalidInput("BANK_REFERENCE_REQUIRED", "اكتب مرجع التحويل كما في إشعار البنك.")
        checked.append(Part(part.method, currency, part.amount, part.bank_account_id, reference))
    return checked


def _refuse_closed(permit: Permit) -> None:
    """A permit is collected while issued, before its last day, in an open year."""
    if permit.status == Permit.Status.COLLECTED:
        held = Receipt.objects.get(permit=permit)
        raise Conflict(
            "PERMIT_COLLECTED",
            f"الإذن {permit.number} حُصِّل من قبل بالإيصال {held.number}.",
            receipt_id=held.pk,
            receipt_number=held.number,
        )
    if permit.status == Permit.Status.CANCELLED:
        raise InvalidState(
            "PERMIT_CANCELLED",
            f"الإذن {permit.number} ملغى: {permit.cancel_reason}",
            status=permit.status,
        )
    if permit.status == Permit.Status.REPLACED:
        replacement = Permit.objects.get(replaces=permit)
        raise InvalidState(
            "PERMIT_REPLACED",
            f"الإذن {permit.number} استُبدل بالإذن {replacement.number}، فيُحصَّل البديل: "
            f"{permit.cancel_reason}",
            replacement_id=replacement.pk,
            replacement_number=replacement.number,
        )
    if permit.state_on(timezone.localdate()) == Permit.EXPIRED:
        raise InvalidState(
            "PERMIT_EXPIRED",
            f"آخر يوم لتحصيل الإذن {permit.number} كان {permit.expires_on.isoformat()}. "
            "يُلغى ويصدر غيره.",
            expires_on=permit.expires_on.isoformat(),
        )
    if not permit.year.is_open:
        raise InvalidState(
            "YEAR_CLOSED",
            f"العام {permit.year.name} مغلق ولا يُحصَّل فيه.",
            status=permit.year.status,
        )


def _refuse_mismatch(permit: Permit, parts: list[Part]) -> Decimal:
    """Refuse parts that do not pay the permit whole; answer what a transfer paid over it.

    The money is the permit's or more. Cash is taken to the permit's amount, so
    only a transfer may bring more, and what it brings over becomes credit.
    """
    for part in parts:
        if part.currency != permit.currency_id:
            raise InvalidInput(
                "PART_CURRENCY_MISMATCH",
                f"الإذن بعملة {permit.currency_id} ويُحصَّل بها. "
                "التحصيل بعملة أخرى يأتي مع السعر المعتمد.",
                currency=permit.currency_id,
            )
    given = sum((part.amount for part in parts), ZERO)
    transferred = sum(
        (part.amount for part in parts if part.method == ReceiptPart.Method.BANK), ZERO
    )
    over = given - permit.total
    if over < 0 or over > transferred:
        raise InvalidInput(
            "TOTAL_MISMATCH",
            f"الإذن بمبلغ {permit.total} {permit.currency_id}، والمقبوض {given}. "
            + (
                "الإذن يُحصَّل كاملاً."
                if over < 0
                else "النقد يُقبض بقدر الإذن، والزائد بالتحويل وحده يصير رصيداً للطالب."
            ),
            expected=str(permit.total),
            given=str(given),
        )
    return over


def _refuse_taken(parts: list[Part], accounts: dict[int, BankAccount]) -> None:
    """A transfer's reference is taken once in its account, so no transfer is counted twice."""
    for part in parts:
        if part.method != ReceiptPart.Method.BANK:
            continue
        held = (
            ReceiptPart.objects.filter(
                method=ReceiptPart.Method.BANK,
                bank_account_id=part.bank_account_id,
                bank_reference=part.reference,
            )
            .select_related("receipt")
            .first()
        )
        if held is not None:
            raise Conflict(
                "TRANSFER_TAKEN",
                f"التحويل {part.reference} إلى الحساب "
                f"{accounts[part.bank_account_id or 0].label} قُبض من قبل "
                f"بالإيصال {held.receipt.number}.",
                receipt_id=held.receipt_id,
                receipt_number=held.receipt.number,
            )


@transaction.atomic
def collect(*, actor: User, permit_id: int, parts: list[Part], attempt_key: str) -> Receipt:
    """Collect a permit whole and post its receipt.

    The receipt settles the charges the permit names, in its lines' order: the
    registration share, then tuition. Cash goes into today's open session, and
    each transfer into the bank account it came to. What a transfer brought
    over the permit becomes the student's credit, which the receipt names.
    """
    within = students.enrollments_within(policy.collection_scope(actor))
    checked = _checked(parts)
    attempt = attempts.claim(
        actor=actor,
        command=COLLECT,
        key=attempt_key,
        payload={
            "permit_id": permit_id,
            # The same parts however they were written or ordered are one request.
            "parts": sorted(
                [
                    part.method,
                    part.currency,
                    str(part.amount.quantize(_CENT)),
                    part.bank_account_id or 0,
                    part.reference,
                ]
                for part in checked
            ),
        },
    )
    if attempt.replayed:
        receipt: Receipt = attempt.result()
        # The role is read again now: an answer is not kept for someone who left the department.
        if not within.filter(pk=receipt.enrollment_id).exists():
            raise InvalidState("PERMIT_NOT_FOUND", "الإذن غير موجود أو خارج أقسامك.")
        return receipt

    found = Permit.objects.filter(pk=permit_id, enrollment__in=within).first()
    if found is None:
        raise InvalidState("PERMIT_NOT_FOUND", "الإذن غير موجود أو خارج أقسامك.")
    enrollment = (
        Enrollment.objects.select_for_update(of=("self",))
        .select_related("student")
        .get(pk=found.enrollment_id)
    )
    permit = Permit.objects.select_for_update(of=("self",)).select_related("year").get(pk=found.pk)
    _refuse_closed(permit)
    over = _refuse_mismatch(permit, checked)

    lines = list(permit.lines.order_by("id"))
    fees.settle([(line.charge_id, line.amount) for line in lines])
    cash = [part for part in checked if part.method == ReceiptPart.Method.CASH]
    transfers = [part for part in checked if part.method == ReceiptPart.Method.BANK]
    session = treasury.lock_todays_session() if cash else None
    accounts = treasury.lock_receiving_accounts(
        [part.bank_account_id for part in transfers if part.bank_account_id is not None],
        permit.currency_id,
    )
    _refuse_taken(transfers, accounts)

    credit = (
        fees.add_credit(
            actor=actor, enrollment=enrollment, amount=over, source=CreditEntry.Source.OVERPAID
        )
        if over > 0
        else None
    )
    receipt = Receipt.objects.create(
        number=next_number(DOCUMENT),
        permit=permit,
        enrollment=enrollment,
        currency_id=permit.currency_id,
        total=permit.total,
        business_date=timezone.localdate(),
        session=session,
        received_by=actor,
        credited=over,
        credit=credit,
    )
    ReceiptPart.objects.bulk_create(
        ReceiptPart(
            receipt=receipt,
            method=part.method,
            currency_id=part.currency,
            amount=part.amount,
            bank_account_id=part.bank_account_id,
            bank_reference=part.reference,
        )
        for part in checked
    )
    Allocation.objects.bulk_create(
        Allocation(receipt=receipt, charge_id=line.charge_id, amount=line.amount) for line in lines
    )
    permits.mark_collected(permit, actor=actor)
    if session is not None:
        for part in cash:
            treasury.take_cash(
                actor=actor,
                session=session,
                document=receipt,
                currency=part.currency,
                amount=part.amount,
            )
    for part in transfers:
        treasury.take_into_bank(
            actor=actor,
            account=accounts[part.bank_account_id or 0],
            document=receipt,
            amount=part.amount,
            business_date=receipt.business_date,
        )

    student = enrollment.student
    record(
        actor=actor,
        action="payments.collect",
        summary=(
            f"حصّل الإذن {permit.number} بالإيصال {receipt.number} من الطالب "
            f"{student.name_ar} ({student.system_no}): {receipt.total} {receipt.currency_id}"
        ),
        target=receipt,
        data={
            "number": receipt.number,
            "permit_number": permit.number,
            "enrollment_id": enrollment.pk,
            "currency": receipt.currency_id,
            "total": str(receipt.total),
            "business_date": receipt.business_date.isoformat(),
            "parts": [
                {
                    "method": part.method,
                    "currency": part.currency,
                    "amount": str(part.amount),
                    **(
                        {"bank_account_id": part.bank_account_id, "reference": part.reference}
                        if part.method == ReceiptPart.Method.BANK
                        else {}
                    ),
                }
                for part in checked
            ],
            "credited": str(over),
            "allocations": [
                {"charge_id": line.charge_id, "amount": str(line.amount)} for line in lines
            ],
        },
    )
    attempt.complete(receipt)
    return receipt


# Paid moves: paid money taken off a charge and made student credit.


def _left_on(charge: Charge) -> list[tuple[Allocation | CreditEntry, Decimal]]:
    """What paid a charge and has not been moved off it: allocations, then credit spent on it."""
    sources: list[tuple[Allocation | CreditEntry, Decimal]] = []
    for allocation in (
        Allocation.objects.filter(charge=charge)
        .annotate(taken=Coalesce(Sum("moved__amount"), Decimal("0.00")))
        .order_by("pk")
    ):
        sources.append((allocation, allocation.amount - allocation.taken))
    for spent in (
        CreditEntry.objects.filter(charge=charge, source=CreditEntry.Source.APPLIED)
        .annotate(taken=Coalesce(Sum("moved__amount"), Decimal("0.00")))
        .order_by("pk")
    ):
        sources.append((spent, -spent.amount - spent.taken))
    return [(source, left) for source, left in sources if left > 0]


def move_paid(
    *,
    actor: User,
    charge_id: int,
    to_enrollment: Enrollment,
    decision: StatusDecision,
    reason: str,
) -> PaidMove | None:
    """Take all a charge has paid off it, and credit it to an enrollment of the same student.

    The move points at the allocations and the credit spent that paid the
    charge, and never edits them. Nothing paid, nothing moved. Called by the
    decision's command, inside its transaction, with both enrollments locked;
    the charge is locked here. That command takes the attempt key and writes
    the audit record.
    """
    charge = Charge.objects.select_for_update().get(pk=charge_id)
    amount = charge.paid
    if amount <= 0:
        return None
    sources = _left_on(charge)
    if sum((left for _, left in sources), Decimal("0.00")) != amount:
        raise InvalidState(
            "PAID_UNTRACED",
            f"ما سُدِّد من البند ({amount}) لا يطابق تخصيصاته والرصيد المخصوم له.",
            charge_id=charge.pk,
        )
    fees.take_paid(charge, amount)
    credit = fees.add_credit(actor=actor, enrollment=to_enrollment, amount=amount)
    move = PaidMove.objects.create(
        charge=charge,
        amount=amount,
        reason=reason,
        decision=decision,
        credit=credit,
        created_by=actor,
    )
    PaidMoveLine.objects.bulk_create(
        PaidMoveLine(
            move=move,
            allocation=source if isinstance(source, Allocation) else None,
            applied=source if isinstance(source, CreditEntry) else None,
            amount=left,
        )
        for source, left in sources
    )
    return move


TRANSFER = "payments.transfer"
_SHARES = (FeeType.REGISTRATION.value, FeeType.TUITION.value)


def _year_shares(enrollment: Enrollment, term: Term) -> list[Charge]:
    """The enrollment's two shares in the term and the terms after it in the year, in order."""
    found = Charge.objects.select_related("term").filter(
        enrollment=enrollment,
        term__year_id=term.year_id,
        term__half__gte=term.half,
        fee_type__in=_SHARES,
    )
    return sorted(found, key=lambda c: (c.term.half, _SHARES.index(c.fee_type), c.pk))


@transaction.atomic
def transfer_program(
    *,
    actor: User,
    enrollment_id: int,
    program_id: int,
    term_id: int,
    reason: str,
    reference: str,
    attempt_key: str,
) -> Enrollment:
    """Move a student to another program from a term they are registered in.

    The old enrollment ends «محوَّل» by a decision on its reference, and a new
    one opens in the new program, at the same semester, registered in the term
    with the new program's charges in full. What the old one paid in this term
    and the terms after it in the year is moved off its charges by a paid-move
    document and becomes the new enrollment's credit, and what was unpaid is
    relieved: it is owed in the new program instead. The credit is then spent
    on the new charges, in the order they are collected; what is left stays
    credit for the permits to come. Earlier terms stay with the old enrollment.

    It moves money, so it takes an attempt key. Locks: the year, the old
    enrollment, its charges, then the new enrollment's.
    """
    writable = students.enrollments_to_write(actor)
    reason = reason.strip()
    reference = reference.strip()
    if not reason:
        raise InvalidInput("REASON_REQUIRED", "اكتب سبب التحويل.")
    if not reference:
        raise InvalidInput("REFERENCE_REQUIRED", "اكتب مرجع قرار التحويل.")
    if len(reference) > 80:
        raise InvalidInput("REFERENCE_TOO_LONG", "مرجع القرار ٨٠ حرفاً على الأكثر.")
    attempt = attempts.claim(
        actor=actor,
        command=TRANSFER,
        key=attempt_key,
        payload={
            "enrollment_id": enrollment_id,
            "program_id": program_id,
            "term_id": term_id,
            "reason": reason,
            "reference": reference,
        },
    )
    if attempt.replayed:
        moved: Enrollment = attempt.result()
        # The role is read again now: an answer is not kept for someone who left the department.
        if not writable.filter(pk=moved.pk).exists():
            raise InvalidState("ENROLLMENT_NOT_FOUND", "الالتحاق غير موجود أو خارج أقسامك.")
        return moved

    term = Term.objects.filter(pk=term_id).first()
    if term is None:
        raise InvalidState("TERM_NOT_FOUND", "الفصل غير موجود.")
    year = AcademicYear.objects.select_for_update().get(pk=term.year_id)
    if not year.is_open:
        raise InvalidState(
            "YEAR_CLOSED", f"العام {year.name} مغلق ولا يُحوَّل فيه.", status=year.status
        )
    try:
        enrollment = (
            writable.select_for_update(of=("self",))
            .select_related("student", "program", "admission_year")
            .get(pk=enrollment_id)
        )
    except Enrollment.DoesNotExist:
        raise InvalidState("ENROLLMENT_NOT_FOUND", "الالتحاق غير موجود أو خارج أقسامك.") from None
    if enrollment.admin_status != Enrollment.Admin.ACTIVE:
        raise InvalidState(
            "ENROLLMENT_NOT_ACTIVE",
            f"حالة الطالب «{enrollment.get_admin_status_display()}» لا تسمح بالتحويل.",
            admin_status=enrollment.admin_status,
        )
    pending = students.pending_decision(enrollment)
    if pending is not None:
        raise Conflict(
            "DECISION_PENDING",
            f"للطالب طلب {pending.get_kind_display()} بانتظار السداد. يُلغى أولاً.",
            decision_id=pending.pk,
            kind=pending.kind,
        )
    held = Permit.objects.filter(enrollment=enrollment, status=Permit.Status.ISSUED).first()
    if held is not None:
        raise Conflict(
            "PERMIT_OPEN",
            f"للطالب إذن قائم رقم {held.number}. يُلغى بسببه أو يُحصَّل قبل التحويل.",
            permit_id=held.pk,
            number=held.number,
            state=held.state_on(timezone.localdate()),
        )
    registration = (
        TermRegistration.objects.studied()
        .filter(enrollment=enrollment, term=term)
        .select_related("term")
        .first()
    )
    if registration is None:
        raise InvalidState(
            "NOT_REGISTERED_IN_TERM",
            "الطالب غير مقيَّد في هذا الفصل. التحويل من فصل يدرسه الطالب.",
        )

    moved, decision = students.open_transfer(
        actor=actor,
        enrollment=enrollment,
        program_id=program_id,
        registration=registration,
        reason=reason,
        reference=reference,
    )
    old_shares = _year_shares(enrollment, term)
    moves: list[PaidMove] = []
    reliefs: list[ChargeRelief] = []
    for charge in old_shares:
        done = move_paid(
            actor=actor,
            charge_id=charge.pk,
            to_enrollment=moved,
            decision=decision,
            reason=PaidMove.Reason.TRANSFER,
        )
        if done is not None:
            moves.append(done)
        lifted = fees.relieve(
            actor=actor,
            charge_id=charge.pk,
            decision=decision,
            reason=ChargeRelief.Reason.TRANSFER,
        )
        if lifted is not None:
            reliefs.append(lifted)
    fees.register_for_term(
        actor=actor, enrollment_id=moved.pk, term_id=term.pk, semester_no=registration.semester_no
    )
    # Written in this transaction, so no one else sees them to lock them.
    new_shares = _year_shares(moved, term)
    spent = fees.apply_credit(actor=actor, enrollment=moved, charges=new_shares)
    left = fees.credit_balance(moved)

    student = enrollment.student
    record(
        actor=actor,
        action="payments.transfer",
        summary=(
            f"حوّل الطالب {student.name_ar} ({student.system_no}) من «{enrollment.program.name}» "
            f"إلى «{moved.program.name}» من {term}، ونقل {sum(m.amount for m in moves)} "
            f"{moved.currency_id} رصيداً خُصم منه {-sum(e.amount for e in spent)}"
        ),
        target=moved,
        data={
            "from_enrollment_id": enrollment.pk,
            "enrollment_id": moved.pk,
            "program_id": moved.program_id,
            "term_id": term.pk,
            "semester_no": registration.semester_no,
            "decision_id": decision.pk,
            "reference": reference,
            "currency": moved.currency_id,
            "moved": [{"charge_id": m.charge_id, "amount": str(m.amount)} for m in moves],
            "relieved": [{"charge_id": r.charge_id, "amount": str(r.amount)} for r in reliefs],
            "credit_spent": [{"charge_id": e.charge_id, "amount": str(-e.amount)} for e in spent],
            "credit_left": str(left),
        },
    )
    attempt.complete(moved)
    return moved


SUSPEND_AFTER_MOVE = "payments.academic_suspension"


@transaction.atomic
def suspend_after_promotion(
    *, actor: User, registration_id: int, reason: str, reference: str, attempt_key: str
) -> TermRegistration:
    """Take back a move between years when the review after it suspends the student.

    The outcome is what the review-first move would have left: the student is
    suspended at the registration they were moved on from, studies nothing of
    the new year, and owes nothing for it (decision of 2026-12-04). The
    registration the move opened stays, cancelled. A permit open for the student
    is cancelled. What the year's two shares of both terms were paid leaves them
    by a paid-move document that points at the receipt's allocations, and
    becomes the student's credit; what was not paid is relieved. The receipt
    and its allocations stay as they are.

    It moves money, so it takes an attempt key. Locks: the year, the
    enrollment, its permit, then its charges.
    """
    writable = students.enrollments_to_write(actor)
    reason = " ".join(reason.split())
    reference = " ".join(reference.split())
    if not reason:
        raise InvalidInput("REASON_REQUIRED", "اكتب سبب التعليق الأكاديمي.")
    if not reference:
        raise InvalidInput("REFERENCE_REQUIRED", "اكتب مرجع الكشف الذي صدر به التعليق.")
    attempt = attempts.claim(
        actor=actor,
        command=SUSPEND_AFTER_MOVE,
        key=attempt_key,
        payload={"registration_id": registration_id, "reason": reason, "reference": reference},
    )
    if attempt.replayed:
        done: TermRegistration = attempt.result()
        # The role is read again now: an answer is not kept for someone who left the department.
        if not writable.filter(pk=done.enrollment_id).exists():
            raise InvalidState("REGISTRATION_NOT_FOUND", "القيد غير موجود أو خارج أقسامك.")
        return done

    found = (
        TermRegistration.objects.filter(pk=registration_id, enrollment__in=writable)
        .values_list("term__year_id", "enrollment_id")
        .first()
    )
    if found is None:
        raise InvalidState("REGISTRATION_NOT_FOUND", "القيد غير موجود أو خارج أقسامك.")
    year = AcademicYear.objects.select_for_update().get(pk=found[0])
    if not year.is_open:
        raise InvalidState(
            "YEAR_CLOSED", f"العام {year.name} مغلق ولا يُعدَّل فيه قيد.", status=year.status
        )
    enrollment = (
        Enrollment.objects.select_for_update(of=("self",))
        .select_related("student")
        .get(pk=found[1])
    )
    if enrollment.admin_status != Enrollment.Admin.ACTIVE:
        raise InvalidState(
            "ENROLLMENT_NOT_ACTIVE",
            f"حالة الطالب «{enrollment.get_admin_status_display()}» لا تسمح بهذا القرار.",
            admin_status=enrollment.admin_status,
        )
    pending = students.pending_decision(enrollment)
    if pending is not None:
        raise Conflict(
            "DECISION_PENDING",
            f"للطالب طلب {pending.get_kind_display()} بانتظار السداد. يُلغى أولاً.",
            decision_id=pending.pk,
            kind=pending.kind,
        )
    registration, decision = students.decide_suspension_after_move(
        actor=actor,
        enrollment=enrollment,
        registration_id=registration_id,
        reason=reason,
        reference=reference,
    )
    cancelled = [
        permits.cancel_permit(
            actor=actor, permit_id=held.pk, reason=f"تعليق أكاديمي بالمرجع «{reference}»: {reason}"
        )
        for held in Permit.objects.filter(enrollment=enrollment, status=Permit.Status.ISSUED)
    ]
    moves: list[PaidMove] = []
    reliefs: list[ChargeRelief] = []
    first = Term.objects.get(year=year, half=Term.Half.FIRST)
    for charge in _year_shares(enrollment, first):
        done_move = move_paid(
            actor=actor,
            charge_id=charge.pk,
            to_enrollment=enrollment,
            decision=decision,
            reason=PaidMove.Reason.ACADEMIC_SUSPENSION,
        )
        if done_move is not None:
            moves.append(done_move)
        lifted = fees.relieve(
            actor=actor,
            charge_id=charge.pk,
            decision=decision,
            reason=ChargeRelief.Reason.ACADEMIC_SUSPENSION,
        )
        if lifted is not None:
            reliefs.append(lifted)
    correction = students.cancel_registration(
        actor=actor, registration=registration, reason=reason, reference=reference
    )
    left = fees.credit_balance(enrollment)

    student = enrollment.student
    record(
        actor=actor,
        action="payments.academic_suspension",
        summary=(
            f"ألغى قيد الطالب {student.name_ar} ({student.system_no}) في {registration.term} "
            f"بالتعليق الأكاديمي بالمرجع «{reference}»، ونقل "
            f"{sum((m.amount for m in moves), ZERO)} {enrollment.currency_id} رصيداً: {reason}"
        ),
        target=registration,
        data={
            "enrollment_id": enrollment.pk,
            "term_id": registration.term_id,
            "semester_no": registration.semester_no,
            "decision_id": decision.pk,
            "correction_id": correction.pk,
            "reference": reference,
            "currency": enrollment.currency_id,
            "permits_cancelled": [p.pk for p in cancelled],
            "moved": [{"charge_id": m.charge_id, "amount": str(m.amount)} for m in moves],
            "relieved": [{"charge_id": r.charge_id, "amount": str(r.amount)} for r in reliefs],
            "credit_left": str(left),
        },
    )
    attempt.complete(registration)
    return registration
