"""What each office reads of the college's work: queries only, nothing is written.

Every report reads through the owning module's own scope, so an office counts only what
it may open, and each number leads to the documents that make it up.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from decimal import Decimal
from typing import Any

from django.db.models import (
    Case,
    Count,
    DecimalField,
    Exists,
    F,
    Max,
    Min,
    OuterRef,
    Prefetch,
    Q,
    QuerySet,
    Subquery,
    Sum,
    Value,
    When,
)
from django.db.models.functions import Round, TruncMonth
from django.utils import timezone

from apps.access import policy
from apps.certificates import services as certificates
from apps.certificates.models import (
    CertificateRequest,
    CertificateTransition,
    DuesReview,
    Office,
)
from apps.college.models import AcademicYear, FeeType, Term
from apps.expenses.models import ExpenseVoucher
from apps.fees.models import Charge, CreditEntry, Discount
from apps.identity.models import User
from apps.kernel.letters import by_name, name_key
from apps.kernel.money import MONEY_DIGITS, MONEY_PLACES
from apps.payments import services as payments
from apps.payments.models import Allocation, EmergencyReceipt, Receipt, ReceiptChange, ReceiptPart
from apps.permits.models import Permit, PermitBatchRow, PermitLine
from apps.students import services as students
from apps.students.models import Enrollment, PromotionDecision, StatusDecision, TermRegistration
from apps.treasury import services as treasury
from apps.treasury.models import (
    BankAccount,
    BankFee,
    BankReconciliation,
    Currency,
    ExchangeRate,
    MoneyMovement,
)


@dataclass(frozen=True)
class StatusCount:
    """How many requests stand in one status, who they wait on, and since when the oldest."""

    status: str
    status_label: str
    waits_on: str
    waits_on_label: str
    count: int
    oldest_since: datetime | None


def certificate_tracking(
    user: User, *, kind_id: int | None = None, department_id: int | None = None
) -> list[StatusCount]:
    """Every status of the path, in its order, with the requests the user reads in it."""
    requests = certificates.requests_for(user)
    if kind_id is not None:
        requests = requests.filter(kind_id=kind_id)
    if department_id is not None:
        requests = requests.filter(enrollment__program__department_id=department_id)
    counted = {
        row["status"]: row
        for row in requests.order_by()
        .values("status")
        .annotate(count=Count("id"), oldest_since=Min("waiting_since"))
    }
    rows = []
    for status in CertificateRequest.Status:
        office = certificates.WAITS_ON[status] or ""
        found: Mapping[str, Any] = counted.get(status.value, {})
        rows.append(
            StatusCount(
                status=status.value,
                status_label=status.label,
                waits_on=office,
                waits_on_label=Office(office).label if office else "",
                count=found.get("count", 0),
                oldest_since=found.get("oldest_since"),
            )
        )
    return rows


Status = CertificateRequest.Status

#: The returns listed with their reasons: the latest this many, out of how many there were.
RETURNS_SHOWN = 200


@dataclass(frozen=True)
class DecisionCount:
    """How many requests of one kind, in one department, academic affairs decided each way."""

    kind: int
    kind_name: str
    department: int
    department_name: str
    eligible: int
    incomplete: int
    ineligible: int


@dataclass(frozen=True)
class Return:
    """A request academic affairs sent back to the registrar, with what it asked for and when."""

    request: int
    number: int
    name_ar: str
    kind_name: str
    department_name: str
    reason: str
    at: datetime
    status: str
    status_label: str


@dataclass(frozen=True)
class Decisions:
    counts: list[DecisionCount]
    returns: list[Return]
    returns_total: int


def academic_decisions(
    user: User,
    *,
    kind_id: int | None = None,
    department_id: int | None = None,
    since: date | None = None,
    until: date | None = None,
) -> Decisions:
    """Academic affairs' decisions on the requests the user reports on, by kind and department.

    Each count is of requests, so it matches the list it opens: a request returned twice
    is one returned request. Every return is listed with its reason and day, the latest first.
    """
    requests = certificates.decisions_read_by(user).order_by().values("pk")
    steps = certificates.academic_steps(since=since, until=until).filter(request__in=requests)
    if kind_id is not None:
        steps = steps.filter(request__kind_id=kind_id)
    if department_id is not None:
        steps = steps.filter(request__enrollment__program__department_id=department_id)

    def requests_decided(outcome: str) -> Count:
        return Count("request", distinct=True, filter=Q(to_status=certificates.OUTCOMES[outcome]))

    counts = [
        DecisionCount(
            kind=row["request__kind_id"],
            kind_name=row["request__kind__name"],
            department=row["request__enrollment__program__department_id"],
            department_name=row["request__enrollment__program__department__name"],
            eligible=row["eligible"],
            incomplete=row["incomplete"],
            ineligible=row["ineligible"],
        )
        for row in steps.values(
            "request__kind_id",
            "request__kind__name",
            "request__enrollment__program__department_id",
            "request__enrollment__program__department__name",
        )
        .annotate(
            eligible=requests_decided("eligible"),
            incomplete=requests_decided("incomplete"),
            ineligible=requests_decided("ineligible"),
        )
        .order_by(
            *by_name("request__kind__name"),
            *by_name("request__enrollment__program__department__name"),
        )
    ]

    returned = steps.filter(to_status=Status.RETURNED_TO_REGISTRAR)
    returns = [
        Return(
            request=step.request_id,
            number=step.request.number,
            name_ar=step.request.name_ar,
            kind_name=step.request.kind.name,
            department_name=step.request.enrollment.program.department.name,
            reason=step.reason,
            at=step.at,
            status=step.request.status,
            status_label=step.request.get_status_display(),
        )
        for step in returned.select_related(
            "request__kind", "request__enrollment__program__department"
        ).order_by("-at", "-id")[:RETURNS_SHOWN]
    ]
    return Decisions(counts=counts, returns=returns, returns_total=returned.count())


@dataclass(frozen=True)
class Amount:
    currency: str
    amount: Decimal


@dataclass(frozen=True)
class DelegationUse:
    """A delegation to reduce tuition, with what its registrar has reduced under it."""

    delegation: int
    registrar_name: str
    max_percent: Decimal
    valid_from: date
    valid_to: date
    reference: str
    granted_by_name: str
    state: str
    revoked_at: datetime | None
    revoke_reason: str
    used_count: int
    highest_percent: Decimal | None
    used: list[Amount]


@dataclass(frozen=True)
class DiscountUsed:
    """One reduction made under a delegation: whose tuition, which term, how much and why."""

    discount: int
    student: int
    system_no: str
    student_name: str
    term: str
    percent: Decimal
    amount: Decimal
    currency: str
    reason: str
    decided_by_name: str
    decided_at: datetime


DELEGATION_STATES = ("in_force", "upcoming", "ended", "revoked")


def delegation_state(
    revoked_at: datetime | None, valid_from: date, valid_to: date, today: date
) -> str:
    """Where a delegation stands today: withdrawn first, whatever its days."""
    if revoked_at is not None:
        return "revoked"
    if today < valid_from:
        return "upcoming"
    if today > valid_to:
        return "ended"
    return "in_force"


def delegation_use(user: User, *, in_force_only: bool = False) -> list[DelegationUse]:
    """The delegations the user sees, the latest first, each with its use.

    Academic affairs and the chief registrar see every delegation, a registrar only
    their own. Amounts are summed in each currency on its own.
    """
    delegations = policy.delegations_for(user)
    if in_force_only:
        delegations = delegations.in_force()
    delegations = delegations.order_by("-valid_from", "-id")
    found = list(delegations)
    discounts = Discount.objects.filter(delegation__in=[one.pk for one in found])
    counted: dict[int, Mapping[str, Any]] = {
        row["delegation_id"]: row
        for row in discounts.values("delegation_id").annotate(
            used_count=Count("id"), highest_percent=Max("percent")
        )
    }
    summed: dict[int, list[Amount]] = {}
    for row in (
        discounts.values("delegation_id", "charge__currency_id")
        .annotate(total=Sum("amount"))
        .order_by("delegation_id", "charge__currency_id")
    ):
        summed.setdefault(row["delegation_id"], []).append(
            Amount(currency=str(row["charge__currency_id"]), amount=row["total"])
        )
    today = timezone.localdate()
    return [
        DelegationUse(
            delegation=one.pk,
            registrar_name=one.registrar.full_name,
            max_percent=one.max_percent,
            valid_from=one.valid_from,
            valid_to=one.valid_to,
            reference=one.reference,
            granted_by_name=one.granted_by.full_name,
            state=delegation_state(one.revoked_at, one.valid_from, one.valid_to, today),
            revoked_at=one.revoked_at,
            revoke_reason=one.revoke_reason,
            used_count=counted.get(one.pk, {}).get("used_count", 0),
            highest_percent=counted.get(one.pk, {}).get("highest_percent"),
            used=summed.get(one.pk, []),
        )
        for one in found
    ]


def discounts_under(user: User, delegation_id: int) -> list[DiscountUsed] | None:
    """Every reduction made under one delegation the user sees, the latest first.

    None when the delegation is not one the user sees, so it reads as not there.
    """
    if not policy.delegations_for(user).filter(pk=delegation_id).exists():
        return None
    return [
        DiscountUsed(
            discount=one.pk,
            student=one.charge.enrollment.student_id,
            system_no=one.charge.enrollment.student.system_no,
            student_name=one.charge.enrollment.student.name_ar,
            term=str(one.charge.term),
            percent=one.percent,
            amount=one.amount,
            currency=one.charge.currency_id,
            reason=one.reason,
            decided_by_name=one.decided_by.full_name,
            decided_at=one.decided_at,
        )
        for one in Discount.objects.filter(delegation_id=delegation_id)
        .select_related("charge__enrollment__student", "charge__term__year", "decided_by")
        .order_by("-decided_at", "-id")
    ]


# The registry's student counts (plan §7): who studies a term, and how far it is paid.

Payment = TermRegistration.Payment


def _registry_files(user: User) -> QuerySet[Enrollment]:
    """Enrollments the registry reports count: of the departments the user's registry role
    covers. Refused at once to finance and to everyone outside the registry office (F-080).
    """
    return students.enrollments_within(policy.registry_reports_scope(user))


def _registrations_read_by(user: User) -> QuerySet[TermRegistration]:
    """Terms studied in the departments the user's registry role covers.

    A registration a suspension cancelled stays on record and is no term studied.
    """
    return TermRegistration.objects.studied().filter(
        enrollment__in=_registry_files(user).values("pk")
    )


def counted_term(user: User, term_id: int | None) -> Term | None:
    """The term asked for, or else the latest one studied in the user's departments."""
    terms = Term.objects.select_related("year")
    if term_id is not None:
        return terms.filter(pk=term_id).first()
    latest = (
        _registrations_read_by(user)
        .order_by("-term__year__start_year", "-term__half")
        .values_list("term_id", flat=True)
        .first()
    )
    return None if latest is None else terms.get(pk=latest)


