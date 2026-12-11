"""Commands and readings on spending.

The kinds of expense are reference data, not financial documents: adding or
changing one takes no attempt key. Sent twice, the second arrival is told the
name is taken, and nothing changes.

A request is a financial document: each command on it takes an attempt key, locks
the request, checks its state, writes, and records what it did, in one transaction.
"""

from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from typing import Any

from django.db import IntegrityError, models, transaction
from django.utils import timezone

from apps.access import policy
from apps.access.models import Role
from apps.audit import attempts
from apps.audit.numbering import next_number
from apps.audit.services import record
from apps.expenses.models import (
    DEAN_REFERENCE_PREFIX,
    DeanDecision,
    ExpenseRequest,
    ExpenseType,
    ExpenseVoucher,
)
from apps.identity.models import User
from apps.kernel.errors import Conflict, InvalidInput, InvalidState, NotAllowed
from apps.kernel.letters import by_name
from apps.treasury import services as treasury
from apps.treasury.models import Currency, MoneyMovement

NAME_LENGTH = 120


def expense_types_for(user: User) -> models.QuerySet[ExpenseType]:
    """Every kind of expense, those in use first. Read by whoever prepares spending."""
    policy.require_spending(user)
    return ExpenseType.objects.order_by("-is_active", *by_name("name"), "id")


def _checked_name(name: str) -> str:
    name = " ".join(name.split())
    if not name:
        raise InvalidInput("NAME_REQUIRED", "اكتب اسم نوع المصروف.")
    if len(name) > NAME_LENGTH:
        raise InvalidInput(
            "NAME_TOO_LONG", f"اسم نوع المصروف {NAME_LENGTH} حرفاً على الأكثر.", limit=NAME_LENGTH
        )
    return name


def _refuse_twin(name: str, *, other_than: int | None = None) -> None:
    twins = ExpenseType.objects.filter(name__iexact=name)
    if other_than is not None:
        twins = twins.exclude(pk=other_than)
    twin = twins.first()
    if twin is not None:
        raise Conflict(
            "EXPENSE_TYPE_EXISTS",
            f"نوع المصروف «{twin.name}» موجود من قبل.",
            expense_type_id=twin.pk,
        )


def _saved(kind: ExpenseType, name: str) -> None:
    """Writes the row; a twin written beside it between the check and here is refused too."""
    try:
        with transaction.atomic():
            kind.save()
    except IntegrityError:
        _refuse_twin(name, other_than=kind.pk)
        raise


@transaction.atomic
def add_expense_type(*, actor: User, name: str) -> ExpenseType:
    policy.require_spending(actor, manage=True)
    name = _checked_name(name)
    _refuse_twin(name)
    kind = ExpenseType(name=name, created_by=actor)
    _saved(kind, name)
    record(
        actor=actor,
        action="expenses.type.add",
        summary=f"أضاف نوع المصروف «{name}»",
        target=kind,
        data={"name": name},
    )
    return kind


@transaction.atomic
def change_expense_type(
    *, actor: User, type_id: int, name: str | None = None, is_active: bool | None = None
) -> ExpenseType:
    """Renames a kind or puts it out of use, or back. What was paid under it keeps it."""
    policy.require_spending(actor, manage=True)
    kind = ExpenseType.objects.select_for_update().filter(pk=type_id).first()
    if kind is None:
        raise InvalidState("EXPENSE_TYPE_NOT_FOUND", "نوع المصروف غير موجود.")
    if name is None and is_active is None:
        raise InvalidInput("NOTHING_TO_CHANGE", "اكتب الاسم الجديد أو اختر إيقاف النوع أو إعادته.")
    before = {"name": kind.name, "is_active": kind.is_active}
    if name is not None:
        name = _checked_name(name)
        _refuse_twin(name, other_than=kind.pk)
        kind.name = name
    if is_active is not None:
        kind.is_active = is_active
    after = {"name": kind.name, "is_active": kind.is_active}
    if after == before:
        return kind
    _saved(kind, kind.name)
    record(
        actor=actor,
        action="expenses.type.change",
        summary=f"غيّر نوع المصروف «{before['name']}»",
        target=kind,
        data={"before": before, "after": after},
    )
    return kind


# Requests.

SUBMIT = "expenses.request.submit"
CHANGE = "expenses.request.change"
APPROVE = "expenses.request.record_approval"
CANCEL = "expenses.request.cancel"

PAYEE_LENGTH = 160
TEXT_LENGTH = 500
REFERENCE_LENGTH = 120
_CENT = Decimal("0.01")

