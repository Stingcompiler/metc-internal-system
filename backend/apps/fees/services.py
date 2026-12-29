"""Commands and readings on what students owe.

A registration and the charges it raises are written in one transaction: the
registration by the students module, the charges here. Neither creates a
financial document, so the command takes no attempt key: sent twice, it is
refused as a clean conflict that names the registration already there.

A discount changes what a student owes, so it takes an attempt key: sent twice
with one key, it answers with the discount the first arrival granted.
"""

from dataclasses import dataclass
from decimal import ROUND_DOWN, ROUND_HALF_UP, Decimal
from typing import Any

from django.db import transaction
from django.db.models import DecimalField, F, OuterRef, QuerySet, Subquery, Sum, Value
from django.db.models.functions import Coalesce
from django.db.models.lookups import GreaterThan, LessThanOrEqual

from apps.access import policy
from apps.access.models import DiscountDelegation, Role
from apps.audit import attempts
from apps.audit.services import record
from apps.college import services as college
from apps.college.models import AcademicYear, CertificateKind, FeeType, Term
from apps.fees.models import (
    Charge,
    ChargeRelief,
    CreditEntry,
    CreditRelease,
    Discount,
    OpeningBalance,
)
from apps.identity.models import User
from apps.kernel.errors import Conflict, DomainError, InvalidInput, InvalidState, NotAllowed
from apps.kernel.money import MONEY_DIGITS, MONEY_PLACES
from apps.students import services as students
from apps.students.models import (
    Enrollment,
    PromotionDecision,
    StatusDecision,
    Student,
    TermRegistration,
)

_CENT = Decimal("0.01")
ZERO = Decimal("0.00")

# Within a term the registration share is settled before tuition, and listed first.
_ORDER: tuple[str, ...] = (FeeType.REGISTRATION.value, FeeType.TUITION.value)


def term_shares(annual: Decimal) -> tuple[Decimal, Decimal]:
    """An annual amount over the two terms. An odd cent falls on the second term."""
    first = (annual / 2).quantize(_CENT, rounding=ROUND_DOWN)
    return first, annual - first


def _raise_charges(actor: User, enrollment: Enrollment, term: Term) -> list[Charge]:
    """Raise the registration and tuition shares the registration makes due.

    Registering for the first term raises the second term's shares as well, so
    the year can be paid in advance; that does not register the student in it.
    A share raised earlier is left as it is.
    """
    year = term.year
    fee = college.registration_fee(year).get(enrollment.currency_id)
    if fee is None:
        raise InvalidState(
            "REGISTRATION_FEE_NOT_SET",
            f"لم تُحدَّد رسوم التسجيل للعام {year.name} بعملة {enrollment.currency_id}."
            " يحدّدها كبير المسجلين من «الأعوام والرسوم».",
            year_id=year.pk,
        )
    registration_shares = term_shares(fee)
    # The tuition now: a correction made before these charges are raised counts.
    tuition_shares = term_shares(enrollment.tuition_now[1])
    terms = [term]
    if term.half == Term.Half.FIRST:
        terms = list(Term.objects.filter(year=year).order_by("half"))
    held = set(
        Charge.objects.filter(
            enrollment=enrollment, term__in=terms, fee_type__in=_ORDER
        ).values_list("term_id", "fee_type")
    )
    raised: list[Charge] = []
    for due in terms:
        amounts = {
            FeeType.REGISTRATION.value: registration_shares[due.half - 1],
            FeeType.TUITION.value: tuition_shares[due.half - 1],
        }
        for fee_type in _ORDER:
            amount = amounts[fee_type]
            if amount <= 0 or (due.pk, fee_type) in held:
                continue
            raised.append(
                Charge.objects.create(
                    enrollment=enrollment,
                    term=due,
                    fee_type=fee_type,
                    currency_id=enrollment.currency_id,
                    original=amount,
                    net=amount,
                    created_by=actor,
                )
            )
    if raised:
        student = enrollment.student
        record(
            actor=actor,
            action="fees.charges.raise",
            summary=(
                f"أنشأ مستحقات الطالب {student.name_ar} ({student.system_no}) للعام {year.name}"
            ),
            target=enrollment,
            data={
                "currency": enrollment.currency_id,
                "charges": [
                    {
                        "charge_id": charge.pk,
                        "term_id": charge.term_id,
                        "fee_type": charge.fee_type,
                        "amount": str(charge.net),
                    }
                    for charge in raised
                ],
            },
        )
    return raised


@transaction.atomic
def register_for_term(
    *, actor: User, enrollment_id: int, term_id: int, semester_no: int
) -> TermRegistration:
    """Register a student for a term and raise what the term makes due."""
    registration = students.open_registration(
        actor=actor, enrollment_id=enrollment_id, term_id=term_id, semester_no=semester_no
    )
    _raise_charges(actor, registration.enrollment, registration.term)
    # A term paid in advance is registered already paid, in part or in full.
    _mark_term(registration.enrollment_id, registration.term_id)
    return registration


@transaction.atomic
def admit_student(
    *, actor: User, term_id: int | None = None, semester_no: int | None = None, **admission: Any
) -> Student:
    """Open a new student's file and, when a term is named, register them in it at once.

    The registrar chooses the term and the semester on the admission form
    (the developer's instruction of 2026-12-10), so the file opens with what the
    term makes due. It is the admission command and the registration command,
    one after the other in one transaction: a registration that is refused
    leaves no file behind. With no term the student is admitted only, and is
    registered later from the file.
    """
    if (term_id is None) != (semester_no is None):
        raise InvalidInput(
            "TERM_AND_SEMESTER_TOGETHER",
            "القيد عند القبول يحتاج الفصل من العام والفصل الدراسي في البرنامج معاً.",
        )
    student = students.admit_student(actor=actor, **admission)
    if term_id is not None and semester_no is not None:
        enrollment = Enrollment.objects.get(student=student)
        register_for_term(
            actor=actor, enrollment_id=enrollment.pk, term_id=term_id, semester_no=semester_no
        )
    return student


@transaction.atomic
def admit_listed_student(*, actor: User, term_id: int, **listed: Any) -> Student:
    """Open a file from a line of a list and register the student in the term at once.

    A list of new students is registered as it is posted (the developer's
    instruction of 2026-12-10): semester 1, in the first term of the admission
    year, with all the term makes due and nothing paid. It is the listed-file
    command and the registration command, one after the other in one
    transaction: a registration that is refused leaves no file behind.
    """
    student = students.open_listed_file(actor=actor, **listed)
    enrollment = Enrollment.objects.get(student=student)
    register_for_term(actor=actor, enrollment_id=enrollment.pk, term_id=term_id, semester_no=1)
    return student


@transaction.atomic
def open_old_file(
    *, actor: User, term_id: int | None = None, semester_no: int | None = None, **old: Any
) -> Student:
    """Open an old student's file and, when a term is named, register them in it at once.

    The registrar chooses the student's present term on the old student's form
    as on the admission form (the developer's instruction of 2026-12-10). The
    terms studied before the system are written closed with nothing due, by the
    students module's own command; then the present term is registered by the
    registration command, with what it makes due. One transaction: a
    registration that is refused leaves no file behind. With no term the file
    opens with its past terms only, and the student is registered from it later.
    """
    if (term_id is None) != (semester_no is None):
        raise InvalidInput(
            "TERM_AND_SEMESTER_TOGETHER",
            "القيد عند فتح الملف يحتاج الفصل من العام والفصل الدراسي في البرنامج معاً.",
        )
    student = students.open_old_file(actor=actor, **old)
    if term_id is not None and semester_no is not None:
        enrollment = Enrollment.objects.get(student=student)
        register_for_term(
            actor=actor, enrollment_id=enrollment.pk, term_id=term_id, semester_no=semester_no
        )
    return student


