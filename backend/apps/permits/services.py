"""Commands and readings on payment permits.

Issuing a permit creates a financial document, so the command takes an attempt
key: sent twice with one key, it answers with the permit the first arrival
issued. Locks are taken in the order every command uses: the year, then the
enrollment, then the permit, then the charges, then the number counter.
"""

from dataclasses import dataclass
from datetime import date
from decimal import Decimal

from django.db import transaction
from django.db.models import Case, Exists, OuterRef, Q, QuerySet, When
from django.utils import timezone

from apps.access import policy
from apps.access.models import Role
from apps.audit import attempts
from apps.audit.numbering import next_number
from apps.audit.services import record
from apps.college import services as college
from apps.college.models import AcademicYear, FeeType, Term
from apps.fees.models import Charge
from apps.identity.models import User
from apps.kernel.errors import Conflict, InvalidInput, InvalidState
from apps.permits.models import Permit, PermitLine
from apps.students import services as students
from apps.students.models import Enrollment, Student, TermRegistration

ISSUE = "permits.issue"
REPLACE = "permits.replace"
DOCUMENT = "permit"
_CENT = Decimal("0.01")

# Within a term the registration share is collected before tuition.
_ORDER: tuple[str, ...] = (FeeType.REGISTRATION.value, FeeType.TUITION.value)


def _position(charge: Charge) -> tuple[int, int, int]:
    """The first term before the second, and within a term registration before tuition."""
    rank = _ORDER.index(charge.fee_type) if charge.fee_type in _ORDER else len(_ORDER)
    return charge.term.half, rank, charge.pk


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
            "enrollment__student",
            "enrollment__program__department",
            "created_by",
            "cancelled_by",
            "replaces",
            "replaced_by",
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


def _check_amount(amount: Decimal | None) -> None:
    if amount is not None and amount != amount.quantize(_CENT):
        raise InvalidInput("AMOUNT_NOT_IN_CENTS", "المبلغ بخانتين عشريتين على الأكثر.")


def _open_year(year_id: int) -> AcademicYear:
    year = AcademicYear.objects.select_for_update().get(pk=year_id)
    if not year.is_open:
        raise InvalidState(
            "YEAR_CLOSED", f"العام {year.name} مغلق ولا يصدر فيه إذن.", status=year.status
        )
    return year


def _check_enrollment(enrollment: Enrollment) -> None:
    """A permit is issued to an active student whose admission documents are complete."""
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


def _check_expiry(expires_on: date) -> None:
    if expires_on < timezone.localdate():
        raise InvalidInput("EXPIRY_IN_PAST", "آخر يوم للتحصيل لا يكون قبل اليوم.")


def _write(
    *,
    actor: User,
    enrollment: Enrollment,
    year: AcademicYear,
    terms: list[Term],
    amount: Decimal | None,
    expires_on: date,
    kind: str,
    replaces: Permit | None = None,
) -> tuple[Permit, list[PermitLine]]:
    """Write a permit for what remains of the terms' charges, or for a smaller amount.

    The amount is laid over the charges in the order they are collected. A
    permit for two terms covers all that remains of the first and reaches into
    the second: one that stopped short of it would be a permit for the first.
    """
    charges = sorted(
        Charge.objects.select_for_update(of=("self",))
        .select_related("term")
        .filter(enrollment=enrollment, term__in=terms),
        key=_position,
    )
    due = sum((charge.remaining for charge in charges), Decimal("0.00"))
    where = "في هذا الفصل" if len(terms) == 1 else "في الفصلين"
    if due <= 0:
        raise InvalidState("NOTHING_DUE", f"لا متبقٍّ على الطالب {where}.")
    floor = Decimal("0.00")
    if kind == Permit.Kind.ADVANCE:
        # The year's first term, not the first the permit covers: a replacement of
        # one written after the first term was paid covers the second alone.
        first = sum(
            (c.remaining for c in charges if c.term.half == Term.Half.FIRST), Decimal("0.00")
        )
        if first == due:
            raise InvalidState(
                "NOTHING_DUE_AHEAD",
                "لا متبقٍّ على الطالب في الفصل الثاني. يصدر له إذن فردي للفصل الأول.",
            )
        floor = first
    total = due if amount is None else amount
    if not floor < total <= due:
        lowest = "" if floor == 0 else f"، وإذن الفصلين يزيد على متبقي الفصل الأول {floor}"
        raise InvalidInput(
            "AMOUNT_OUT_OF_RANGE",
            f"المتبقي على الطالب {where} {due} {enrollment.currency_id}{lowest}.",
            due=str(due),
            currency=enrollment.currency_id,
            **({"floor": str(floor)} if floor else {}),
        )
    permit = Permit.objects.create(
        number=next_number(DOCUMENT),
        enrollment=enrollment,
        year=year,
        currency_id=enrollment.currency_id,
        total=total,
        kind=kind,
        expires_on=expires_on,
        replaces=replaces,
        created_by=actor,
    )
    lines = PermitLine.objects.bulk_create(
        PermitLine(permit=permit, charge=charge, amount=share)
        for charge, share in _spread(total, charges)
    )
    return permit, lines