# What may still change, and what may be cancelled: nothing paid, cancelled or rejected.
# A request the dean returned is changed and goes back to the dean as a new version.
OPEN_STATES = (
    ExpenseRequest.Status.AWAITING_APPROVAL,
    ExpenseRequest.Status.APPROVED,
    ExpenseRequest.Status.RETURNED,
)


@dataclass(frozen=True)
class NewRequest:
    type_id: int
    payee: str
    purpose: str
    expense_date: date
    currency: str
    amount: Decimal
    source: str = ExpenseRequest.Source.CASH


def expense_requests_for(user: User) -> models.QuerySet[ExpenseRequest]:
    """Every request, the latest first, with the dean's decisions on it. Read by whoever
    prepares spending, and by the dean while the dean's account is on."""
    policy.require_reading_spending(user)
    return (
        ExpenseRequest.objects.select_related(
            "type", "created_by", "approval_recorded_by", "cancelled_by", "voucher"
        )
        .prefetch_related(
            models.Prefetch(
                "decisions",
                queryset=DeanDecision.objects.select_related("decided_by").order_by("-number"),
            )
        )
        .order_by("-number")
    )


def _one_line(text: str) -> str:
    return " ".join(text.split())


def _checked_request(new: NewRequest, today: date) -> NewRequest:
    payee = _one_line(new.payee)
    purpose = _one_line(new.purpose)
    if not payee:
        raise InvalidInput("PAYEE_REQUIRED", "اكتب اسم المستفيد.")
    if len(payee) > PAYEE_LENGTH:
        raise InvalidInput("PAYEE_TOO_LONG", f"اسم المستفيد {PAYEE_LENGTH} حرفاً على الأكثر.")
    if not purpose:
        raise InvalidInput("PURPOSE_REQUIRED", "اكتب بيان الصرف: ماذا يُدفع ولماذا.")
    if len(purpose) > TEXT_LENGTH:
        raise InvalidInput("PURPOSE_TOO_LONG", f"البيان {TEXT_LENGTH} حرف على الأكثر.")
    amount = new.amount
    if amount <= 0 or amount != amount.quantize(_CENT):
        raise InvalidInput("AMOUNT_INVALID", "المبلغ أكبر من صفر وبخانتين عشريتين على الأكثر.")
    if new.expense_date > today:
        raise InvalidInput(
            "EXPENSE_DATE_INVALID",
            f"تاريخ المصروف لا يكون بعد اليوم {today.isoformat()}.",
            latest=today.isoformat(),
        )
    if new.source not in ExpenseRequest.Source.values:
        raise InvalidInput(
            "SOURCE_UNKNOWN",
            "مصدر الدفع المتاح الخزينة. الدفع المباشر من البنك ينتظر قرار الكلية.",
            sources=list(ExpenseRequest.Source.values),
        )
    return NewRequest(
        type_id=new.type_id,
        payee=payee,
        purpose=purpose,
        expense_date=new.expense_date,
        currency=new.currency.strip().upper(),
        amount=amount,
        source=new.source,
    )


def _usable_type(type_id: int, *, current: ExpenseType | None = None) -> ExpenseType:
    """A kind in use. A request keeps a kind stopped after it was written, but takes no new one."""
    kind = ExpenseType.objects.filter(pk=type_id).first()
    if kind is None:
        raise InvalidState("EXPENSE_TYPE_NOT_FOUND", "نوع المصروف غير موجود.")
    if not kind.is_active and kind != current:
        raise InvalidState(
            "EXPENSE_TYPE_INACTIVE",
            f"نوع المصروف «{kind.name}» موقوف الاستعمال."
            " اختر نوعاً آخر، أو يعيده المدير المالي من أنواع المصروفات.",
        )
    return kind


def _usable_currency(code: str) -> Currency:
    currency = Currency.objects.filter(code=code, is_active=True).first()
    if currency is None:
        raise InvalidInput("CURRENCY_UNKNOWN", f"العملة {code} غير معروفة أو غير نشطة.")
    return currency


def _facts(request: ExpenseRequest) -> dict[str, Any]:
    return {
        "type_id": request.type_id,
        "payee": request.payee,
        "purpose": request.purpose,
        "expense_date": request.expense_date.isoformat(),
        "currency": request.currency_id,
        "amount": str(request.amount),
        "source": request.source,
    }