# Moving students on from the first term of a year to the second.

PROMOTE = "fees.promotion.within_year"


@dataclass(frozen=True)
class PromotionRow:
    """One student as the promotion sees them: where they are, where they go, or why not."""

    source: TermRegistration
    to_semester: int
    excluded: str = ""
    """The refusal code when the student stays where they are; empty when they move."""
    reason: str = ""
    target: TermRegistration | None = None


@dataclass(frozen=True)
class Promotion:
    year: AcademicYear
    moving: list[PromotionRow]
    excluded: list[PromotionRow]
    already: int
    """Students of the first term already registered in the second, left as they are."""


def _request_waits(decision: StatusDecision) -> tuple[str, str]:
    """Why a move leaves out a student whose freeze or withdrawal still waits for payment."""
    return (
        "DECISION_PENDING",
        f"له طلب {decision.get_kind_display()} بانتظار السداد. يُحصَّل إذنه أو يُلغى أولاً.",
    )


def _promotion(actor: User, year_id: int, *, lock: bool) -> Promotion:
    """Who moves from the first term to the second, and who stays and why.

    The chief registrar moves the year as one, so it covers every department.
    """
    policy.require_role(actor, Role.CHIEF_REGISTRAR)
    years = AcademicYear.objects.select_for_update() if lock else AcademicYear.objects
    year = years.filter(pk=year_id).first()
    if year is None:
        raise InvalidState("YEAR_NOT_FOUND", "العام غير موجود.")
    if not year.is_open:
        raise InvalidState(
            "YEAR_CLOSED", f"العام {year.name} مغلق ولا يقبل قيوداً جديدة.", status=year.status
        )
    first = Term.objects.get(year=year, half=Term.Half.FIRST)
    second = Term.objects.get(year=year, half=Term.Half.SECOND)
    moved_on = set(
        TermRegistration.objects.filter(term=second).values_list("enrollment_id", flat=True)
    )
    sources = (
        TermRegistration.objects.studied()
        .filter(term=first)
        .select_related("term", "enrollment__student", "enrollment__program__department")
        .order_by("enrollment__program__department__code", "enrollment__student__system_no")
    )
    moving: list[PromotionRow] = []
    excluded: list[PromotionRow] = []
    already = 0
    frozen = students.frozen_terms(sources.values_list("enrollment_id", flat=True))
    waiting = students.awaiting_payment(sources.values_list("enrollment_id", flat=True))
    for source in sources:
        enrollment = source.enrollment
        if enrollment.pk in moved_on:
            already += 1
            continue
        to_semester = source.semester_no + 1
        if (enrollment.pk, source.term_id) in frozen:
            excluded.append(PromotionRow(source, to_semester, *_frozen(source)))
        elif enrollment.admin_status != Enrollment.Admin.ACTIVE:
            excluded.append(
                PromotionRow(
                    source,
                    to_semester,
                    "ENROLLMENT_NOT_ACTIVE",
                    f"الحالة «{enrollment.get_admin_status_display()}».",
                )
            )
        elif enrollment.pk in waiting:
            excluded.append(
                PromotionRow(source, to_semester, *_request_waits(waiting[enrollment.pk]))
            )
        elif to_semester > enrollment.program.last_semester_no:
            excluded.append(
                PromotionRow(
                    source,
                    to_semester,
                    "LAST_SEMESTER",
                    f"بلغ آخر فصل في البرنامج ({source.semester_no}). يُراجَع وضعه.",
                )
            )
        else:
            moving.append(PromotionRow(source, to_semester))
    return Promotion(year=year, moving=moving, excluded=excluded, already=already)


def _frozen(source: TermRegistration) -> tuple[str, str]:
    """Why a student who froze this term does not move on from it."""
    return (
        "FROZEN_TERM",
        f"جُمِّد في الفصل الدراسي {source.semester_no}، فيعود إليه بقيد فردي بعد فك تجميده.",
    )


def promotion_preview(actor: User, year_id: int) -> Promotion:
    """What moving the year on would do, without doing it."""
    return _promotion(actor, year_id, lock=False)


@transaction.atomic
def promote_within_year(*, actor: User, year_id: int) -> Promotion:
    """Register every active student of the first term in the next semester, in the second term.

    Each student moves on in the payment state they are in: the second term's
    status comes from its own payments, and what is owed for the first stays
    there. A student who cannot move is listed with the reason and left as is.
    It writes no financial document, so it takes no attempt key: run again, it
    finds the students it moved already registered and moves only the rest.
    """
    plan = _promotion(actor, year_id, lock=True)
    second = Term.objects.get(year=plan.year, half=Term.Half.SECOND)
    moved: list[PromotionRow] = []
    excluded = list(plan.excluded)
    for row in plan.moving:
        try:
            with transaction.atomic():
                target = students.open_registration(
                    actor=actor,
                    enrollment_id=row.source.enrollment_id,
                    term_id=second.pk,
                    semester_no=row.to_semester,
                )
                _raise_charges(actor, target.enrollment, second)
                _mark_term(target.enrollment_id, second.pk)
                students.record_promotion(
                    actor=actor,
                    source=row.source,
                    target=target,
                    method=PromotionDecision.Method.WITHIN_YEAR,
                )
        except DomainError as refused:
            excluded.append(
                PromotionRow(row.source, row.to_semester, refused.code, refused.message)
            )
            continue
        target.refresh_from_db()
        moved.append(PromotionRow(row.source, row.to_semester, target=target))
    record(
        actor=actor,
        action=PROMOTE,
        summary=(
            f"رحّل {len(moved)} طالباً إلى الفصل الثاني من العام {plan.year.name}، "
            f"واستُبعد {len(excluded)}"
        ),
        target=plan.year,
        data={
            "moved": [row.source.enrollment_id for row in moved],
            "excluded": [
                {"enrollment_id": row.source.enrollment_id, "code": row.excluded}
                for row in excluded
            ],
            "already": plan.already,
        },
    )
    return Promotion(year=plan.year, moving=moved, excluded=excluded, already=plan.already)


# Moving students on from one year to the next.

PROMOTE_BETWEEN = "fees.promotion.between_years"
DIRECT = "direct"
REVIEW_FIRST = "review_first"
MODES = (DIRECT, REVIEW_FIRST)
REFERENCE_LENGTH = 200


@dataclass(frozen=True)
class ArrivalRow:
    """One student of last year's second term: where they go next year, or why not."""

    source: TermRegistration
    to_semester: int
    """The next semester, for a student who moves on."""
    repeat_semester: int
    """The first semester of the same level, for a student who repeats it."""
    excluded: str = ""
    reason: str = ""
    target: TermRegistration | None = None


@dataclass(frozen=True)
class BetweenYears:
    year: AcademicYear
    """The year the students move into."""
    source_year: AcademicYear
    mode: str
    moving: list[ArrivalRow]
    """Who moves on to the next semester: in a preview, every student who could."""
    repeating: list[ArrivalRow]
    suspended: list[ArrivalRow]
    excluded: list[ArrivalRow]
    already: int
    """Students already registered in the year, left as they are."""