@dataclass(frozen=True)
class RegistrationCount:
    """The registrations of one semester of one program in a term, by how far each is paid."""

    department: int
    department_name: str
    program: int
    program_name: str
    level_no: int
    semester_no: int
    unregistered: int
    registered: int
    fully_registered: int


@dataclass(frozen=True)
class StudentCounts:
    rows: list[RegistrationCount]
    unregistered: int
    registered: int
    fully_registered: int
    students: int


def student_counts(
    user: User, term: Term | None, *, department_id: int | None = None
) -> StudentCounts:
    """Each program's semesters studied in a term, by registration status.

    The totals count registrations by status, and the students once each: a student
    with two enrollments studying the same term is one student.
    """
    if term is None:
        # Still refused to an outsider, before answering that there is nothing.
        _registrations_read_by(user)
        return StudentCounts(rows=[], unregistered=0, registered=0, fully_registered=0, students=0)
    registrations = _registrations_read_by(user).filter(term=term)
    if department_id is not None:
        registrations = registrations.filter(enrollment__program__department_id=department_id)
    rows = [
        RegistrationCount(
            department=row["enrollment__program__department_id"],
            department_name=row["enrollment__program__department__name"],
            program=row["enrollment__program_id"],
            program_name=row["enrollment__program__name"],
            level_no=row["level_no"],
            semester_no=row["semester_no"],
            unregistered=row["unregistered"],
            registered=row["registered"],
            fully_registered=row["fully_registered"],
        )
        for row in registrations.order_by()
        .values(
            "enrollment__program__department_id",
            "enrollment__program__department__name",
            "enrollment__program_id",
            "enrollment__program__name",
            "level_no",
            "semester_no",
        )
        .annotate(
            unregistered=Count("id", filter=Q(payment_status=Payment.UNREGISTERED)),
            registered=Count("id", filter=Q(payment_status=Payment.REGISTERED)),
            fully_registered=Count("id", filter=Q(payment_status=Payment.FULLY_REGISTERED)),
        )
        .order_by(
            "enrollment__program__department__name",
            "enrollment__program__name",
            "semester_no",
        )
    ]
    return StudentCounts(
        rows=rows,
        unregistered=sum(row.unregistered for row in rows),
        registered=sum(row.registered for row in rows),
        fully_registered=sum(row.fully_registered for row in rows),
        students=registrations.values("enrollment__student_id").distinct().count(),
    )


def registrations_behind(
    user: User,
    term: Term | None,
    *,
    year_id: int | None = None,
    department_id: int | None = None,
    program_id: int | None = None,
    semester_no: int | None = None,
    payment: str | None = None,
    decision: str | None = None,
    moved: str | None = None,
) -> QuerySet[TermRegistration]:
    """The registrations one number of a registry report is made of, by the student's name.

    A term or a year is always named: a number is never read across every year.
    """
    registrations = _registrations_read_by(user)
    if term is None and year_id is None:
        return registrations.none()
    if term is not None:
        registrations = registrations.filter(term=term)
    if year_id is not None:
        registrations = registrations.filter(term__year_id=year_id)
    if department_id is not None:
        registrations = registrations.filter(enrollment__program__department_id=department_id)
    if program_id is not None:
        registrations = registrations.filter(enrollment__program_id=program_id)
    if semester_no is not None:
        registrations = registrations.filter(semester_no=semester_no)
    if payment is not None:
        registrations = registrations.filter(payment_status=payment)
    if decision is not None:
        registrations = registrations.filter(academic_decision=decision)
    if moved is not None:
        registrations = registrations.filter(promoted_from__method=moved)
    return registrations.select_related(
        "enrollment__student", "enrollment__program__department"
    ).order_by(*by_name("enrollment__student__name_ar"), "id")


# The registry's moves (plan §7): who moved on, who repeats, who waits on the review,
# and who was suspended, in one year.

Academic = TermRegistration.Academic
Method = PromotionDecision.Method


def counted_year(user: User, year_id: int | None) -> AcademicYear | None:
    """The year asked for, or else the latest one studied in the user's departments."""
    if year_id is not None:
        return AcademicYear.objects.filter(pk=year_id).first()
    latest = (
        _registrations_read_by(user)
        .order_by("-term__year__start_year")
        .values_list("term__year_id", flat=True)
        .first()
    )
    return None if latest is None else AcademicYear.objects.get(pk=latest)


@dataclass(frozen=True)
class MoveCount:
    """One program's registrations in a year, by how they came and what was decided on them."""

    department: int
    department_name: str
    program: int
    program_name: str
    moved_within: int
    moved_in: int
    repeating: int
    pending_review: int
    suspended: int


def moves(
    user: User, year: AcademicYear | None, *, department_id: int | None = None
) -> list[MoveCount]:
    """Each program's registrations of a year that moved, repeat, wait or were suspended.

    Moved within the year: opened in its second term by the move from the first. Moved in:
    opened by the move from last year, whatever was decided on it since. Repeating: the
    level is studied again. Pending review: moved directly, awaiting the academic review.
    Suspended: the student stopped at this registration. A registration a suspension took
    back is no term studied, and counts nowhere.
    """
    registrations = _registrations_read_by(user)
    if year is None:
        return []
    registrations = registrations.filter(term__year=year)
    if department_id is not None:
        registrations = registrations.filter(enrollment__program__department_id=department_id)
    found = (
        registrations.order_by()
        .values(
            "enrollment__program__department_id",
            "enrollment__program__department__name",
            "enrollment__program_id",
            "enrollment__program__name",
        )
        .annotate(
            moved_within=Count("id", filter=Q(promoted_from__method=Method.WITHIN_YEAR)),
            moved_in=Count("id", filter=Q(promoted_from__method=Method.BETWEEN_YEARS)),
            repeating=Count("id", filter=Q(academic_decision=Academic.REPEAT)),
            pending_review=Count("id", filter=Q(academic_decision=Academic.PENDING_REVIEW)),
            suspended=Count("id", filter=Q(academic_decision=Academic.SUSPENDED)),
        )
        # A program with none of these is left out.
        .filter(
            Q(moved_within__gt=0)
            | Q(moved_in__gt=0)
            | Q(repeating__gt=0)
            | Q(pending_review__gt=0)
            | Q(suspended__gt=0)
        )
        .order_by(
            *by_name("enrollment__program__department__name"),
            *by_name("enrollment__program__name"),
        )
    )
    return [
        MoveCount(
            department=row["enrollment__program__department_id"],
            department_name=row["enrollment__program__department__name"],
            program=row["enrollment__program_id"],
            program_name=row["enrollment__program__name"],
            moved_within=row["moved_within"],
            moved_in=row["moved_in"],
            repeating=row["repeating"],
            pending_review=row["pending_review"],
            suspended=row["suspended"],
        )
        for row in found
    ]


Change = StatusDecision.Kind
Cause = StatusDecision.Cause

# The status changes the registry counts, each the approved decisions it is made of.
STATUS_CHANGES: dict[str, Q] = {
    "frozen": Q(kind=Change.FREEZE),
    "unfrozen": Q(kind=Change.UNFREEZE),
    "voluntary": Q(kind=Change.WITHDRAWAL, cause=Cause.VOLUNTARY),
    "death": Q(kind=Change.WITHDRAWAL, cause=Cause.DEATH),
    "dropout": Q(kind=Change.WITHDRAWAL, cause=Cause.DROPOUT),
    "returned": Q(kind=Change.RETURN),
}


@dataclass(frozen=True)
class StatusChangeCount:
    """One program's freezes and withdrawals approved within the days, and the way back."""

    department: int
    department_name: str
    program: int
    program_name: str
    frozen: int
    unfrozen: int
    voluntary: int
    death: int
    dropout: int
    returned: int


def _changes_read_by(
    user: User,
    *,
    since: date | None,
    until: date | None,
    department_id: int | None,
    program_id: int | None = None,
) -> QuerySet[StatusDecision]:
    """Freezes, withdrawals and the way back from each, approved on a day within the given
    ones, in the departments the user's registry role covers. A request still awaiting
    its payment, or cancelled, changed nothing and is not counted.
    """
    changes = StatusDecision.objects.filter(
        enrollment__in=_registry_files(user).values("pk"),
        state=StatusDecision.State.APPROVED,
        kind__in=[Change.FREEZE, Change.UNFREEZE, Change.WITHDRAWAL, Change.RETURN],
    )
    if since is not None:
        changes = changes.filter(approved_at__date__gte=since)
    if until is not None:
        changes = changes.filter(approved_at__date__lte=until)
    if department_id is not None:
        changes = changes.filter(enrollment__program__department_id=department_id)
    if program_id is not None:
        changes = changes.filter(enrollment__program_id=program_id)
    return changes


def status_changes(
    user: User,
    *,
    since: date | None = None,
    until: date | None = None,
    department_id: int | None = None,
) -> list[StatusChangeCount]:
    """Each program's freezes, withdrawals by cause, and returns, approved within the days.

    Counted by the day of approval, since a withdrawal on death or dropout names no term.
    A program with none of these is left out.
    """
    found = (
        _changes_read_by(user, since=since, until=until, department_id=department_id)
        .order_by()
        .values(
            "enrollment__program__department_id",
            "enrollment__program__department__name",
            "enrollment__program_id",
            "enrollment__program__name",
        )
        .annotate(
            frozen=Count("id", filter=STATUS_CHANGES["frozen"]),
            unfrozen=Count("id", filter=STATUS_CHANGES["unfrozen"]),
            voluntary=Count("id", filter=STATUS_CHANGES["voluntary"]),
            death=Count("id", filter=STATUS_CHANGES["death"]),
            dropout=Count("id", filter=STATUS_CHANGES["dropout"]),
            returned=Count("id", filter=STATUS_CHANGES["returned"]),
        )
        .order_by(
            *by_name("enrollment__program__department__name"),
            *by_name("enrollment__program__name"),
        )
    )
    return [
        StatusChangeCount(
            department=row["enrollment__program__department_id"],
            department_name=row["enrollment__program__department__name"],
            program=row["enrollment__program_id"],
            program_name=row["enrollment__program__name"],
            frozen=row["frozen"],
            unfrozen=row["unfrozen"],
            voluntary=row["voluntary"],
            death=row["death"],
            dropout=row["dropout"],
            returned=row["returned"],
        )
        for row in found
    ]


def changes_behind(
    user: User,
    *,
    since: date | None = None,
    until: date | None = None,
    department_id: int | None = None,
    program_id: int | None = None,
    change: str | None = None,
) -> QuerySet[StatusDecision]:
    """The approved decisions one number of the status changes is made of, the latest first."""
    changes = _changes_read_by(
        user, since=since, until=until, department_id=department_id, program_id=program_id
    )
    if change is not None:
        changes = changes.filter(STATUS_CHANGES[change])
    return changes.select_related(
        "enrollment__student", "enrollment__program__department", "term__year"
    ).order_by("-approved_at", "-id")


# What can wait for its payment: a freeze, or a withdrawal by choice.
AWAITING_KINDS = (Change.FREEZE, Change.WITHDRAWAL)