@transaction.atomic
def submit_expense_request(*, actor: User, new: NewRequest, attempt_key: str) -> ExpenseRequest:
    """Write a request to pay, numbered, waiting for the dean's approval on paper."""
    policy.require_spending(actor)
    checked = _checked_request(new, timezone.localdate())
    attempt = attempts.claim(
        actor=actor,
        command=SUBMIT,
        key=attempt_key,
        payload=_payload(checked),
    )
    if attempt.replayed:
        replayed: ExpenseRequest = attempt.result()
        return replayed
    kind = _usable_type(checked.type_id)
    currency = _usable_currency(checked.currency)
    request = ExpenseRequest.objects.create(
        number=next_number(SUBMIT),
        type=kind,
        payee=checked.payee,
        purpose=checked.purpose,
        expense_date=checked.expense_date,
        currency=currency,
        amount=checked.amount,
        source=checked.source,
        status=ExpenseRequest.Status.AWAITING_APPROVAL,
        created_by=actor,
    )
    record(
        actor=actor,
        action=SUBMIT,
        summary=(
            f"أعدّ طلب الصرف {request.number}: {checked.amount} {checked.currency} "
            f"إلى {checked.payee}"
        ),
        target=request,
        data=_facts(request),
    )
    attempt.complete(request)
    return request


def _locked(request_id: int) -> ExpenseRequest:
    request = ExpenseRequest.objects.select_for_update().filter(pk=request_id).first()
    if request is None:
        raise InvalidState("EXPENSE_REQUEST_NOT_FOUND", "طلب الصرف غير موجود.")
    return request


def _refuse_closed(request: ExpenseRequest) -> None:
    if request.status not in OPEN_STATES:
        raise InvalidState(
            "EXPENSE_REQUEST_CLOSED",
            f"طلب الصرف {request.number} {request.get_status_display()}، فلا يتغير.",
            status=request.status,
        )


def _refuse_other_version(request: ExpenseRequest, version: int) -> None:
    if request.version != version:
        raise Conflict(
            "EXPENSE_REQUEST_CHANGED",
            f"تغيّر طلب الصرف {request.number} بعد أن فتحته: هو الآن في نسخته "
            f"{request.version}. راجعه من جديد.",
            version=request.version,
            status=request.status,
        )


@transaction.atomic
def change_expense_request(
    *, actor: User, request_id: int, version: int, new: NewRequest, attempt_key: str
) -> ExpenseRequest:
    """Rewrite a request not yet paid. Any change counts a new version and voids its approval,
    which must then be given again to what the request now says."""
    policy.require_spending(actor)
    checked = _checked_request(new, timezone.localdate())
    attempt = attempts.claim(
        actor=actor,
        command=CHANGE,
        key=attempt_key,
        payload={"request_id": request_id, "version": version, **_payload(checked)},
    )
    if attempt.replayed:
        replayed: ExpenseRequest = attempt.result()
        return replayed
    request = _locked(request_id)
    _refuse_closed(request)
    _refuse_other_version(request, version)
    before = _facts(request)
    request.type = _usable_type(checked.type_id, current=request.type)
    request.currency = _usable_currency(checked.currency)
    request.payee = checked.payee
    request.purpose = checked.purpose
    request.expense_date = checked.expense_date
    request.amount = checked.amount
    request.source = checked.source
    after = _facts(request)
    if after == before:
        raise InvalidInput("NOTHING_TO_CHANGE", "لم يتغير شيء في الطلب. عدّل ما تريد ثم احفظ.")
    voided = request.status == ExpenseRequest.Status.APPROVED
    voided_reference = request.approval_reference
    was_returned = request.status == ExpenseRequest.Status.RETURNED
    request.version += 1
    request.status = ExpenseRequest.Status.AWAITING_APPROVAL
    request.approval_reference = ""
    request.approval_date = None
    request.approval_recorded_by = None
    request.approval_recorded_at = None
    request.save()
    record(
        actor=actor,
        action=CHANGE,
        summary=(
            f"عدّل طلب الصرف {request.number} إلى نسخته {request.version}"
            + (f"، فبطل تصديقه {voided_reference}" if voided else "")
            + ("، بعد أن أعاده العميد للتعديل" if was_returned else "")
        ),
        target=request,
        data={
            "before": before,
            "after": after,
            "version": request.version,
            "voided_approval": voided_reference if voided else None,
        },
    )
    attempt.complete(request)
    return request