def _row(source: TermRegistration, code: str = "", reason: str = "") -> ArrivalRow:
    return ArrivalRow(
        source, source.semester_no + 1, source.level_no * 2 - 1, excluded=code, reason=reason
    )


@dataclass(frozen=True)
class _Arrivals:
    year: AcademicYear
    source_year: AcademicYear
    candidates: list[ArrivalRow]
    excluded: list[ArrivalRow]
    already: set[int]
    """Enrollments of last year registered in this year already."""


def _studied_year_before(year: AcademicYear) -> AcademicYear:
    """The year students move on from: the one before, or past the years the college did
    not study in, the last one studied. A year missing between them leaves nothing to
    follow, so it is refused, as a missing year before always was."""
    start = year.start_year - 1
    before = AcademicYear.objects.filter(start_year=start).first()
    while before is not None and not before.studied:
        start -= 1
        before = AcademicYear.objects.filter(start_year=start).first()
    if before is None:
        missing = f"{start}-{start + 1}"
        raise InvalidState(
            "PREVIOUS_YEAR_NOT_FOUND",
            f"لا عام قبل {year.name} يُرحَّل منه الطلاب: العام {missing} ليس في النظام.",
            missing_start_year=start,
        )
    return before


def _arrivals(actor: User, year_id: int, *, lock: bool) -> _Arrivals:
    """Last year's students as the move into this year sees them.

    The candidates are the students registered in last year's second term. A
    student of its first term with no registration in its second is shown as
    incomplete, for review.
    """
    policy.require_role(actor, Role.CHIEF_REGISTRAR)
    years = AcademicYear.objects.select_for_update() if lock else AcademicYear.objects
    year = years.filter(pk=year_id).first()
    if year is None:
        raise InvalidState("YEAR_NOT_FOUND", "العام غير موجود.")
    if not year.is_open:
        raise InvalidState(
            "YEAR_CLOSED", f"العام {year.name} مغلق ولا يقبل قيوداً جديدة.", status=year.status
        )
    source_year = _studied_year_before(year)
    here = set(
        TermRegistration.objects.filter(term__year=year).values_list("enrollment_id", flat=True)
    )
    rows = list(
        TermRegistration.objects.studied()
        .filter(term__year=source_year)
        .select_related("term__year", "enrollment__student", "enrollment__program__department")
        .order_by(
            "enrollment__program__department__code",
            "enrollment__student__system_no",
            "term__half",
        )
    )
    later = set(
        TermRegistration.objects.filter(
            enrollment__in={row.enrollment_id for row in rows},
            term__year__start_year__gt=year.start_year,
        ).values_list("enrollment_id", flat=True)
    )
    seconds = {row.enrollment_id for row in rows if row.term.half == Term.Half.SECOND}
    frozen = students.frozen_terms({row.enrollment_id for row in rows})
    examinees = students.examinees_in(year.pk)
    waiting = students.awaiting_payment({row.enrollment_id for row in rows})
    candidates: list[ArrivalRow] = []
    excluded: list[ArrivalRow] = []
    already: set[int] = set()
    for row in rows:
        enrollment = row.enrollment
        if row.term.half == Term.Half.FIRST and enrollment.pk in seconds:
            continue
        if enrollment.pk in here:
            already.add(enrollment.pk)
        elif (enrollment.pk, row.term_id) in frozen:
            excluded.append(_row(row, *_frozen(row)))
        elif row.term.half == Term.Half.FIRST:
            excluded.append(
                _row(
                    row,
                    "NO_SECOND_TERM",
                    f"قُيِّد في الفصل الأول من العام {source_year.name} وحده. يُراجَع وضعه.",
                )
            )
        elif enrollment.admin_status != Enrollment.Admin.ACTIVE:
            excluded.append(
                _row(
                    row,
                    "ENROLLMENT_NOT_ACTIVE",
                    f"الحالة «{enrollment.get_admin_status_display()}».",
                )
            )
        elif enrollment.pk in waiting:
            excluded.append(_row(row, *_request_waits(waiting[enrollment.pk])))
        elif row.academic_decision == TermRegistration.Academic.SUSPENDED:
            excluded.append(_row(row, "SUSPENDED_ACADEMIC", "معلَّق أكاديمياً."))
        elif enrollment.pk in examinees:
            excluded.append(
                _row(
                    row,
                    "EXTERNAL_EXAMINEE",
                    f"ممتحن من الخارج في العام {year.name}، فلا يُقيَّد في فصوله.",
                )
            )
        elif enrollment.pk in later:
            excluded.append(
                _row(
                    row,
                    "REGISTRATION_CONFLICT",
                    f"له قيد بعد العام {year.name}. يُراجَع قبل ترحيله.",
                )
            )
        else:
            candidates.append(_row(row))
    return _Arrivals(year, source_year, candidates, excluded, already)


def _last_semester(row: ArrivalRow) -> ArrivalRow | None:
    """The refusal for a student who would move past the program's last semester."""
    last = row.source.enrollment.program.last_semester_no
    if row.to_semester <= last:
        return None
    return _row(
        row.source,
        "LAST_SEMESTER",
        f"بلغ آخر فصل في البرنامج ({row.source.semester_no}). يُراجَع وضعه.",
    )


def between_years_preview(actor: User, year_id: int) -> BetweenYears:
    """Who would move into the year, to which semester or to repeat which, and who stays.

    Every student who could move on is listed with both destinations, the next
    semester and the repeat of the level, since the review that picks between
    them may come with the run.
    """
    seen = _arrivals(actor, year_id, lock=False)
    moving: list[ArrivalRow] = []
    excluded = list(seen.excluded)
    for row in seen.candidates:
        refused = _last_semester(row)
        if refused is None:
            moving.append(row)
        else:
            excluded.append(refused)
    return BetweenYears(
        year=seen.year,
        source_year=seen.source_year,
        mode="",
        moving=moving,
        repeating=[],
        suspended=[],
        excluded=excluded,
        already=len(seen.already),
    )


def _check_lists(mode: str, repeat: list[int], suspended: list[int], reference: str) -> None:
    if mode not in MODES:
        raise InvalidInput("MODE_UNKNOWN", "اختر الترحيل المباشر أو المراجعة أولاً.")
    if len(reference) > REFERENCE_LENGTH:
        raise InvalidInput("REFERENCE_TOO_LONG", f"المرجع {REFERENCE_LENGTH} حرف على الأكثر.")
    if mode == DIRECT:
        if repeat or suspended:
            raise InvalidInput(
                "LISTS_NEED_REVIEW",
                "اختيار المعيدين والمعلّقين يكون في «المراجعة أولاً»، "
                "والترحيل المباشر يرحّل الجميع بانتظار المراجعة.",
            )
        return
    if not reference:
        raise InvalidInput("REFERENCE_REQUIRED", "اكتب مرجع الكشف الذي أُخذ منه المعيدون والمعلّقون.")
    both = sorted(set(repeat) & set(suspended))
    if both:
        raise InvalidInput(
            "IN_BOTH_LISTS", "طالب واحد لا يكون معيداً ومعلّقاً معاً.", enrollment_ids=both
        )