def awaiting_payment(
    user: User, *, department_id: int | None = None, kind: str | None = None
) -> QuerySet[StatusDecision]:
    """Freezes and withdrawals asked for and not paid yet, the longest waiting first.

    Each comes with the permit it waits on, in `open_permits`: the issued one, which a
    replacement takes over. A request changes nothing until its permit is collected.
    """
    decisions = StatusDecision.objects.filter(
        enrollment__in=_registry_files(user).values("pk"),
        state=StatusDecision.State.AWAITING_PAYMENT,
    )
    if department_id is not None:
        decisions = decisions.filter(enrollment__program__department_id=department_id)
    if kind is not None:
        decisions = decisions.filter(kind=kind)
    return (
        decisions.select_related(
            "enrollment__student", "enrollment__program__department", "term__year", "requested_by"
        )
        .prefetch_related(
            Prefetch(
                "permits",
                queryset=Permit.objects.filter(status=Permit.Status.ISSUED).order_by("-id"),
                to_attr="open_permits",
            )
        )
        .order_by("requested_at", "id")
    )


# Permits issued in a year, by the state each is in today.
PERMIT_STATES = ("issued", "expired", "collected", "cancelled", "replaced")


def _permit_states(today: date) -> dict[str, Q]:
    """Each state as `Permit.state_on` names it: an issued permit past its last day expired."""
    Status = Permit.Status
    return {
        "issued": Q(status=Status.ISSUED, expires_on__gte=today),
        "expired": Q(status=Status.ISSUED, expires_on__lt=today),
        "collected": Q(status=Status.COLLECTED),
        "cancelled": Q(status=Status.CANCELLED),
        "replaced": Q(status=Status.REPLACED),
    }


@dataclass(frozen=True)
class PermitCount:
    """One program's permits of a year, by the state each is in today."""

    department: int
    department_name: str
    program: int
    program_name: str
    issued: int
    expired: int
    collected: int
    cancelled: int
    replaced: int


def _permits_read_by(
    user: User,
    year: AcademicYear,
    *,
    department_id: int | None,
    program_id: int | None = None,
    kind: str | None = None,
) -> QuerySet[Permit]:
    """The year's permits of the students in the user's registry departments."""
    found = Permit.objects.filter(enrollment__in=_registry_files(user).values("pk"), year=year)
    if department_id is not None:
        found = found.filter(enrollment__program__department_id=department_id)
    if program_id is not None:
        found = found.filter(enrollment__program_id=program_id)
    if kind is not None:
        found = found.filter(kind=kind)
    return found


def permit_counts(
    user: User,
    year: AcademicYear | None,
    *,
    department_id: int | None = None,
    kind: str | None = None,
) -> list[PermitCount]:
    """Each program's permits issued in the year, by the state each is in today.

    A replaced permit and the one that replaced it are two permits, each counted once.
    """
    if year is None:
        return []
    states = _permit_states(timezone.localdate())
    found = (
        _permits_read_by(user, year, department_id=department_id, kind=kind)
        .order_by()
        .values(
            "enrollment__program__department_id",
            "enrollment__program__department__name",
            "enrollment__program_id",
            "enrollment__program__name",
        )
        .annotate(
            issued=Count("id", filter=states["issued"]),
            expired=Count("id", filter=states["expired"]),
            collected=Count("id", filter=states["collected"]),
            cancelled=Count("id", filter=states["cancelled"]),
            replaced=Count("id", filter=states["replaced"]),
        )
        .order_by(
            *by_name("enrollment__program__department__name"),
            *by_name("enrollment__program__name"),
        )
    )
    return [
        PermitCount(
            department=row["enrollment__program__department_id"],
            department_name=row["enrollment__program__department__name"],
            program=row["enrollment__program_id"],
            program_name=row["enrollment__program__name"],
            issued=row["issued"],
            expired=row["expired"],
            collected=row["collected"],
            cancelled=row["cancelled"],
            replaced=row["replaced"],
        )
        for row in found
    ]


def permits_behind(
    user: User,
    year: AcademicYear | None,
    *,
    department_id: int | None = None,
    program_id: int | None = None,
    kind: str | None = None,
    state: str | None = None,
) -> QuerySet[Permit]:
    """The permits one number of the permits report is made of, the latest first.

    No year studied yet in the user's departments is no permit to list.
    """
    if year is None:
        _registry_files(user)  # still refused to whoever is not of the registry
        return Permit.objects.none()
    found = _permits_read_by(
        user, year, department_id=department_id, program_id=program_id, kind=kind
    )
    if state is not None:
        found = found.filter(_permit_states(timezone.localdate())[state])
    return found.select_related(
        "year", "enrollment__student", "enrollment__program__department"
    ).order_by("-created_at", "-id")


# Why a batch left a registration out, as the batch writes it (apps.permits.services).
EXCLUSION_REASONS: dict[str, str] = {
    "NOTHING_DUE": "لا متبقٍّ عليه في الفصل",
    "CREDIT_COVERS_DUE": "رصيده يغطي المتبقي",
    "PERMIT_OPEN": "له إذن قائم أو منتهٍ لم يُلغَ",
    "DOCS_PENDING": "مستند القبول لم يكتمل",
    "ENROLLMENT_NOT_ACTIVE": "ليس نشطاً",
    "GRADUATED": "متخرج",
    "NOTHING_DUE_AHEAD": "لا متبقٍّ عليه إلا في الفصل الأول",
    "BATCH_EXPIRED": "انقضى آخر يوم في الإصدار قبل الوصول إليه",
}


def exclusion_label(reason: str) -> str:
    """The reason in words, or its code when the batch wrote one this report does not know."""
    return EXCLUSION_REASONS.get(reason, reason)


@dataclass(frozen=True)
class ExclusionCount:
    reason: str
    reason_label: str
    count: int


def _exclusions_read_by(
    user: User, year: AcademicYear, *, department_id: int | None
) -> QuerySet[PermitBatchRow]:
    """The registrations the year's batches left out, in the user's registry departments."""
    found = PermitBatchRow.objects.filter(
        outcome=PermitBatchRow.Outcome.EXCLUDED,
        batch__year=year,
        registration__enrollment__in=_registry_files(user).values("pk"),
    )
    if department_id is not None:
        found = found.filter(registration__enrollment__program__department_id=department_id)
    return found


def exclusions(
    user: User, year: AcademicYear | None, *, department_id: int | None = None
) -> list[ExclusionCount]:
    """How many registrations the year's batches left out, by reason, the most first."""
    if year is None:
        return []
    found = (
        _exclusions_read_by(user, year, department_id=department_id)
        .order_by()
        .values("reason")
        .annotate(count=Count("id"))
        .order_by("-count", "reason")
    )
    return [
        ExclusionCount(
            reason=row["reason"], reason_label=exclusion_label(row["reason"]), count=row["count"]
        )
        for row in found
    ]


def excluded_behind(
    user: User,
    year: AcademicYear | None,
    *,
    department_id: int | None = None,
    reason: str | None = None,
) -> QuerySet[PermitBatchRow]:
    """The registrations behind one reason, by semester, department and student number."""
    if year is None:
        _registry_files(user)  # still refused to whoever is not of the registry
        return PermitBatchRow.objects.none()
    found = _exclusions_read_by(user, year, department_id=department_id)
    if reason is not None:
        found = found.filter(reason=reason)
    return found.select_related(
        "batch",
        "registration__term__year",
        "registration__enrollment__student",
        "registration__enrollment__program__department",
    ).order_by(
        "batch__semester_no",
        "registration__enrollment__program__department__code",
        "registration__enrollment__student__system_no",
        "id",
    )


def pending_documents(user: User, *, department_id: int | None = None) -> QuerySet[Enrollment]:
    """Files whose admission documents are still awaited, the longest admitted first.

    Whatever the student's state since: a withdrawn student's file still lacks the paper.
    No permit is issued to an enrollment while it waits (`DOCS_PENDING`).
    """
    found = _registry_files(user).filter(docs_status=Enrollment.Docs.PENDING)
    if department_id is not None:
        found = found.filter(program__department_id=department_id)
    return found.select_related("student", "program__department", "admission_year").order_by(
        "created_at", "id"
    )


# The graduates: who a year's graduations closed, and who of them still owes.

MONEY = DecimalField(max_digits=MONEY_DIGITS, decimal_places=MONEY_PLACES)
ZERO_MONEY = Decimal("0.00")


def _owed_now() -> Subquery:
    """What the decision's enrollment still owes on every charge raised, in its currency."""
    owed = (
        Charge.objects.filter(enrollment=OuterRef("enrollment"))
        .order_by()
        .values("enrollment")
        .annotate(total=Sum(F("net") - F("paid")))
        .values("total")
    )
    # A graduate studied the last semester, so charges were raised on the enrollment.
    return Subquery(owed, output_field=MONEY)


def _graduations_read_by(
    user: User,
    year: AcademicYear | None,
    *,
    department_id: int | None,
    program_id: int | None = None,
) -> QuerySet[StatusDecision]:
    """The graduations documented in the year's terms, in the departments the user's
    registry role covers, each carrying `owed`: what its enrollment still owes now."""
    found = StatusDecision.objects.filter(
        enrollment__in=_registry_files(user).values("pk"),
        kind=Change.GRADUATION,
        state=StatusDecision.State.APPROVED,
    )
    # No year studied yet is nothing graduated, still refused to whoever is not of the registry.
    found = found.none() if year is None else found.filter(term__year=year)
    if department_id is not None:
        found = found.filter(enrollment__program__department_id=department_id)
    if program_id is not None:
        found = found.filter(enrollment__program_id=program_id)
    return found.annotate(owed=_owed_now())


@dataclass(frozen=True)
class GraduateCount:
    """One program's graduates of a year, and how many of them still owe."""

    department: int
    department_name: str
    program: int
    program_name: str
    graduates: int
    owing: int


def graduate_counts(
    user: User, year: AcademicYear | None, *, department_id: int | None = None
) -> list[GraduateCount]:
    """Each program's graduates of the year, by the term each graduation closed.

    A graduate who still owes stays owing: graduation lifts nothing (plan §3), so the
    number of those who do is read beside them. A program with none is left out.
    """
    found = (
        _graduations_read_by(user, year, department_id=department_id)
        .order_by()
        .values(
            "enrollment__program__department_id",
            "enrollment__program__department__name",
            "enrollment__program_id",
            "enrollment__program__name",
        )
        .annotate(graduates=Count("id"), owing=Count("id", filter=Q(owed__gt=0)))
        .order_by(
            *by_name("enrollment__program__department__name"),
            *by_name("enrollment__program__name"),
        )
    )
    return [
        GraduateCount(
            department=row["enrollment__program__department_id"],
            department_name=row["enrollment__program__department__name"],
            program=row["enrollment__program_id"],
            program_name=row["enrollment__program__name"],
            graduates=row["graduates"],
            owing=row["owing"],
        )
        for row in found
    ]