def _payload(checked: NewRequest) -> dict[str, str | int]:
    return {
        "type_id": checked.type_id,
        "payee": checked.payee,
        "purpose": checked.purpose,
        "expense_date": checked.expense_date.isoformat(),
        "currency": checked.currency,
        "amount": str(checked.amount),
        "source": checked.source,
    }


def _require_finance_manager(actor: User, what: str) -> None:
    if not policy.has_role(actor, Role.FINANCE_MANAGER):
        raise NotAllowed(
            "ROLE_REQUIRED", f"{what} للمدير المالي.", required_roles=[Role.FINANCE_MANAGER.value]
        )


@transaction.atomic
def record_paper_approval(
    *,
    actor: User,
    request_id: int,
    version: int,
    reference: str,
    approved_on: date,
    attempt_key: str,
) -> ExpenseRequest:
    """Write the dean's approval given on paper: its reference and its day, for the version
    the finance manager has in front of them. Nothing is paid without it."""
    _require_finance_manager(actor, "تسجيل التصديق الورقي")
    reference = _one_line(reference)
    if not reference:
        raise InvalidInput("APPROVAL_REFERENCE_REQUIRED", "اكتب مرجع التصديق كما على الورقة.")
    if len(reference) > REFERENCE_LENGTH:
        raise InvalidInput(
            "APPROVAL_REFERENCE_TOO_LONG", f"مرجع التصديق {REFERENCE_LENGTH} حرفاً على الأكثر."
        )
    if reference.upper().startswith(DEAN_REFERENCE_PREFIX):
        raise InvalidInput(
            "APPROVAL_REFERENCE_RESERVED",
            f"المراجع التي تبدأ بـ {DEAN_REFERENCE_PREFIX} لقرارات العميد في النظام. "
            "اكتب مرجع الورقة كما هو.",
        )
    today = timezone.localdate()
    if approved_on > today:
        raise InvalidInput(
            "APPROVAL_DATE_INVALID",
            f"تاريخ التصديق لا يكون بعد اليوم {today.isoformat()}.",
            latest=today.isoformat(),
        )
    attempt = attempts.claim(
        actor=actor,
        command=APPROVE,
        key=attempt_key,
        payload={
            "request_id": request_id,
            "version": version,
            "reference": reference,
            "approved_on": approved_on.isoformat(),
        },
    )
    if attempt.replayed:
        replayed: ExpenseRequest = attempt.result()
        return replayed
    request = _locked(request_id)
    if request.status != ExpenseRequest.Status.AWAITING_APPROVAL:
        raise InvalidState(
            "EXPENSE_REQUEST_NOT_AWAITING",
            f"طلب الصرف {request.number} {request.get_status_display()}، فلا يُسجَّل له تصديق.",
            status=request.status,
            approval_reference=request.approval_reference,
        )
    _refuse_other_version(request, version)
    if approved_on < timezone.localdate(request.created_at):
        raise InvalidInput(
            "APPROVAL_BEFORE_REQUEST",
            "تاريخ التصديق قبل إعداد الطلب في النظام. التصديق يكون على الطلب المطبوع منه.",
            earliest=timezone.localdate(request.created_at).isoformat(),
        )
    request.status = ExpenseRequest.Status.APPROVED
    request.approval_reference = reference
    request.approval_date = approved_on
    request.approval_recorded_by = actor
    request.approval_recorded_at = timezone.now()
    request.save()
    record(
        actor=actor,
        action=APPROVE,
        summary=f"سجّل التصديق الورقي {reference} لطلب الصرف {request.number}",
        target=request,
        data={
            "version": request.version,
            "reference": reference,
            "approved_on": approved_on.isoformat(),
        },
    )
    attempt.complete(request)
    return request


@transaction.atomic
def cancel_expense_request(
    *, actor: User, request_id: int, reason: str, attempt_key: str
) -> ExpenseRequest:
    """Close a request that will not be paid, with why. It stays, numbered, as it was."""
    _require_finance_manager(actor, "إلغاء طلب الصرف")
    reason = _one_line(reason)
    if not reason:
        raise InvalidInput("CANCEL_REASON_REQUIRED", "اكتب سبب إلغاء الطلب.")
    if len(reason) > TEXT_LENGTH:
        raise InvalidInput("CANCEL_REASON_TOO_LONG", f"السبب {TEXT_LENGTH} حرف على الأكثر.")
    attempt = attempts.claim(
        actor=actor,
        command=CANCEL,
        key=attempt_key,
        payload={"request_id": request_id, "reason": reason},
    )
    if attempt.replayed:
        replayed: ExpenseRequest = attempt.result()
        return replayed
    request = _locked(request_id)
    _refuse_closed(request)
    was = request.status
    request.status = ExpenseRequest.Status.CANCELLED
    request.cancel_reason = reason
    request.cancelled_by = actor
    request.cancelled_at = timezone.now()
    request.save()
    record(
        actor=actor,
        action=CANCEL,
        summary=f"ألغى طلب الصرف {request.number}: {reason}",
        target=request,
        data={"was": was, "reason": reason, "version": request.version},
    )
    attempt.complete(request)
    return request


