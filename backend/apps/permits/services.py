"""Commands and readings on payment permits.

Issuing a permit creates a financial document, so the command takes an attempt
key: sent twice with one key, it answers with the permit the first arrival
issued. Locks are taken in the order every command uses: the year, then the
enrollment, then the permit, then the charges, then the number counter.
"""

from dataclasses import dataclass, replace
from datetime import date
from decimal import Decimal

from django.db import transaction
from django.db.models import (
    Case,
    Count,
    Exists,
    F,
    OuterRef,
    Q,
    QuerySet,
    Subquery,
    Sum,
    When,
)
from django.utils import timezone

from apps.access import policy
from apps.access.models import Role
from apps.audit import attempts
from apps.audit.numbering import next_number
from apps.audit.services import record
from apps.college import services as college
from apps.college.models import AcademicYear, CertificateKind, FeeType, Term
from apps.fees import services as fees
from apps.fees.models import Charge, ChargeRelief, CreditEntry
from apps.identity.models import User
from apps.kernel.errors import Conflict, InvalidInput, InvalidState
from apps.permits.models import Permit, PermitBatch, PermitBatchRow, PermitLine
from apps.students import services as students
from apps.students.models import Enrollment, StatusDecision, Student, TermRegistration

ISSUE = "permits.issue"
ISSUE_EXAM = "permits.issue_exam"
ISSUE_SETTLEMENT = "permits.issue_settlement"
ISSUE_CERTIFICATE = "permits.issue_certificate"
SPEND_CREDIT = "permits.credit"
REPLACE = "permits.replace"
DOCUMENT = "permit"
_CENT = Decimal("0.01")

# Within a term the registration share is collected before tuition.
_ORDER: tuple[str, ...] = (FeeType.REGISTRATION.value, FeeType.TUITION.value)


def _position(charge: Charge) -> tuple[int, int, int]:
    """The first term before the second, and within a term registration before tuition."""
    rank = _ORDER.index(charge.fee_type) if charge.fee_type in _ORDER else len(_ORDER)
    return charge.term.half, rank, charge.pk


def _in_years(charge: Charge) -> tuple[int, int, int, int]:
    """Earlier years first, then as within a term: the order a permit over years is collected in."""
    return (charge.term.year.start_year, *_position(charge))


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


def _check_enrollment(enrollment: Enrollment, *, docs: bool = True, graduate: bool = False) -> None:
    """A permit is issued to an active student whose admission documents are complete.

    A permit for a withdrawal asks for no documents: a student may leave before completing them.
    With `graduate`, a graduate is issued one too, for what they still owe of
    the terms they studied: graduation lifts no debt.
    """
    allowed = {Enrollment.Admin.ACTIVE, *([Enrollment.Admin.GRADUATED] if graduate else [])}
    if enrollment.admin_status not in allowed:
        raise InvalidState(
            "ENROLLMENT_NOT_ACTIVE",
            f"حالة الطالب «{enrollment.get_admin_status_display()}» لا تسمح بإصدار إذن.",
            admin_status=enrollment.admin_status,
        )
    if docs and enrollment.docs_status != Enrollment.Docs.COMPLETE:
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
    decision: StatusDecision | None = None,
    charge_ids: list[int] | None = None,
) -> tuple[Permit, list[PermitLine]]:
    """Write a permit for what remains of the terms' charges, or for a smaller amount.

    The amount is laid over the charges in the order they are collected. A
    permit for two terms covers all that remains of the first and reaches into
    the second: one that stopped short of it would be a permit for the first.
    A term's charges are its two shares; a permit for a decision names its own
    charges instead.
    """
    found = Charge.objects.select_for_update(of=("self",)).select_related("term__year")
    if charge_ids is None:
        found = found.filter(enrollment=enrollment, term__in=terms, fee_type__in=_ORDER)
    else:
        found = found.filter(enrollment=enrollment, pk__in=charge_ids)
    charges = sorted(found, key=_in_years)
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
        decision=decision,
        created_by=actor,
    )
    lines = PermitLine.objects.bulk_create(
        PermitLine(permit=permit, charge=charge, amount=share)
        for charge, share in _spread(total, charges)
    )
    return permit, lines


_SPEND_INSTEAD = " يُخصم الرصيد من مستحق الفصل بلا إذن."
"""What a permit refused for credit that covers it all leaves the registrar to do."""


def _credit_covers(
    balance: Decimal, due: Decimal, currency: str, then: str = _SPEND_INSTEAD
) -> InvalidState:
    return InvalidState(
        "CREDIT_COVERS_DUE",
        f"رصيد الطالب {balance} {currency} يغطي المتبقي {due}، فلا يبقى ما يصدر به إذن.{then}",
        credit=str(balance),
        due=str(due),
        currency=currency,
    )


_FREEZE_AGAIN = " يُلغى طلب التجميد ويُطلب ثانية، فيُعتمد في الحال بخصم الرصيد."
"""What a freeze waiting on a permit does once credit covers what it demands."""


def _spend_on(
    actor: User, enrollment: Enrollment, charges: list[Charge], then: str = _SPEND_INSTEAD
) -> list[CreditEntry]:
    """Spend the student's credit on locked charges, in order, before a permit for the rest.

    Spent once, at issue: cancelling the permit later leaves the charges paid by
    it. Credit that covers all the charges owe is not spent here, since no permit
    would be left to write.
    """
    balance = fees.credit_available(enrollment)
    if balance <= 0:
        return []
    due = sum((charge.remaining for charge in charges), Decimal("0.00"))
    if 0 < due <= balance:
        raise _credit_covers(balance, due, enrollment.currency_id, then)
    return fees.apply_credit(actor=actor, enrollment=enrollment, charges=charges)


def _spend_credit(actor: User, enrollment: Enrollment, terms: list[Term]) -> list[CreditEntry]:
    """Spend the student's credit on the terms' shares before a permit is written for the rest.

    Every permit for terms spends it: one issued alone, for two terms, in a
    batch, or in place of another.
    """
    charges = sorted(
        Charge.objects.select_for_update(of=("self",))
        .select_related("term")
        .filter(enrollment=enrollment, term__in=terms, fee_type__in=_ORDER),
        key=_position,
    )
    return _spend_on(actor, enrollment, charges)


def _after_credit(spent: list[CreditEntry]) -> str:
    """The words the audit adds to a permit's summary when credit paid part of it first."""
    return f"، بعد خصم {-sum(e.amount for e in spent)} من رصيده" if spent else ""


def _lines_data(lines: list[PermitLine]) -> list[dict[str, object]]:
    return [{"charge_id": line.charge_id, "amount": str(line.amount)} for line in lines]


def _credit_data(spent: list[CreditEntry]) -> list[dict[str, object]]:
    return [{"charge_id": entry.charge_id, "amount": str(-entry.amount)} for entry in spent]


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
    _check_enrollment(enrollment, graduate=True)
    if not TermRegistration.objects.studied().filter(enrollment=enrollment, term=term).exists():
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
    spent = _spend_credit(actor, enrollment, terms)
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
            + _after_credit(spent)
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
            **({"credit": _credit_data(spent)} if spent else {}),
        },
    )
    attempt.complete(permit)
    return permit