@transaction.atomic
def promote_between_years(
    *,
    actor: User,
    year_id: int,
    mode: str,
    repeat: list[int] | None = None,
    suspended: list[int] | None = None,
    reference: str = "",
) -> BetweenYears:
    """Move last year's students into the first term of this year.

    Direct: every student who can move goes on to the next semester, with the
    registration awaiting the academic review. Review first: the repeaters and
    the academically suspended are named from an external list; the repeaters
    register again at the first semester of their level, the suspended stay
    where they are with the decision written on their last registration, and
    the rest move on approved. Each student is a savepoint of their own, so one
    refusal stops no one else. Paying ahead registers no one.

    It writes no financial document, so it takes no attempt key: run again, it
    finds the students it moved already registered and moves only the rest.
    """
    repeat = sorted(set(repeat or []))
    suspended = sorted(set(suspended or []))
    reference = reference.strip()
    _check_lists(mode, repeat, suspended, reference)
    seen = _arrivals(actor, year_id, lock=True)
    year, source_year = seen.year, seen.source_year
    known = {row.source.enrollment_id for row in (*seen.candidates, *seen.excluded)}
    strangers = sorted((set(repeat) | set(suspended)) - known - seen.already)
    if strangers:
        raise InvalidInput(
            "NOT_IN_PREVIOUS_YEAR",
            f"في القائمة من ليس من طلاب العام {source_year.name}.",
            enrollment_ids=strangers,
        )
    excluded = list(seen.excluded)
    first = Term.objects.get(year=year, half=Term.Half.FIRST)
    moved: list[ArrivalRow] = []
    repeated: list[ArrivalRow] = []
    stopped: list[ArrivalRow] = []
    for row in seen.candidates:
        enrollment_id = row.source.enrollment_id
        if enrollment_id in suspended:
            students.suspend_academically(registration=row.source)
            stopped.append(row)
            continue
        again = enrollment_id in repeat
        if not again:
            refused = _last_semester(row)
            if refused is not None:
                excluded.append(refused)
                continue
        try:
            with transaction.atomic():
                target = students.open_registration(
                    actor=actor,
                    enrollment_id=enrollment_id,
                    term_id=first.pk,
                    semester_no=row.repeat_semester if again else row.to_semester,
                    kind=(TermRegistration.Kind.REPEAT if again else TermRegistration.Kind.REGULAR),
                    academic=(
                        TermRegistration.Academic.REPEAT
                        if again
                        else TermRegistration.Academic.PENDING_REVIEW
                        if mode == DIRECT
                        else TermRegistration.Academic.APPROVED
                    ),
                )
                _raise_charges(actor, target.enrollment, first)
                _mark_term(target.enrollment_id, first.pk)
                students.record_promotion(
                    actor=actor,
                    source=row.source,
                    target=target,
                    method=(
                        PromotionDecision.Method.REPEAT
                        if again
                        else PromotionDecision.Method.BETWEEN_YEARS
                    ),
                    reference=reference,
                )
        except DomainError as refused_by:
            excluded.append(_row(row.source, refused_by.code, refused_by.message))
            continue
        target.refresh_from_db()
        done = ArrivalRow(row.source, row.to_semester, row.repeat_semester, target=target)
        (repeated if again else moved).append(done)
    record(
        actor=actor,
        action=PROMOTE_BETWEEN,
        summary=(
            f"رحّل {len(moved)} طالباً من العام {source_year.name} إلى العام {year.name}، "
            f"وأعاد {len(repeated)}، وعلّق {len(stopped)}، واستُبعد {len(excluded)}"
        ),
        target=year,
        data={
            "mode": mode,
            "reference": reference,
            "source_year": source_year.name,
            "moved": [row.source.enrollment_id for row in moved],
            "repeated": [row.source.enrollment_id for row in repeated],
            "suspended": [row.source.enrollment_id for row in stopped],
            "excluded": [
                {"enrollment_id": row.source.enrollment_id, "code": row.excluded}
                for row in excluded
            ],
            "already": len(seen.already),
        },
    )
    return BetweenYears(
        year=year,
        source_year=source_year,
        mode=mode,
        moving=moved,
        repeating=repeated,
        suspended=stopped,
        excluded=excluded,
        already=len(seen.already),
    )


def shares_fit(shares: list[tuple[int, Decimal]]) -> bool:
    """Whether every share is no more than what remains of its charge, the charges locked.

    For a command that has taken the money already and must not be refused: it asks
    first, and settles only what fits. The charges stay locked until the calling
    transaction ends, in the order `settle` locks them, so what it answers holds.
    """
    wanted = dict(shares)
    charges = list(Charge.objects.select_for_update().filter(pk__in=wanted).order_by("pk"))
    return len(charges) == len(wanted) and all(
        0 < wanted[charge.pk] <= charge.remaining for charge in charges
    )


def settle(shares: list[tuple[int, Decimal]]) -> list[Charge]:
    """Add what a receipt allocates to each charge, and mark each term's payments.

    Called inside the collecting transaction, after it has locked the
    enrollment. The charges are locked here, in one order. A share larger than
    what remains of its charge is refused: the charge changed after the permit
    was issued.
    """
    wanted = dict(shares)
    charges = list(Charge.objects.select_for_update().filter(pk__in=wanted).order_by("pk"))
    if len(charges) != len(wanted):
        raise InvalidState("CHARGE_NOT_FOUND", "أحد بنود الإذن لم يعد موجوداً.")
    for charge in charges:
        share = wanted[charge.pk]
        if not 0 < share <= charge.remaining:
            raise InvalidState(
                "CHARGE_CHANGED",
                f"المتبقي على بند «{charge.get_fee_type_display()}» {charge.remaining} "
                f"{charge.currency_id}، وأقل مما خُصِّص له في الإذن. "
                "يُلغى الإذن ويصدر غيره بما بقي فعلاً.",
                charge_id=charge.pk,
                remaining=str(charge.remaining),
            )
        charge.paid += share
        charge.save(update_fields=["paid"])
    for enrollment_id, term_id in sorted({(c.enrollment_id, c.term_id) for c in charges}):
        _mark_term(enrollment_id, term_id)
    return charges


def _mark_term(enrollment_id: int, term_id: int) -> None:
    """Set a term's payment status from what its charges now say."""
    # A term's payments are its two shares; a withdrawal fee is not what the term is paid by.
    term_charges = Charge.objects.filter(
        enrollment_id=enrollment_id, term_id=term_id, fee_type__in=_ORDER
    )
    paid = sum((charge.paid for charge in term_charges), ZERO)
    remaining = sum((charge.remaining for charge in term_charges), ZERO)
    students.set_payment_status(
        enrollment_id=enrollment_id, term_id=term_id, status=payment_status(paid, remaining)
    )


DISCOUNT = "fees.discount"
_PERCENT = Decimal("0.01")


