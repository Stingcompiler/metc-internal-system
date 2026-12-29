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

import re
from dataclasses import dataclass
from datetime import date
from decimal import Decimal

from django.db import connection, transaction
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
from apps.access.models import Role
from apps.audit import attempts
from apps.audit.numbering import next_number
from apps.audit.services import record
from apps.college.models import AcademicYear, FeeType, Term
from apps.fees import services as fees
from apps.fees.models import Charge, ChargeRelief, CreditEntry
from apps.identity.models import User
from apps.kernel.errors import Conflict, InvalidInput, InvalidState, NotAllowed
from apps.kernel.money import MONEY_DIGITS, MONEY_PLACES
from apps.payments.models import (
    Allocation,
    EmergencyDecision,
    EmergencyReceipt,
    PaidMove,
    PaidMoveLine,
    PaperBook,
    PaperCount,
    PaperVoid,
    PriorPayment,
    Receipt,
    ReceiptChange,
    ReceiptPart,
)
from apps.permits import services as permits
from apps.permits.models import Permit, PermitLine
from apps.students import services as students
from apps.students.models import Enrollment, StatusDecision, Student, TermRegistration
from apps.treasury import services as treasury
from apps.treasury.models import (
    BankAccount,
    CashCount,
    CashSession,
    Currency,
    ExchangeRate,
    MoneyMovement,
)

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
            "permit",
            "enrollment__student",
            "enrollment__program__department",
            "received_by",
            "change",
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
            "يستبدله المسجل ببديل بآخر يوم جديد.",
            expires_on=permit.expires_on.isoformat(),
        )
    if not permit.year.is_open:
        raise InvalidState(
            "YEAR_CLOSED",
            f"العام {permit.year.name} مغلق ولا يُحصَّل فيه.",
            status=permit.year.status,
        )


@dataclass(frozen=True)
class Change:
    """Cash handed back from the box, and what it is worth in the receipt's currency."""

    currency: str
    amount: Decimal
    equivalent: Decimal
    rate: ExchangeRate | None


@dataclass(frozen=True)
class Valued:
    """What each part is worth in the permit's currency, and where the money over it goes."""

    equivalents: list[Decimal | None]
    rates: list[ExchangeRate | None]
    credited: Decimal
    change: Change | None


def _known(currencies: set[str]) -> None:
    active = set(
        Currency.objects.filter(code__in=currencies, is_active=True).values_list("code", flat=True)
    )
    for code in sorted(currencies - active):
        raise InvalidInput("CURRENCY_UNKNOWN", f"لا عملة نشطة بالرمز {code}.", currency=code)


def _confirmed(used: list[ExchangeRate], rate_id: int | None) -> None:
    """The money is valued at one rate, the one in force, which the clerk saw and sent."""
    rates = {rate.pk: rate for rate in used}
    if len(rates) > 1:
        raise InvalidInput(
            "CURRENCY_PAIR_UNSUPPORTED",
            "يُحصَّل الإذن بعملته وعملة أخرى واحدة على الأكثر، بسعرها المعتمد.",
        )
    if not rates:
        return
    rate = next(iter(rates.values()))
    shown = f"{rate.rate.normalize():f}"
    state = {"rate_id": rate.pk, "currency": rate.currency_id, "rate": shown}
    if rate_id is None:
        raise InvalidInput(
            "RATE_REQUIRED",
            f"أكّد السعر المعتمد لعملة {rate.currency_id}: {shown}، ثم أرسل.",
            **state,
        )
    if rate_id != rate.pk:
        raise Conflict(
            "RATE_CHANGED",
            f"تغيّر السعر المعتمد لعملة {rate.currency_id}، والنافذ الآن {shown}. "
            "راجع المبلغ به ثم أرسل.",
            **state,
        )


def _value(
    permit: Permit, parts: list[Part], rate_id: int | None, change_currency: str | None
) -> Valued:
    """Value the parts in the permit's currency, and refuse what does not pay it whole.

    Each part in another currency is worth its amount at the approved rate,
    rounded to the cent half up. The money is the permit's or more. Cash is
    taken to the permit's amount and the rest handed back as change, in the base
    currency unless another is asked for; but where a transfer came in, only the
    transfer may bring more, and what it brings over becomes credit.
    """
    into = permit.currency_id
    _known({part.currency for part in parts} | ({change_currency} if change_currency else set()))
    rates = [treasury.rate_between(part.currency, into) for part in parts]
    # A rate the clerk did not see is named before anything is counted at it.
    _confirmed([rate for rate in rates if rate is not None], rate_id)
    equivalents = [
        None if rate is None else treasury.worth(part.amount, part.currency, into, rate)
        for part, rate in zip(parts, rates, strict=True)
    ]
    for part, equivalent in zip(parts, equivalents, strict=True):
        # Ten pounds are not a cent of a dollar at 2,500. The database refuses a part worth
        # nothing; the clerk is told which part, and to take the money without it.
        if equivalent is not None and equivalent <= 0:
            raise InvalidInput(
                "PART_TOO_SMALL",
                f"الجزء {part.amount} {part.currency} لا يبلغ سنتاً بعملة الإذن {into}. "
                "اقبض المبلغ دونه، أو زِده.",
                currency=part.currency,
                amount=str(part.amount),
                into=into,
            )
    worths = [
        part.amount if equivalent is None else equivalent
        for part, equivalent in zip(parts, equivalents, strict=True)
    ]
    given = sum(worths, ZERO)
    transferred = sum(
        (
            value
            for part, value in zip(parts, worths, strict=True)
            if part.method == ReceiptPart.Method.BANK
        ),
        ZERO,
    )
    over = given - permit.total
    if over < 0 or (transferred > 0 and over > transferred):
        raise InvalidInput(
            "TOTAL_MISMATCH",
            f"الإذن بمبلغ {permit.total} {into}، والمقبوض يساوي {given}. "
            + (
                "الإذن يُحصَّل كاملاً."
                if over < 0
                else "النقد يُقبض بقدر الإذن، والزائد بالتحويل وحده يصير رصيداً للطالب."
            ),
            expected=str(permit.total),
            given=str(given),
        )
    change = None
    if over > 0 and transferred == 0:
        change = _change(permit, parts, over, change_currency)
    if change is not None and change.rate is not None:
        _confirmed([rate for rate in [*rates, change.rate] if rate is not None], rate_id)
    return Valued(
        equivalents=equivalents,
        rates=rates,
        credited=over if transferred > 0 else ZERO,
        change=change,
    )


def _change(permit: Permit, parts: list[Part], over: Decimal, asked: str | None) -> Change:
    """What is handed back for cash over the permit, worth exactly what was over.

    Paid all in the change's currency, the change is what was given less what
    the permit asks in that currency, so the student gets back to the cent what
    they handed over too much.
    """
    into = permit.currency_id
    currency = asked or Currency.objects.get(is_base=True).code
    rate = treasury.rate_between(currency, into)
    if currency == into:
        amount = over
    elif all(part.currency == currency for part in parts):
        given = sum((part.amount for part in parts), ZERO)
        amount = given - treasury.paying(permit.total, into, currency, rate)
    else:
        amount = treasury.worth(over, into, currency, rate)
    if amount <= 0:
        raise InvalidInput(
            "CHANGE_TOO_SMALL",
            f"الزائد {over} {into} لا يبلغ سنتاً بعملة {currency}. اقبض المبلغ المطلوب بالضبط.",
        )
    return Change(currency=currency, amount=amount, equivalent=over, rate=rate)