# The dean's decision in the system: an add-on behind FEATURE_DEAN_APPROVAL. Off, the dean
# approves on paper and the finance manager writes the reference, as above. On, both stand:
# the paper approval stays the fallback for a day the dean cannot sign in.

DECIDE = "expenses.request.dean_decide"


def _checked_decision(decision: str, reason: str) -> str:
    if decision not in DeanDecision.Decision.values:
        raise InvalidInput(
            "DECISION_UNKNOWN",
            "القرار تصديق أو إعادة للتعديل أو رفض.",
            allowed=list(DeanDecision.Decision.values),
        )
    reason = _one_line(reason)
    if decision == DeanDecision.Decision.APPROVED:
        if reason:
            raise InvalidInput(
                "DECISION_REASON_NOT_ASKED", "التصديق بلا سبب. السبب للإعادة والرفض."
            )
        return reason
    if not reason:
        what = "إعادته" if decision == DeanDecision.Decision.RETURNED else "رفضه"
        raise InvalidInput("DECISION_REASON_REQUIRED", f"اكتب سبب {what}.")
    if len(reason) > TEXT_LENGTH:
        raise InvalidInput("DECISION_REASON_TOO_LONG", f"السبب {TEXT_LENGTH} حرف على الأكثر.")
    return reason


@transaction.atomic
def decide_as_dean(
    *,
    actor: User,
    request_id: int,
    version: int,
    decision: str,
    reason: str = "",
    attempt_key: str,
) -> DeanDecision:
    """The dean approves, returns for changes, or rejects the version of a request in front
    of them. The decision keeps what it was given on; an approval's number is the approval
    reference the request and its voucher carry. A rejection is final."""
    if not policy.has_role(actor, Role.DEAN):
        raise NotAllowed(
            "ROLE_REQUIRED", "القرار على طلب الصرف للعميد.", required_roles=[Role.DEAN.value]
        )
    if not policy.dean_approval_on():
        raise NotAllowed(
            "DEAN_APPROVAL_OFF",
            "تصديق العميد في النظام غير مفعَّل. يصدّق العميد ورقياً ويسجّل المدير المالي المرجع.",
        )
    reason = _checked_decision(decision, reason)
    attempt = attempts.claim(
        actor=actor,
        command=DECIDE,
        key=attempt_key,
        payload={
            "request_id": request_id,
            "version": version,
            "decision": decision,
            "reason": reason,
        },
    )
    if attempt.replayed:
        replayed: DeanDecision = attempt.result()
        return replayed
    request = _locked(request_id)
    if request.status != ExpenseRequest.Status.AWAITING_APPROVAL:
        raise InvalidState(
            "EXPENSE_REQUEST_NOT_AWAITING",
            f"طلب الصرف {request.number} {request.get_status_display()}، فلا قرار عليه.",
            status=request.status,
            approval_reference=request.approval_reference,
        )
    _refuse_other_version(request, version)
    if request.created_by_id == actor.pk:
        raise NotAllowed(
            "DEAN_OWN_REQUEST",
            f"أعددت طلب الصرف {request.number} بنفسك، فلا تقرر عليه. "
            "يصدّق عليه من ينوب عنك، أو يُصدَّق ورقياً.",
        )
    made = DeanDecision.objects.create(
        number=next_number(DECIDE),
        request=request,
        version=request.version,
        decision=decision,
        reason=reason,
        type=request.type,
        payee=request.payee,
        purpose=request.purpose,
        expense_date=request.expense_date,
        currency=request.currency,
        amount=request.amount,
        source=request.source,
        decided_by=actor,
    )
    if decision == DeanDecision.Decision.APPROVED:
        request.status = ExpenseRequest.Status.APPROVED
        request.approval_reference = made.reference
        request.approval_date = timezone.localdate()
        request.approval_recorded_by = actor
        request.approval_recorded_at = timezone.now()
        summary = f"صدّق العميد على طلب الصرف {request.number} بالقرار {made.reference}"
    elif decision == DeanDecision.Decision.RETURNED:
        request.status = ExpenseRequest.Status.RETURNED
        summary = f"أعاد العميد طلب الصرف {request.number} للتعديل: {reason}"
    else:
        request.status = ExpenseRequest.Status.REJECTED
        summary = f"رفض العميد طلب الصرف {request.number}: {reason}"
    request.save()
    record(
        actor=actor,
        action=DECIDE,
        summary=summary,
        target=request,
        data={
            "decision": decision,
            "decision_number": made.number,
            "version": request.version,
            "reason": reason,
            "facts": _facts(request),
        },
    )
    attempt.complete(made)
    return made


