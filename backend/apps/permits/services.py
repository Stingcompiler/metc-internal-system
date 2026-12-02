"""Commands and readings on payment permits.

Issuing a permit creates a financial document, so the command takes an attempt
key: sent twice with one key, it answers with the permit the first arrival
issued. Locks are taken in the order every command uses: the year, then the
enrollment, then the number counter.
"""

from datetime import date
from decimal import Decimal

from django.db import transaction
from django.db.models import Case, Q, QuerySet, When
from django.utils import timezone

from apps.audit import attempts
from apps.audit.numbering import next_number
from apps.audit.services import record
from apps.college.models import AcademicYear, FeeType, Term
from apps.fees.models import Charge
from apps.identity.models import User
from apps.kernel.errors import Conflict, InvalidInput, InvalidState
from apps.permits.models import Permit, PermitLine
from apps.students import services as students
from apps.students.models import Enrollment, Student, TermRegistration

ISSUE = "permits.issue"
DOCUMENT = "permit"
_CENT = Decimal("0.01")

# Within a term the registration share is collected before tuition.
_ORDER: tuple[str, ...] = (FeeType.REGISTRATION.value, FeeType.TUITION.value)


def _position(charge: Charge) -> tuple[int, int]:
    rank = _ORDER.index(charge.fee_type) if charge.fee_type in _ORDER else len(_ORDER)
    return rank, charge.pk


def _spread(amount: Decimal, charges: list[Charge]) -> list[tuple[Charge, Decimal]]:
    """Lay an amount over what remains of each charge, in the order they are collected."""
    lines: list[tuple[Charge, Decimal]] = []
    left = amount
    for charge in charges:
        share = min(left, charge.remaining)
        if share > 0:
            lines.append((charge, share))
            left -= share
    return lines


# Reading within scope.


def permits_for(user: User) -> QuerySet[Permit]:
    """Permits of enrollments whose files the user may read. Use it instead of Permit.objects."""
    return (
        Permit.objects.filter(enrollment__in=students.enrollments_for(user))
        .select_related(
            "enrollment__student", "enrollment__program__department", "created_by", "cancelled_by"
        )
        .prefetch_related("lines__charge__term__year")
    )


def search(permits: QuerySet[Permit], text: str) -> QuerySet[Permit]:
    """Narrow to a permit by its number, or to the permits of the students the text finds.

    Digits may be a permit's number or part of a student's: the permit with
    that very number comes first, since that is what a clerk reads off the paper.
    """
    text = text.strip()
    if not text:
        return permits
    found = Q(enrollment__student__in=students.search(Student.objects.all(), text))
    if not (text.isascii() and text.isdigit()):
        return permits.filter(found)
    number = int(text)
    return (
        permits.filter(found | Q(number=number))
        .annotate(other=Case(When(number=number, then=0), default=1))
        .order_by("other", "-number")
    )


def in_state(permits: QuerySet[Permit], state: str) -> QuerySet[Permit]:
    """Narrow to permits in one state, as `Permit.state_on` names it today."""
    today = timezone.localdate()
    if state == Permit.EXPIRED:
        return permits.filter(status=Permit.Status.ISSUED, expires_on__lt=today)
    if state == Permit.Status.ISSUED:
        return permits.filter(status=Permit.Status.ISSUED, expires_on__gte=today)
    return permits.filter(status=state)


# Commands.