@transaction.atomic
def discount_tuition(
    *, actor: User, charge_id: int, percent: Decimal, reason: str, attempt_key: str
) -> Discount:
    """Reduce one term's tuition by a percent of it, under the registrar's own delegation.

    The registration share is never reduced, nor a term of a closed year, nor
    beyond the ceiling academic affairs set. A charge is reduced once. The
    reduction changes what a permit already issued for it may collect: that
    permit is refused at the counter until it is cancelled and issued again.
    Locks are taken in the order every command uses: the year, the enrollment,
    then the charge.
    """
    writable = students.enrollments_to_write(actor)
    reason = reason.strip()
    if not reason:
        raise InvalidInput("REASON_REQUIRED", "اكتب سبب التخفيض.")
    if percent != percent.quantize(_PERCENT) or not 0 < percent <= 100:
        raise InvalidInput(
            "PERCENT_INVALID", "التخفيض نسبة أكبر من صفر وحتى 100، بخانتين عشريتين على الأكثر."
        )
    attempt = attempts.claim(
        actor=actor,
        command=DISCOUNT,
        key=attempt_key,
        payload={"charge_id": charge_id, "percent": str(percent), "reason": reason},
    )
    if attempt.replayed:
        granted: Discount = attempt.result()
        # The role is read again now: an answer is not kept for someone who left the department.
        if not writable.filter(pk=granted.charge.enrollment_id).exists():
            raise InvalidState("CHARGE_NOT_FOUND", "البند غير موجود أو خارج أقسامك.")
        return granted

    found = (
        Charge.objects.filter(pk=charge_id, enrollment__in=writable)
        .select_related("term__year")
        .first()
    )
    if found is None:
        raise InvalidState("CHARGE_NOT_FOUND", "البند غير موجود أو خارج أقسامك.")
    year = AcademicYear.objects.select_for_update().get(pk=found.term.year_id)
    if not year.is_open:
        raise InvalidState(
            "YEAR_CLOSED",
            f"العام {year.name} مغلق، والتخفيض على فصول العام المفتوح فقط.",
            status=year.status,
        )
    enrollment = (
        Enrollment.objects.select_for_update(of=("self",))
        .select_related("student")
        .get(pk=found.enrollment_id)
    )
    charge = Charge.objects.select_for_update().get(pk=found.pk)
    if charge.fee_type != FeeType.TUITION:
        raise InvalidState(
            "NOT_TUITION",
            "رسوم التسجيل واجبة بالكامل ولا تُخفَّض."
            if charge.fee_type == FeeType.REGISTRATION
            else "التخفيض على رسوم الدراسة وحدها.",
            fee_type=charge.fee_type,
        )
    held = Discount.objects.filter(charge=charge).first()
    if held is not None:
        raise Conflict(
            "ALREADY_DISCOUNTED",
            f"خُفِّضت دراسة هذا الفصل {held.percent}٪ من قبل، والتخفيض لا يُعدَّل.",
            discount_id=held.pk,
            percent=str(held.percent),
        )
    # Locked, so academic affairs cannot withdraw it halfway through this command.
    delegation = (
        DiscountDelegation.objects.select_for_update().in_force().filter(registrar=actor).first()
    )
    if delegation is None:
        raise NotAllowed(
            "NO_DELEGATION",
            "لا تفويض تخفيض نافذاً لك اليوم. تمنحه الشؤون العلمية بسقف ومدة.",
        )
    if percent > delegation.max_percent:
        raise NotAllowed(
            "ABOVE_DELEGATION",
            f"سقف تفويضك {delegation.max_percent}٪، والمطلوب {percent}٪.",
            max_percent=str(delegation.max_percent),
        )
    amount = (charge.original * percent / 100).quantize(_CENT, rounding=ROUND_HALF_UP)
    if amount <= 0:
        raise InvalidInput(
            "DISCOUNT_TOO_SMALL", "النسبة أصغر من أن تخفض قرشاً واحداً من دراسة الفصل."
        )
    if charge.original - amount < charge.paid:
        raise InvalidState(
            "PAID_BEYOND_DISCOUNT",
            f"سُدِّد من دراسة هذا الفصل {charge.paid} {charge.currency_id}، "
            f"وهو أكثر مما يبقى بعد التخفيض ({charge.original - amount}).",
            paid=str(charge.paid),
        )

    granted = Discount.objects.create(
        charge=charge,
        percent=percent,
        amount=amount,
        delegation=delegation,
        reason=reason,
        decided_by=actor,
    )
    charge.discount = amount
    charge.net = charge.original - amount
    charge.save(update_fields=["discount", "net"])
    _mark_term(enrollment.pk, charge.term_id)
    student = enrollment.student
    record(
        actor=actor,
        action="fees.discount",
        summary=(
            f"خفّض دراسة {charge.term} للطالب {student.name_ar} ({student.system_no}) "
            f"{percent}٪: {amount} {charge.currency_id}"
        ),
        target=granted,
        data={
            "charge_id": charge.pk,
            "percent": str(percent),
            "amount": str(amount),
            "currency": charge.currency_id,
            "net": str(charge.net),
            "delegation_id": delegation.pk,
            "reason": reason,
        },
    )
    attempt.complete(granted)
    return granted


def payment_status(paid: Decimal, remaining: Decimal) -> str:
    """A term is unpaid until the first payment, then paid in part, then fully."""
    if paid <= 0:
        return TermRegistration.Payment.UNREGISTERED
    if remaining > 0:
        return TermRegistration.Payment.REGISTERED
    return TermRegistration.Payment.FULLY_REGISTERED


# Reading.


@dataclass(frozen=True)
class TermStatement:
    term: Term
    registration: TermRegistration | None
    charges: list[Charge]

    @property
    def net(self) -> Decimal:
        return sum((charge.net for charge in self.charges), ZERO)

    @property
    def paid(self) -> Decimal:
        return sum((charge.paid for charge in self.charges), ZERO)

    @property
    def remaining(self) -> Decimal:
        return self.net - self.paid


@dataclass(frozen=True)
class Statement:
    enrollment: Enrollment
    terms: list[TermStatement]
    credit: Decimal
    # What of the credit is held for review: counted in `credit`, and not spent yet.
    credit_held: Decimal = ZERO

    @property
    def credit_available(self) -> Decimal:
        """What may be spent of the credit now, so no screen works it out for itself."""
        return self.credit - self.credit_held

    @property
    def currency(self) -> str:
        return self.enrollment.currency_id

    @property
    def net(self) -> Decimal:
        return sum((term.net for term in self.terms), ZERO)

    @property
    def paid(self) -> Decimal:
        return sum((term.paid for term in self.terms), ZERO)

    @property
    def remaining(self) -> Decimal:
        return self.net - self.paid


def statement(user: User, enrollment_id: int) -> Statement:
    """What an enrollment owes, term by term. Raises Enrollment.DoesNotExist outside the scope."""
    enrollment = students.enrollments_for(user).select_related("student").get(pk=enrollment_id)
    registrations = {
        row.term_id: row
        for row in TermRegistration.objects.filter(enrollment=enrollment).select_related(
            "term__year"
        )
    }
    by_term: dict[int, list[Charge]] = {}
    for charge in Charge.objects.filter(enrollment=enrollment).select_related(
        "term__year", "discount_record__decided_by"
    ):
        by_term.setdefault(charge.term_id, []).append(charge)
    terms = {row.term_id: row.term for row in registrations.values()}
    terms.update({rows[0].term_id: rows[0].term for rows in by_term.values()})

    def position(charge: Charge) -> tuple[int, int]:
        rank = _ORDER.index(charge.fee_type) if charge.fee_type in _ORDER else len(_ORDER)
        return rank, charge.pk

    return Statement(
        enrollment=enrollment,
        terms=[
            TermStatement(
                term=term,
                registration=registrations.get(term.pk),
                charges=sorted(by_term.get(term.pk, []), key=position),
            )
            for term in sorted(terms.values(), key=lambda t: (t.year.start_year, t.half))
        ],
        credit=credit_balance(enrollment),
        credit_held=credit_held(enrollment),
    )