@dataclass(frozen=True)
class Quote:
    """What pays a permit whole in a currency, and the rate that says so."""

    permit: Permit
    currency: str
    amount: Decimal
    rate: ExchangeRate | None


def quote(*, actor: User, permit_id: int, currency: str) -> Quote:
    """The least amount in a currency that is worth the permit at the rate in force.

    The clerk reads it before taking money in that currency, and sends back the
    rate it names: if another is approved meanwhile, the collection is refused
    with `RATE_CHANGED` and the clerk quotes again. It writes nothing.
    """
    within = students.enrollments_within(policy.collection_scope(actor))
    permit = Permit.objects.filter(pk=permit_id, enrollment__in=within).first()
    if permit is None:
        raise InvalidState("PERMIT_NOT_FOUND", "الإذن غير موجود أو خارج أقسامك.")
    code = currency.strip().upper()
    _known({code})
    rate = treasury.rate_between(code, permit.currency_id)
    return Quote(
        permit=permit,
        currency=code,
        amount=treasury.paying(permit.total, permit.currency_id, code, rate),
        rate=rate,
    )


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


def _post_receipt(
    *,
    actor: User,
    permit: Permit,
    enrollment: Enrollment,
    lines: list[PermitLine],
    parts: list[Part],
    valued: Valued,
    session: CashSession | None,
    accounts: dict[int, BankAccount],
    business_date: date,
    source: str = Receipt.Source.DIRECT,
) -> Receipt:
    """Write a receipt for a permit whose charges are settled, and move its money.

    The caller holds the enrollment, the permit, the charges, the session and the
    accounts locked, in that order. Cash goes into the session, change out of it,
    and each transfer into its account.
    """
    checked = parts
    cash = [part for part in parts if part.method == ReceiptPart.Method.CASH]
    transfers = [part for part in parts if part.method == ReceiptPart.Method.BANK]
    over = valued.credited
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
        business_date=business_date,
        source=source,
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
            rate=rate,
            rate_value=rate.rate if rate else None,
            equivalent=equivalent,
        )
        for part, rate, equivalent in zip(checked, valued.rates, valued.equivalents, strict=True)
    )
    change = valued.change
    if change is not None:
        ReceiptChange.objects.create(
            receipt=receipt,
            currency_id=change.currency,
            amount=change.amount,
            rate=change.rate,
            rate_value=change.rate.rate if change.rate else None,
            equivalent=change.equivalent,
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
                on=receipt.business_date,
            )
        if change is not None:
            treasury.take_cash(
                actor=actor,
                session=session,
                document=receipt,
                currency=change.currency,
                amount=change.amount,
                direction=MoneyMovement.Direction.OUT,
                on=receipt.business_date,
            )
    for part in transfers:
        treasury.take_into_bank(
            actor=actor,
            account=accounts[part.bank_account_id or 0],
            document=receipt,
            amount=part.amount,
            business_date=receipt.business_date,
        )
    return receipt


@transaction.atomic
def collect(
    *,
    actor: User,
    permit_id: int,
    parts: list[Part],
    attempt_key: str,
    rate_id: int | None = None,
    change_currency: str | None = None,
) -> Receipt:
    """Collect a permit whole and post its receipt.

    The receipt settles the charges the permit names, in its lines' order: the
    registration share, then tuition. Cash goes into today's open session, and
    each transfer into the bank account it came to. Money in another currency
    is valued at the approved rate the clerk confirmed (`rate_id`). Cash over
    the permit is handed back from the box as change, on the receipt; what a
    transfer brought over it becomes the student's credit, which the receipt names.
    """
    within = students.enrollments_within(policy.collection_scope(actor))
    checked = _checked(parts)
    change_currency = change_currency.strip().upper() if change_currency else None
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
            "rate_id": rate_id,
            "change_currency": change_currency,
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
    valued = _value(permit, checked, rate_id, change_currency)

    lines = list(permit.lines.order_by("id"))
    fees.settle([(line.charge_id, line.amount) for line in lines])
    cash = [part for part in checked if part.method == ReceiptPart.Method.CASH]
    transfers = [part for part in checked if part.method == ReceiptPart.Method.BANK]
    session = treasury.lock_open_session() if cash else None
    accounts = treasury.lock_receiving_accounts(
        {part.bank_account_id: part.currency for part in transfers if part.bank_account_id}
    )
    _refuse_taken(transfers, accounts)

    receipt = _post_receipt(
        actor=actor,
        permit=permit,
        enrollment=enrollment,
        lines=lines,
        parts=checked,
        valued=valued,
        session=session,
        accounts=accounts,
        business_date=timezone.localdate(),
    )
    change = valued.change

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
                    **(
                        {"rate": str(rate.rate), "equivalent": str(equivalent)}
                        if rate is not None
                        else {}
                    ),
                }
                for part, rate, equivalent in zip(
                    checked, valued.rates, valued.equivalents, strict=True
                )
            ],
            "credited": str(valued.credited),
            "change": None
            if change is None
            else {
                "currency": change.currency,
                "amount": str(change.amount),
                "equivalent": str(change.equivalent),
                **({"rate": str(change.rate.rate)} if change.rate else {}),
            },
            "allocations": [
                {"charge_id": line.charge_id, "amount": str(line.amount)} for line in lines
            ],
        },
    )
    attempt.complete(receipt)
    return receipt


# Paper receipts: cash taken while the system was out of reach, posted later.

POST_EMERGENCY = "payments.emergency.post"


@dataclass(frozen=True)
class Paper:
    """What a paper receipt says: its number, the day, the cash, and who paid."""

    paper_number: str
    business_date: date
    currency: str
    amount: Decimal
    written_permit: int | None = None
    written_student_no: str = ""
    written_name: str = ""
    note: str = ""


def _read_paper(paper: Paper) -> Paper:
    number = " ".join(paper.paper_number.split()).upper()
    if not number:
        raise InvalidInput("PAPER_NUMBER_REQUIRED", "اكتب رقم الإيصال الورقي كما في الدفتر.")
    if len(number) > 30:
        raise InvalidInput("PAPER_NUMBER_INVALID", "رقم الإيصال الورقي لا يزيد على 30 حرفاً.")
    if paper.amount <= 0 or paper.amount != paper.amount.quantize(_CENT):
        raise InvalidInput(
            "AMOUNT_INVALID", "المبلغ المقبوض أكبر من صفر وبخانتين عشريتين على الأكثر."
        )
    if paper.business_date > timezone.localdate():
        raise InvalidInput("BUSINESS_DATE_INVALID", "يوم القبض لا يكون بعد اليوم.")
    currency = paper.currency.strip().upper()
    _known({currency})
    student_no = "".join(paper.written_student_no.split())
    name = " ".join(paper.written_name.split())
    if paper.written_permit is None and not student_no and not name:
        raise InvalidInput(
            "WHO_PAID_REQUIRED", "اكتب رقم الإذن أو رقم الطالب أو اسمه كما في الإيصال الورقي."
        )
    return Paper(
        paper_number=number,
        business_date=paper.business_date,
        currency=currency,
        amount=paper.amount,
        written_permit=paper.written_permit,
        written_student_no=student_no,
        written_name=name,
        note=paper.note.strip(),
    )