# Paying out of the box.

PAY = "expenses.request.pay"


def expense_vouchers_for(user: User) -> models.QuerySet[ExpenseVoucher]:
    """Every voucher, the latest first. Read by whoever prepares spending, and by the dean."""
    policy.require_reading_spending(user)
    return ExpenseVoucher.objects.select_related("request", "request__type", "paid_by").order_by(
        "-number"
    )


def _refuse_unapproved(request: ExpenseRequest) -> None:
    """Nothing is paid without its approval, nor paid twice, nor paid once cancelled."""
    if request.status == ExpenseRequest.Status.APPROVED:
        return
    if request.status == ExpenseRequest.Status.AWAITING_APPROVAL:
        raise InvalidState(
            "APPROVAL_REQUIRED",
            f"طلب الصرف {request.number} بلا مرجع تصديق، فلا يُصرف. "
            "يسجّل المدير المالي التصديق الورقي أولاً.",
            status=request.status,
        )
    if request.status == ExpenseRequest.Status.PAID:
        voucher = ExpenseVoucher.objects.get(request=request)
        raise InvalidState(
            "EXPENSE_REQUEST_PAID",
            f"صُرف طلب الصرف {request.number} من قبل بسند الصرف {voucher.number}.",
            status=request.status,
            voucher_id=voucher.pk,
            voucher_number=voucher.number,
        )
    raise InvalidState(
        "EXPENSE_REQUEST_CLOSED",
        f"طلب الصرف {request.number} {request.get_status_display()}، فلا يُصرف.",
        status=request.status,
    )


@transaction.atomic
def pay_expense_request(
    *, actor: User, request_id: int, version: int, note: str = "", attempt_key: str
) -> ExpenseVoucher:
    """Pay an approved request in cash out of today's box, with a numbered voucher.

    The box must hold the amount in the request's currency; the request becomes paid
    and is not touched again.
    """
    policy.require_spending(actor)
    note = _one_line(note)
    if len(note) > TEXT_LENGTH:
        raise InvalidInput("NOTE_TOO_LONG", f"الملاحظة {TEXT_LENGTH} حرف على الأكثر.")
    attempt = attempts.claim(
        actor=actor,
        command=PAY,
        key=attempt_key,
        payload={"request_id": request_id, "version": version, "note": note},
    )
    if attempt.replayed:
        replayed: ExpenseVoucher = attempt.result()
        return replayed
    request = _locked(request_id)
    _refuse_unapproved(request)
    _refuse_other_version(request, version)
    session = treasury.lock_open_session()
    voucher = ExpenseVoucher.objects.create(
        number=next_number(PAY),
        request=request,
        version=request.version,
        payee=request.payee,
        currency=request.currency,
        amount=request.amount,
        approval_reference=request.approval_reference,
        session=session,
        business_date=timezone.localdate(),
        note=note,
        paid_by=actor,
    )
    treasury.take_cash(
        actor=actor,
        session=session,
        document=voucher,
        currency=request.currency_id,
        amount=request.amount,
        direction=MoneyMovement.Direction.OUT,
    )
    request.status = ExpenseRequest.Status.PAID
    request.save(update_fields=["status"])
    record(
        actor=actor,
        action=PAY,
        summary=(
            f"صرف طلب الصرف {request.number} بسند الصرف {voucher.number}: "
            f"{voucher.amount} {voucher.currency_id} إلى {voucher.payee}"
        ),
        target=voucher,
        data={
            "request_id": request.pk,
            "version": voucher.version,
            "currency": voucher.currency_id,
            "amount": str(voucher.amount),
            "approval_reference": voucher.approval_reference,
            "business_date": voucher.business_date.isoformat(),
            "note": note,
        },
    )
    attempt.complete(voucher)
    return voucher