# Charges raised and lifted by status decisions.


def raise_exam_charge(*, actor: User, enrollment: Enrollment, term: Term) -> Charge:
    """The exam fee of a term for an external examinee: raised once, then the same charge.

    Raised at the year's exam fee in force today, in the student's currency, and
    kept at that amount after. A permit cancelled before it was collected leaves
    the charge owed, so the next exam permit of the term is for it again. Called
    by the exam permit, inside its transaction, with the enrollment locked.
    """
    held = Charge.objects.filter(enrollment=enrollment, term=term, fee_type=FeeType.EXAM).first()
    if held is not None:
        return held
    amount = college.exam_fee(term.year).get(enrollment.currency_id)
    if amount is None:
        raise InvalidState(
            "EXAM_FEE_NOT_SET",
            f"لم تُحدَّد رسوم الامتحانات للعام {term.year.name} بعملة الطالب "
            f"({enrollment.currency_id}). يحددها كبير المسجلين أولاً.",
            currency=enrollment.currency_id,
        )
    return Charge.objects.create(
        enrollment=enrollment,
        term=term,
        fee_type=FeeType.EXAM,
        currency_id=enrollment.currency_id,
        original=amount,
        net=amount,
        created_by=actor,
    )


def raise_certificate_charge(
    *, actor: User, enrollment: Enrollment, term: Term, kind: CertificateKind
) -> Charge:
    """The fee of a kind of certificate, raised on the term the registrar names.

    At the fee of the term's year in force today, in the student's currency, and
    kept at that amount after. The request it pays for holds the charge, so it
    is raised once for each request. Called by the certificate's fee permit,
    inside its transaction, with the enrollment locked.
    """
    amount = college.certificate_fee(term.year, kind).get(enrollment.currency_id)
    if amount is None:
        raise InvalidState(
            "CERTIFICATE_FEE_NOT_SET",
            f"لم تُحدَّد رسوم «{kind.name}» للعام {term.year.name} بعملة الطالب "
            f"({enrollment.currency_id}). يحددها كبير المسجلين أولاً.",
            currency=enrollment.currency_id,
        )
    return Charge.objects.create(
        enrollment=enrollment,
        term=term,
        fee_type=FeeType.CERTIFICATE,
        currency_id=enrollment.currency_id,
        original=amount,
        net=amount,
        created_by=actor,
    )


def raise_withdrawal_charge(
    *, actor: User, enrollment: Enrollment, term: Term, amount: Decimal
) -> Charge:
    """Raise the flat withdrawal fee on the term it was asked in, in the student's currency.

    Called by the withdrawal request, inside its transaction, with the enrollment locked.
    """
    return Charge.objects.create(
        enrollment=enrollment,
        term=term,
        fee_type=FeeType.WITHDRAWAL,
        currency_id=enrollment.currency_id,
        original=amount,
        net=amount,
        created_by=actor,
    )


def relieve(
    *, actor: User, charge_id: int, decision: StatusDecision, reason: str
) -> ChargeRelief | None:
    """Lift what remains of a charge off the student, on a decision. Paid stays paid.

    Nothing remains of a paid charge, so it is left as it is. Called inside the
    decision's transaction, with the enrollment locked; the charge is locked here.
    """
    charge = Charge.objects.select_for_update().get(pk=charge_id)
    lifted = charge.remaining
    if lifted <= 0:
        return None
    relief = ChargeRelief.objects.create(
        charge=charge, amount=lifted, reason=reason, decision=decision, decided_by=actor
    )
    # An earlier decision may have lifted part of it already: a freeze, before this transfer.
    charge.relief += lifted
    charge.net = charge.original - charge.discount - charge.relief
    charge.save(update_fields=["relief", "net"])
    _mark_term(charge.enrollment_id, charge.term_id)
    return relief


def owed(enrollment: Enrollment) -> Decimal:
    """What an enrollment still owes on every charge raised, in its currency.

    A credit balance is not taken off: it pays a charge only through its own command.
    """
    rows = Charge.objects.filter(enrollment=enrollment).values_list("net", "paid")
    return sum((net - paid for net, paid in rows), ZERO)


OWED_AT_ONCE = 100


def owed_by_many(user: User, enrollment_ids: list[int]) -> list[tuple[Enrollment, Decimal]]:
    """What each of many enrollments still owes, for a list that shows it beside each row.

    Only enrollments whose files the user may read are answered: one outside the
    user's departments is left out without a word, as if it did not exist. Each
    is answered, at zero when nothing is owed. A credit balance is not taken off.
    """
    if len(enrollment_ids) > OWED_AT_ONCE:
        raise InvalidInput(
            "TOO_MANY_ENROLLMENTS", f"لا يُسأل عن أكثر من {OWED_AT_ONCE} التحاق في المرة."
        )
    enrollments = list(students.enrollments_for(user).filter(pk__in=enrollment_ids).order_by("pk"))
    rows = (
        Charge.objects.filter(enrollment__in=enrollments)
        .values("enrollment_id")
        .annotate(left=Sum(F("net") - F("paid")))
    )
    left = {row["enrollment_id"]: row["left"] for row in rows}
    return [(enrollment, left.get(enrollment.pk, ZERO)) for enrollment in enrollments]


# The student list by what is owed. `students` narrows the list; what is owed is read here,
# above it, so the module below never reads the charges.

OWES = ("yes", "no")


def _owed_on(enrollment: str = "pk") -> Coalesce:
    """What an enrollment still owes on every charge, as an expression; zero with no charge."""
    left = (
        Charge.objects.filter(enrollment=OuterRef(enrollment))
        .values("enrollment")
        .annotate(left=Sum(F("net") - F("paid")))
        .values("left")
    )
    return Coalesce(
        Subquery(
            left, output_field=DecimalField(max_digits=MONEY_DIGITS, decimal_places=MONEY_PLACES)
        ),
        Value(ZERO),
        output_field=DecimalField(max_digits=MONEY_DIGITS, decimal_places=MONEY_PLACES),
    )


def _owing(user: User, params: Any) -> tuple[QuerySet[Student], QuerySet[Enrollment]]:
    """The list `students.listed` gives, narrowed again to who owes, or to who owes nothing."""
    listed, enrollments = students.listed(user, params)
    owes = params.get("owes")
    if owes in OWES:
        left = _owed_on()
        enrollments = enrollments.filter(
            GreaterThan(left, ZERO) if owes == "yes" else LessThanOrEqual(left, ZERO)
        )
        listed = listed.filter(pk__in=enrollments.values("student_id"))
    return listed, enrollments


def with_owed(enrollments: QuerySet[Enrollment]) -> QuerySet[Enrollment]:
    """The enrollments, each with `owed`: what it still owes on every charge, zero with none."""
    return enrollments.annotate(owed=_owed_on())