def graduates_behind(
    user: User,
    year: AcademicYear | None,
    *,
    department_id: int | None = None,
    program_id: int | None = None,
    owing: bool = False,
) -> QuerySet[StatusDecision]:
    """The graduations one number of the graduates report is made of, by student name."""
    found = _graduations_read_by(user, year, department_id=department_id, program_id=program_id)
    if owing:
        found = found.filter(Q(owed__gt=0))
    return found.select_related(
        "enrollment__student", "enrollment__program__department", "term__year"
    ).order_by(*by_name("enrollment__student__name_ar"), "id")


# The day's collection: what finance took in, by who took it, for which fee, and how.


def _collected(
    user: User, *, since: date | None, until: date | None, department_id: int | None
) -> QuerySet[Receipt]:
    """Receipts of the departments the user collects for, of business days within the given
    ones. A receipt is counted on its business day, the day its money came in, so a paper
    receipt posted later is counted on the day it was written."""
    found = Receipt.objects.filter(
        enrollment__in=students.enrollments_within(policy.collection_scope(user)).values("pk")
    )
    if since is not None:
        found = found.filter(business_date__gte=since)
    if until is not None:
        found = found.filter(business_date__lte=until)
    if department_id is not None:
        found = found.filter(enrollment__program__department_id=department_id)
    return found


@dataclass(frozen=True)
class CollectedTotal:
    """The receipts of the days in one currency, and what they took in."""

    currency: str
    receipts: int
    amount: Decimal


@dataclass(frozen=True)
class CollectorTotal:
    """What one employee collected in one currency."""

    collector: int
    collector_name: str
    currency: str
    receipts: int
    amount: Decimal


@dataclass(frozen=True)
class FeeTotal:
    """What the receipts settled of one fee, in the charge's currency."""

    fee_type: str
    fee_label: str
    currency: str
    amount: Decimal


@dataclass(frozen=True)
class MethodTotal:
    """What came in cash, or by transfer into one bank account, in the currency it came in."""

    method: str
    method_label: str
    bank_account: int | None
    bank_account_name: str
    currency: str
    amount: Decimal


@dataclass(frozen=True)
class CurrencyAmount:
    currency: str
    amount: Decimal


@dataclass(frozen=True)
class Collection:
    totals: list[CollectedTotal]
    collectors: list[CollectorTotal]
    fees: list[FeeTotal]
    credited: list[CurrencyAmount]
    methods: list[MethodTotal]
    change: list[CurrencyAmount]


FEE_LABELS: Mapping[str, str] = dict(FeeType.choices)
METHOD_LABELS: Mapping[str, str] = dict(ReceiptPart.Method.choices)


def collection(
    user: User,
    *,
    since: date | None = None,
    until: date | None = None,
    department_id: int | None = None,
) -> Collection:
    """What the receipts of the days took in, in each currency on its own.

    By the employee who collected; by the fee each settled, with what a transfer paid
    beyond its permit and went to the student's credit; and by how it came in: cash into
    the box in the currency handed over, or a transfer into each bank account, with the
    change handed back from the box. Amounts in two currencies are never added up.
    """
    receipts = _collected(user, since=since, until=until, department_id=department_id)
    within = receipts.values("pk")
    totals = [
        CollectedTotal(str(row["currency_id"]), row["receipts"], row["amount"])
        for row in receipts.order_by()
        .values("currency_id")
        .annotate(receipts=Count("id"), amount=Sum("total"))
        .order_by("currency_id")
    ]
    collectors = [
        CollectorTotal(
            collector=row["received_by_id"],
            collector_name=row["received_by__full_name"],
            currency=str(row["currency_id"]),
            receipts=row["receipts"],
            amount=row["amount"],
        )
        for row in receipts.order_by()
        .values("received_by_id", "received_by__full_name", "currency_id")
        .annotate(receipts=Count("id"), amount=Sum("total"))
        .order_by(*by_name("received_by__full_name"), "received_by_id", "currency_id")
    ]
    fees = [
        FeeTotal(
            fee_type=row["charge__fee_type"],
            fee_label=FEE_LABELS.get(row["charge__fee_type"], row["charge__fee_type"]),
            currency=str(row["charge__currency_id"]),
            amount=row["amount"],
        )
        for row in Allocation.objects.filter(receipt__in=within)
        .order_by()
        .values("charge__fee_type", "charge__currency_id")
        .annotate(amount=Sum("amount"))
        .order_by("charge__fee_type", "charge__currency_id")
    ]
    credited = [
        CurrencyAmount(str(row["currency_id"]), row["amount"])
        for row in receipts.filter(credited__gt=0)
        .order_by()
        .values("currency_id")
        .annotate(amount=Sum("credited"))
        .order_by("currency_id")
    ]
    methods = [
        MethodTotal(
            method=row["method"],
            method_label=METHOD_LABELS[row["method"]],
            bank_account=row["bank_account_id"],
            bank_account_name=(
                f"{row['bank_account__bank_name']} · {row['bank_account__account_name']}"
                if row["bank_account_id"]
                else ""
            ),
            currency=str(row["currency_id"]),
            amount=row["amount"],
        )
        for row in ReceiptPart.objects.filter(receipt__in=within)
        .order_by()
        .values(
            "method",
            "bank_account_id",
            "bank_account__bank_name",
            "bank_account__account_name",
            "currency_id",
        )
        .annotate(amount=Sum("amount"))
        .order_by("method", *by_name("bank_account__bank_name"), "bank_account_id", "currency_id")
    ]
    change = [
        CurrencyAmount(str(row["currency_id"]), row["amount"])
        for row in ReceiptChange.objects.filter(receipt__in=within)
        .order_by()
        .values("currency_id")
        .annotate(amount=Sum("amount"))
        .order_by("currency_id")
    ]
    return Collection(totals, collectors, fees, credited, methods, change)


def collection_behind(
    user: User,
    *,
    since: date | None = None,
    until: date | None = None,
    department_id: int | None = None,
    collector_id: int | None = None,
    fee: str | None = None,
    method: str | None = None,
    account_id: int | None = None,
    currency: str | None = None,
    change: bool = False,
    credited: bool = False,
    year_id: int | None = None,
) -> QuerySet[Receipt]:
    """The receipts one number of the day's collection, or of the comparison by year, is
    made of, the latest first. A year is the year of the receipt's permit.

    The currency is the receipt's, but the part's for a number by how it came in, and the
    change's for the change handed back, since those are the currencies they are counted in.
    """
    found = _collected(user, since=since, until=until, department_id=department_id)
    if year_id is not None:
        found = found.filter(permit__year_id=year_id)
    if collector_id is not None:
        found = found.filter(received_by_id=collector_id)
    if fee is not None:
        settled = Allocation.objects.filter(receipt=OuterRef("pk"), charge__fee_type=fee)
        found = found.filter(Exists(settled))
    if method is not None or account_id is not None:
        parts = ReceiptPart.objects.filter(receipt=OuterRef("pk"))
        if method is not None:
            parts = parts.filter(method=method)
        if account_id is not None:
            parts = parts.filter(bank_account_id=account_id)
        if currency is not None:
            parts = parts.filter(currency_id=currency)
        found = found.filter(Exists(parts))
    elif change:
        handed = ReceiptChange.objects.filter(receipt=OuterRef("pk"))
        if currency is not None:
            handed = handed.filter(currency_id=currency)
        found = found.filter(Exists(handed))
    elif currency is not None:
        found = found.filter(currency_id=currency)
    if credited:
        found = found.filter(credited__gt=0)
    return found.select_related(
        "enrollment__student", "enrollment__program", "received_by"
    ).order_by("-business_date", "-number")


# The receipts collected over a period (finance's own report): every receipt of the days
# on its own line, with what each day or month took in and what the whole period did.


@dataclass(frozen=True)
class CollectedSpan:
    """One day, or one month, of the period in one currency."""

    start: date
    currency: str
    receipts: int
    amount: Decimal


@dataclass(frozen=True)
class Collector:
    id: int
    name: str


@dataclass(frozen=True)
class CollectedReceipts:
    totals: list[CollectedTotal]
    spans: list[CollectedSpan]
    collectors: list[Collector]


def collected_receipts(
    user: User,
    *,
    since: date,
    until: date,
    department_id: int | None = None,
    collector_id: int | None = None,
    method: str | None = None,
    currency: str | None = None,
) -> QuerySet[Receipt]:
    """The receipts of the business days, the latest first, each with what it settled and
    how it came in.

    The currency is the receipt's own. A method keeps the receipts any part of which came
    in that way, each counted whole: a receipt paid part in cash and part by transfer is
    in both.
    """
    found = _collected(user, since=since, until=until, department_id=department_id)
    if collector_id is not None:
        found = found.filter(received_by_id=collector_id)
    if method is not None:
        parts = ReceiptPart.objects.filter(receipt=OuterRef("pk"), method=method)
        found = found.filter(Exists(parts))
    if currency is not None:
        found = found.filter(currency_id=currency)
    return (
        found.select_related("enrollment__student", "enrollment__program", "received_by")
        .prefetch_related("parts", "allocations__charge")
        .order_by("-business_date", "-number")
    )


def collected_summary(
    user: User,
    *,
    since: date,
    until: date,
    by_month: bool = False,
    department_id: int | None = None,
    collector_id: int | None = None,
    method: str | None = None,
    currency: str | None = None,
) -> CollectedReceipts:
    """What the period's receipts came to, each currency on its own: over the whole
    period, and day by day or month by month, the latest first. With them, everyone who
    collected in the period, whichever of them is asked for, so one can be chosen."""
    receipts = collected_receipts(
        user,
        since=since,
        until=until,
        department_id=department_id,
        collector_id=collector_id,
        method=method,
        currency=currency,
    ).order_by()
    totals = [
        CollectedTotal(str(row["currency_id"]), row["receipts"], row["amount"])
        for row in receipts.values("currency_id")
        .annotate(receipts=Count("id"), amount=Sum("total"))
        .order_by("currency_id")
    ]
    start = TruncMonth("business_date") if by_month else F("business_date")
    spans = [
        CollectedSpan(row["start"], str(row["currency_id"]), row["receipts"], row["amount"])
        for row in receipts.annotate(start=start)
        .values("start", "currency_id")
        .annotate(receipts=Count("id"), amount=Sum("total"))
        .order_by("-start", "currency_id")
    ]
    everyone = (
        _collected(user, since=since, until=until, department_id=department_id)
        .order_by()
        .values_list("received_by_id", "received_by__full_name")
        .distinct()
        .order_by("received_by__full_name", "received_by_id")
    )
    return CollectedReceipts(totals, spans, [Collector(pk, name) for pk, name in everyone])


# Collection compared by year and department, the receipts of every year the college
# collected in, each currency apart and worth its amount in pounds.


@dataclass(frozen=True)
class ComparedYear:
    id: int
    name: str


@dataclass(frozen=True)
class ComparedDepartment:
    id: int
    name: str


@dataclass(frozen=True)
class ComparedCell:
    """What one department's students paid in one year, in one currency."""

    year: int
    department: int
    currency: str
    receipts: int
    amount: Decimal


@dataclass(frozen=True)
class ComparedYearTotal:
    year: int
    currency: str
    receipts: int
    amount: Decimal