def _not_collectable_on(permit: Permit, day: date) -> str:
    """Why a permit could not be collected on the day the paper says, or nothing."""
    if permit.status != Permit.Status.ISSUED:
        return {
            Permit.Status.COLLECTED: "PERMIT_COLLECTED",
            Permit.Status.CANCELLED: "PERMIT_CANCELLED",
            Permit.Status.REPLACED: "PERMIT_REPLACED",
        }[Permit.Status(permit.status)]
    if timezone.localdate(permit.created_at) > day:
        return "PERMIT_NOT_ISSUED_YET"
    if permit.state_on(day) == Permit.EXPIRED:
        return "PERMIT_EXPIRED"
    if not permit.year.is_open:
        return "YEAR_CLOSED"
    return ""


def emergency_receipts_for(user: User) -> QuerySet[EmergencyReceipt]:
    """Paper receipts posted for the departments the user collects for, and those whose
    student is not known yet, which no department holds."""
    within = students.enrollments_within(policy.collection_scope(user))
    return (
        EmergencyReceipt.objects.filter(Q(enrollment__in=within) | Q(enrollment__isnull=True))
        .select_related(
            "permit", "enrollment__student", "receipt", "posted_by", "counted_in__session"
        )
        .prefetch_related("decisions__decided_by")
    )


def unsettled(papers: QuerySet[EmergencyReceipt]) -> QuerySet[EmergencyReceipt]:
    """Of these papers, those finance still has to look at.

    Not what collected its permit, and not credit a decision released: that is
    the student's to spend like any other. Rejected credit stays, since it is
    still held.
    """
    released = EmergencyDecision.objects.filter(outcome=EmergencyDecision.Outcome.RELEASED)
    return papers.exclude(outcome=EmergencyReceipt.Outcome.ALLOCATED).exclude(
        pk__in=released.values("paper_id")
    )


def set_against(count: CashCount) -> Decimal:
    """What the papers posted after a count have already claimed of what it found over."""
    claimed: Decimal | None = EmergencyReceipt.objects.filter(counted_in=count).aggregate(
        total=Sum("amount")
    )["total"]
    return claimed or ZERO


def _box_of(paper: Paper) -> tuple[CashSession, CashCount | None]:
    """The box that held the paper's day, locked, and the count its cash is in if any.

    The box still takes its papers: the cash comes into it, and there is no count. It was
    counted before this paper was posted: the cash was in the drawer, so that count found
    it over. The paper is set against what the count found over and no one has claimed,
    and brings no cash in again. With nothing over to cover it, it is refused as before:
    there is no cash in the box to answer for it.
    """
    try:
        return treasury.lock_session_on(paper.business_date), None
    except InvalidState as closed:
        if closed.code != "SESSION_CLOSED_ON_DAY":
            raise
        held = CashSession.objects.get(pk=closed.state["session_id"])
        count = treasury.lock_count_without_papers(session=held, currency=paper.currency)
        left = max(count.difference - set_against(count), ZERO) if count is not None else ZERO
        if count is not None and left >= paper.amount:
            return held, count
        if left == ZERO:
            raise
        raise InvalidState(
            "SESSION_CLOSED_ON_DAY",
            f"{closed.message} بقي من زيادة جرده {left} {paper.currency}، "
            f"ولا تكفي لمبلغ الورقة {paper.amount}.",
            **closed.state,
            surplus_left=str(left),
        ) from None


@transaction.atomic
def post_emergency_receipt(*, actor: User, paper: Paper, attempt_key: str) -> EmergencyReceipt:
    """Post a paper receipt: take its cash into the box of its day once, then settle it.

    - The permit it names, if that could be collected that day for this amount and
      currency, is collected by a receipt of its own.
    - Otherwise, when the student is known and paid in the currency of the
      enrollment, the money becomes the student's credit, held for review. So it
      does when a charge of the permit was reduced or paid since it was issued.
    - Otherwise it is held until the student is known.

    A paper number already posted is refused, naming what it was posted as: the
    cash is never taken twice.

    The box of that day still takes its papers, or it was counted with this paper's cash
    in the drawer: then the paper is set against what that count found over, brings no
    cash in again, collects no permit, and is credit held for review or held until the
    student is known (`_box_of`).
    """
    within = students.enrollments_within(policy.collection_scope(actor))
    paper = _read_paper(paper)
    attempt = attempts.claim(
        actor=actor,
        command=POST_EMERGENCY,
        key=attempt_key,
        payload={
            "paper_number": paper.paper_number,
            "business_date": paper.business_date.isoformat(),
            "currency": paper.currency,
            "amount": str(paper.amount.quantize(_CENT)),
            "written_permit": paper.written_permit,
            "written_student_no": paper.written_student_no,
            "written_name": paper.written_name,
            **attempts.typed(note=paper.note),
        },
    )
    if attempt.replayed:
        posted: EmergencyReceipt = attempt.result()
        return posted

    # One paper number at a time, whatever day or permit it names.
    with connection.cursor() as cursor:
        cursor.execute(
            "SELECT pg_advisory_xact_lock(hashtext(%s))", [f"{POST_EMERGENCY}:{paper.paper_number}"]
        )
    already = EmergencyReceipt.objects.filter(paper_number=paper.paper_number).first()
    if already is not None:
        raise Conflict(
            "PAPER_RECEIPT_POSTED",
            f"الإيصال الورقي {paper.paper_number} رُحّل من قبل ({already.get_outcome_display()})، "
            "ولا يُقبض نقده مرة ثانية.",
            emergency_id=already.pk,
            outcome=already.outcome,
        )
    _refuse_outside_a_book(paper)

    # Who paid, as far as the paper tells.
    reason = ""
    found = (
        Permit.objects.filter(number=paper.written_permit, enrollment__in=within).first()
        if paper.written_permit is not None
        else None
    )
    named = (
        within.filter(
            Q(student__system_no=paper.written_student_no)
            | Q(student__university_no=paper.written_student_no)
        )
        .order_by("-id")
        .first()
        if paper.written_student_no
        else None
    )
    enrollment_id: int | None = None
    if found is not None:
        enrollment_id = found.enrollment_id
        # A student number written beside the permit must be the permit's student.
        if paper.written_student_no and (
            named is None or named.student_id != found.enrollment.student_id
        ):
            reason, enrollment_id = "STUDENT_MISMATCH", None
    elif named is not None:
        enrollment_id = named.pk
        reason = "PERMIT_NOT_FOUND" if paper.written_permit is not None else "NO_PERMIT"
    else:
        reason = "STUDENT_UNKNOWN"

    enrollment = (
        Enrollment.objects.select_for_update(of=("self",)).get(pk=enrollment_id)
        if enrollment_id is not None
        else None
    )
    permit = (
        Permit.objects.select_for_update(of=("self",)).select_related("year").get(pk=found.pk)
        if found is not None
        else None
    )
    if permit is not None and not reason:
        reason = _not_collectable_on(permit, paper.business_date)
        if not reason and paper.currency != permit.currency_id:
            reason = "CURRENCY_DIFFERS"
        if not reason and paper.amount != permit.total:
            reason = "AMOUNT_DIFFERS"

    receipt: Receipt | None = None
    credit: CreditEntry | None = None
    lines = list(permit.lines.order_by("id")) if permit is not None and not reason else []
    # A charge reduced or paid since the permit was issued: the cash was taken on paper
    # all the same, so it is not refused here as it is at the counter. Nothing is
    # allocated in part: the whole amount goes to review, with why.
    if lines and not fees.shares_fit([(line.charge_id, line.amount) for line in lines]):
        reason = "CHARGE_CHANGED"
    # After the enrollment, the permit and its charges, as every collection locks them.
    session, counted_in = _box_of(paper)
    if counted_in is not None and not reason:
        # A box already counted takes no receipt: the permit is not collected by this paper.
        reason = "AFTER_COUNT"
    if permit is not None and enrollment is not None and not reason:
        outcome = EmergencyReceipt.Outcome.ALLOCATED
        fees.settle([(line.charge_id, line.amount) for line in lines])
        receipt = _post_receipt(
            actor=actor,
            permit=permit,
            enrollment=enrollment,
            lines=lines,
            parts=[Part(ReceiptPart.Method.CASH, paper.currency, paper.amount)],
            valued=Valued(equivalents=[None], rates=[None], credited=ZERO, change=None),
            session=session,
            accounts={},
            business_date=paper.business_date,
            source=Receipt.Source.EMERGENCY,
        )
    elif enrollment is not None and paper.currency == enrollment.currency_id:
        outcome = EmergencyReceipt.Outcome.CREDITED
        credit = fees.add_credit(
            actor=actor,
            enrollment=enrollment,
            amount=paper.amount,
            source=CreditEntry.Source.EMERGENCY,
        )
    else:
        outcome = EmergencyReceipt.Outcome.HELD
        # A known student whose money came in another currency than they are charged in.
        if enrollment is not None:
            reason = "CURRENCY_DIFFERS"

    emergency = EmergencyReceipt.objects.create(
        paper_number=paper.paper_number,
        business_date=paper.business_date,
        session=session,
        currency_id=paper.currency,
        amount=paper.amount,
        written_permit=paper.written_permit,
        written_student_no=paper.written_student_no,
        written_name=paper.written_name,
        permit=permit,
        enrollment=enrollment,
        outcome=outcome,
        reason=reason,
        receipt=receipt,
        credit=credit,
        counted_in=counted_in,
        note=paper.note,
        posted_by=actor,
    )
    if receipt is None and counted_in is None:
        treasury.take_cash(
            actor=actor,
            session=session,
            document=emergency,
            currency=paper.currency,
            amount=paper.amount,
            on=paper.business_date,
        )
    record(
        actor=actor,
        action=POST_EMERGENCY,
        summary=(
            f"رحّل الإيصال الورقي {emergency.paper_number} ليوم "
            f"{emergency.business_date.isoformat()}: {emergency.amount} {emergency.currency_id}، "
            f"{emergency.get_outcome_display()}"
            + ("، ونقدها في زيادة جرد سبق ترحيلها" if counted_in is not None else "")
        ),
        target=emergency,
        data={
            "paper_number": emergency.paper_number,
            "business_date": emergency.business_date.isoformat(),
            "currency": emergency.currency_id,
            "amount": str(emergency.amount),
            "outcome": outcome,
            "reason": reason,
            "permit_number": permit.number if permit else None,
            "enrollment_id": enrollment.pk if enrollment else None,
            "receipt_number": receipt.number if receipt else None,
            "credit_id": credit.pk if credit else None,
            "counted_in": counted_in.pk if counted_in else None,
            "counted_session_id": counted_in.session_id if counted_in else None,
        },
    )
    attempt.complete(emergency)
    return emergency