def students_by_owed(user: User, params: Any) -> tuple[QuerySet[Student], QuerySet[Enrollment]]:
    """The student list, narrowed by what is owed, and ordered by it when `order` is `owed`.

    Ordered by what is owed, the students come currency by currency, by the code of each, and
    within a currency the largest first: amounts in two currencies are never compared. A
    student is placed by the enrollment that owes most among those the list shows.
    """
    listed, enrollments = _owing(user, params)
    if params.get("order") == "owed":
        largest = (
            enrollments.filter(student=OuterRef("pk"))
            .annotate(left=_owed_on())
            .order_by("-left", "pk")
        )
        currency = Subquery(largest.values("currency_id")[:1])
        top = Subquery(
            largest.values("left")[:1],
            output_field=DecimalField(max_digits=MONEY_DIGITS, decimal_places=MONEY_PLACES),
        )
        listed = listed.order_by(currency.asc(), top.desc(nulls_last=True), "system_no")
    return listed, enrollments


def owed_total(user: User, params: Any) -> list[tuple[str, Decimal]]:
    """What the whole list owes, currency by currency: every row on every page, not one page.

    A currency in which nothing is owed is left out; a credit balance is not taken off.
    """
    listed, enrollments = _owing(user, params)
    # The search narrows the students, not their enrollments: both are kept to the list.
    counted = enrollments.filter(student__in=listed.values("pk"))
    rows = (
        Charge.objects.filter(enrollment__in=counted.values("pk"))
        .values("currency_id")
        .annotate(left=Sum(F("net") - F("paid")))
        .order_by("currency_id")
    )
    return [(str(row["currency_id"]), row["left"]) for row in rows if row["left"] > 0]


# Student credit: paid money no charge holds, kept per enrollment.


def credit_balance(enrollment: Enrollment) -> Decimal:
    """What an enrollment holds in credit: the sum of its rows, never a stored figure."""
    rows = CreditEntry.objects.filter(enrollment=enrollment).values_list("amount", flat=True)
    return sum(rows, ZERO)


def _under_review() -> QuerySet[CreditEntry]:
    """Credit a paper receipt brought that no decision has released yet."""
    return CreditEntry.objects.filter(source=CreditEntry.Source.EMERGENCY, release__isnull=True)


def credit_held(enrollment: Enrollment) -> Decimal:
    """What of an enrollment's credit is held for review, and so not spent yet.

    The plan, section 3: «الرصيد قيد المراجعة يُخصم بعد حسمه». It is what paper
    receipts brought and no decision has released, and never more than the balance:
    credit spent before this rule stands as it was spent, and holds nothing back.
    """
    under = _under_review().filter(enrollment=enrollment).aggregate(held=Sum("amount"))["held"]
    return max(min(under or ZERO, credit_balance(enrollment)), ZERO)


def credit_available(enrollment: Enrollment) -> Decimal:
    """What an enrollment may spend of its credit now: the balance less what is held."""
    return credit_balance(enrollment) - credit_held(enrollment)


def credits_available(enrollment_ids: list[int]) -> dict[int, Decimal]:
    """What each of many enrollments may spend of its credit, read at once.

    One that may spend nothing is left out, whatever it holds for review.
    """
    balances = {
        row["enrollment_id"]: row["balance"]
        for row in CreditEntry.objects.filter(enrollment_id__in=enrollment_ids)
        .values("enrollment_id")
        .annotate(balance=Sum("amount"))
    }
    under = {
        row["enrollment_id"]: row["held"]
        for row in _under_review()
        .filter(enrollment_id__in=enrollment_ids)
        .values("enrollment_id")
        .annotate(held=Sum("amount"))
    }
    free = {
        enrollment_id: balance - max(min(under.get(enrollment_id, ZERO), balance), ZERO)
        for enrollment_id, balance in balances.items()
    }
    return {enrollment_id: amount for enrollment_id, amount in free.items() if amount > 0}


def release_credit(*, actor: User, entry: CreditEntry) -> CreditRelease:
    """Make credit held for review the student's to spend.

    Called by the decision on the paper receipt that brought it, inside its
    transaction with the enrollment locked; that decision names the row returned.
    The database refuses a second release of the same credit, and a release of
    credit no paper brought.
    """
    return CreditRelease.objects.create(entry=entry, released_by=actor)


def take_paid(charge: Charge, amount: Decimal) -> None:
    """Lower what a locked charge has paid, for a paid-move document that names it.

    Called by the document's command, inside its transaction, with the
    enrollment and the charge locked. The term's payment status follows.
    """
    if not 0 < amount <= charge.paid:
        raise InvalidState(
            "PAID_BELOW_MOVE",
            f"سُدِّد من البند {charge.paid} {charge.currency_id} فقط، ولا يُنقل منه {amount}.",
            paid=str(charge.paid),
        )
    charge.paid -= amount
    charge.save(update_fields=["paid"])
    _mark_term(charge.enrollment_id, charge.term_id)


def add_credit(
    *,
    actor: User,
    enrollment: Enrollment,
    amount: Decimal,
    source: str = CreditEntry.Source.PAID_MOVE,
) -> CreditEntry:
    """Credit an enrollment with paid money no charge holds.

    Called by the document that brought it, which names the row it returns: a
    paid move, or a receipt whose transfer paid more than its permit. The
    database refuses a row that no such document names (payments, migrations
    0004 and 0007).
    """
    return CreditEntry.objects.create(
        enrollment=enrollment,
        currency_id=enrollment.currency_id,
        amount=amount,
        source=source,
        created_by=actor,
    )


def apply_credit(
    *, actor: User, enrollment: Enrollment, charges: list[Charge], limit: Decimal | None = None
) -> list[CreditEntry]:
    """Spend an enrollment's credit on what remains of locked charges, in the order given.

    Each charge it reaches pays the share it takes, as a receipt's allocation
    would, and the credit goes down by as much. It spends all the credit it may
    (`credit_available`), or no more than `limit`. Called inside a command's transaction, with the
    enrollment and the charges locked; the charges passed in are updated in place.
    """
    # What is held for review is the student's and is not spent until it is decided.
    left = credit_available(enrollment)
    if limit is not None:
        left = min(left, limit)
    spent: list[CreditEntry] = []
    touched: set[tuple[int, int]] = set()
    for charge in charges:
        share = min(left, charge.remaining)
        if share <= 0:
            continue
        spent.append(
            CreditEntry.objects.create(
                enrollment=enrollment,
                currency_id=enrollment.currency_id,
                amount=-share,
                source=CreditEntry.Source.APPLIED,
                charge=charge,
                created_by=actor,
            )
        )
        charge.paid += share
        charge.save(update_fields=["paid"])
        touched.add((charge.enrollment_id, charge.term_id))
        left -= share
    for enrollment_id, term_id in sorted(touched):
        _mark_term(enrollment_id, term_id)
    return spent


# Opening balances: what a student owed and had paid when the college began on the system.

OPEN_BALANCE = "fees.opening_balance"
_OPENING_FEES: tuple[str, ...] = _ORDER


@dataclass(frozen=True)
class OpeningLine:
    """One fee of one term as the college's records stood: what it came to and what was paid."""

    term_id: int
    fee_type: str
    owed: Decimal
    paid: Decimal


def _money(amount: Decimal) -> bool:
    return amount == amount.quantize(_CENT)