@dataclass(frozen=True)
class ComparedBaseTotal:
    """A year's receipts in every currency, worth their amounts in the base currency at the
    rate in force when each was posted; None when one of them had no rate."""

    year: int
    amount: Decimal | None


@dataclass(frozen=True)
class CollectionComparison:
    base_currency: str
    years: list[ComparedYear]
    departments: list[ComparedDepartment]
    cells: list[ComparedCell]
    totals: list[ComparedYearTotal]
    base_totals: list[ComparedBaseTotal]


def collection_comparison(user: User, *, department_id: int | None = None) -> CollectionComparison:
    """What the receipts took in, year by year and department by department.

    A receipt counts in the year of its permit, the open year it was issued and paid in,
    since a closed year neither issues nor collects; and in the department of the
    enrollment it paid for. A receipt counts what it settled of its permit, as the day's
    collection does. Amounts in two currencies are never added up: each year is also worth
    its receipts in the base currency, each at the rate when it was posted.
    """
    base = Currency.objects.get(is_base=True).code
    receipts = _collected(user, since=None, until=None, department_id=department_id)
    rows = list(
        receipts.order_by()
        .values(
            "permit__year_id",
            "permit__year__start_year",
            "enrollment__program__department_id",
            "enrollment__program__department__code",
            "enrollment__program__department__name",
            "currency_id",
        )
        .annotate(receipts=Count("id"), amount=Sum("total"))
    )
    years = sorted({(row["permit__year__start_year"], row["permit__year_id"]) for row in rows})
    departments = sorted(
        {
            (
                row["enrollment__program__department__code"],
                row["enrollment__program__department_id"],
                row["enrollment__program__department__name"],
            )
            for row in rows
        }
    )
    year_order = {pk: index for index, (_, pk) in enumerate(years)}
    department_order = {pk: index for index, (_, pk, _) in enumerate(departments)}
    cells = sorted(
        (
            ComparedCell(
                year=row["permit__year_id"],
                department=row["enrollment__program__department_id"],
                currency=str(row["currency_id"]),
                receipts=row["receipts"],
                amount=row["amount"],
            )
            for row in rows
        ),
        key=lambda cell: (
            cell.currency,
            department_order[cell.department],
            year_order[cell.year],
        ),
    )
    totals: dict[tuple[str, int], list[Any]] = {}
    for cell in cells:
        total = totals.setdefault((cell.currency, cell.year), [0, ZERO_MONEY])
        total[0] += cell.receipts
        total[1] += cell.amount
    worth = {
        row["permit__year_id"]: None if row["unrated"] else row["base"]
        for row in receipts.annotate(base_now=_worth("total", "currency_id", "posted_at", base))
        .order_by()
        .values("permit__year_id")
        .annotate(base=Sum("base_now"), unrated=Count("pk", filter=Q(base_now__isnull=True)))
    }
    return CollectionComparison(
        base_currency=base,
        years=[ComparedYear(pk, f"{start}-{start + 1}") for start, pk in years],
        departments=[ComparedDepartment(pk, name) for _, pk, name in departments],
        cells=cells,
        totals=[
            ComparedYearTotal(year, currency, count, amount)
            for (currency, year), (count, amount) in sorted(
                totals.items(), key=lambda item: (item[0][0], year_order[item[0][1]])
            )
        ],
        base_totals=[ComparedBaseTotal(pk, worth[pk]) for _, pk in years],
    )


# Student credit: what the college owes each student, paid money no charge holds.

ADMIN_LABELS: Mapping[str, str] = dict(Enrollment.Admin.choices)


def _credit_held() -> Subquery:
    """What the enrollment holds in credit today. Credit is always in the enrollment's
    currency, as are the charges it pays (`add_credit`, `apply_credit`)."""
    held = (
        CreditEntry.objects.filter(enrollment=OuterRef("pk"))
        .order_by()
        .values("enrollment")
        .annotate(total=Sum("amount"))
        .values("total")
    )
    return Subquery(held, output_field=MONEY)


def _holding_credit(user: User, *, department_id: int | None) -> QuerySet[Enrollment]:
    """The enrollments the user collects for that hold credit today, with what they hold."""
    found = (
        students.enrollments_within(policy.collection_scope(user))
        .annotate(held=_credit_held())
        .filter(Q(held__gt=0))
    )
    if department_id is not None:
        found = found.filter(program__department_id=department_id)
    return found


@dataclass(frozen=True)
class CreditCount:
    """How many students of one standing hold credit in one currency, and how much."""

    admin_status: str
    admin_status_label: str
    currency: str
    students: int
    amount: Decimal


@dataclass(frozen=True)
class StudentsTotal:
    currency: str
    students: int
    amount: Decimal


@dataclass(frozen=True)
class Credits:
    rows: list[CreditCount]
    totals: list[StudentsTotal]


def credits(user: User, *, department_id: int | None = None) -> Credits:
    """The credit students hold today, the college's debt to them, in each currency apart.

    By the student's standing, so the credit of who has left the college, by withdrawal,
    graduation or transfer, stays in sight: it is never paid back in cash and waits for
    a permit that may never come.
    """
    holding = _holding_credit(user, department_id=department_id)
    rows: dict[tuple[str, str], list[Any]] = {}
    for status, currency, held in holding.values_list("admin_status", "currency_id", F("held")):
        row = rows.setdefault((status, str(currency)), [0, Decimal(0)])
        row[0] += 1
        row[1] += held
    order = list(ADMIN_LABELS)
    counted = [
        CreditCount(status, ADMIN_LABELS[status], currency, row[0], row[1])
        for (status, currency), row in sorted(
            rows.items(), key=lambda item: (item[0][1], order.index(item[0][0]))
        )
    ]
    totals: dict[str, list[Any]] = {}
    for count in counted:
        total = totals.setdefault(count.currency, [0, Decimal(0)])
        total[0] += count.students
        total[1] += count.amount
    return Credits(
        counted,
        [StudentsTotal(currency, total[0], total[1]) for currency, total in sorted(totals.items())],
    )


def credits_behind(
    user: User,
    *,
    department_id: int | None = None,
    status: str | None = None,
    currency: str | None = None,
) -> QuerySet[Enrollment]:
    """The students one number of the credit report is made of, the largest credit first,
    with the last day their credit moved."""
    found = _holding_credit(user, department_id=department_id)
    if status is not None:
        found = found.filter(admin_status=status)
    if currency is not None:
        found = found.filter(currency_id=currency)
    last = (
        CreditEntry.objects.filter(enrollment=OuterRef("pk"))
        .order_by("-created_at", "-id")
        .values("created_at")[:1]
    )
    return (
        found.annotate(last_moved_at=Subquery(last))
        .select_related("student", "program__department")
        .order_by(F("held").desc(), *by_name("student__name_ar"), "id")
    )


# Arrears: what students still owe on every charge raised, as the clearance reads it.


def _owing_charges(
    user: User, *, department_id: int | None, status: str | None
) -> QuerySet[Charge]:
    """Charges of the enrollments the user collects for with something left to pay, and due.

    A term's registration and tuition shares are due once the student is registered in it:
    registering for the first term raises the second's too, so the year can be paid in
    advance, and those wait. Every other fee is due once raised.
    """
    registered = TermRegistration.objects.filter(
        enrollment=OuterRef("enrollment"), term=OuterRef("term")
    )
    shares = [FeeType.REGISTRATION, FeeType.TUITION]
    found = Charge.objects.filter(
        Q(Exists(registered)) | ~Q(fee_type__in=shares),
        enrollment__in=students.enrollments_within(policy.collection_scope(user)).values("pk"),
        net__gt=F("paid"),
    )
    if department_id is not None:
        found = found.filter(enrollment__program__department_id=department_id)
    if status is not None:
        found = found.filter(enrollment__admin_status=status)
    return found


@dataclass(frozen=True)
class ArrearsCount:
    """What the students owe of one fee in one currency, and how many owe it."""

    fee_type: str
    fee_label: str
    currency: str
    students: int
    amount: Decimal


@dataclass(frozen=True)
class Arrears:
    fees: list[ArrearsCount]
    totals: list[StudentsTotal]


def arrears(user: User, *, department_id: int | None = None, status: str | None = None) -> Arrears:
    """What students owe today on every charge due, by fee and in each currency apart.

    Nothing is written off or waived, so a debt stays whatever became of the student; the
    standing narrows it. A credit the student holds is not taken off, as in the clearance:
    it pays a charge only through its own command.
    """
    owing = _owing_charges(user, department_id=department_id, status=status).order_by()
    fees = [
        ArrearsCount(
            fee_type=row["fee_type"],
            fee_label=FEE_LABELS.get(row["fee_type"], row["fee_type"]),
            currency=str(row["currency_id"]),
            students=row["students"],
            amount=row["amount"],
        )
        for row in owing.values("fee_type", "currency_id")
        # By student, not by enrollment: one moved to another program may owe on both.
        .annotate(
            students=Count("enrollment__student", distinct=True), amount=Sum(F("net") - F("paid"))
        )
        .order_by("currency_id", "fee_type")
    ]
    totals = [
        StudentsTotal(str(row["currency_id"]), row["students"], row["amount"])
        for row in owing.values("currency_id")
        .annotate(
            students=Count("enrollment__student", distinct=True), amount=Sum(F("net") - F("paid"))
        )
        .order_by("currency_id")
    ]
    return Arrears(fees, totals)


def arrears_behind(
    user: User,
    *,
    department_id: int | None = None,
    status: str | None = None,
    fee: str | None = None,
    currency: str | None = None,
) -> QuerySet[Enrollment]:
    """The students one number of the arrears report is made of, the largest debt first,
    with what they owe of it and the oldest term they still owe for.

    One line for each enrollment: a student moved to another program who owes on both is
    counted once in the number and read here twice, each debt with its own program.
    """
    owing = _owing_charges(user, department_id=department_id, status=status)
    if fee is not None:
        owing = owing.filter(fee_type=fee)
    if currency is not None:
        owing = owing.filter(currency_id=currency)
    theirs = owing.filter(enrollment=OuterRef("pk")).order_by()
    owed = theirs.values("enrollment").annotate(total=Sum(F("net") - F("paid"))).values("total")
    oldest = theirs.order_by("term__year__start_year", "term__half", "term_id")
    return (
        Enrollment.objects.filter(pk__in=owing.values("enrollment"))
        .annotate(
            owed=Subquery(owed, output_field=MONEY),
            since_term=Subquery(oldest.values("term_id")[:1]),
            since_year=Subquery(oldest.values("term__year__start_year")[:1]),
            since_half=Subquery(oldest.values("term__half")[:1]),
        )
        .select_related("student", "program__department")
        .order_by(F("owed").desc(), *by_name("student__name_ar"), "id")
    )


# The cash count: each day of the box in each currency, counted at opening and closing.