# Deciding credit held for review (plan section 3: «الرصيد قيد المراجعة يُخصم بعد حسمه»).

DECIDE_EMERGENCY = "payments.emergency.decide"
RELEASE_EMERGENCY = "payments.emergency.release"
REJECT_EMERGENCY = "payments.emergency.reject"
DECISION_NOTE_LENGTH = 300


def _require_paper_decider(actor: User) -> None:
    if not policy.has_role(actor, Role.FINANCE_MANAGER):
        raise NotAllowed(
            "ROLE_REQUIRED",
            "إجازة رصيد قيد المراجعة أو رفضه للمدير المالي.",
            required_roles=[Role.FINANCE_MANAGER.value],
        )


@transaction.atomic
def decide_emergency_credit(
    *, actor: User, emergency_id: int, outcome: str, note: str, attempt_key: str
) -> EmergencyDecision:
    """Decide the credit a paper receipt brought: release it to be spent, or keep it held.

    Until a release, that credit counts in the student's balance and nothing spends
    it. A release makes it spendable from then on: the next permit or replacement
    takes it once, as it takes any credit, and what was issued before stays as
    issued. A rejection writes why and keeps the credit held; a release may follow
    it. Whoever posted the paper does not decide it.

    Locks: the paper, then the enrollment, as the commands that spend credit lock it.
    """
    _require_paper_decider(actor)
    if outcome not in EmergencyDecision.Outcome.values:
        raise InvalidInput("OUTCOME_INVALID", "القرار إجازة أو رفض.")
    note = " ".join(note.split())
    if not note:
        raise InvalidInput("NOTE_REQUIRED", "اكتب سبب القرار ومرجعه.")
    if len(note) > DECISION_NOTE_LENGTH:
        raise InvalidInput("NOTE_TOO_LONG", f"سبب القرار {DECISION_NOTE_LENGTH} حرفاً على الأكثر.")
    attempt = attempts.claim(
        actor=actor,
        command=DECIDE_EMERGENCY,
        key=attempt_key,
        payload={"emergency_id": emergency_id, "outcome": outcome, **attempts.typed(note=note)},
    )
    if attempt.replayed:
        decided: EmergencyDecision = attempt.result()
        return decided

    paper = (
        emergency_receipts_for(actor)
        .select_for_update(of=("self",))
        .filter(pk=emergency_id)
        .first()
    )
    if paper is None:
        raise InvalidState("PAPER_RECEIPT_NOT_FOUND", "الإيصال الورقي غير موجود.")
    if (
        paper.outcome != EmergencyReceipt.Outcome.CREDITED
        or paper.credit is None
        or paper.enrollment_id is None
    ):
        raise InvalidState(
            "PAPER_NOT_UNDER_REVIEW",
            f"الإيصال الورقي {paper.paper_number} {paper.get_outcome_display()}، "
            "وليس رصيداً قيد المراجعة.",
            outcome=paper.outcome,
        )
    enrollment = Enrollment.objects.select_for_update(of=("self",)).get(pk=paper.enrollment_id)
    standing = paper.review
    if standing == EmergencyReceipt.Review.RELEASED:
        raise InvalidState(
            "PAPER_CREDIT_RELEASED",
            f"رصيد الإيصال الورقي {paper.paper_number} أُجيز من قبل، فلا يُقرَّر ثانية.",
            review=standing,
        )
    if (
        standing == EmergencyReceipt.Review.REJECTED
        and outcome == EmergencyDecision.Outcome.REJECTED
    ):
        raise InvalidState(
            "PAPER_CREDIT_REJECTED",
            f"رصيد الإيصال الورقي {paper.paper_number} مرفوض من قبل وما زال محتجزاً.",
            review=standing,
        )
    if paper.posted_by_id == actor.pk:
        raise NotAllowed(
            "OWN_POSTING", "لا يقرّر الرصيد من رحّل ورقته. يرحّلها محصّل ويقرّرها المدير المالي."
        )

    released = outcome == EmergencyDecision.Outcome.RELEASED
    decision = EmergencyDecision.objects.create(
        paper=paper,
        outcome=outcome,
        note=note,
        release=fees.release_credit(actor=actor, entry=paper.credit) if released else None,
        decided_by=actor,
    )
    student = enrollment.student
    record(
        actor=actor,
        action=RELEASE_EMERGENCY if released else REJECT_EMERGENCY,
        summary=(
            f"{'أجاز' if released else 'رفض'} رصيد الإيصال الورقي {paper.paper_number} "
            f"للطالب {student.name_ar}: {paper.amount} {paper.currency_id}"
            + ("" if released else "، ويبقى محتجزاً")
        ),
        target=paper,
        data={
            "paper_number": paper.paper_number,
            "enrollment_id": enrollment.pk,
            "currency": paper.currency_id,
            "amount": str(paper.amount),
            "outcome": outcome,
            "note": note,
            "credit_id": paper.credit_id,
            "decision_id": decision.pk,
        },
    )
    attempt.complete(decision)
    return decision