@transaction.atomic
def issue_permit(
    *,
    actor: User,
    enrollment_id: int,
    term_id: int,
    expires_on: date,
    attempt_key: str,
    amount: Decimal | None = None,
) -> Permit:
    """Issue a permit for what a student owes for one term they are registered in.

    Without an amount the permit is for all that remains of the term. A smaller
    amount is laid over the registration share first, then tuition.
    """
    writable = students.enrollments_to_write(actor)
    if amount is not None and amount != amount.quantize(_CENT):
        raise InvalidInput("AMOUNT_NOT_IN_CENTS", "المبلغ بخانتين عشريتين على الأكثر.")
    attempt = attempts.claim(
        actor=actor,
        command=ISSUE,
        key=attempt_key,
        payload={
            "enrollment_id": enrollment_id,
            "term_id": term_id,
            "expires_on": expires_on.isoformat(),
            # The same amount however it was written: 250 and 250.00 are one request.
            "amount": None if amount is None else str(amount.quantize(_CENT)),
        },
    )
    if attempt.replayed:
        permit: Permit = attempt.result()
        # The role is read again now: an answer is not kept for someone who left the department.
        if not writable.filter(pk=permit.enrollment_id).exists():
            raise InvalidState("ENROLLMENT_NOT_FOUND", "الالتحاق غير موجود أو خارج أقسامك.")
        return permit

    term = Term.objects.filter(pk=term_id).first()
    if term is None:
        raise InvalidState("TERM_NOT_FOUND", "الفصل غير موجود.")
    year = AcademicYear.objects.select_for_update().get(pk=term.year_id)
    if not year.is_open:
        raise InvalidState(
            "YEAR_CLOSED", f"العام {year.name} مغلق ولا يصدر فيه إذن.", status=year.status
        )
    try:
        enrollment = (
            writable.select_for_update(of=("self",)).select_related("student").get(pk=enrollment_id)
        )
    except Enrollment.DoesNotExist:
        raise InvalidState("ENROLLMENT_NOT_FOUND", "الالتحاق غير موجود أو خارج أقسامك.") from None
    if enrollment.admin_status != Enrollment.Admin.ACTIVE:
        raise InvalidState(
            "ENROLLMENT_NOT_ACTIVE",
            f"حالة الطالب «{enrollment.get_admin_status_display()}» لا تسمح بإصدار إذن.",
            admin_status=enrollment.admin_status,
        )
    if enrollment.docs_status != Enrollment.Docs.COMPLETE:
        raise InvalidState(
            "DOCS_PENDING",
            f"مستندات القبول ناقصة ({enrollment.docs_note}). يصدر الإذن بعد استكمالها.",
            docs_status=enrollment.docs_status,
        )
    if not TermRegistration.objects.filter(enrollment=enrollment, term=term).exists():
        raise InvalidState(
            "NOT_REGISTERED_IN_TERM", "الطالب غير مقيَّد في هذا الفصل. يُقيَّد أولاً ثم يصدر الإذن."
        )
    today = timezone.localdate()
    if expires_on < today:
        raise InvalidInput("EXPIRY_IN_PAST", "آخر يوم للتحصيل لا يكون قبل اليوم.")
    held = Permit.objects.filter(enrollment=enrollment, status=Permit.Status.ISSUED).first()
    if held is not None:
        expired = held.state_on(today) == Permit.EXPIRED
        raise Conflict(
            "PERMIT_OPEN",
            f"للطالب إذن {'منتهي الصلاحية' if expired else 'قائم'} رقم {held.number}. "
            "يُلغى بسببه قبل إصدار غيره.",
            permit_id=held.pk,
            number=held.number,
            state=held.state_on(today),
        )

    charges = sorted(
        Charge.objects.select_for_update().filter(enrollment=enrollment, term=term), key=_position
    )
    due = sum((charge.remaining for charge in charges), Decimal("0.00"))
    if due <= 0:
        raise InvalidState("NOTHING_DUE", "لا متبقٍّ على الطالب في هذا الفصل.")
    total = due if amount is None else amount
    if not 0 < total <= due:
        raise InvalidInput(
            "AMOUNT_OUT_OF_RANGE",
            f"المتبقي على الطالب في هذا الفصل {due} {enrollment.currency_id}، "
            "والإذن يصدر به أو بجزء منه.",
            due=str(due),
            currency=enrollment.currency_id,
        )

    permit = Permit.objects.create(
        number=next_number(DOCUMENT),
        enrollment=enrollment,
        year=year,
        currency_id=enrollment.currency_id,
        total=total,
        kind=Permit.Kind.INDIVIDUAL,
        expires_on=expires_on,
        created_by=actor,
    )
    lines = PermitLine.objects.bulk_create(
        PermitLine(permit=permit, charge=charge, amount=share)
        for charge, share in _spread(total, charges)
    )
    student = enrollment.student
    record(
        actor=actor,
        action="permits.issue",
        summary=(
            f"أصدر الإذن {permit.number} للطالب {student.name_ar} ({student.system_no}) "
            f"بمبلغ {total} {permit.currency_id}"
        ),
        target=permit,
        data={
            "number": permit.number,
            "enrollment_id": enrollment.pk,
            "term_id": term.pk,
            "currency": permit.currency_id,
            "total": str(total),
            "expires_on": expires_on.isoformat(),
            "lines": [{"charge_id": line.charge_id, "amount": str(line.amount)} for line in lines],
        },
    )
    attempt.complete(permit)
    return permit


@transaction.atomic
def cancel_permit(*, actor: User, permit_id: int, reason: str) -> Permit:
    """Cancel a permit that has not been collected. The permit stays, with why it was cancelled.

    It writes no new document, so it takes no attempt key: sent twice, the
    second arrival is told the permit is no longer open, and nothing changes.
    """
    writable = students.enrollments_to_write(actor)
    reason = reason.strip()
    if not reason:
        raise InvalidInput("REASON_REQUIRED", "اكتب سبب إلغاء الإذن.")
    found = Permit.objects.filter(pk=permit_id, enrollment__in=writable).first()
    if found is None:
        raise InvalidState("PERMIT_NOT_FOUND", "الإذن غير موجود أو خارج أقسامك.")
    # The enrollment first, then the permit: the order collection takes them in.
    enrollment = (
        Enrollment.objects.select_for_update(of=("self",))
        .select_related("student")
        .get(pk=found.enrollment_id)
    )
    permit = Permit.objects.select_for_update(of=("self",)).get(pk=found.pk)
    if permit.status != Permit.Status.ISSUED:
        raise InvalidState(
            "PERMIT_NOT_OPEN",
            f"الإذن {permit.number} {permit.get_status_display()}، ولا يُلغى.",
            status=permit.status,
        )
    permit.status = Permit.Status.CANCELLED
    permit.cancel_reason = reason
    permit.cancelled_by = actor
    permit.cancelled_at = timezone.now()
    permit.save(update_fields=["status", "cancel_reason", "cancelled_by", "cancelled_at"])
    student = enrollment.student
    record(
        actor=actor,
        action="permits.cancel",
        summary=(
            f"ألغى الإذن {permit.number} للطالب {student.name_ar} ({student.system_no}): {reason}"
        ),
        target=permit,
        data={"number": permit.number, "enrollment_id": enrollment.pk, "reason": reason},
    )
    return permit


def mark_collected(permit: Permit) -> None:
    """Record that a permit was collected. The collecting command holds it locked."""
    if permit.status != Permit.Status.ISSUED:
        raise InvalidState(
            "PERMIT_NOT_OPEN",
            f"الإذن {permit.number} {permit.get_status_display()}، ولا يُحصَّل.",
            status=permit.status,
        )
    permit.status = Permit.Status.COLLECTED
    permit.save(update_fields=["status"])