def open_balance(
    *,
    actor: User,
    enrollment: Enrollment,
    reference: str,
    lines: list[OpeningLine],
    credit: Decimal,
) -> OpeningBalance:
    """Write an enrollment's opening balance: its charges, what paid them, and its credit.

    Each line becomes a charge of origin «رصيد افتتاحي» in a term the student is
    registered in. What was paid on it before the system comes in as credit that
    names this document and goes out to the charge at once, so the charge's
    payments are traced as a receipt's are, and a later paid move can take them
    off. Credit the student held is brought in the same way and stays. The
    terms' payment status follows.

    Called by the import's posting command, inside its transaction, with the
    enrollment the same command opened: that command holds the permission and
    the audit of the batch. `bring_prior_payment` calls it too, for an amount
    paid before the system on charges the system raised.
    """
    reference = " ".join(reference.split())
    if not reference:
        raise InvalidInput("REFERENCE_REQUIRED", "اكتب مستند المصدر للرصيد الافتتاحي.")
    if not lines and credit == 0:
        raise InvalidInput("OPENING_EMPTY", "الرصيد الافتتاحي بلا بند ولا رصيد دائن.")
    if credit < 0 or not _money(credit):
        raise InvalidInput(
            "AMOUNT_INVALID", "الرصيد الدائن مبلغ لا يقل عن صفر وبخانتين عشريتين على الأكثر."
        )
    registered = set(
        TermRegistration.objects.filter(enrollment=enrollment).values_list("term_id", flat=True)
    )
    seen: set[tuple[int, str]] = set()
    for line in lines:
        if line.fee_type not in _OPENING_FEES:
            raise InvalidInput(
                "FEE_TYPE_NOT_OPENED",
                "الرصيد الافتتاحي على رسوم التسجيل أو رسوم الدراسة لفصل.",
                fee_type=line.fee_type,
            )
        if not (line.owed > 0 and 0 <= line.paid <= line.owed):
            raise InvalidInput(
                "AMOUNT_INVALID",
                "المستحق أكبر من صفر، والمسدَّد بين صفر والمستحق.",
                term_id=line.term_id,
                fee_type=line.fee_type,
            )
        if not (_money(line.owed) and _money(line.paid)):
            raise InvalidInput(
                "AMOUNT_INVALID",
                "المبالغ بخانتين عشريتين على الأكثر.",
                term_id=line.term_id,
                fee_type=line.fee_type,
            )
        if line.term_id not in registered:
            raise InvalidInput(
                "TERM_NOT_REGISTERED",
                "البند الافتتاحي على فصل قُيِّد فيه الطالب.",
                term_id=line.term_id,
            )
        if (line.term_id, line.fee_type) in seen:
            raise InvalidInput(
                "LINE_REPEATED",
                "لكل فصل بند تسجيل واحد وبند دراسة واحد.",
                term_id=line.term_id,
                fee_type=line.fee_type,
            )
        seen.add((line.term_id, line.fee_type))

    opening = OpeningBalance.objects.create(
        enrollment=enrollment, reference=reference, created_by=actor
    )
    charges = [
        (
            Charge.objects.create(
                enrollment=enrollment,
                term_id=line.term_id,
                fee_type=line.fee_type,
                currency_id=enrollment.currency_id,
                original=line.owed,
                net=line.owed,
                origin=Charge.Origin.OPENING,
                opening=opening,
                created_by=actor,
            ),
            line.paid,
        )
        for line in lines
    ]
    brought = credit + sum((paid for _, paid in charges), ZERO)
    if brought > 0:
        CreditEntry.objects.create(
            enrollment=enrollment,
            currency_id=enrollment.currency_id,
            amount=brought,
            source=CreditEntry.Source.OPENING,
            opening=opening,
            created_by=actor,
        )
    for charge, paid in charges:
        if paid > 0:
            # Marks the term's payments too; a term nothing was paid on stays unregistered.
            apply_credit(actor=actor, enrollment=enrollment, charges=[charge], limit=paid)
    return opening


def _prior_charges(enrollment: Enrollment, *, lock: bool) -> list[Charge]:
    """The registration and tuition charges an enrollment still owes, as they are collected."""
    rows = Charge.objects.select_related("term__year").filter(
        enrollment=enrollment, fee_type__in=_ORDER
    )
    if lock:
        rows = rows.select_for_update(of=("self",))
    return sorted(
        (charge for charge in rows if charge.remaining > 0),
        key=lambda c: (c.term.year.start_year, c.term.half, _ORDER.index(c.fee_type), c.pk),
    )


def prior_due(enrollment: Enrollment) -> Decimal:
    """What a payment made before the system may cover: what is left of registration and tuition."""
    return sum((charge.remaining for charge in _prior_charges(enrollment, lock=False)), ZERO)


def has_opening_balance(enrollment: Enrollment) -> bool:
    return OpeningBalance.objects.filter(enrollment=enrollment).exists()


def bring_prior_payment(
    *, actor: User, enrollment: Enrollment, reference: str, amount: Decimal
) -> OpeningBalance:
    """Bring in what a student paid before the system, onto the charges the system raised.

    The amount comes in as the credit of an opening balance that carries the
    paper's reference, and goes out at once to the registration and tuition
    charges still owed, earliest first. No more than they owe is taken, so none
    of it is left as credit. Nothing enters a box or an account: it is no receipt.

    Called by the command that approves the prior payment, inside its transaction,
    with the enrollment locked; the charges are locked here. That command holds
    the permission, the attempt key and the audit.
    """
    charges = _prior_charges(enrollment, lock=True)
    due = sum((charge.remaining for charge in charges), ZERO)
    if amount > due:
        raise InvalidState(
            "PRIOR_OVER_DUE",
            f"المبلغ {amount} {enrollment.currency_id} أكثر من المتبقي على الطالب من رسوم "
            f"التسجيل والدراسة ({due}).",
            due=str(due),
            amount=str(amount),
            currency=enrollment.currency_id,
        )
    opening = open_balance(
        actor=actor, enrollment=enrollment, reference=reference, lines=[], credit=amount
    )
    apply_credit(actor=actor, enrollment=enrollment, charges=charges, limit=amount)
    return opening


@dataclass(frozen=True)
class FreezeSplit:
    """A year's shares split by a freeze: what it demands, and what it lifts once approved."""

    demanded: list[Charge]
    lifted: list[Charge]


def freeze_split(*, enrollment: Enrollment, term: Term, timing: str) -> FreezeSplit:
    """Which of the year's shares a freeze asked in this term demands, and which it lifts.

    Before the term's cutoff it demands the year's registration shares, and lifts
    the tuition of this term and the terms after it. After the cutoff it also
    demands the tuition of this term and the terms before it in the year, and
    lifts only the tuition of the terms after it. What was paid stays paid in
    both: the demand is what remains, and the lifting reaches only what remains.
    Tuition of an earlier term asked before the cutoff is neither demanded nor
    lifted: it stays owed.
    """
    charges = sorted(
        Charge.objects.select_related("term").filter(
            enrollment=enrollment, term__year_id=term.year_id, fee_type__in=_ORDER
        ),
        key=lambda c: (c.term.half, _ORDER.index(c.fee_type), c.pk),
    )
    before = timing == StatusDecision.Timing.BEFORE
    demanded: list[Charge] = []
    lifted: list[Charge] = []
    for charge in charges:
        if charge.fee_type == FeeType.REGISTRATION:
            demanded.append(charge)
        elif charge.term.half > term.half or (before and charge.term.half == term.half):
            lifted.append(charge)
        elif not before:
            demanded.append(charge)
    return FreezeSplit(demanded=demanded, lifted=lifted)