# Paper books: the numbered books emergency receipts are written in (plan section 4).

HAND_OUT_BOOK = "payments.emergency.book.hand_out"
VOID_PAPER = "payments.emergency.book.void"
MATCH_BOOK = "payments.emergency.book.match"
BOOK_LEAVES = 1000
VOID_REASON_LENGTH = 300
_PRINTED = re.compile(r"(?P<prefix>.*?)(?P<number>[0-9]{1,9})")
_BOOKS_LOCK = "payments.emergency.book"


def _as_printed(value: str) -> str:
    """A paper's number as the posting command reads it: single spaces, upper case."""
    return " ".join(value.split()).upper()


def _split(printed: str) -> tuple[str, int, int] | None:
    """A printed number as its prefix, its number and the width it is printed at."""
    found = _PRINTED.fullmatch(printed)
    if found is None or len(printed) > 30:
        return None
    return found["prefix"], int(found["number"]), len(found["number"])


def _leaf_of(printed: str) -> tuple[PaperBook, int] | None:
    """The book a printed number is a leaf of, and which leaf, if a book handed out holds it."""
    parts = _split(printed)
    if parts is None:
        return None
    prefix, number, digits = parts
    book = (
        PaperBook.objects.select_related("holder")
        .filter(prefix=prefix, digits=digits, first_number__lte=number, last_number__gte=number)
        .first()
    )
    return None if book is None else (book, number)


def _refuse_outside_a_book(paper: Paper) -> None:
    """From the day the first book was handed out, a paper comes from a book handed out.

    Called with the paper's number locked. A paper of a day before that is taken as it
    always was: the rule does not reach back. A leaf recorded void is not posted.
    """
    found = _leaf_of(paper.paper_number)
    if found is None:
        if PaperBook.objects.filter(first_day__lte=paper.business_date).exists():
            raise InvalidState(
                "PAPER_NOT_IN_A_BOOK",
                f"الرقم {paper.paper_number} ليس في دفتر طوارئ مسلَّم. "
                "يسلّم المدير المالي الدفتر لمحصّله قبل ترحيل أوراقه.",
            )
        return
    book, leaf = found
    if PaperVoid.objects.filter(book=book, number=leaf).exists():
        raise Conflict(
            "PAPER_VOID",
            f"الورقة {paper.paper_number} مسجَّلة ملغاة في دفترها، فلا تُرحَّل.",
            book_id=book.pk,
        )


@dataclass(frozen=True)
class BookState:
    """A book as its leaves stand: which were posted, which voided, and how it was matched."""

    book: PaperBook
    posted: frozenset[int]
    void: frozenset[int]
    last_used: int | None
    matched_now: bool

    @property
    def accounted(self) -> frozenset[int]:
        return self.posted | self.void

    @property
    def reached(self) -> int | None:
        """The highest leaf posted or voided: the book was used at least this far."""
        return max(self.accounted, default=None)

    @property
    def missing(self) -> list[int]:
        """Leaves before the highest one accounted for that were neither posted nor voided."""
        reached = self.reached
        if reached is None:
            return []
        return [
            leaf
            for leaf in range(self.book.first_number, reached + 1)
            if leaf not in self.accounted
        ]

    @property
    def remaining(self) -> int:
        """Leaves not reached yet."""
        reached = self.reached
        return self.book.last_number - (self.book.first_number - 1 if reached is None else reached)

    @property
    def finished(self) -> bool:
        return self.last_used == self.book.last_number


def book_states(books: list[PaperBook], session: CashSession | None = None) -> list[BookState]:
    """How each book stands now, and whether its match in this box still holds.

    A match holds while no leaf beyond the one it named has been posted or voided since.
    """
    states = []
    for book in books:
        printed = {
            book.paper(leaf): leaf for leaf in range(book.first_number, book.last_number + 1)
        }
        posted = frozenset(
            printed[number]
            for number in EmergencyReceipt.objects.filter(paper_number__in=printed).values_list(
                "paper_number", flat=True
            )
        )
        void = frozenset(
            PaperVoid.objects.filter(book=book).values_list("number", flat=True).order_by()
        )
        matches = list(PaperCount.objects.filter(book=book).order_by("id"))
        here = [one for one in matches if session is not None and one.session_id == session.pk]
        before_any = book.first_number - 1
        reached = max(posted | void, default=before_any)
        named = here[-1].last_used if here else None
        states.append(
            BookState(
                book=book,
                posted=posted,
                void=void,
                last_used=matches[-1].last_used if matches else None,
                matched_now=bool(here) and reached <= (before_any if named is None else named),
            )
        )
    return states


def paper_book_states(books: list[PaperBook]) -> list[BookState]:
    """The books as they stand against the box open now, if one is."""
    return book_states(books, CashSession.objects.filter(status=CashSession.Status.OPEN).first())


def paper_books_for(user: User) -> QuerySet[PaperBook]:
    """The paper books, for whoever collects or reads the box. Custody is the college's:
    every book is shown to each of them."""
    if not (policy.can_collect(user) or policy.can_read_treasury(user)):
        raise NotAllowed(
            "ROLE_REQUIRED",
            "دفاتر إيصالات الطوارئ يطّلع عليها من يحصّل ومن له الخزينة.",
            required_roles=sorted({*policy.COLLECTORS, *policy.TREASURY_READERS}),
        )
    return PaperBook.objects.select_related("holder", "handed_by")


def paper_book_holders(user: User) -> QuerySet[User]:
    """Who a book may be handed to, for the finance manager who hands them out."""
    if not policy.has_role(user, Role.FINANCE_MANAGER):
        raise NotAllowed(
            "ROLE_REQUIRED",
            "تسليم دفاتر إيصالات الطوارئ للمدير المالي.",
            required_roles=[Role.FINANCE_MANAGER.value],
        )
    return policy.collectors()


def _books_in_use() -> list[PaperBook]:
    """Books with leaves still to account for: never matched to their last leaf."""
    return list(
        PaperBook.objects.select_related("holder")
        .exclude(counts__last_used=F("last_number"))
        .order_by("id")
    )