@dataclass(frozen=True)
class CashDay:
    """One currency of one day of the box: counted at opening, what moved, and the closing."""

    session: int
    business_date: date
    opened_at: datetime
    status: str
    closed_automatically: bool
    currency: str
    opening_counted: Decimal
    opening_difference: Decimal
    opening_explanation: str
    cash_in: Decimal
    cash_out: Decimal
    expected: Decimal
    closing_counted: Decimal | None
    closing_difference: Decimal | None
    closing_explanation: str

    @property
    def differs(self) -> bool:
        return self.opening_difference != 0 or bool(self.closing_difference)


@dataclass(frozen=True)
class CashTotal:
    """One currency over the days: what moved, and what the counts differed by."""

    currency: str
    days: int
    cash_in: Decimal
    cash_out: Decimal
    differences: int
    difference: Decimal


@dataclass(frozen=True)
class CashCounts:
    days: list[CashDay]
    totals: list[CashTotal]


def cash_counts(
    user: User, *, since: date, until: date, differences_only: bool = False
) -> CashCounts:
    """The box's days within the dates, the latest first, each currency on its own.

    Each day as its session shows it: what was counted at opening against the last
    closing, the cash in and out, what was expected, and what was counted at closing,
    each difference with what explains it. A day still open has no closing yet. The
    totals cover every day of the dates; `differences_only` keeps the days whose
    opening or closing count differed.
    """
    sessions = list(
        treasury.sessions_for(user)
        .filter(business_date__gte=since, business_date__lte=until)
        .order_by("-opened_at", "-id")
    )
    treasury.attach_figures(sessions)
    days = [
        CashDay(
            session=session.pk,
            business_date=session.business_date,
            opened_at=session.opened_at,
            status=session.status,
            closed_automatically=session.closed_automatically,
            currency=figures.currency,
            opening_counted=figures.opening_counted,
            opening_difference=figures.opening_difference,
            opening_explanation=figures.opening_explanation,
            cash_in=figures.cash_in,
            cash_out=figures.cash_out,
            expected=figures.expected,
            closing_counted=figures.closing_counted,
            closing_difference=figures.closing_difference,
            closing_explanation=figures.closing_explanation,
        )
        for session in sessions
        for figures in session.figures  # type: ignore[attr-defined]
    ]
    totals: dict[str, list[Any]] = {}
    for day in days:
        total = totals.setdefault(day.currency, [0, ZERO_MONEY, ZERO_MONEY, 0, ZERO_MONEY])
        total[0] += 1
        total[1] += day.cash_in
        total[2] += day.cash_out
        if day.differs:
            total[3] += 1
            total[4] += day.opening_difference + (day.closing_difference or ZERO_MONEY)
    return CashCounts(
        [day for day in days if day.differs] if differences_only else days,
        [CashTotal(currency, *total) for currency, total in sorted(totals.items())],
    )


# Paper receipts posted but not settled: the student's credit held for review, or money
# held until the student is known.


@dataclass(frozen=True)
class UnsettledTotal:
    """One outcome in one currency: how many papers, their money, and the oldest day."""

    outcome: str
    currency: str
    papers: int
    amount: Decimal
    oldest: date


@dataclass(frozen=True)
class UnsettledReceipts:
    totals: list[UnsettledTotal]
    papers: list[EmergencyReceipt]


def unsettled_receipts(user: User) -> UnsettledReceipts:
    """Posted paper receipts finance still has to settle, the oldest first.

    Those that did not collect their permit, less the credit a decision released.

    The cash is in the box already; what is left is to settle it, by a counter document
    that will point to the paper. Each paper's age is counted from the day its cash was
    taken, and whoever posted it answers for it. The papers are those of the user's
    departments and those whose student is not known yet, as on the paper receipts list.
    """
    # Credit a decision released is settled: it is the student's to spend like any other.
    unsettled = payments.unsettled(payments.emergency_receipts_for(user))
    totals = [
        UnsettledTotal(
            outcome=row["outcome"],
            currency=str(row["currency_id"]),
            papers=row["papers"],
            amount=row["amount"],
            oldest=row["oldest"],
        )
        for row in unsettled.order_by()
        .values("outcome", "currency_id")
        .annotate(papers=Count("id"), amount=Sum("amount"), oldest=Min("business_date"))
        .order_by("outcome", "currency_id")
    ]
    return UnsettledReceipts(totals, list(unsettled.order_by("business_date", "paper_number")))


# The monthly budget: the month's revenue from students by fee and its spending by kind,
# each currency on its own, and what each is worth in the base currency at the rate in
# force when its document was posted.


@dataclass(frozen=True)
class BudgetLine:
    """One line of the month in one currency, and its worth in the base currency.

    `base_amount` is None when a document of the line was posted before any rate was
    approved for its currency; `unrated` counts those documents.
    """

    key: str
    label: str
    currency: str
    amount: Decimal
    base_amount: Decimal | None
    unrated: int


@dataclass(frozen=True)
class BudgetTotal:
    currency: str
    revenue: Decimal
    spending: Decimal
    net: Decimal


@dataclass(frozen=True)
class Budget:
    since: date
    until: date
    base_currency: str
    revenue: list[BudgetLine]
    spending: list[BudgetLine]
    totals: list[BudgetTotal]
    base_revenue: Decimal | None
    base_spending: Decimal | None
    base_net: Decimal | None


CREDITED = "credited"
CREDITED_LABEL = "زاد على الإذن رصيداً للطالب"


def _rate_at(currency: str, moment: str) -> Subquery:
    """The rate approved last for the row's currency up to the row's moment."""
    return Subquery(
        ExchangeRate.objects.filter(
            currency_id=OuterRef(currency), effective_at__lte=OuterRef(moment)
        )
        .order_by("-effective_at", "-id")
        .values("rate")[:1]
    )


def _worth(amount: str, currency: str, moment: str, base: str) -> Case:
    """An amount's worth in the base currency, each document rounded to the cent."""
    return Case(
        When(**{currency: base}, then=F(amount)),
        default=Round(F(amount) * _rate_at(currency, moment), 2),
        output_field=MONEY,
    )


def _lines(rows: Any, key: str, label: Any, currency: str) -> list[BudgetLine]:
    return [
        BudgetLine(
            key=str(row[key]),
            label=label(row),
            currency=str(row[currency]),
            amount=row["amount"],
            base_amount=None if row["unrated"] else row["base"],
            unrated=row["unrated"],
        )
        for row in rows
    ]


def _summed() -> dict[str, Any]:
    return {
        "amount": Sum("amount_now"),
        "base": Sum("base_now"),
        "unrated": Count("pk", filter=Q(base_now__isnull=True)),
    }


def budget(user: User, *, month: date) -> Budget:
    """The month's revenue and spending, by line, in each currency apart.

    Revenue is what the month's receipts took in from students: what each settled of
    every fee, and what a transfer paid beyond its permit as the student's credit, on the
    receipt's business day. Spending is what each kind of expense paid out of the box, on
    the voucher's day. Each line is also worth its amount in the base currency, every
    document at the rate in force when it was posted; the base totals are only given when
    every document of the month had a rate. Nothing from a later month changes a month.

    The worth is rounded to the cent once for each document in a line: what a receipt took
    for a fee, however many charges of that fee it paid; what it credited; a voucher.
    """
    policy.require_budget(user)
    since = month.replace(day=1)
    until = (since + timedelta(days=32)).replace(day=1) - timedelta(days=1)
    base = Currency.objects.get(is_base=True).code
    receipts = Receipt.objects.filter(business_date__gte=since, business_date__lte=until)
    # What each receipt took for each fee, worth what that sum is worth: a receipt that paid
    # two charges of one fee is one document for the fee, and is rounded once.
    taken = (
        Allocation.objects.filter(receipt__in=receipts.values("pk"))
        .order_by()
        .values("receipt_id", "receipt__posted_at", "charge__fee_type", "charge__currency_id")
        .annotate(amount_now=Sum("amount"))
        .annotate(base_now=_worth("amount_now", "charge__currency_id", "receipt__posted_at", base))
    )
    by_fee: dict[tuple[str, str], dict[str, Any]] = {}
    for row in taken:
        fee, code = str(row["charge__fee_type"]), str(row["charge__currency_id"])
        fee_line = by_fee.setdefault(
            (fee, code),
            {
                "charge__fee_type": fee,
                "charge__currency_id": code,
                "amount": ZERO_MONEY,
                "base": ZERO_MONEY,
                "unrated": 0,
            },
        )
        fee_line["amount"] += row["amount_now"]
        if row["base_now"] is None:
            fee_line["unrated"] += 1
        else:
            fee_line["base"] += row["base_now"]
    fees = [by_fee[key] for key in sorted(by_fee)]
    credited = (
        receipts.filter(credited__gt=0)
        .annotate(
            amount_now=F("credited"),
            base_now=_worth("credited", "currency_id", "posted_at", base),
        )
        .order_by()
        .values("currency_id")
        .annotate(**_summed())
        .order_by("currency_id")
    )
    vouchers = (
        ExpenseVoucher.objects.filter(business_date__gte=since, business_date__lte=until)
        .annotate(
            amount_now=F("amount"),
            base_now=_worth("amount", "currency_id", "paid_at", base),
        )
        .order_by()
        .values("request__type_id", "request__type__name", "currency_id")
        .annotate(**_summed())
        .order_by()
    )
    revenue = _lines(
        fees,
        "charge__fee_type",
        lambda row: FEE_LABELS.get(row["charge__fee_type"], row["charge__fee_type"]),
        "charge__currency_id",
    ) + [
        BudgetLine(
            CREDITED, CREDITED_LABEL, line.currency, line.amount, line.base_amount, line.unrated
        )
        for line in _lines(credited, "currency_id", lambda row: "", "currency_id")
    ]
    # Kinds by name in the order of their letters (apps.kernel.letters).
    spending = sorted(
        _lines(vouchers, "request__type_id", lambda row: row["request__type__name"], "currency_id"),
        key=lambda line: (name_key(line.label), int(line.key), line.currency),
    )
    totals: dict[str, list[Decimal]] = {}
    for line in revenue:
        totals.setdefault(line.currency, [ZERO_MONEY, ZERO_MONEY])[0] += line.amount
    for line in spending:
        totals.setdefault(line.currency, [ZERO_MONEY, ZERO_MONEY])[1] += line.amount

    def based(lines: list[BudgetLine]) -> Decimal | None:
        if any(line.base_amount is None for line in lines):
            return None
        return sum((line.base_amount or ZERO_MONEY for line in lines), ZERO_MONEY)

    base_revenue, base_spending = based(revenue), based(spending)
    return Budget(
        since=since,
        until=until,
        base_currency=base,
        revenue=revenue,
        spending=spending,
        totals=[
            BudgetTotal(currency, earned, spent, earned - spent)
            for currency, (earned, spent) in sorted(totals.items())
        ],
        base_revenue=base_revenue,
        base_spending=base_spending,
        base_net=(
            None if base_revenue is None or base_spending is None else base_revenue - base_spending
        ),
    )