@transaction.atomic
def issue_exam_permit(
    *, actor: User, enrollment_id: int, term_id: int, expires_on: date, attempt_key: str
) -> Permit:
    """Issue an external examinee the permit for a term's exam fee, and for nothing else.

    The student is an external examinee of the term's year, so registered in
    none of its terms: the exam fee is all a permit of that year asks of them.
    The term's exam charge is raised with the first permit and paid in full.
    """
    writable = students.enrollments_to_write(actor)
    attempt = attempts.claim(
        actor=actor,
        command=ISSUE_EXAM,
        key=attempt_key,
        payload={
            "enrollment_id": enrollment_id,
            "term_id": term_id,
            "expires_on": expires_on.isoformat(),
        },
    )
    if attempt.replayed:
        permit: Permit = attempt.result()
        # The role is read again now: an answer is not kept for someone who left the department.
        if not writable.filter(pk=permit.enrollment_id).exists():
            raise InvalidState("ENROLLMENT_NOT_FOUND", "الالتحاق غير موجود أو خارج أقسامك.")
        return permit

    term = Term.objects.select_related("year").filter(pk=term_id).first()
    if term is None:
        raise InvalidState("TERM_NOT_FOUND", "الفصل غير موجود.")
    year = _open_year(term.year_id)
    try:
        enrollment = (
            writable.select_for_update(of=("self",)).select_related("student").get(pk=enrollment_id)
        )
    except Enrollment.DoesNotExist:
        raise InvalidState("ENROLLMENT_NOT_FOUND", "الالتحاق غير موجود أو خارج أقسامك.") from None
    _check_enrollment(enrollment)
    if enrollment.pk not in students.examinees_in(year.pk):
        raise InvalidState(
            "NOT_EXTERNAL_EXAMINEE",
            f"الطالب ليس ممتحناً من الخارج في العام {year.name}. "
            "إذن الامتحانات وحده للممتحن من الخارج.",
            year_id=year.pk,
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
    charge = fees.raise_exam_charge(actor=actor, enrollment=enrollment, term=term)
    # Credit pays the exam fee first. Credit that covers it all is refused with
    # the fee it would pay, and the fee raised here goes with the refusal.
    spent = _spend_on(
        actor, enrollment, [Charge.objects.select_for_update(of=("self",)).get(pk=charge.pk)]
    )
    permit, lines = _write(
        actor=actor,
        enrollment=enrollment,
        year=year,
        terms=[term],
        amount=None,
        expires_on=expires_on,
        kind=Permit.Kind.EXAM,
        charge_ids=[charge.pk],
    )
    student = enrollment.student
    record(
        actor=actor,
        action=ISSUE_EXAM,
        summary=(
            f"أصدر إذن الامتحانات {permit.number} للطالب {student.name_ar} ({student.system_no}) "
            f"عن {term.get_half_display()} من العام {year.name} بمبلغ {permit.total} "
            f"{permit.currency_id}{_after_credit(spent)}"
        ),
        target=permit,
        data={
            "number": permit.number,
            "enrollment_id": enrollment.pk,
            "term_id": term.pk,
            "currency": permit.currency_id,
            "total": str(permit.total),
            "expires_on": expires_on.isoformat(),
            "lines": _lines_data(lines),
            **({"credit": _credit_data(spent)} if spent else {}),
        },
    )
    attempt.complete(permit)
    return permit


@transaction.atomic
def issue_settlement_permit(
    *, actor: User, enrollment_id: int, expires_on: date, attempt_key: str
) -> Permit:
    """Issue a permit for everything a student still owes, in full: the plan's settlement.

    It clears the way for a certificate: finance sends a request back while
    anything is owed, and reviews it again once the student has paid. There is
    no waiver and no part payment. Every charge with something left, whatever
    the student's state now: a graduate or a student who left owes what they
    owed. Credit pays first, as for any permit.

    Debt of a closed year is settled here too (the plan, section 15): the permit
    is written in an open year and each line points to the charge as it was
    raised, in the year it was due. The closed year is not opened or changed;
    the receipt carries the day the money comes. The permit belongs to the
    latest open year the student owes in, or, when all the debt is in closed
    years, to the latest open year there is.
    """
    writable = students.enrollments_to_write(actor)
    attempt = attempts.claim(
        actor=actor,
        command=ISSUE_SETTLEMENT,
        key=attempt_key,
        payload={"enrollment_id": enrollment_id, "expires_on": expires_on.isoformat()},
    )
    if attempt.replayed:
        permit: Permit = attempt.result()
        # The role is read again now: an answer is not kept for someone who left the department.
        if not writable.filter(pk=permit.enrollment_id).exists():
            raise InvalidState("ENROLLMENT_NOT_FOUND", "الالتحاق غير موجود أو خارج أقسامك.")
        return permit

    if not writable.filter(pk=enrollment_id).exists():
        raise InvalidState("ENROLLMENT_NOT_FOUND", "الالتحاق غير موجود أو خارج أقسامك.")
    owing = Charge.objects.filter(enrollment_id=enrollment_id, net__gt=F("paid"))
    owed_in = set(owing.values_list("term__year_id", flat=True))
    # The open year a debt that is all in closed years would be collected in. Read before
    # the locks so it is locked with the others, in the one order; read again under them.
    current = (
        AcademicYear.objects.filter(status=AcademicYear.Status.OPEN)
        .order_by("-start_year")
        .values_list("pk", flat=True)
        .first()
    )
    # The years first, in one order, then the enrollment: the order every command locks in.
    # A year closing now is waited for, and its debt is then a closed year's.
    locked = [
        AcademicYear.objects.select_for_update().get(pk=year_id)
        for year_id in sorted(owed_in | ({current} if current is not None else set()))
    ]
    owed_open = [one for one in locked if one.is_open and one.pk in owed_in]
    years = owed_open or [one for one in locked if one.is_open]
    enrollment = (
        writable.select_for_update(of=("self",)).select_related("student").get(pk=enrollment_id)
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
    charges = sorted(
        Charge.objects.select_for_update(of=("self",))
        .select_related("term__year")
        .filter(enrollment=enrollment, net__gt=F("paid")),
        key=_in_years,
    )
    if not charges:
        raise InvalidState("NOTHING_DUE", "لا متبقٍّ على الطالب.", currency=enrollment.currency_id)
    if not years:
        raise InvalidState(
            "NO_OPEN_YEAR",
            "لا عام مفتوح يصدر فيه إذن التسوية. يفتح كبير المسجلين العام الجاري أولاً.",
            currency=enrollment.currency_id,
        )
    spent = _spend_on(actor, enrollment, charges)
    year = max(years, key=lambda one: one.start_year)
    permit, lines = _write(
        actor=actor,
        enrollment=enrollment,
        year=year,
        terms=[],
        amount=None,
        expires_on=expires_on,
        kind=Permit.Kind.SETTLEMENT,
        charge_ids=[charge.pk for charge in charges],
    )
    student = enrollment.student
    record(
        actor=actor,
        action=ISSUE_SETTLEMENT,
        summary=(
            f"أصدر إذن التسوية {permit.number} للطالب {student.name_ar} ({student.system_no}) "
            f"بكامل ما عليه {permit.total} {permit.currency_id}{_after_credit(spent)}"
        ),
        target=permit,
        data={
            "number": permit.number,
            "enrollment_id": enrollment.pk,
            "currency": permit.currency_id,
            "total": str(permit.total),
            "expires_on": expires_on.isoformat(),
            "lines": _lines_data(lines),
            **({"credit": _credit_data(spent)} if spent else {}),
        },
    )
    attempt.complete(permit)
    return permit


@dataclass(frozen=True)
class CertificateFee:
    """What a certificate's fee came to: its charge, and the permit for it or the credit paid."""

    charge: Charge
    permit: Permit | None
    credit: list[CreditEntry]


def issue_certificate_permit(
    *,
    actor: User,
    enrollment_id: int,
    kind: CertificateKind,
    expires_on: date,
    request_number: int,
    term_id: int | None = None,
    charge_id: int | None = None,
) -> CertificateFee:
    """The permit for a certificate's fee, for a request the certificates module holds.

    The first time, the fee is raised on the term the registrar names, in an open
    year; after a permit for it was cancelled, the same charge is asked for again.
    The student's state does not matter: a graduate or one who left asks for a
    certificate too. The fee is asked for in full: credit pays it only when it
    covers all of it, and then no permit is written (system design §15, as for
    the withdrawal fee). Called by the request's command inside its transaction,
    with the request locked and the actor's departments checked.
    """
    if charge_id is None:
        found = Term.objects.select_related("year").filter(pk=term_id) if term_id else None
        term = None if found is None else found.first()
        if term is None:
            raise InvalidState("TERM_NOT_FOUND", "الفصل غير موجود.")
    else:
        term = Charge.objects.select_related("term__year").get(pk=charge_id).term
    year = _open_year(term.year_id)
    enrollment = (
        Enrollment.objects.select_for_update(of=("self",))
        .select_related("student")
        .get(pk=enrollment_id)
    )
    _check_expiry(expires_on)
    today = timezone.localdate()
    _refuse_open_permit(enrollment, today)
    if charge_id is None:
        charge = fees.raise_certificate_charge(
            actor=actor, enrollment=enrollment, term=term, kind=kind
        )
    else:
        charge = Charge.objects.select_for_update(of=("self",)).get(pk=charge_id)
    due = charge.remaining
    if due <= 0:
        raise InvalidState("NOTHING_DUE", "رسوم الشهادة مسدَّدة، ولا يصدر لها إذن.")
    student = enrollment.student
    about = (
        f"للطالب {student.name_ar} ({student.system_no}) عن «{kind.name}» "
        f"بطلب الشهادة {request_number}"
    )
    if fees.credit_available(enrollment) >= due:
        spent = fees.apply_credit(actor=actor, enrollment=enrollment, charges=[charge])
        record(
            actor=actor,
            action=ISSUE_CERTIFICATE,
            summary=f"سدّد رسوم الشهادة {due} {charge.currency_id} من الرصيد {about}، بلا إذن",
            target=enrollment,
            data={
                "enrollment_id": enrollment.pk,
                "request_number": request_number,
                "currency": charge.currency_id,
                "total": str(due),
                "credit": _credit_data(spent),
            },
        )
        return CertificateFee(charge=charge, permit=None, credit=spent)
    permit, lines = _write(
        actor=actor,
        enrollment=enrollment,
        year=year,
        terms=[term],
        amount=None,
        expires_on=expires_on,
        kind=Permit.Kind.CERTIFICATE,
        charge_ids=[charge.pk],
    )
    record(
        actor=actor,
        action=ISSUE_CERTIFICATE,
        summary=(
            f"أصدر إذن رسوم الشهادة {permit.number} {about} بمبلغ {permit.total} "
            f"{permit.currency_id}"
        ),
        target=permit,
        data={
            "number": permit.number,
            "enrollment_id": enrollment.pk,
            "request_number": request_number,
            "term_id": term.pk,
            "currency": permit.currency_id,
            "total": str(permit.total),
            "expires_on": expires_on.isoformat(),
            "lines": _lines_data(lines),
        },
    )
    return CertificateFee(charge=charge, permit=permit, credit=[])


@transaction.atomic
def spend_credit(*, actor: User, enrollment_id: int, term_id: int, attempt_key: str) -> Enrollment:
    """Pay what a term owes from the student's credit, with no permit, when the credit covers it.

    The plan's allocation without a permit: a permit is refused when credit
    covers all it would ask (`CREDIT_COVERS_DUE`), and this command spends the
    credit instead. A student registered in the term pays its shares; an
    external examinee of its year, its exam fee, raised here if no permit
    raised it before. Credit short of what the term owes is left for the next
    permit (`CREDIT_SHORT`). The checks are the permit's: an open year, an
    active student or a graduate, complete documents, and no permit open.
    """
    writable = students.enrollments_to_write(actor)
    attempt = attempts.claim(
        actor=actor,
        command=SPEND_CREDIT,
        key=attempt_key,
        payload={"enrollment_id": enrollment_id, "term_id": term_id},
    )
    if attempt.replayed:
        entry: CreditEntry = attempt.result()
        # The role is read again now: an answer is not kept for someone who left the department.
        if not writable.filter(pk=entry.enrollment_id).exists():
            raise InvalidState("ENROLLMENT_NOT_FOUND", "الالتحاق غير موجود أو خارج أقسامك.")
        return Enrollment.objects.get(pk=entry.enrollment_id)

    term = Term.objects.select_related("year").filter(pk=term_id).first()
    if term is None:
        raise InvalidState("TERM_NOT_FOUND", "الفصل غير موجود.")
    year = _open_year(term.year_id)
    enrollment = _lock_enrollment(writable, enrollment_id)
    _check_enrollment(enrollment, graduate=True)
    _refuse_open_permit(enrollment, timezone.localdate())
    if TermRegistration.objects.studied().filter(enrollment=enrollment, term=term).exists():
        charges = sorted(
            Charge.objects.select_for_update(of=("self",))
            .select_related("term")
            .filter(enrollment=enrollment, term=term, fee_type__in=_ORDER),
            key=_position,
        )
    elif enrollment.pk in students.examinees_in(year.pk):
        charge = fees.raise_exam_charge(actor=actor, enrollment=enrollment, term=term)
        charges = [Charge.objects.select_for_update(of=("self",)).get(pk=charge.pk)]
    else:
        raise InvalidState(
            "NOT_REGISTERED_IN_TERM",
            "الطالب غير مقيَّد في هذا الفصل ولا ممتحن من الخارج في عامه، فلا مستحق فيه.",
        )
    due = sum((charge.remaining for charge in charges), Decimal("0.00"))
    if due <= 0:
        raise InvalidState("NOTHING_DUE", "لا متبقٍّ على الطالب في هذا الفصل.")
    balance = fees.credit_available(enrollment)
    if balance < due:
        held = fees.credit_held(enrollment)
        raise InvalidState(
            "CREDIT_SHORT",
            f"رصيد الطالب المتاح {balance} {enrollment.currency_id} أقل من المتبقي {due}، "
            "فيُخصم عند إصدار الإذن."
            + (f" وله {held} قيد المراجعة لا يُخصم حتى تحسمه المالية." if held > 0 else ""),
            credit=str(balance),
            due=str(due),
            currency=enrollment.currency_id,
            # Named only when something is held, so the refusal reads as it did without it.
            **({"held": str(held)} if held > 0 else {}),
        )
    spent = fees.apply_credit(actor=actor, enrollment=enrollment, charges=charges)
    student = enrollment.student
    record(
        actor=actor,
        action=SPEND_CREDIT,
        summary=(
            f"خصم {due} {enrollment.currency_id} من رصيد الطالب {student.name_ar} "
            f"({student.system_no}) سدّد بها متبقي {term.get_half_display()} "
            f"من العام {year.name} بلا إذن"
        ),
        target=enrollment,
        data={
            "enrollment_id": enrollment.pk,
            "term_id": term.pk,
            "currency": enrollment.currency_id,
            "total": str(due),
            "credit": _credit_data(spent),
        },
    )
    attempt.complete(spent[0])
    return enrollment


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
    and for what remains of them now or a smaller amount. A settlement, a
    certificate's fee and the permit of a freeze or a withdrawal are for all
    they ask: collecting them is what clears the student or approves the request.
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
    # A request's permit follows its request. A permit for dues follows the
    # debt, after graduation too. A settlement follows it whatever the student's state.
    settlement = original.kind == Permit.Kind.SETTLEMENT
    if settlement and amount is not None:
        raise InvalidInput(
            "SETTLEMENT_IN_FULL", "إذن التسوية بكامل ما على الطالب، ولا يُستبدل بمبلغ أقل."
        )
    certificate = original.kind == Permit.Kind.CERTIFICATE
    if certificate and amount is not None:
        raise InvalidInput(
            "CERTIFICATE_FEE_IN_FULL", "إذن رسوم الشهادة بكامل الرسوم، ولا يُستبدل بمبلغ أقل."
        )
    of_request = original.decision_id is not None
    # A freeze or a withdrawal is approved when its permit is collected, so the permit asks
    # for all the request asks. A smaller one would approve it with the rest unpaid.
    if original.decision is not None and amount is not None:
        raise InvalidInput(
            "REQUEST_PERMIT_IN_FULL",
            f"إذن طلب {original.decision.get_kind_display()} بكامل ما يطلبه الطلب، "
            "ولا يُستبدل بمبلغ أقل.",
        )
    if not (settlement or certificate):
        _check_enrollment(enrollment, docs=not of_request, graduate=not of_request)
    _check_expiry(expires_on)

    terms = list(
        Term.objects.filter(pk__in=original.lines.values("charge__term_id")).order_by("half")
    )
    # A permit for a decision, for exams or a settlement pays for the same charges
    # again; one for terms, for their shares.
    own_charges = original.decision_id is not None or original.kind in (
        Permit.Kind.EXAM,
        Permit.Kind.SETTLEMENT,
        Permit.Kind.CERTIFICATE,
    )
    charge_ids = list(original.lines.values_list("charge_id", flat=True)) if own_charges else None
    original.status = Permit.Status.REPLACED
    original.cancel_reason = reason
    original.cancelled_by = actor
    original.cancelled_at = timezone.now()
    original.save(update_fields=["status", "cancel_reason", "cancelled_by", "cancelled_at"])
    # Replaced for what remains after the student's credit. A withdrawal's fee is
    # left as it was: credit spent on it is not given back if the request is cancelled.
    # A certificate's fee is asked for in full: credit pays it only when it covers it all.
    if charge_ids is None:
        spent = _spend_credit(actor, enrollment, terms)
    elif original.kind in (Permit.Kind.WITHDRAWAL, Permit.Kind.CERTIFICATE):
        spent = []
    else:
        spent = _spend_on(
            actor,
            enrollment,
            sorted(
                Charge.objects.select_for_update(of=("self",))
                .select_related("term")
                .filter(pk__in=charge_ids),
                key=_position,
            ),
            _FREEZE_AGAIN if original.kind == Permit.Kind.FREEZE else _SPEND_INSTEAD,
        )
    permit, lines = _write(
        actor=actor,
        enrollment=enrollment,
        year=year,
        terms=terms,
        amount=amount,
        expires_on=expires_on,
        kind=original.kind,
        replaces=original,
        decision=original.decision,
        charge_ids=charge_ids,
    )
    student = enrollment.student
    record(
        actor=actor,
        action=REPLACE,
        summary=(
            f"استبدل الإذن {original.number} بالإذن {permit.number} للطالب {student.name_ar} "
            f"({student.system_no}) بمبلغ {permit.total} {permit.currency_id}"
            f"{_after_credit(spent)}: {reason}"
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
            **({"credit": _credit_data(spent)} if spent else {}),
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
    if permit.decision_id is not None:
        raise InvalidState(
            "PERMIT_OF_A_REQUEST",
            f"الإذن {permit.number} لطلب {permit.get_kind_display()}، ويُلغى بإلغاء الطلب نفسه.",
            decision_id=permit.decision_id,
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


def mark_collected(permit: Permit, *, actor: User) -> None:
    """Record that a permit was collected. The collecting command holds it locked."""
    if permit.status != Permit.Status.ISSUED:
        raise InvalidState(
            "PERMIT_NOT_OPEN",
            f"الإذن {permit.number} {permit.get_status_display()}، ولا يُحصَّل.",
            status=permit.status,
        )
    permit.status = Permit.Status.COLLECTED
    permit.save(update_fields=["status"])
    if permit.decision_id is not None:
        # Paid in full: the request it paid for is approved in the same transaction.
        decision = students.approve_decision(permit.decision_id)
        if decision.kind == StatusDecision.Kind.FREEZE:
            _lift_for_freeze(actor=actor, decision=decision)


# Withdrawal: requested, paid for, then approved.

WITHDRAW = "permits.withdrawal"
_CAUSES = StatusDecision.Cause


def _refuse_open_permit(enrollment: Enrollment, today: date) -> None:
    held = Permit.objects.filter(enrollment=enrollment, status=Permit.Status.ISSUED).first()
    if held is not None:
        raise Conflict(
            "PERMIT_OPEN",
            f"للطالب إذن قائم رقم {held.number}. يُلغى بسببه أو يُحصَّل قبل هذا الطلب.",
            permit_id=held.pk,
            number=held.number,
            state=held.state_on(today),
        )


def _refuse_pending(enrollment: Enrollment) -> None:
    pending = students.pending_decision(enrollment)
    if pending is not None:
        raise Conflict(
            "DECISION_PENDING",
            f"للطالب طلب {pending.get_kind_display()} بانتظار السداد. يُلغى أولاً.",
            decision_id=pending.pk,
            kind=pending.kind,
        )


def timing_on(term: Term, day: date) -> str:
    """Before the term's cutoff or after it. The cutoff day itself is after: the term has begun."""
    cutoff = term.effective_cutoff
    if cutoff is None:
        raise InvalidState(
            "CUTOFF_NOT_SET",
            f"لم تُحدَّد بداية {term.get_half_display()} ولا حدّه الفاصل، فلا تُعرف الرسوم الواجبة."
            " يحدّدهما كبير المسجلين من «الأعوام والرسوم».",
            term_id=term.pk,
        )
    return StatusDecision.Timing.BEFORE if day < cutoff else StatusDecision.Timing.AFTER


@transaction.atomic
def request_withdrawal(
    *,
    actor: User,
    enrollment_id: int,
    cause: str,
    reason: str,
    attempt_key: str,
    reference: str = "",
    term_id: int | None = None,
    expires_on: date | None = None,
) -> StatusDecision:
    """Ask for a student's withdrawal, or record it on death or dropout.

    A voluntary withdrawal is paid for first: the request raises the flat
    withdrawal fee on the term, at its value before or after the term's cutoff
    today, and issues a permit for it; collecting the permit approves the
    withdrawal. Credit that covers the whole fee pays it, and the withdrawal is
    approved at once with no permit. On death or dropout the withdrawal is recorded on its reference
    and approved at once, with nothing to pay; what the student owed stays owed.
    It writes a document, so it takes an attempt key.
    """
    writable = students.enrollments_to_write(actor)
    reason = " ".join(reason.split())
    reference = " ".join(reference.split())
    if cause not in (_CAUSES.VOLUNTARY, _CAUSES.DEATH, _CAUSES.DROPOUT):
        raise InvalidInput("UNKNOWN_CAUSE", "سبب الانسحاب غير معروف.", cause=cause)
    if not reason:
        raise InvalidInput("REASON_REQUIRED", "اكتب سبب الانسحاب.")
    voluntary = cause == _CAUSES.VOLUNTARY
    if voluntary and (term_id is None or expires_on is None):
        raise InvalidInput(
            "TERM_AND_EXPIRY_REQUIRED",
            "الانسحاب الاختياري تُسدَّد رسومه أولاً: اختر الفصل وآخر يوم للتحصيل.",
        )
    if not voluntary and not reference:
        raise InvalidInput("REFERENCE_REQUIRED", "الوفاة والانقطاع يوثَّقان بمرجع القرار.")
    attempt = attempts.claim(
        actor=actor,
        command=WITHDRAW,
        key=attempt_key,
        payload={
            "enrollment_id": enrollment_id,
            "cause": cause,
            "reason": reason,
            "reference": reference,
            "term_id": term_id,
            "expires_on": expires_on.isoformat() if expires_on else None,
        },
    )
    if attempt.replayed:
        decision: StatusDecision = attempt.result()
        if not writable.filter(pk=decision.enrollment_id).exists():
            raise InvalidState("ENROLLMENT_NOT_FOUND", "الالتحاق غير موجود أو خارج أقسامك.")
        return decision

    today = timezone.localdate()
    if term_id is not None and expires_on is not None and voluntary:
        decision = _request_paid_withdrawal(
            actor=actor,
            writable=writable,
            enrollment_id=enrollment_id,
            term_id=term_id,
            expires_on=expires_on,
            reason=reason,
            reference=reference,
            today=today,
        )
    else:
        decision = _record_unpaid_withdrawal(
            actor=actor,
            writable=writable,
            enrollment_id=enrollment_id,
            cause=cause,
            reason=reason,
            reference=reference,
            today=today,
        )
    attempt.complete(decision)
    return decision


def _lock_enrollment(writable: QuerySet[Enrollment], enrollment_id: int) -> Enrollment:
    try:
        return (
            writable.select_for_update(of=("self",)).select_related("student").get(pk=enrollment_id)
        )
    except Enrollment.DoesNotExist:
        raise InvalidState("ENROLLMENT_NOT_FOUND", "الالتحاق غير موجود أو خارج أقسامك.") from None


def _request_paid_withdrawal(
    *,
    actor: User,
    writable: QuerySet[Enrollment],
    enrollment_id: int,
    term_id: int,
    expires_on: date,
    reason: str,
    reference: str,
    today: date,
) -> StatusDecision:
    term = Term.objects.filter(pk=term_id).first()
    if term is None:
        raise InvalidState("TERM_NOT_FOUND", "الفصل غير موجود.")
    year = _open_year(term.year_id)
    enrollment = _lock_enrollment(writable, enrollment_id)
    _check_enrollment(enrollment, docs=False)
    if not TermRegistration.objects.studied().filter(enrollment=enrollment, term=term).exists():
        raise InvalidState(
            "NOT_REGISTERED_IN_TERM",
            "الطالب غير مقيَّد في هذا الفصل. يُطلب الانسحاب في فصل مقيَّد فيه.",
        )
    _refuse_pending(enrollment)
    _refuse_open_permit(enrollment, today)
    _check_expiry(expires_on)
    timing = timing_on(term, today)
    amount = college.withdrawal_fee(year, on=today).get(timing, {}).get(enrollment.currency_id)
    if amount is None:
        raise InvalidState(
            "WITHDRAWAL_FEE_NOT_SET",
            f"لم تُحدَّد رسوم الانسحاب للعام {year.name}. يحددها كبير المسجلين أولاً.",
            year_id=year.pk,
        )
    if fees.credit_available(enrollment) >= amount:
        return _withdraw_on_credit(
            actor=actor,
            enrollment=enrollment,
            term=term,
            timing=timing,
            amount=amount,
            reason=reason,
            reference=reference,
        )

    decision = students.request_decision(
        actor=actor,
        enrollment=enrollment,
        kind=StatusDecision.Kind.WITHDRAWAL,
        cause=_CAUSES.VOLUNTARY,
        term=term,
        timing=timing,
        reason=reason,
        reference=reference,
    )
    charge = fees.raise_withdrawal_charge(
        actor=actor, enrollment=enrollment, term=term, amount=amount
    )
    permit, lines = _write(
        actor=actor,
        enrollment=enrollment,
        year=year,
        terms=[term],
        amount=None,
        expires_on=expires_on,
        kind=Permit.Kind.WITHDRAWAL,
        decision=decision,
        charge_ids=[charge.pk],
    )
    student = enrollment.student
    record(
        actor=actor,
        action="permits.withdrawal.request",
        summary=(
            f"طلب انسحاب الطالب {student.name_ar} ({student.system_no}) "
            f"{decision.get_timing_display()}، وأصدر الإذن {permit.number} "
            f"برسومه {permit.total} {permit.currency_id}: {reason}"
        ),
        target=decision,
        data={
            "enrollment_id": enrollment.pk,
            "term_id": term.pk,
            "timing": timing,
            "reason": reason,
            "reference": reference,
            "charge_id": charge.pk,
            "permit_number": permit.number,
            "currency": permit.currency_id,
            "total": str(permit.total),
            "expires_on": expires_on.isoformat(),
            "lines": _lines_data(lines),
        },
    )
    return decision


def _withdraw_on_credit(
    *,
    actor: User,
    enrollment: Enrollment,
    term: Term,
    timing: str,
    amount: Decimal,
    reason: str,
    reference: str,
) -> StatusDecision:
    """Withdraw a student whose credit pays the whole fee: approved at once, with no permit.

    Credit is spent on the fee only when it covers it. Spent on part of it, it
    would be lost if the request were cancelled: cancelling lifts what remains
    of the fee and gives nothing paid back.
    """
    decision = students.decide_at_once(
        actor=actor,
        enrollment=enrollment,
        kind=StatusDecision.Kind.WITHDRAWAL,
        cause=_CAUSES.VOLUNTARY,
        term=term,
        timing=timing,
        reason=reason,
        reference=reference,
    )
    charge = fees.raise_withdrawal_charge(
        actor=actor, enrollment=enrollment, term=term, amount=amount
    )
    spent = fees.apply_credit(actor=actor, enrollment=enrollment, charges=[charge])
    student = enrollment.student
    record(
        actor=actor,
        action="permits.withdrawal.approve",
        summary=(
            f"سحب الطالب {student.name_ar} ({student.system_no}) "
            f"{decision.get_timing_display()} برسومه {amount} {enrollment.currency_id} "
            f"مخصوماً من رصيده: {reason}"
        ),
        target=decision,
        data={
            "enrollment_id": enrollment.pk,
            "term_id": term.pk,
            "timing": timing,
            "reason": reason,
            "reference": reference,
            "charge_id": charge.pk,
            "currency": enrollment.currency_id,
            "total": str(amount),
            "credit": _credit_data(spent),
        },
    )
    return decision


# Whose death or dropout is recorded as a withdrawal: a student still on the college's books.
_LEAVES_BY_DEATH_OR_DROPOUT = (
    Enrollment.Admin.ACTIVE,
    Enrollment.Admin.FROZEN,
    Enrollment.Admin.FINANCIALLY_SUSPENDED,
)


def _record_unpaid_withdrawal(
    *,
    actor: User,
    writable: QuerySet[Enrollment],
    enrollment_id: int,
    cause: str,
    reason: str,
    reference: str,
    today: date,
) -> StatusDecision:
    enrollment = _lock_enrollment(writable, enrollment_id)
    if enrollment.admin_status == Enrollment.Admin.WITHDRAWN:
        raise InvalidState(
            "ALREADY_WITHDRAWN", "الطالب منسحب من قبل.", admin_status=enrollment.admin_status
        )
    if enrollment.admin_status not in _LEAVES_BY_DEATH_OR_DROPOUT:
        # A graduate has left with a certificate, and a transferred file is closed beside the
        # one that replaced it: withdrawn, either could be brought back active by a return.
        raise InvalidState(
            "ENROLLMENT_NOT_ACTIVE",
            f"حالة الطالب «{enrollment.get_admin_status_display()}»، "
            "والوفاة والانقطاع يوثَّقان لمن يدرس أو جُمِّد أو أُوقف مالياً.",
            admin_status=enrollment.admin_status,
        )
    _refuse_pending(enrollment)
    _refuse_open_permit(enrollment, today)
    decision = students.decide_at_once(
        actor=actor,
        enrollment=enrollment,
        kind=StatusDecision.Kind.WITHDRAWAL,
        cause=cause,
        reason=reason,
        reference=reference,
    )
    student = enrollment.student
    record(
        actor=actor,
        action="permits.withdrawal.record",
        summary=(
            f"وثّق انسحاب الطالب {student.name_ar} ({student.system_no}) "
            f"بسبب {decision.get_cause_display()} (المرجع {reference}): {reason}"
        ),
        target=decision,
        data={
            "enrollment_id": enrollment.pk,
            "cause": cause,
            "reason": reason,
            "reference": reference,
        },
    )
    return decision


@transaction.atomic
def cancel_request(*, actor: User, decision_id: int, reason: str) -> StatusDecision:
    """Cancel a request still waiting for payment, with its permit and what it charged.

    The permit is cancelled with the same reason, and what the request raised
    and nobody paid is lifted off the student by a relief that names the
    request. Nothing is deleted. It writes no new financial document, so it
    takes no attempt key: sent twice, the second arrival finds it cancelled.
    """
    writable = students.enrollments_to_write(actor)
    reason = " ".join(reason.split())
    if not reason:
        raise InvalidInput("REASON_REQUIRED", "اكتب سبب إلغاء الطلب.")
    found = StatusDecision.objects.filter(pk=decision_id, enrollment__in=writable).first()
    if found is None:
        raise InvalidState("DECISION_NOT_FOUND", "الطلب غير موجود أو خارج أقسامك.")
    enrollment = _lock_enrollment(writable, found.enrollment_id)
    decision = StatusDecision.objects.select_for_update().get(pk=found.pk)
    if decision.state != StatusDecision.State.AWAITING_PAYMENT:
        raise InvalidState(
            "DECISION_NOT_PENDING",
            f"الطلب {decision.get_state_display()}، ولا يُلغى.",
            state=decision.state,
        )
    now = timezone.now()
    cancelled: list[int] = []
    for permit in Permit.objects.select_for_update(of=("self",)).filter(
        decision=decision, status=Permit.Status.ISSUED
    ):
        permit.status = Permit.Status.CANCELLED
        permit.cancel_reason = reason
        permit.cancelled_by = actor
        permit.cancelled_at = now
        permit.save(update_fields=["status", "cancel_reason", "cancelled_by", "cancelled_at"])
        cancelled.append(permit.number)
    # What the request itself raised: a withdrawal's fee. A freeze raised nothing;
    # the shares its permit asked for stay owed as they were.
    charge_ids = sorted(
        set(
            PermitLine.objects.filter(
                permit__decision=decision, charge__fee_type=FeeType.WITHDRAWAL
            ).values_list("charge_id", flat=True)
        )
    )
    reliefs = [
        relief
        for charge_id in charge_ids
        if (
            relief := fees.relieve(
                actor=actor,
                charge_id=charge_id,
                decision=decision,
                reason=ChargeRelief.Reason.REQUEST_CANCELLED,
            )
        )
        is not None
    ]
    students.cancel_decision(actor=actor, decision=decision, reason=reason)
    student = enrollment.student
    record(
        actor=actor,
        action="permits.request.cancel",
        summary=(
            f"ألغى طلب {decision.get_kind_display()} للطالب {student.name_ar} "
            f"({student.system_no}): {reason}"
        ),
        target=decision,
        data={
            "enrollment_id": enrollment.pk,
            "reason": reason,
            "permits_cancelled": cancelled,
            "relieved": [
                {"charge_id": relief.charge_id, "amount": str(relief.amount)} for relief in reliefs
            ],
        },
    )
    return decision


# Freeze: requested, paid for, then approved; or approved at once when nothing is left to pay.

FREEZE = "permits.freeze"


@transaction.atomic
def request_freeze(
    *,
    actor: User,
    enrollment_id: int,
    term_id: int,
    expires_on: date,
    reason: str,
    attempt_key: str,
    reference: str = "",
) -> StatusDecision:
    """Ask to freeze a student's year from a term, for what the freeze demands.

    Before the term's cutoff it demands what remains of the year's registration;
    after it, also what remains of the tuition of this term and the terms before
    it in the year. The student's credit pays that first; a permit is issued for
    what is left and collecting it approves the freeze. With nothing left to pay,
    credit having paid it or not, the freeze is approved at once. On approval
    what remains of the tuition the freeze does not demand is lifted by relief;
    what was paid stays paid. It writes a document, so it takes an attempt key.
    """
    writable = students.enrollments_to_write(actor)
    reason = " ".join(reason.split())
    reference = " ".join(reference.split())
    if not reason:
        raise InvalidInput("REASON_REQUIRED", "اكتب سبب التجميد.")
    attempt = attempts.claim(
        actor=actor,
        command=FREEZE,
        key=attempt_key,
        payload={
            "enrollment_id": enrollment_id,
            "term_id": term_id,
            "expires_on": expires_on.isoformat(),
            "reason": reason,
            "reference": reference,
        },
    )
    if attempt.replayed:
        decision: StatusDecision = attempt.result()
        if not writable.filter(pk=decision.enrollment_id).exists():
            raise InvalidState("ENROLLMENT_NOT_FOUND", "الالتحاق غير موجود أو خارج أقسامك.")
        return decision

    today = timezone.localdate()
    term = Term.objects.filter(pk=term_id).first()
    if term is None:
        raise InvalidState("TERM_NOT_FOUND", "الفصل غير موجود.")
    year = _open_year(term.year_id)
    enrollment = _lock_enrollment(writable, enrollment_id)
    _check_enrollment(enrollment, docs=False)
    if not TermRegistration.objects.studied().filter(enrollment=enrollment, term=term).exists():
        raise InvalidState(
            "NOT_REGISTERED_IN_TERM",
            "الطالب غير مقيَّد في هذا الفصل. يُطلب التجميد في فصل مقيَّد فيه.",
        )
    latest = (
        TermRegistration.objects.filter(enrollment=enrollment)
        .select_related("term__year")
        .order_by("-term__year__start_year", "-term__half")
        .first()
    )
    if latest is not None and latest.term_id != term.pk:
        raise InvalidState(
            "NOT_LATEST_TERM",
            f"آخر قيد للطالب في {latest.term.get_half_display()} من العام "
            f"{latest.term.year.name}، فيُطلب التجميد فيه.",
            term_id=latest.term_id,
        )
    _refuse_pending(enrollment)
    _refuse_open_permit(enrollment, today)
    _check_expiry(expires_on)
    timing = timing_on(term, today)
    split = fees.freeze_split(enrollment=enrollment, term=term, timing=timing)
    owed = sorted(
        Charge.objects.select_for_update(of=("self",))
        .select_related("term")
        .filter(pk__in=[charge.pk for charge in split.demanded if charge.remaining > 0]),
        key=_position,
    )
    # The student's credit pays what the freeze demands first, all of it if it can.
    spent = fees.apply_credit(actor=actor, enrollment=enrollment, charges=owed) if owed else []
    owed = [charge for charge in owed if charge.remaining > 0]
    student = enrollment.student
    data: dict[str, object] = {
        "enrollment_id": enrollment.pk,
        "term_id": term.pk,
        "timing": timing,
        "reason": reason,
        "reference": reference,
        **({"credit": _credit_data(spent)} if spent else {}),
    }
    if not owed:
        decision = students.decide_at_once(
            actor=actor,
            enrollment=enrollment,
            kind=StatusDecision.Kind.FREEZE,
            term=term,
            timing=timing,
            reason=reason,
            reference=reference,
        )
        reliefs = _lift_for_freeze(actor=actor, decision=decision)
        record(
            actor=actor,
            action="permits.freeze.approve",
            summary=(
                f"جمّد الطالب {student.name_ar} ({student.system_no}) "
                f"{decision.get_timing_display()} ولا متبقٍّ عليه{_after_credit(spent)}: {reason}"
            ),
            target=decision,
            data={**data, "relieved": _reliefs_data(reliefs)},
        )
        attempt.complete(decision)
        return decision

    decision = students.request_decision(
        actor=actor,
        enrollment=enrollment,
        kind=StatusDecision.Kind.FREEZE,
        term=term,
        timing=timing,
        reason=reason,
        reference=reference,
    )
    permit, lines = _write(
        actor=actor,
        enrollment=enrollment,
        year=year,
        terms=[term],
        amount=None,
        expires_on=expires_on,
        kind=Permit.Kind.FREEZE,
        decision=decision,
        charge_ids=[charge.pk for charge in owed],
    )
    record(
        actor=actor,
        action="permits.freeze.request",
        summary=(
            f"طلب تجميد الطالب {student.name_ar} ({student.system_no}) "
            f"{decision.get_timing_display()}، وأصدر الإذن {permit.number} "
            f"بالمطلوب {permit.total} {permit.currency_id}{_after_credit(spent)}: {reason}"
        ),
        target=decision,
        data={
            **data,
            "permit_number": permit.number,
            "currency": permit.currency_id,
            "total": str(permit.total),
            "expires_on": expires_on.isoformat(),
            "lines": _lines_data(lines),
        },
    )
    attempt.complete(decision)
    return decision


def _lift_for_freeze(*, actor: User, decision: StatusDecision) -> list[ChargeRelief]:
    """Lift what remains of the tuition an approved freeze does not demand."""
    if decision.term_id is None:  # A freeze always names its term; the table says so.
        raise ValueError(f"Freeze {decision.pk} names no term.")
    term = Term.objects.get(pk=decision.term_id)
    enrollment = Enrollment.objects.get(pk=decision.enrollment_id)
    split = fees.freeze_split(enrollment=enrollment, term=term, timing=decision.timing)
    return [
        relief
        for charge in split.lifted
        if (
            relief := fees.relieve(
                actor=actor,
                charge_id=charge.pk,
                decision=decision,
                reason=ChargeRelief.Reason.FREEZE,
            )
        )
        is not None
    ]


def _reliefs_data(reliefs: list[ChargeRelief]) -> list[dict[str, str | int]]:
    return [{"charge_id": relief.charge_id, "amount": str(relief.amount)} for relief in reliefs]


# Issuing a semester's permits at once.

BATCH = "permits.batch"
BATCH_CHUNK = 25
"""Registrations worked through in one transaction. Small, so the year is not held long."""


def _batch_half(semester_no: int) -> int:
    """Odd semesters fall in the first term of the year, even ones in the second."""
    return Term.Half.FIRST if semester_no % 2 == 1 else Term.Half.SECOND


def _batch_registrations(term: Term, semester_no: int) -> QuerySet[TermRegistration]:
    return TermRegistration.objects.studied().filter(term=term, semester_no=semester_no)


def _left_out(enrollment: Enrollment, held: Permit | None, today: date) -> tuple[str, str]:
    """Why a registration gets no permit from the batch, or two empty strings.

    A student who owes nothing for the term is the last check, made on the
    charges themselves: the preview sums them, the batch takes them locked.
    """
    if enrollment.admin_status == Enrollment.Admin.GRADUATED:
        return "GRADUATED", "الطالب متخرج: يصدر له إذن فردي بما بقي عليه."
    try:
        _check_enrollment(enrollment)
    except InvalidState as refused:
        return refused.code, refused.message
    if held is not None:
        expired = held.state_on(today) == Permit.EXPIRED
        return (
            "PERMIT_OPEN",
            f"للطالب إذن {'منتهي الصلاحية' if expired else 'قائم'} رقم {held.number}.",
        )
    return "", ""


_NOTHING_DUE = "لا متبقٍّ على الطالب في هذا الفصل."


@dataclass(frozen=True)
class BatchCandidate:
    """A registration of the semester, as the batch would meet it now."""

    registration: TermRegistration
    due: Decimal
    """What the permit would be for: what remains of the term after the student's credit."""
    reason: str = ""
    note: str = ""
    credit: Decimal = Decimal("0.00")
    """What the batch would spend of the student's credit before the permit."""


@dataclass(frozen=True)
class BatchPreview:
    year: AcademicYear
    term: Term
    semester_no: int
    batch: PermitBatch | None
    """The semester's batch if one was started. Issuing again is refused."""
    to_issue: list[BatchCandidate]
    excluded: list[BatchCandidate]


def _year_for_batch(year_id: int, *, lock: bool) -> AcademicYear:
    years = AcademicYear.objects.select_for_update() if lock else AcademicYear.objects
    year = years.filter(pk=year_id).first()
    if year is None:
        raise InvalidState("YEAR_NOT_FOUND", "العام الدراسي غير موجود.")
    if not year.is_open:
        raise InvalidState(
            "YEAR_CLOSED", f"العام {year.name} مغلق ولا يصدر فيه إذن.", status=year.status
        )
    return year


def _check_semester(semester_no: int) -> None:
    if semester_no < 1:
        raise InvalidInput("SEMESTER_INVALID", "الفصل الدراسي رقم من 1 فأكثر.")


def batch_preview(actor: User, year_id: int, semester_no: int) -> BatchPreview:
    """Who the semester's batch would issue a permit to, and who it would leave out and why."""
    policy.require_role(actor, Role.CHIEF_REGISTRAR)
    _check_semester(semester_no)
    year = _year_for_batch(year_id, lock=False)
    term = Term.objects.get(year=year, half=_batch_half(semester_no))
    registrations = list(
        _batch_registrations(term, semester_no)
        .select_related("enrollment__student", "enrollment__program__department")
        .order_by("enrollment__program__department__code", "enrollment__student__system_no")
    )
    enrollment_ids = [registration.enrollment_id for registration in registrations]
    held = {
        permit.enrollment_id: permit
        for permit in Permit.objects.filter(
            enrollment_id__in=enrollment_ids, status=Permit.Status.ISSUED
        )
    }
    due: dict[int, Decimal] = {
        row["enrollment_id"]: row["due"]
        for row in Charge.objects.filter(
            term=term, enrollment_id__in=enrollment_ids, fee_type__in=_ORDER
        )
        .values("enrollment_id")
        .annotate(due=Sum(F("net") - F("paid")))
    }
    credit = fees.credits_available(enrollment_ids)
    today = timezone.localdate()
    to_issue: list[BatchCandidate] = []
    excluded: list[BatchCandidate] = []
    for registration in registrations:
        enrollment = registration.enrollment
        owed = due.get(enrollment.pk, Decimal("0.00"))
        balance = credit.get(enrollment.pk, Decimal("0.00"))
        reason, note = _left_out(enrollment, held.get(enrollment.pk), today)
        if not reason and owed <= 0:
            reason, note = "NOTHING_DUE", _NOTHING_DUE
        elif not reason and owed <= balance:
            covered = _credit_covers(balance, owed, enrollment.currency_id)
            reason, note = covered.code, covered.message
        if reason:
            excluded.append(
                BatchCandidate(registration=registration, due=owed, reason=reason, note=note)
            )
        else:
            spend = min(balance, owed)
            to_issue.append(
                BatchCandidate(registration=registration, due=owed - spend, credit=spend)
            )
    return BatchPreview(
        year=year,
        term=term,
        semester_no=semester_no,
        batch=PermitBatch.objects.filter(year=year, semester_no=semester_no).first(),
        to_issue=to_issue,
        excluded=excluded,
    )


@transaction.atomic
def start_batch(
    *, actor: User, year_id: int, semester_no: int, expires_on: date, attempt_key: str
) -> PermitBatch:
    """Start the one batch of a year and semester. `run_batch` then issues its permits.

    Sent twice with one key, it answers with the batch the first arrival
    started, which goes on where it stopped. Any other second batch for the
    same year and semester is refused, however it was asked for.
    """
    policy.require_role(actor, Role.CHIEF_REGISTRAR)
    _check_semester(semester_no)
    attempt = attempts.claim(
        actor=actor,
        command=BATCH,
        key=attempt_key,
        payload={
            "year_id": year_id,
            "semester_no": semester_no,
            "expires_on": expires_on.isoformat(),
        },
    )
    if attempt.replayed:
        replayed: PermitBatch = attempt.result()
        return replayed

    year = _year_for_batch(year_id, lock=True)
    _check_expiry(expires_on)
    existing = PermitBatch.objects.filter(year=year, semester_no=semester_no).first()
    if existing is not None:
        if existing.status == PermitBatch.Status.DONE:
            message = f"صدرت أذونات الفصل {semester_no} من العام {year.name} جماعياً من قبل."
        else:
            message = (
                f"بدأ إصدار أذونات الفصل {semester_no} من العام {year.name} ولم يكتمل. "
                "يُستأنف الإصدار نفسه."
            )
        raise Conflict("BATCH_EXISTS", message, batch_id=existing.pk, status=existing.status)
    term = Term.objects.get(year=year, half=_batch_half(semester_no))
    if not _batch_registrations(term, semester_no).exists():
        raise InvalidState(
            "NO_REGISTRATIONS",
            f"لا قيود في الفصل {semester_no} من العام {year.name}. يُقيَّد الطلاب أولاً.",
        )
    batch = PermitBatch.objects.create(
        year=year, term=term, semester_no=semester_no, expires_on=expires_on, started_by=actor
    )
    record(
        actor=actor,
        action="permits.batch.start",
        summary=f"بدأ الإصدار الجماعي لأذونات الفصل {semester_no} من العام {year.name}",
        target=batch,
        data={
            "year_id": year.pk,
            "semester_no": semester_no,
            "expires_on": expires_on.isoformat(),
        },
    )
    attempt.complete(batch)
    return batch


def _issue_in_batch(actor: User, batch: PermitBatch, registration: TermRegistration) -> None:
    """Issue one registration its permit, or record why not. The batch holds the year locked."""
    enrollment = (
        Enrollment.objects.select_for_update(of=("self",))
        .select_related("student")
        .get(pk=registration.enrollment_id)
    )
    held = Permit.objects.filter(enrollment=enrollment, status=Permit.Status.ISSUED).first()
    today = timezone.localdate()
    if batch.expires_on < today:
        # Resumed after its last day: no permit is issued already expired, and the
        # batch still completes, so it does not keep the year from closing.
        reason, note = (
            "BATCH_EXPIRED",
            "انقضى آخر يوم للتحصيل في الإصدار قبل الوصول إلى الطالب. يصدر له إذن فردي.",
        )
    else:
        reason, note = _left_out(enrollment, held, today)
    if not reason:
        try:
            # Spent inside the permit's savepoint: a permit refused gives back what it spent.
            with transaction.atomic():
                spent = _spend_credit(actor, enrollment, [batch.term])
                permit, lines = _write(
                    actor=actor,
                    enrollment=enrollment,
                    year=batch.year,
                    terms=[batch.term],
                    amount=None,
                    expires_on=batch.expires_on,
                    kind=Permit.Kind.BATCH,
                )
        except InvalidState as refused:
            reason, note = refused.code, refused.message
    if reason:
        PermitBatchRow.objects.create(
            batch=batch,
            registration=registration,
            outcome=PermitBatchRow.Outcome.EXCLUDED,
            reason=reason,
            note=note,
        )
        return
    PermitBatchRow.objects.create(
        batch=batch, registration=registration, outcome=PermitBatchRow.Outcome.ISSUED, permit=permit
    )
    student = enrollment.student
    record(
        actor=actor,
        action=ISSUE,
        summary=(
            f"أصدر الإذن {permit.number} ({permit.get_kind_display()}) للطالب {student.name_ar} "
            f"({student.system_no}) بمبلغ {permit.total} {permit.currency_id}"
            + _after_credit(spent)
        ),
        target=permit,
        data={
            "number": permit.number,
            "enrollment_id": enrollment.pk,
            "term_id": batch.term_id,
            "kind": permit.kind,
            "batch_id": batch.pk,
            "currency": permit.currency_id,
            "total": str(permit.total),
            "expires_on": batch.expires_on.isoformat(),
            "lines": _lines_data(lines),
            **({"credit": _credit_data(spent)} if spent else {}),
        },
    )


@transaction.atomic
def _work_on(actor: User, batch_id: int) -> bool:
    """Work through the next registrations that have no row yet. False once nothing is left.

    The year is locked first, as every command in it locks it, then the batch,
    so two runs of one batch take turns and neither repeats the other's rows.
    Then the students of the part, and only then the permit numbers.
    """
    batch = PermitBatch.objects.get(pk=batch_id)
    _year_for_batch(batch.year_id, lock=True)
    batch = PermitBatch.objects.select_for_update().select_related("year", "term").get(pk=batch_id)
    if batch.status == PermitBatch.Status.DONE:
        return False
    worked = PermitBatchRow.objects.filter(batch=batch, registration=OuterRef("pk"))
    chunk = list(
        _batch_registrations(batch.term, batch.semester_no)
        .exclude(Exists(worked))
        .order_by("pk")[:BATCH_CHUNK]
    )
    # Every student of the part is locked before the first permit takes its number, in
    # one order. The number is then held with no student left to wait for: a permit of
    # another year locks its student first and the number after, as this now does.
    list(
        Enrollment.objects.select_for_update(of=("self",))
        .filter(pk__in=[registration.enrollment_id for registration in chunk])
        .order_by("pk")
        .values_list("pk", flat=True)
    )
    for registration in chunk:
        _issue_in_batch(actor, batch, registration)
    if chunk:
        return True
    batch.status = PermitBatch.Status.DONE
    batch.finished_at = timezone.now()
    batch.save(update_fields=["status", "finished_at"])
    counts = _counts(batch)
    record(
        actor=actor,
        action="permits.batch.finish",
        summary=(
            f"اكتمل الإصدار الجماعي لأذونات الفصل {batch.semester_no} من العام "
            f"{batch.year.name}: صدر {counts['issued']} واستُبعد {counts['excluded']}"
        ),
        target=batch,
        data=counts,
    )
    return False


def _counts(batch: PermitBatch) -> dict[str, int]:
    return batch.rows.aggregate(
        issued=Count("pk", filter=Q(outcome=PermitBatchRow.Outcome.ISSUED)),
        excluded=Count("pk", filter=Q(outcome=PermitBatchRow.Outcome.EXCLUDED)),
    )


def run_batch(*, actor: User, batch_id: int) -> PermitBatch:
    """Issue a started batch's permits, a few registrations to a transaction, until none is left.

    Each part commits on its own. A run cut off part way leaves the batch
    running with the rows it wrote, and running it again goes on from the
    registrations that have none. A batch that is done is not run again.
    """
    policy.require_role(actor, Role.CHIEF_REGISTRAR)
    batch = PermitBatch.objects.filter(pk=batch_id).first()
    if batch is None:
        raise InvalidState("BATCH_NOT_FOUND", "الإصدار الجماعي غير موجود.")
    if batch.status == PermitBatch.Status.DONE:
        raise InvalidState(
            "BATCH_DONE",
            f"اكتمل إصدار أذونات الفصل {batch.semester_no} ولا يُعاد.",
            status=batch.status,
        )
    while _work_on(actor, batch_id):
        pass
    return PermitBatch.objects.get(pk=batch_id)


@dataclass(frozen=True)
class BatchReport:
    batch: PermitBatch
    issued: int
    excluded: int
    waiting: int
    """Registrations of the semester with no row yet. None once the batch is done."""
    rows: list[PermitBatchRow]


def _batches(actor: User) -> QuerySet[PermitBatch]:
    policy.require_role(actor, Role.CHIEF_REGISTRAR)
    return PermitBatch.objects.select_related("year", "term", "started_by")


def batches(actor: User, year_id: int | None = None) -> list[BatchReport]:
    """The batches started, the latest first, with their counts and no rows."""
    found = _batches(actor)
    if year_id is not None:
        found = found.filter(year_id=year_id)
    return [_report(batch, rows=False) for batch in found]


def batch_summary(batch: PermitBatch) -> BatchReport:
    """A batch's counts, for a reading that has already passed the role check."""
    return _report(batch, rows=False)


def batch_report(actor: User, batch_id: int) -> BatchReport:
    """Who the batch issued a permit to, and who it left out and why."""
    batch = _batches(actor).filter(pk=batch_id).first()
    if batch is None:
        raise InvalidState("BATCH_NOT_FOUND", "الإصدار الجماعي غير موجود.")
    return _report(batch, rows=True)


def _report(batch: PermitBatch, *, rows: bool) -> BatchReport:
    counts = _counts(batch)
    worked = PermitBatchRow.objects.filter(batch=batch, registration=OuterRef("pk"))
    waiting = (
        0
        if batch.status == PermitBatch.Status.DONE
        else _batch_registrations(batch.term, batch.semester_no).exclude(Exists(worked)).count()
    )
    listed = (
        list(
            batch.rows.select_related(
                "registration__enrollment__student",
                "registration__enrollment__program__department",
                "permit",
            ).order_by(
                "registration__enrollment__program__department__code",
                "registration__enrollment__student__system_no",
            )
        )
        if rows
        else []
    )
    return BatchReport(
        batch=batch,
        issued=counts["issued"],
        excluded=counts["excluded"],
        waiting=waiting,
        rows=listed,
    )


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
    running_batches: list[PermitBatch]
    """Batches started and not done. They keep the year open, as open permits do."""
    to_suspend: list[Enrollment]
    """Active students registered in both terms who paid nothing of the year.

    The close suspends them financially (plan §3, «تعذّر السداد للفصلين»). Each
    carries `year_net`, what the year asks of them. Once closed, the list holds
    those actually suspended.
    """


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
    # A term's shares paid before the student was registered in it. An exam fee
    # is paid with no registration by design, so it is not one of them.
    paid_ahead = list(
        Charge.objects.filter(term__year=year, paid__gt=0, fee_type__in=_ORDER)
        .exclude(Exists(registered))
        .select_related("term", "enrollment__student", "enrollment__program__department")
        .order_by(
            "enrollment__program__department__code",
            "enrollment__student__system_no",
            "term__half",
            "pk",
        )
    )
    running_batches = list(
        PermitBatch.objects.filter(year=year, status=PermitBatch.Status.RUNNING).order_by(
            "semester_no"
        )
    )
    return YearClose(
        year=year,
        open_permits=open_permits,
        pending_review=pending_review,
        paid_ahead=paid_ahead,
        running_batches=running_batches,
        to_suspend=_owing_the_whole_year(year),
    )


def _owing_the_whole_year(year: AcademicYear) -> list[Enrollment]:
    """Active students registered in both terms of the year who paid none of it.

    "Paid nothing" reads every charge of the year, so a payment on either term
    keeps the student out. The registration fee is never discounted, so a
    registered student always owes the year something.
    """
    both_terms = (
        TermRegistration.objects.filter(term__year=year)
        .values("enrollment")
        .annotate(terms=Count("term", distinct=True))
        .filter(terms=2)
        .values("enrollment")
    )
    of_the_year = Charge.objects.filter(enrollment=OuterRef("pk"), term__year=year)
    totals = of_the_year.values("enrollment")
    return list(
        Enrollment.objects.filter(admin_status=Enrollment.Admin.ACTIVE, pk__in=both_terms)
        .annotate(
            year_net=Subquery(totals.annotate(total=Sum("net")).values("total")),
            year_paid=Subquery(totals.annotate(total=Sum("paid")).values("total")),
        )
        .filter(year_paid=0)
        .select_related("student", "program__department")
        .order_by("program__department__code", "student__system_no")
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
    if seen.running_batches:
        semesters = [batch.semester_no for batch in seen.running_batches]
        raise InvalidState(
            "BATCH_RUNNING",
            f"لا يُقفل العام {year.name} وفيه إصدار جماعي لم يكتمل (الفصل "
            f"{'، '.join(str(n) for n in semesters)}). يُستأنف الإصدار حتى يكتمل.",
            semesters=semesters,
        )
    # Who owed both terms and paid nothing is suspended on the close's reference.
    suspended = {
        decision.enrollment_id
        for decision in students.suspend_for_nonpayment(
            actor=actor,
            enrollment_ids=[enrollment.pk for enrollment in seen.to_suspend],
            term=Term.objects.select_related("year").get(year=year, half=Term.Half.SECOND),
            reference=reference,
        )
    }
    seen = replace(seen, to_suspend=[e for e in seen.to_suspend if e.pk in suspended])
    # An external examinee's status is for the year: it ends with it, and its row stays.
    examinees = students.end_examinees_at_close(actor=actor, year=year, reference=reference)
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
            "suspended": sorted(suspended),
            "examinees_ended": examinees,
        },
    )
    return seen