def paper_books_matched(session: CashSession) -> None:
    """Refuse the closing of a box by hand while a book in use is not matched in it.

    Registered with the treasury, which calls it with the session locked: no paper is
    posted to this box while it is asked. The plan, section 4: the day's electronic close
    waits until its papers are posted and matched. With no book handed out it asks nothing.
    """
    unmatched = [
        state.book for state in book_states(_books_in_use(), session) if not state.matched_now
    ]
    if unmatched:
        named = "، ".join(f"{book} ({book.holder.full_name})" for book in unmatched)
        raise InvalidState(
            "PAPER_BOOKS_NOT_MATCHED",
            f"لا تُقفل الخزينة قبل مطابقة دفاتر الطوارئ: {named}. "
            "يرحّل كل محصّل أوراق دفتره ثم يطابقه هو أو المدير المالي.",
            book_ids=[book.pk for book in unmatched],
        )


def _require_book_keeper(actor: User, book: PaperBook) -> None:
    """A book's leaves are answered for by whoever holds it, or by the finance manager."""
    if actor.pk != book.holder_id and not policy.has_role(actor, Role.FINANCE_MANAGER):
        raise NotAllowed(
            "NOT_THE_HOLDER",
            f"الدفتر {book} عهدة {book.holder.full_name}. "
            "يسجّل أوراقه الملغاة ويطابقه حامله أو المدير المالي.",
            holder_id=book.holder_id,
        )


@transaction.atomic
def hand_out_paper_book(
    *, actor: User, holder_id: int, first_paper: str, last_paper: str, attempt_key: str
) -> PaperBook:
    """Hand a numbered paper book to a collector: from now its leaves are answered for.

    For the finance manager alone. The book is the numbers from its first to its last as
    printed, with one prefix and one width, and no book handed out before holds any of
    them. From its day on, no paper is posted that is not a leaf of a book handed out.
    """
    if not policy.has_role(actor, Role.FINANCE_MANAGER):
        raise NotAllowed(
            "ROLE_REQUIRED",
            "تسليم دفاتر إيصالات الطوارئ للمدير المالي.",
            required_roles=[Role.FINANCE_MANAGER.value],
        )
    first = _split(_as_printed(first_paper))
    last = _split(_as_printed(last_paper))
    if first is None or last is None:
        raise InvalidInput(
            "PAPER_NUMBER_INVALID",
            "اكتب أول رقم في الدفتر وآخره كما هما مطبوعان، وكلٌّ ينتهي برقم من تسع خانات على الأكثر.",
        )
    prefix, first_number, digits = first
    if (prefix, digits) != (last[0], last[2]):
        raise InvalidInput(
            "PAPER_BOOK_MIXED", "أول الدفتر وآخره بالحروف نفسها قبل الرقم وبعدد الخانات نفسه."
        )
    last_number = last[1]
    if first_number > last_number:
        raise InvalidInput("PAPER_BOOK_BACKWARDS", "آخر رقم في الدفتر لا يسبق أوله.")
    if last_number - first_number >= BOOK_LEAVES:
        raise InvalidInput("PAPER_BOOK_TOO_LARGE", f"الدفتر {BOOK_LEAVES} ورقة على الأكثر.")
    attempt = attempts.claim(
        actor=actor,
        command=HAND_OUT_BOOK,
        key=attempt_key,
        payload={
            "holder_id": holder_id,
            "prefix": prefix,
            "digits": digits,
            "first_number": first_number,
            "last_number": last_number,
        },
    )
    if attempt.replayed:
        handed: PaperBook = attempt.result()
        return handed

    holder = User.objects.filter(pk=holder_id, is_active=True).first()
    if holder is None or not policy.can_collect(holder):
        raise InvalidState(
            "HOLDER_DOES_NOT_COLLECT",
            "الدفتر يُسلَّم لمن يحصّل: موظف حسابات أو المدير المالي، بحساب نشط.",
        )
    # One book at a time, so two handed out together are compared with each other.
    with connection.cursor() as cursor:
        cursor.execute("SELECT pg_advisory_xact_lock(hashtext(%s))", [_BOOKS_LOCK])
    held = (
        PaperBook.objects.select_related("holder")
        .filter(
            prefix=prefix,
            digits=digits,
            first_number__lte=last_number,
            last_number__gte=first_number,
        )
        .first()
    )
    if held is not None:
        raise Conflict(
            "PAPER_BOOK_OVERLAPS",
            f"الدفتر {held} مسلَّم من قبل إلى {held.holder.full_name}، وفيه بعض هذه الأرقام.",
            book_id=held.pk,
        )
    book = PaperBook.objects.create(
        prefix=prefix,
        digits=digits,
        first_number=first_number,
        last_number=last_number,
        holder=holder,
        first_day=timezone.localdate(),
        handed_by=actor,
    )
    record(
        actor=actor,
        action=HAND_OUT_BOOK,
        summary=f"سلّم دفتر إيصالات الطوارئ {book} إلى {holder.full_name}",
        target=book,
        data={
            "first_paper": book.paper(first_number),
            "last_paper": book.paper(last_number),
            "holder_id": holder.pk,
            "first_day": book.first_day.isoformat(),
        },
    )
    attempt.complete(book)
    return book


@transaction.atomic
def void_paper(*, actor: User, paper_number: str, reason: str, attempt_key: str) -> PaperVoid:
    """Record a leaf of a book void: spoiled and never used, with why.

    For the book's holder or the finance manager. A leaf already posted is not voided,
    and a void leaf is never posted: both hold the lock on the paper's number.
    """
    policy.collection_scope(actor)
    printed = _as_printed(paper_number)
    reason = " ".join(reason.split())
    if not reason:
        raise InvalidInput("REASON_REQUIRED", "اكتب سبب إلغاء الورقة.")
    if len(reason) > VOID_REASON_LENGTH:
        raise InvalidInput("REASON_TOO_LONG", f"سبب الإلغاء {VOID_REASON_LENGTH} حرفاً على الأكثر.")
    attempt = attempts.claim(
        actor=actor,
        command=VOID_PAPER,
        key=attempt_key,
        payload={"paper_number": printed, **attempts.typed(reason=reason)},
    )
    if attempt.replayed:
        recorded: PaperVoid = attempt.result()
        return recorded

    with connection.cursor() as cursor:
        cursor.execute(
            "SELECT pg_advisory_xact_lock(hashtext(%s))", [f"{POST_EMERGENCY}:{printed}"]
        )
    found = _leaf_of(printed)
    if found is None:
        raise InvalidState("PAPER_NOT_IN_A_BOOK", f"الرقم {printed or '…'} ليس في دفتر طوارئ مسلَّم.")
    book, leaf = found
    _require_book_keeper(actor, book)
    posted = EmergencyReceipt.objects.filter(paper_number=printed).first()
    if posted is not None:
        raise Conflict(
            "PAPER_RECEIPT_POSTED",
            f"الإيصال الورقي {printed} رُحّل من قبل ({posted.get_outcome_display()})، فلا يُلغى.",
            emergency_id=posted.pk,
            outcome=posted.outcome,
        )
    if PaperVoid.objects.filter(book=book, number=leaf).exists():
        raise Conflict("PAPER_VOID", f"الورقة {printed} مسجَّلة ملغاة من قبل.", book_id=book.pk)
    void = PaperVoid.objects.create(book=book, number=leaf, reason=reason, recorded_by=actor)
    record(
        actor=actor,
        action=VOID_PAPER,
        summary=f"سجّل الورقة {printed} ملغاة من دفتر الطوارئ {book}: {reason}",
        target=void,
        data={"paper_number": printed, "book_id": book.pk, "reason": reason},
    )
    attempt.complete(void)
    return void