def _lines_data(lines: list[PermitLine]) -> list[dict[str, object]]:
    return [{"charge_id": line.charge_id, "amount": str(line.amount)} for line in lines]


@transaction.atomic
def issue_permit(
    *,
    actor: User,
    enrollment_id: int,
    term_id: int,
    expires_on: date,
    attempt_key: str,
    amount: Decimal | None = None,
    advance: bool = False,
) -> Permit:
    """Issue a permit for what a student owes for one term they are registered in.

    Without an amount the permit is for all that remains of the term. A smaller
    amount is laid over the registration share first, then tuition. With
    `advance`, from the first term, it covers the first term and the second of
    the same year in one payment: the second term's charges were raised with
    the first term's registration, so it is paid before the student moves on.
    """
    writable = students.enrollments_to_write(actor)
    _check_amount(amount)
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
            # Named only when asked, so a key sent before it existed reads the same.
            **({"advance": True} if advance else {}),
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
    if advance and term.half != Term.Half.FIRST:
        raise InvalidInput(
            "ADVANCE_FROM_FIRST_TERM", "إذن الفصلين يصدر من الفصل الأول ويشمل الثاني معه."
        )
    year = _open_year(term.year_id)
    try:
        enrollment = (
            writable.select_for_update(of=("self",)).select_related("student").get(pk=enrollment_id)
        )
    except Enrollment.DoesNotExist:
        raise InvalidState("ENROLLMENT_NOT_FOUND", "الالتحاق غير موجود أو خارج أقسامك.") from None
    _check_enrollment(enrollment)
    if not TermRegistration.objects.filter(enrollment=enrollment, term=term).exists():
        raise InvalidState(
            "NOT_REGISTERED_IN_TERM", "الطالب غير مقيَّد في هذا الفصل. يُقيَّد أولاً ثم يصدر الإذن."
        )
    _check_expiry(expires_on)
    today = timezone.localdate()
    held = Permit.objects.filter(enrollment=enrollment, status=Permit.Status.ISSUED).first()
    if held is not None:
        expired = held.state_on(today) == Permit.EXPIRED
        raise Conflict(
            "PERMIT_OPEN",
            f"للطالب إذن {'منتهي الصلاحية' if expired else 'قائم'} رقم {held.number}. "
            "يُلغى بسببه أو يُستبدل قبل إصدار غيره.",
            permit_id=held.pk,
            number=held.number,
            state=held.state_on(today),
        )

    terms = list(Term.objects.filter(year=year).order_by("half")) if advance else [term]
    permit, lines = _write(
        actor=actor,
        enrollment=enrollment,
        year=year,
        terms=terms,
        amount=amount,
        expires_on=expires_on,
        kind=Permit.Kind.ADVANCE if advance else Permit.Kind.INDIVIDUAL,
    )
    student = enrollment.student
    record(
        actor=actor,
        action="permits.issue",
        summary=(
            f"أصدر الإذن {permit.number} ({permit.get_kind_display()}) للطالب {student.name_ar} "
            f"({student.system_no}) بمبلغ {permit.total} {permit.currency_id}"
        ),
        target=permit,
        data={
            "number": permit.number,
            "enrollment_id": enrollment.pk,
            "term_id": term.pk,
            **({"kind": permit.kind, "term_ids": [t.pk for t in terms]} if advance else {}),
            "currency": permit.currency_id,
            "total": str(permit.total),
            "expires_on": expires_on.isoformat(),
            "lines": _lines_data(lines),
        },
    )
    attempt.complete(permit)
    return permit