def budget_vouchers(user: User, *, month: date) -> QuerySet[ExpenseVoucher]:
    """The month's vouchers behind its spending, in the order they were paid."""
    policy.require_budget(user)
    since = month.replace(day=1)
    until = (since + timedelta(days=32)).replace(day=1) - timedelta(days=1)
    return (
        ExpenseVoucher.objects.filter(business_date__gte=since, business_date__lte=until)
        .select_related("request__type")
        .order_by("business_date", "number")
    )


# Clearance and certificate fees: what finance found when it reviewed a request, and the
# certificate fees still to be paid, paid and not confirmed, and confirmed.

CLEARANCE_STAGES = ("unpaid", "unconfirmed", "confirmed")


def _clearance_requests(user: User, *, department_id: int | None) -> QuerySet[CertificateRequest]:
    """The requests of the departments the user collects for."""
    scope = policy.collection_scope(user)
    found = CertificateRequest.objects.all()
    if scope is not None:
        found = found.filter(enrollment__program__department_id__in=scope)
    if department_id is not None:
        found = found.filter(enrollment__program__department_id=department_id)
    return found


def _in_days(field: str, since: date | None, until: date | None) -> Q:
    """A moment on one of the days, read in the college's time."""
    within = Q()
    if since is not None:
        within &= Q(**{f"{field}__date__gte": since})
    if until is not None:
        within &= Q(**{f"{field}__date__lte": until})
    return within


def _reviews(
    user: User, *, since: date | None, until: date | None, department_id: int | None
) -> QuerySet[DuesReview]:
    requests = _clearance_requests(user, department_id=department_id)
    return DuesReview.objects.filter(
        _in_days("reviewed_at", since, until), request__in=requests.values("pk")
    )


def _fees(
    user: User,
    stage: str,
    *,
    since: date | None,
    until: date | None,
    department_id: int | None,
) -> QuerySet[CertificateRequest]:
    """The requests at one stage of their fee: not yet paid in full and paid in full but not
    confirmed, today; confirmed on the days asked for."""
    requests = _clearance_requests(user, department_id=department_id)
    if stage == "confirmed":
        confirmed = CertificateTransition.objects.filter(
            _in_days("at", since, until), to_status=CertificateRequest.Status.READY_TO_PRINT
        )
        return requests.filter(pk__in=confirmed.values("request"))
    due = requests.filter(status=CertificateRequest.Status.FEE_DUE)
    if stage == "unpaid":
        return due.filter(fee_charge__net__gt=F("fee_charge__paid"))
    return due.filter(fee_charge__net__lte=F("fee_charge__paid"))


@dataclass(frozen=True)
class ClearanceCount:
    """One kind of certificate in one currency: the reviews of the days by outcome, and its
    fees at each stage. A request reviewed twice on the days is counted twice."""

    kind: int
    kind_name: str
    currency: str
    cleared: int
    settlement: int
    owed: Decimal
    unpaid: int
    remaining: Decimal
    unconfirmed: int
    unconfirmed_amount: Decimal
    confirmed: int
    confirmed_amount: Decimal


@dataclass(frozen=True)
class Clearance:
    rows: list[ClearanceCount]
    totals: list[ClearanceCount]


_ZERO = Decimal("0.00")


def clearance(
    user: User,
    *,
    since: date | None,
    until: date | None,
    department_id: int | None = None,
) -> Clearance:
    """What finance found when it reviewed a request on the days, nothing owed or something,
    and each certificate fee: still to be paid and paid but not confirmed today, confirmed on
    the days. By kind and in each currency apart; the fee is in the student's currency."""
    cells: dict[tuple[int, str], dict[str, Any]] = {}
    names: dict[int, str] = {}

    def cell(kind: int, name: str, currency: Any) -> dict[str, Any]:
        names[kind] = name
        return cells.setdefault(
            (kind, str(currency)),
            {
                "cleared": 0,
                "settlement": 0,
                "owed": _ZERO,
                "unpaid": 0,
                "remaining": _ZERO,
                "unconfirmed": 0,
                "unconfirmed_amount": _ZERO,
                "confirmed": 0,
                "confirmed_amount": _ZERO,
            },
        )

    reviews = (
        _reviews(user, since=since, until=until, department_id=department_id)
        .order_by()
        .values("request__kind_id", "request__kind__name", "currency_id", "outcome")
        .annotate(count=Count("id"), owed=Sum("owed"))
    )
    for row in reviews:
        found = cell(row["request__kind_id"], row["request__kind__name"], row["currency_id"])
        found[row["outcome"]] += row["count"]
        found["owed"] += row["owed"]
    amounts = {
        "unpaid": ("remaining", F("fee_charge__net") - F("fee_charge__paid")),
        "unconfirmed": ("unconfirmed_amount", F("fee_charge__net")),
        "confirmed": ("confirmed_amount", F("fee_charge__net")),
    }
    for stage, (field, amount) in amounts.items():
        rows = (
            _fees(user, stage, since=since, until=until, department_id=department_id)
            .order_by()
            .values("kind_id", "kind__name", "fee_charge__currency_id")
            .annotate(count=Count("id"), amount=Sum(amount, output_field=MONEY))
        )
        for fee in rows:
            found = cell(fee["kind_id"], fee["kind__name"], fee["fee_charge__currency_id"])
            found[stage] += fee["count"]
            found[field] += fee["amount"]

    ordered = sorted(
        cells.items(), key=lambda item: (item[0][1], name_key(names[item[0][0]]), item[0][0])
    )
    counted = [
        ClearanceCount(kind, names[kind], currency, **row) for (kind, currency), row in ordered
    ]
    totals: dict[str, dict[str, Any]] = {}
    for count in counted:
        total = totals.setdefault(count.currency, {})
        for name, value in vars(count).items():
            if name not in ("kind", "kind_name", "currency"):
                total[name] = total.get(name, 0) + value
    return Clearance(
        counted,
        [ClearanceCount(0, "", currency, **total) for currency, total in sorted(totals.items())],
    )


def clearance_reviews(
    user: User,
    *,
    since: date | None,
    until: date | None,
    department_id: int | None = None,
    kind_id: int | None = None,
    outcome: str | None = None,
    currency: str | None = None,
) -> QuerySet[DuesReview]:
    """The reviews behind one number of the clearance report, in the order they were made."""
    found = _reviews(user, since=since, until=until, department_id=department_id)
    if kind_id is not None:
        found = found.filter(request__kind_id=kind_id)
    if outcome is not None:
        found = found.filter(outcome=outcome)
    if currency is not None:
        found = found.filter(currency_id=currency)
    return found.select_related(
        "request__kind",
        "request__enrollment__student",
        "request__enrollment__program__department",
        "reviewed_by",
    ).order_by("reviewed_at", "id")


def clearance_fees(
    user: User,
    stage: str,
    *,
    since: date | None,
    until: date | None,
    department_id: int | None = None,
    kind_id: int | None = None,
    currency: str | None = None,
) -> QuerySet[CertificateRequest]:
    """The requests behind one fee number of the clearance report, the longest waiting first,
    each with what is left of its fee and since when it waits or when it was confirmed."""
    found = _fees(user, stage, since=since, until=until, department_id=department_id)
    if kind_id is not None:
        found = found.filter(kind_id=kind_id)
    if currency is not None:
        found = found.filter(fee_charge__currency_id=currency)
    # Since it came to wait on its fee, or when finance confirmed it.
    step = (
        CertificateRequest.Status.READY_TO_PRINT
        if stage == "confirmed"
        else CertificateRequest.Status.FEE_DUE
    )
    moved = CertificateTransition.objects.filter(request=OuterRef("pk"), to_status=step).order_by(
        "-at", "-id"
    )
    return (
        found.annotate(
            remaining=F("fee_charge__net") - F("fee_charge__paid"),
            since=Subquery(moved.values("at")[:1]),
        )
        .select_related(
            "kind", "fee_charge", "enrollment__student", "enrollment__program__department"
        )
        .order_by("since", "number")
    )


# Reconciliation and transfers: money moved between the college's own accounts, the box
# and the banks, and how far each bank account is matched with the bank's statement.

MOVED_KINDS: Mapping[str, str] = {
    "deposit": "إيداع من الخزينة في البنك",
    "between": "تحويل بين حسابين",
    "withdrawal": "سحب من البنك إلى الخزينة",
    "fee": "عمولة بنكية",
}


def _reconciled(account: str, day: str) -> Exists:
    """Whether the account is matched with the bank's statement through the day."""
    return Exists(
        BankReconciliation.objects.filter(
            bank_account_id=OuterRef(account), statement_date__gte=OuterRef(day)
        )
    )


@dataclass(frozen=True)
class MovedMoney:
    """One document that moved money between the college's accounts.

    In the currency that left; a transfer across currencies keeps what arrived beside it.
    Reconciled when every bank account it touched is matched with the bank's statement
    through the day it touched it.
    """

    kind: str
    kind_label: str
    id: int
    business_date: date
    bank_date: date | None
    session: int | None
    from_account: BankAccount | None
    to_account: BankAccount | None
    currency: str
    amount: Decimal
    received_amount: Decimal | None
    received_currency: str | None
    reference: str
    approval_reference: str
    reconciled: bool
    created_at: datetime


def moved_money(
    user: User,
    *,
    since: date,
    until: date,
    kind: str | None = None,
    currency: str | None = None,
    unreconciled: bool = False,
) -> list[MovedMoney]:
    """Deposits, transfers between accounts, withdrawals into the box and the fees banks
    charged, on the business days, in the order they were made."""
    days = {"business_date__gte": since, "business_date__lte": until}
    found: list[MovedMoney] = []
    transfers = (
        treasury.transfers_for(user)
        .filter(**days)
        .annotate(
            settled=(Q(from_account__isnull=True) | _reconciled("from_account_id", "business_date"))
            & _reconciled("to_account_id", "bank_date")
        )
    )
    for one in transfers:
        found.append(
            MovedMoney(
                kind=one.kind,
                kind_label=MOVED_KINDS[one.kind],
                id=one.pk,
                business_date=one.business_date,
                bank_date=one.bank_date,
                session=one.session_id,
                from_account=one.from_account,
                to_account=one.to_account,
                currency=one.currency_id,
                amount=one.amount,
                # Only a transfer between two accounts keeps what arrived; a deposit never does.
                received_amount=one.received_amount,
                received_currency=(
                    None if one.received_amount is None else one.to_account.currency_id
                ),
                reference=one.reference,
                approval_reference="",
                reconciled=one.settled,
                created_at=one.created_at,
            )
        )
    withdrawals = (
        treasury.withdrawals_for(user)
        .filter(**days)
        .select_related("from_account")
        .annotate(settled=_reconciled("from_account_id", "business_date"))
    )
    for drawn in withdrawals:
        found.append(
            MovedMoney(
                kind="withdrawal",
                kind_label=MOVED_KINDS["withdrawal"],
                id=drawn.pk,
                business_date=drawn.business_date,
                bank_date=None,
                session=drawn.session_id,
                from_account=drawn.from_account,
                to_account=None,
                currency=drawn.currency_id,
                amount=drawn.amount,
                received_amount=None,
                received_currency=None,
                reference=drawn.reference,
                approval_reference=drawn.approval_reference,
                reconciled=drawn.settled,
                created_at=drawn.created_at,
            )
        )
    fees = (
        BankFee.objects.filter(**days)
        .select_related("bank_account", "transfer")
        .annotate(settled=_reconciled("bank_account_id", "business_date"))
    )
    for fee in fees:
        found.append(
            MovedMoney(
                kind="fee",
                kind_label=MOVED_KINDS["fee"],
                id=fee.pk,
                business_date=fee.business_date,
                bank_date=None,
                session=None,
                from_account=fee.bank_account,
                to_account=None,
                currency=fee.currency_id,
                amount=fee.amount,
                received_amount=None,
                received_currency=None,
                reference=fee.transfer.reference,
                approval_reference="",
                reconciled=fee.settled,
                created_at=fee.created_at,
            )
        )
    if kind is not None:
        found = [one for one in found if one.kind == kind]
    if currency is not None:
        found = [one for one in found if one.currency == currency]
    if unreconciled:
        found = [one for one in found if not one.reconciled]
    return sorted(found, key=lambda one: (one.business_date, one.created_at, one.kind, one.id))