@transaction.atomic
def match_paper_book(*, actor: User, book_id: int, last_used: str, attempt_key: str) -> PaperCount:
    """Match a book for the open box: the last leaf used so far, and none before it missing.

    For the book's holder or the finance manager, while the box is open. `last_used` is
    the leaf as printed, or nothing when no leaf of the book has been used. Every leaf up
    to it must have been posted or recorded void, and none beyond it: the box is closed by
    hand only when each book in use is matched so.

    Locks: the open box, then the book.
    """
    policy.collection_scope(actor)
    printed = _as_printed(last_used)
    attempt = attempts.claim(
        actor=actor,
        command=MATCH_BOOK,
        key=attempt_key,
        payload={"book_id": book_id, "last_used": printed},
    )
    if attempt.replayed:
        matched: PaperCount = attempt.result()
        return matched

    session = treasury.lock_open_session()
    book = (
        PaperBook.objects.select_for_update(of=("self",))
        .select_related("holder")
        .filter(pk=book_id)
        .first()
    )
    if book is None:
        raise InvalidState("PAPER_BOOK_NOT_FOUND", "دفتر الطوارئ غير موجود.")
    _require_book_keeper(actor, book)
    leaf = book.leaf(printed) if printed else None
    if printed and leaf is None:
        raise InvalidInput("PAPER_NOT_IN_THIS_BOOK", f"الرقم {printed} ليس من الدفتر {book}.")
    (state,) = book_states([book])
    upto = book.first_number - 1 if leaf is None else leaf
    missing = [
        number for number in range(book.first_number, upto + 1) if number not in state.accounted
    ]
    if missing:
        shown = "، ".join(book.paper(number) for number in missing[:10])
        raise InvalidState(
            "PAPERS_MISSING",
            f"أوراق من الدفتر {book} لم تُرحَّل ولم تُسجَّل ملغاة: {shown}"
            f"{' وغيرها' if len(missing) > 10 else ''}. تُرحَّل أو تُلغى بسببها قبل المطابقة.",
            missing=[book.paper(number) for number in missing[:50]],
            count=len(missing),
        )
    reached = state.reached
    if reached is not None and reached > upto:
        raise InvalidState(
            "LAST_USED_TOO_LOW",
            f"الورقة {book.paper(reached)} من الدفتر رُحّلت أو أُلغيت، وهي بعد الرقم المكتوب. "
            "اكتب آخر رقم استُعمل فعلاً.",
            reached=book.paper(reached),
        )
    count = PaperCount.objects.create(session=session, book=book, last_used=leaf, counted_by=actor)
    record(
        actor=actor,
        action=MATCH_BOOK,
        summary=(
            f"طابق دفتر الطوارئ {book} لخزينة {session.business_date.isoformat()}: "
            + ("لم تُستعمل منه ورقة" if leaf is None else f"آخر ما استُعمل {book.paper(leaf)}")
        ),
        target=count,
        data={
            "book_id": book.pk,
            "session_id": session.pk,
            "last_used": None if leaf is None else book.paper(leaf),
            "posted": len(state.posted),
            "void": len(state.void),
        },
    )
    attempt.complete(count)
    return count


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
            f"ما سُدِّد من البند ({amount}) لا يطابق تخصيصاته والرصيد المخصوم له."
            " لا تُعِد المحاولة، وأبلغ مدير النظام.",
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
    tuition_annual: Decimal | None = None,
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
        raise InvalidInput("REFERENCE_TOO_LONG", "مرجع القرار 80 حرفاً على الأكثر.")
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
            # Named only when typed, so a request sent before the field keeps its fingerprint.
            **({"tuition_annual": str(tuition_annual)} if tuition_annual is not None else {}),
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
        tuition_annual=tuition_annual,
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
            "tuition_annual": str(moved.tuition_annual_base),
            "tuition_typed": tuition_annual is not None,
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


# What a receipt is on the statement of a bank account it brought money into.


# What a student paid on paper before the system, for charges the system raised.

RECORD_PRIOR = "payments.prior.record"
APPROVE_PRIOR = "payments.prior.approve"
REJECT_PRIOR = "payments.prior.reject"
PRIOR_REFERENCE_LENGTH = 120
PRIOR_NOTE_LENGTH = 300


def prior_payments_for(user: User) -> QuerySet[PriorPayment]:
    """Prior payments of the enrollments whose files the user reads."""
    return PriorPayment.objects.filter(
        enrollment__in=students.enrollments_for(user)
    ).select_related("enrollment__student", "enrollment__program", "recorded_by", "decided_by")


def _prior_facts(prior: PriorPayment) -> dict[str, str | int]:
    return {
        "enrollment_id": prior.enrollment_id,
        "amount": str(prior.amount),
        "currency": prior.currency_id,
        "reference": prior.reference,
    }


def _refuse_no_room(enrollment: Enrollment) -> None:
    """One document brings in what was paid before the system, once per enrollment."""
    standing = PriorPayment.objects.filter(
        enrollment=enrollment,
        status__in=[PriorPayment.Status.AWAITING, PriorPayment.Status.APPROVED],
    ).first()
    if standing is not None:
        raise Conflict(
            "PRIOR_PAYMENT_STANDING",
            f"للطالب سداد قبل النظام {standing.get_status_display()} بمرجع {standing.reference}."
            " يُسجَّل غيره بعد رفضه فقط.",
            prior_payment_id=standing.pk,
            status=standing.status,
        )
    if fees.has_opening_balance(enrollment):
        raise Conflict(
            "OPENING_EXISTS",
            "للطالب رصيد افتتاحي من بيانات بدء التشغيل، وفيه ما سدده قبل النظام.",
        )


def _refuse_held_permit(enrollment: Enrollment) -> None:
    held = Permit.objects.filter(enrollment=enrollment, status=Permit.Status.ISSUED).first()
    if held is not None:
        raise Conflict(
            "PERMIT_OPEN",
            f"للطالب إذن قائم رقم {held.number} على ما عليه. يُلغى بسببه أو يُحصَّل قبل السداد "
            "السابق للنظام.",
            permit_id=held.pk,
            number=held.number,
        )


def _prior_amount(enrollment: Enrollment, amount: Decimal) -> None:
    if not amount.is_finite() or amount <= 0 or amount != amount.quantize(_CENT):
        raise InvalidInput("AMOUNT_INVALID", "المبلغ أكبر من صفر وبخانتين عشريتين على الأكثر.")
    due = fees.prior_due(enrollment)
    if due <= 0:
        raise InvalidState(
            "NOTHING_DUE",
            "لا متبقٍّ على الطالب من رسوم التسجيل والدراسة. قيِّده في فصله أولاً لتُنشأ مستحقاته.",
        )
    if amount > due:
        raise InvalidInput(
            "PRIOR_OVER_DUE",
            f"المبلغ أكثر من المتبقي على الطالب من رسوم التسجيل والدراسة ({due} "
            f"{enrollment.currency_id}).",
            due=str(due),
            currency=enrollment.currency_id,
        )