@transaction.atomic
def replace_permit(
    *,
    actor: User,
    permit_id: int,
    reason: str,
    expires_on: date,
    attempt_key: str,
    amount: Decimal | None = None,
) -> Permit:
    """Replace a permit not yet collected by one that points back to it.

    For an instalment, a discount granted after the permit, or a permit that
    expired. The original stays, marked replaced with the reason; the
    replacement is of the same kind, for the same terms, with a new last day,
    and for what remains of them now or a smaller amount.
    """
    writable = students.enrollments_to_write(actor)
    reason = reason.strip()
    if not reason:
        raise InvalidInput("REASON_REQUIRED", "اكتب سبب استبدال الإذن.")
    _check_amount(amount)
    attempt = attempts.claim(
        actor=actor,
        command=REPLACE,
        key=attempt_key,
        payload={
            "permit_id": permit_id,
            "reason": reason,
            "expires_on": expires_on.isoformat(),
            "amount": None if amount is None else str(amount.quantize(_CENT)),
        },
    )
    if attempt.replayed:
        replacement: Permit = attempt.result()
        if not writable.filter(pk=replacement.enrollment_id).exists():
            raise InvalidState("PERMIT_NOT_FOUND", "الإذن غير موجود أو خارج أقسامك.")
        return replacement

    found = Permit.objects.filter(pk=permit_id, enrollment__in=writable).first()
    if found is None:
        raise InvalidState("PERMIT_NOT_FOUND", "الإذن غير موجود أو خارج أقسامك.")
    year = _open_year(found.year_id)
    enrollment = (
        Enrollment.objects.select_for_update(of=("self",))
        .select_related("student")
        .get(pk=found.enrollment_id)
    )
    original = Permit.objects.select_for_update(of=("self",)).get(pk=found.pk)
    if original.status != Permit.Status.ISSUED:
        raise InvalidState(
            "PERMIT_NOT_OPEN",
            f"الإذن {original.number} {original.get_status_display()}، ولا يُستبدل.",
            status=original.status,
        )
    _check_enrollment(enrollment)
    _check_expiry(expires_on)

    terms = list(
        Term.objects.filter(pk__in=original.lines.values("charge__term_id")).order_by("half")
    )
    original.status = Permit.Status.REPLACED
    original.cancel_reason = reason
    original.cancelled_by = actor
    original.cancelled_at = timezone.now()
    original.save(update_fields=["status", "cancel_reason", "cancelled_by", "cancelled_at"])
    permit, lines = _write(
        actor=actor,
        enrollment=enrollment,
        year=year,
        terms=terms,
        amount=amount,
        expires_on=expires_on,
        kind=original.kind,
        replaces=original,
    )
    student = enrollment.student
    record(
        actor=actor,
        action=REPLACE,
        summary=(
            f"استبدل الإذن {original.number} بالإذن {permit.number} للطالب {student.name_ar} "
            f"({student.system_no}) بمبلغ {permit.total} {permit.currency_id}: {reason}"
        ),
        target=permit,
        data={
            "number": permit.number,
            "replaces": original.number,
            "reason": reason,
            "enrollment_id": enrollment.pk,
            "currency": permit.currency_id,
            "was": str(original.total),
            "total": str(permit.total),
            "expires_on": expires_on.isoformat(),
            "lines": _lines_data(lines),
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


# Closing a year.

CLOSE_YEAR = "college.year.close"


@dataclass(frozen=True)
class YearClose:
    """What the chief registrar sees before closing a year.

    Open permits keep the year open: once closed, the year is neither issued
    in nor collected in, so a permit left issued would stay so for ever. The
    other two lists are shown and do not stop the close (system design §15).
    """

    year: AcademicYear
    open_permits: list[Permit]
    pending_review: list[TermRegistration]
    """Registrations moved on before their academic review, still awaiting it."""
    paid_ahead: list[Charge]
    """Charges paid on a term the student is not registered in."""


def _year_close(actor: User, year_id: int, *, lock: bool) -> YearClose:
    policy.require_role(actor, Role.CHIEF_REGISTRAR)
    years = AcademicYear.objects.select_for_update() if lock else AcademicYear.objects
    year = years.filter(pk=year_id).first()
    if year is None:
        raise InvalidState("YEAR_NOT_FOUND", "العام الدراسي غير موجود.")
    if not year.is_open:
        raise Conflict(
            "YEAR_ALREADY_CLOSED",
            f"العام {year.name} مغلق من قبل بالمرجع «{year.close_reference}».",
            close_reference=year.close_reference,
        )
    open_permits = list(
        Permit.objects.filter(year=year, status=Permit.Status.ISSUED)
        .select_related("enrollment__student", "enrollment__program__department")
        .order_by("number")
    )
    pending_review = list(
        TermRegistration.objects.filter(
            term__year=year, academic_decision=TermRegistration.Academic.PENDING_REVIEW
        )
        .select_related("term", "enrollment__student", "enrollment__program__department")
        .order_by("enrollment__program__department__code", "enrollment__student__system_no")
    )
    registered = TermRegistration.objects.filter(
        enrollment=OuterRef("enrollment"), term=OuterRef("term")
    )
    paid_ahead = list(
        Charge.objects.filter(term__year=year, paid__gt=0)
        .exclude(Exists(registered))
        .select_related("term", "enrollment__student", "enrollment__program__department")
        .order_by(
            "enrollment__program__department__code",
            "enrollment__student__system_no",
            "term__half",
            "pk",
        )
    )
    return YearClose(
        year=year, open_permits=open_permits, pending_review=pending_review, paid_ahead=paid_ahead
    )


def year_close_preview(actor: User, year_id: int) -> YearClose:
    """What closing the year would meet, without closing it."""
    return _year_close(actor, year_id, lock=False)


@transaction.atomic
def close_year(*, actor: User, year_id: int, reference: str) -> YearClose:
    """Close a year on a written reference, once no permit of it is left open.

    The year's row is locked first, as every command in the year locks it, so
    no permit is issued or replaced and no student registered beside the close.
    It writes no financial document, so it takes no attempt key: sent twice,
    the second arrival is told the year is closed already.
    """
    reference = reference.strip()
    if not reference:
        raise InvalidInput("REFERENCE_REQUIRED", "اكتب مرجع قرار إقفال العام.")
    if len(reference) > college.CLOSE_REFERENCE_LENGTH:
        raise InvalidInput(
            "REFERENCE_TOO_LONG",
            f"المرجع {college.CLOSE_REFERENCE_LENGTH} حرفاً على الأكثر.",
        )
    seen = _year_close(actor, year_id, lock=True)
    year = seen.year
    if seen.open_permits:
        numbers = [permit.number for permit in seen.open_permits]
        raise InvalidState(
            "OPEN_PERMITS",
            f"لا يُقفل العام {year.name} وفيه أذونات صادرة لم تُحصَّل ({len(numbers)}). "
            "يُحصَّل كل إذن أو يُلغى بسبب قبل الإقفال.",
            permits=numbers,
        )
    college.mark_closed(actor=actor, year=year, reference=reference)
    record(
        actor=actor,
        action=CLOSE_YEAR,
        summary=f"أقفل العام الدراسي {year.name} بالمرجع «{reference}»",
        target=year,
        data={
            "reference": reference,
            "pending_review": [row.pk for row in seen.pending_review],
            "paid_ahead": [charge.pk for charge in seen.paid_ahead],
        },
    )
    return seen