@dataclass(frozen=True)
class MovedCount:
    """How many documents of one kind moved money in one currency, how much, and how many
    of them the bank's statement has not matched yet."""

    kind: str
    kind_label: str
    currency: str
    count: int
    amount: Decimal
    unreconciled: int


@dataclass(frozen=True)
class AccountStanding:
    """A bank account as the ledger holds it today, and its last match with the bank."""

    account: BankAccount
    balance: Decimal
    reconciled_through: date | None
    bank_balance: Decimal | None
    ledger_balance: Decimal | None
    difference: Decimal | None
    explanation: str
    unreconciled_rows: int


@dataclass(frozen=True)
class Transfers:
    moved: list[MovedCount]
    accounts: list[AccountStanding]


def transfers(user: User, *, since: date, until: date) -> Transfers:
    """The money moved between the college's accounts on the days, by kind and currency,
    and every bank account with its balance today and its last reconciliation: the day the
    bank's statement was matched through, the difference then and why, and how many rows
    of the ledger have come after it."""
    counted: dict[tuple[str, str], list[Any]] = {}
    for one in moved_money(user, since=since, until=until):
        row = counted.setdefault((one.kind, one.currency), [0, ZERO_MONEY, 0])
        row[0] += 1
        row[1] += one.amount
        row[2] += 0 if one.reconciled else 1
    order = list(MOVED_KINDS)
    moved = [
        MovedCount(kind, MOVED_KINDS[kind], currency, *row)
        for (kind, currency), row in sorted(
            counted.items(), key=lambda item: (item[0][1], order.index(item[0][0]))
        )
    ]
    today = timezone.localdate()
    accounts = []
    for account in treasury.bank_accounts_for(user):
        last = account.reconciliations.order_by("-statement_date").first()
        after = MoneyMovement.objects.filter(bank_account=account, business_date__lte=today)
        if last is not None:
            after = after.filter(business_date__gt=last.statement_date)
        accounts.append(
            AccountStanding(
                account=account,
                balance=account.balance,  # type: ignore[attr-defined]
                reconciled_through=None if last is None else last.statement_date,
                bank_balance=None if last is None else last.bank_balance,
                ledger_balance=None if last is None else last.ledger_balance,
                difference=None if last is None else last.difference,
                explanation="" if last is None else last.explanation,
                unreconciled_rows=after.count(),
            )
        )
    accounts.sort(
        key=lambda one: (
            one.account.currency_id,
            one.account.bank_name,
            one.account.account_name,
            one.account.pk,
        )
    )
    return Transfers(moved, accounts)


# Instalments and advance payments: the term shares a student pays in parts, each live permit
# a date for the accounts, and what was paid on a term before the student registered in it.

TERM_SHARES = (FeeType.REGISTRATION, FeeType.TUITION)
DUE_WINDOWS: Mapping[str, str] = {
    "overdue": "فات آخر يوم له",
    "week": "يحل خلال سبعة أيام",
    "later": "يحل بعد ذلك",
}
DUE_SOON_DAYS = 7


def _live_share_permits(user: User, *, department_id: int | None) -> QuerySet[Permit]:
    """Issued permits for a term's registration or tuition share, of the enrollments the user
    collects for, each with what remains today on the charges it names and its window.

    An issued permit past its last day is overdue: it stays in the way until it is cancelled
    or replaced, so it is a date the accounts still have to act on.
    """
    today = timezone.localdate()
    shares = PermitLine.objects.filter(permit=OuterRef("pk"), charge__fee_type__in=TERM_SHARES)
    remaining = (
        PermitLine.objects.filter(permit=OuterRef("pk"))
        .order_by()
        .values("permit")
        .annotate(total=Sum(F("charge__net") - F("charge__paid")))
        .values("total")
    )
    found = Permit.objects.filter(
        Exists(shares),
        status=Permit.Status.ISSUED,
        enrollment__in=students.enrollments_within(policy.collection_scope(user)).values("pk"),
    )
    if department_id is not None:
        found = found.filter(enrollment__program__department_id=department_id)
    return found.annotate(
        remaining=Subquery(remaining, output_field=MONEY),
        window=Case(
            When(expires_on__lt=today, then=Value("overdue")),
            When(expires_on__lte=today + timedelta(days=DUE_SOON_DAYS), then=Value("week")),
            default=Value("later"),
        ),
    )


@dataclass(frozen=True)
class DueCount:
    """The live permits of one window in one currency: how many and how much, and of them
    the instalments, which leave something of their charges to pay after them."""

    window: str
    window_label: str
    currency: str
    permits: int
    amount: Decimal
    instalments: int
    left_after: Decimal


@dataclass(frozen=True)
class AdvanceCount:
    """What was paid on one term's shares before the students registered in it."""

    term: Term
    currency: str
    students: int
    amount: Decimal


@dataclass(frozen=True)
class Instalments:
    due: list[DueCount]
    advance: list[AdvanceCount]
    advance_totals: list[StudentsTotal]


def _paid_ahead(user: User, *, department_id: int | None) -> QuerySet[Charge]:
    """A term's shares with something paid on them while the student is not registered in it.

    Registering for the first term raises the second's shares too, so the year can be paid
    ahead; once the student registers in the term, what was paid is simply paid.
    """
    registered = TermRegistration.objects.filter(
        enrollment=OuterRef("enrollment"), term=OuterRef("term")
    )
    found = Charge.objects.filter(
        ~Exists(registered),
        fee_type__in=TERM_SHARES,
        paid__gt=0,
        enrollment__in=students.enrollments_within(policy.collection_scope(user)).values("pk"),
    )
    if department_id is not None:
        found = found.filter(enrollment__program__department_id=department_id)
    return found


def instalments(user: User, *, department_id: int | None = None) -> Instalments:
    """The live permits for term shares by how soon their last day comes, each currency apart,
    and what was paid ahead on terms the students are not registered in yet, by term."""
    order = list(DUE_WINDOWS)
    rows: dict[tuple[str, str], list[Any]] = {}
    for permit in _live_share_permits(user, department_id=department_id).order_by():
        row = rows.setdefault((permit.window, permit.currency_id), [0, ZERO_MONEY, 0, ZERO_MONEY])  # type: ignore[attr-defined]
        left = permit.remaining - permit.total  # type: ignore[attr-defined]
        row[0] += 1
        row[1] += permit.total
        if left > 0:
            row[2] += 1
            row[3] += left
    due = [
        DueCount(window, DUE_WINDOWS[window], currency, *row)
        for (window, currency), row in sorted(
            rows.items(), key=lambda item: (item[0][1], order.index(item[0][0]))
        )
    ]
    ahead = _paid_ahead(user, department_id=department_id).order_by()
    terms = {term.pk: term for term in Term.objects.select_related("year")}
    advance = [
        AdvanceCount(terms[row["term"]], str(row["currency_id"]), row["students"], row["amount"])
        for row in ahead.values("term", "currency_id")
        .annotate(students=Count("enrollment", distinct=True), amount=Sum("paid"))
        .order_by("currency_id", "term__year__start_year", "term__half", "term")
    ]
    totals = [
        StudentsTotal(str(row["currency_id"]), row["students"], row["amount"])
        for row in ahead.values("currency_id")
        .annotate(students=Count("enrollment", distinct=True), amount=Sum("paid"))
        .order_by("currency_id")
    ]
    return Instalments(due, advance, totals)


def instalment_permits(
    user: User,
    *,
    department_id: int | None = None,
    window: str | None = None,
    currency: str | None = None,
    partial: bool = False,
) -> QuerySet[Permit]:
    """The live permits behind one number of the instalments report, the nearest last day
    first, each with what remains on its charges."""
    found = _live_share_permits(user, department_id=department_id)
    if window is not None:
        found = found.filter(window=window)  # type: ignore[misc]  # annotated above
    if currency is not None:
        found = found.filter(currency_id=currency)
    if partial:
        found = found.filter(remaining__gt=F("total"))  # type: ignore[misc]  # annotated above
    return found.select_related("enrollment__student", "enrollment__program__department").order_by(
        "expires_on", "number"
    )


@dataclass(frozen=True)
class PaidAhead:
    """One student's payment ahead on one term: the shares and what was paid on them."""

    enrollment: Enrollment
    term: Term
    currency: str
    registration: Decimal
    tuition: Decimal
    paid: Decimal


def paid_ahead(
    user: User,
    *,
    department_id: int | None = None,
    term_id: int | None = None,
    currency: str | None = None,
) -> list[PaidAhead]:
    """The students behind one number of advance payments, by term and then by name."""
    found = _paid_ahead(user, department_id=department_id)
    if term_id is not None:
        found = found.filter(term_id=term_id)
    if currency is not None:
        found = found.filter(currency_id=currency)
    grouped: dict[tuple[int, int], dict[str, Any]] = {}
    for charge in found.select_related(
        "enrollment__student", "enrollment__program__department", "term__year"
    ):
        one = grouped.setdefault(
            (charge.enrollment_id, charge.term_id),
            {"enrollment": charge.enrollment, "term": charge.term, "currency": charge.currency_id},
        )
        one[charge.fee_type] = one.get(charge.fee_type, ZERO_MONEY) + charge.paid
    rows = [
        PaidAhead(
            enrollment=one["enrollment"],
            term=one["term"],
            currency=str(one["currency"]),
            registration=one.get(FeeType.REGISTRATION, ZERO_MONEY),
            tuition=one.get(FeeType.TUITION, ZERO_MONEY),
            paid=one.get(FeeType.REGISTRATION, ZERO_MONEY) + one.get(FeeType.TUITION, ZERO_MONEY),
        )
        for one in grouped.values()
    ]
    # Names in the order of their letters (apps.kernel.letters).
    return sorted(
        rows,
        key=lambda row: (
            row.term.year.start_year,
            row.term.half,
            row.term.pk,
            name_key(row.enrollment.student.name_ar),
            row.enrollment.pk,
        ),
    )