@transaction.atomic
def record_prior_payment(
    *, actor: User, enrollment_id: int, amount: Decimal, reference: str, attempt_key: str
) -> PriorPayment:
    """Record what a student paid on paper before the system, for the finance manager to decide.

    Nothing is paid by it yet: the charges stay owed until it is approved. It
    covers registration and tuition already raised, and no more than they owe.
    """
    writable = students.enrollments_to_write(actor)
    reference = " ".join(reference.split())
    if not reference:
        raise InvalidInput("REFERENCE_REQUIRED", "اكتب مرجع السداد كما على الورقة.")
    if len(reference) > PRIOR_REFERENCE_LENGTH:
        raise InvalidInput(
            "REFERENCE_TOO_LONG", f"مرجع السداد {PRIOR_REFERENCE_LENGTH} حرفاً على الأكثر."
        )
    attempt = attempts.claim(
        actor=actor,
        command=RECORD_PRIOR,
        key=attempt_key,
        payload={"enrollment_id": enrollment_id, "amount": str(amount), "reference": reference},
    )
    if attempt.replayed:
        recorded: PriorPayment = attempt.result()
        # The role is read again now: an answer is not kept for someone who left the department.
        if not writable.filter(pk=recorded.enrollment_id).exists():
            raise InvalidState("ENROLLMENT_NOT_FOUND", "الالتحاق غير موجود أو خارج أقسامك.")
        return recorded
    try:
        enrollment = (
            writable.select_for_update(of=("self",)).select_related("student").get(pk=enrollment_id)
        )
    except Enrollment.DoesNotExist:
        raise InvalidState("ENROLLMENT_NOT_FOUND", "الالتحاق غير موجود أو خارج أقسامك.") from None
    _refuse_no_room(enrollment)
    _prior_amount(enrollment, amount)
    prior = PriorPayment.objects.create(
        enrollment=enrollment,
        currency_id=enrollment.currency_id,
        amount=amount,
        reference=reference,
        recorded_by=actor,
    )
    record(
        actor=actor,
        action=RECORD_PRIOR,
        summary=(
            f"سجّل سداداً قبل النظام للطالب {enrollment.student.name_ar}: {amount} "
            f"{enrollment.currency_id} بمرجع {reference}، بانتظار اعتماد المدير المالي"
        ),
        target=prior,
        data=_prior_facts(prior),
    )
    attempt.complete(prior)
    return prior


def _require_prior_decider(actor: User) -> None:
    if not policy.has_role(actor, Role.FINANCE_MANAGER):
        raise NotAllowed(
            "ROLE_REQUIRED",
            "اعتماد السداد السابق للنظام أو رفضه للمدير المالي.",
            required_roles=[Role.FINANCE_MANAGER.value],
        )


def _awaiting_prior(actor: User, prior_id: int) -> PriorPayment:
    prior = (
        PriorPayment.objects.select_for_update(of=("self",))
        .select_related("enrollment__student")
        .filter(pk=prior_id)
        .first()
    )
    if prior is None:
        raise InvalidState("PRIOR_PAYMENT_NOT_FOUND", "السداد السابق للنظام غير موجود.")
    if prior.status != PriorPayment.Status.AWAITING:
        raise InvalidState(
            "PRIOR_PAYMENT_DECIDED",
            f"هذا السداد {prior.get_status_display()} من قبل، فلا يُقرَّر ثانية.",
            status=prior.status,
        )
    if prior.recorded_by_id == actor.pk:
        raise NotAllowed("OWN_RECORD", "لا يقرّر السداد من سجّله. يسجّله مسجل ويقرّره المدير المالي.")
    return prior


@transaction.atomic
def approve_prior_payment(*, actor: User, prior_id: int, attempt_key: str) -> PriorPayment:
    """Approve a prior payment: its amount pays the charges, and nothing enters a box.

    The amount comes in as an opening balance's credit under the paper's
    reference and goes onto the registration and tuition the student owes.
    Refused while a permit stands on them, and when they now owe less than it.
    Locks: the prior payment, the enrollment, then its charges.
    """
    _require_prior_decider(actor)
    attempt = attempts.claim(
        actor=actor, command=APPROVE_PRIOR, key=attempt_key, payload={"prior_id": prior_id}
    )
    if attempt.replayed:
        approved: PriorPayment = attempt.result()
        return approved
    prior = _awaiting_prior(actor, prior_id)
    enrollment = Enrollment.objects.select_for_update(of=("self",)).get(pk=prior.enrollment_id)
    _refuse_held_permit(enrollment)
    if fees.has_opening_balance(enrollment):
        raise Conflict(
            "OPENING_EXISTS",
            "للطالب رصيد افتتاحي من بيانات بدء التشغيل، وفيه ما سدده قبل النظام.",
        )
    opening = fees.bring_prior_payment(
        actor=actor, enrollment=enrollment, reference=prior.reference, amount=prior.amount
    )
    prior.status = PriorPayment.Status.APPROVED
    prior.decided_by = actor
    prior.decided_at = timezone.now()
    prior.opening = opening
    prior.save()
    record(
        actor=actor,
        action=APPROVE_PRIOR,
        summary=(
            f"اعتمد السداد السابق للنظام للطالب {prior.enrollment.student.name_ar}: "
            f"{prior.amount} {prior.currency_id} بمرجع {prior.reference}، بلا قبض في الخزينة"
        ),
        target=prior,
        data={**_prior_facts(prior), "opening_id": opening.pk},
    )
    attempt.complete(prior)
    return prior


@transaction.atomic
def reject_prior_payment(*, actor: User, prior_id: int, reason: str) -> PriorPayment:
    """Reject a prior payment for a reason. Nothing is paid, and another may be recorded."""
    _require_prior_decider(actor)
    reason = " ".join(reason.split())
    if not reason:
        raise InvalidInput("REASON_REQUIRED", "اكتب سبب الرفض.")
    if len(reason) > PRIOR_NOTE_LENGTH:
        raise InvalidInput("REASON_TOO_LONG", f"سبب الرفض {PRIOR_NOTE_LENGTH} حرفاً على الأكثر.")
    prior = _awaiting_prior(actor, prior_id)
    prior.status = PriorPayment.Status.REJECTED
    prior.decided_by = actor
    prior.decided_at = timezone.now()
    prior.decision_note = reason
    prior.save()
    record(
        actor=actor,
        action=REJECT_PRIOR,
        summary=(
            f"رفض السداد السابق للنظام للطالب {prior.enrollment.student.name_ar} "
            f"بمرجع {prior.reference}: {reason}"
        ),
        target=prior,
        data={**_prior_facts(prior), "reason": reason},
    )
    return prior


def receipts_on_statement(account: BankAccount, ids: list[int]) -> dict[int, treasury.Described]:
    """Each receipt's number and the bank's reference for what it brought into the account.

    A receipt takes one transfer in each currency, and an account is in one
    currency, so a receipt has one reference in an account.
    """
    references = dict(
        ReceiptPart.objects.filter(receipt_id__in=ids, bank_account=account).values_list(
            "receipt_id", "bank_reference"
        )
    )
    return {
        receipt.pk: treasury.Described(
            number=receipt.number, reference=references.get(receipt.pk, "")
        )
        for receipt in Receipt.objects.filter(pk__in=ids).only("id", "number")
    }
