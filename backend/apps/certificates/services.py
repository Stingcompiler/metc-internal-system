"""Commands and readings on certificate requests.

A request moves between states only through `_move`, which locks it, checks where
it stands, writes the step in its tracking with the office that took it, and
records an audit row, in the command's transaction. Each command takes an attempt
key: sent twice with the same key, the second arrival gets what the first did.

The registry writes requests within its departments: the registrar within theirs,
the chief registrar in every one. Finance reviews the dues of the requests sent to
it within the departments it collects for. Whoever reads student files reads the
requests of the same departments.
"""

from dataclasses import asdict, dataclass
from datetime import date
from typing import Any

from django.db import IntegrityError, transaction
from django.db.models import Exists, OuterRef, Q, QuerySet, Subquery
from django.utils import timezone

from apps.access import policy
from apps.audit import attempts
from apps.audit.numbering import next_number
from apps.audit.services import record
from apps.certificates.models import (
    CertificateRequest,
    CertificateTransition,
    DuesReview,
    Office,
)
from apps.college.models import CertificateKind
from apps.fees import services as fees
from apps.fees.models import Charge
from apps.identity.models import User
from apps.kernel.errors import Conflict, InvalidInput, InvalidState
from apps.permits import services as permits
from apps.permits.models import Permit
from apps.students import services as students
from apps.students.models import Enrollment

Status = CertificateRequest.Status

SUBMIT = "certificates.request.submit"
CHANGE = "certificates.request.change"
REFER_TO_FINANCE = "certificates.request.refer_to_finance"
REVIEW_DUES = "certificates.request.review_dues"
REFER_TO_ACADEMIC = "certificates.request.refer_to_academic"
DECIDE = "certificates.request.decide"
ISSUE_FEE_PERMIT = "certificates.request.issue_fee_permit"
CONFIRM_FEE = "certificates.request.confirm_fee"
RECORD_PRINT = "certificates.request.record_print"
DELIVER = "certificates.request.deliver"
CANCEL = "certificates.request.cancel"

NAME_LENGTH = 150
SPECIALISATION_LENGTH = 200
PASSPORT_LENGTH = 40
REASON_LENGTH = 500
PRINT_NOTE_LENGTH = 200

# Where the registrar may still correct what will be printed.
EDITABLE = (Status.SUBMITTED, Status.RETURNED_TO_REGISTRAR)
# What may still be cancelled: anything running, before a permit asks for its fee.
CANCELLABLE = (
    Status.SUBMITTED,
    Status.FINANCE_REVIEW,
    Status.SETTLEMENT,
    Status.CLEARED,
    Status.ACADEMIC_REVIEW,
    Status.RETURNED_TO_REGISTRAR,
    Status.ELIGIBLE,
)

# Who the next step waits on, for each status. Finished requests wait on no one.
WAITS_ON: dict[str, str | None] = {
    Status.SUBMITTED: Office.REGISTRY,
    Status.FINANCE_REVIEW: Office.FINANCE,
    Status.SETTLEMENT: Office.REGISTRY,
    Status.CLEARED: Office.REGISTRY,
    Status.ACADEMIC_REVIEW: Office.ACADEMIC,
    Status.RETURNED_TO_REGISTRAR: Office.REGISTRY,
    Status.ELIGIBLE: Office.REGISTRY,
    Status.FEE_DUE: Office.FINANCE,
    Status.READY_TO_PRINT: Office.REGISTRY,
    Status.PRINTED: Office.REGISTRY,
    Status.DELIVERED: None,
    Status.CLOSED_INELIGIBLE: None,
    Status.CANCELLED: None,
}


@dataclass(frozen=True)
class Wording:
    """What will be printed on the certificate, as the registrar reviewed it."""

    name_ar: str
    name_en: str
    specialisation: str
    passport_no: str = ""


# Reading within scope.


# What academic affairs decides, and where each decision sends the request.
OUTCOMES: dict[str, str] = {
    "eligible": Status.ELIGIBLE,
    "incomplete": Status.RETURNED_TO_REGISTRAR,
    "ineligible": Status.CLOSED_INELIGIBLE,
}


def _referred_to_academic() -> Exists:
    return Exists(
        CertificateTransition.objects.filter(
            request=OuterRef("pk"), to_status=Status.ACADEMIC_REVIEW
        )
    )


def _waiting_since() -> Subquery:
    """When the request came into the status it is in: its latest step there."""
    return Subquery(
        CertificateTransition.objects.filter(request=OuterRef("pk"), to_status=OuterRef("status"))
        .order_by("-id")
        .values("at")[:1]
    )


def academic_steps(
    *, since: date | None = None, until: date | None = None
) -> QuerySet[CertificateTransition]:
    """Academic affairs' decisions, each a step of a request, on a day within the given ones."""
    steps = CertificateTransition.objects.filter(
        office=Office.ACADEMIC, to_status__in=OUTCOMES.values()
    )
    if since is not None:
        steps = steps.filter(at__date__gte=since)
    if until is not None:
        steps = steps.filter(at__date__lte=until)
    return steps


def decided(
    requests: QuerySet[CertificateRequest],
    outcome: str,
    *,
    since: date | None = None,
    until: date | None = None,
) -> QuerySet[CertificateRequest]:
    """Of these requests, those academic affairs decided this way within the given days."""
    steps = academic_steps(since=since, until=until).filter(to_status=OUTCOMES[outcome])
    return requests.filter(pk__in=steps.values("request_id"))


def decisions_read_by(user: User) -> QuerySet[CertificateRequest]:
    """Requests whose academic decisions the user may report on.

    Academic affairs every request referred to it, and the registry office the requests
    of its departments. Finance follows the requests, not academic affairs' work (F-080).
    """
    policy.require_decisions_reader(user)
    within = Q(pk__in=[])
    if policy.reads_registry_reports(user):
        scope = policy.registry_reports_scope(user)
        if scope is None:
            return CertificateRequest.objects.all()
        within = Q(enrollment__program__department_id__in=scope)
    if policy.can_review_eligibility(user):
        within |= Q(_referred_to_academic())
    return CertificateRequest.objects.filter(within)


def requests_for(user: User) -> QuerySet[CertificateRequest]:
    """Requests the user reads, the latest first, each with when it came into its status.

    Those of the departments whose student files the user reads, and for academic
    affairs every request ever referred to it, in any department.
    """
    reads_files = policy.can_read_student_files(user)
    academic = policy.can_review_eligibility(user)
    requests = (
        CertificateRequest.objects.select_related(
            "kind",
            "created_by",
            "enrollment__student",
            "enrollment__program__department",
            "fee_charge__term__year",
        )
        .prefetch_related("dues_reviews__reviewed_by")
        .annotate(waiting_since=_waiting_since())
        .order_by("-number")
    )
    within = Q(pk__in=[])
    if reads_files or not academic:
        # Refuses one who neither reads student files nor decides eligibility.
        scope = policy.student_files_scope(user)
        if scope is None:
            return requests
        within = Q(enrollment__program__department_id__in=scope)
    if academic:
        within |= Q(_referred_to_academic())
    return requests.filter(within)


def fee_permit(request: CertificateRequest) -> Permit | None:
    """The latest permit issued for a request's fee, in any status.

    None before the fee is asked for, and when credit paid it with no permit.
    """
    if request.fee_charge_id is None:
        return None
    return Permit.objects.filter(lines__charge_id=request.fee_charge_id).order_by("-id").first()


def _requests_to_write(actor: User) -> QuerySet[CertificateRequest]:
    scope = policy.student_files_scope(actor, write=True)
    requests = CertificateRequest.objects.all()
    if scope is not None:
        requests = requests.filter(enrollment__program__department_id__in=scope)
    return requests


def _locked(actor: User, request_id: int) -> CertificateRequest:
    request = (
        _requests_to_write(actor)
        .select_for_update(of=("self",))
        .select_related("kind")
        .filter(pk=request_id)
        .first()
    )
    if request is None:
        raise InvalidState("CERTIFICATE_REQUEST_NOT_FOUND", "طلب الشهادة غير موجود أو خارج أقسامك.")
    return request


# Checking what will be printed.


def _one_line(text: str) -> str:
    return " ".join(text.split())


def _checked(wording: Wording, kind: CertificateKind) -> Wording:
    name_ar = _one_line(wording.name_ar)
    name_en = _one_line(wording.name_en)
    specialisation = _one_line(wording.specialisation)
    passport_no = "".join(wording.passport_no.split()).upper()
    for value, code, label, limit in (
        (name_ar, "NAME_AR", "الاسم بالعربية", NAME_LENGTH),
        (name_en, "NAME_EN", "الاسم بالإنجليزية", NAME_LENGTH),
        (specialisation, "SPECIALISATION", "التخصص", SPECIALISATION_LENGTH),
    ):
        if not value:
            raise InvalidInput(f"{code}_REQUIRED", f"اكتب {label} كما سيُطبع في الشهادة.")
        if len(value) > limit:
            raise InvalidInput(f"{code}_TOO_LONG", f"{label} {limit} حرفاً على الأكثر.", limit=limit)
    if kind.needs_passport:
        if not passport_no:
            raise InvalidInput(
                "PASSPORT_REQUIRED", f"«{kind.name}» تحتاج رقم الجواز كما سيُطبع فيها."
            )
        if len(passport_no) > PASSPORT_LENGTH:
            raise InvalidInput(
                "PASSPORT_TOO_LONG",
                f"رقم الجواز {PASSPORT_LENGTH} حرفاً على الأكثر.",
                limit=PASSPORT_LENGTH,
            )
    else:
        # A kind that prints no passport keeps none, so nothing unseen is stored.
        passport_no = ""
    return Wording(name_ar, name_en, specialisation, passport_no)


def _wording(request: CertificateRequest) -> dict[str, str]:
    return {
        "name_ar": request.name_ar,
        "name_en": request.name_en,
        "specialisation": request.specialisation,
        "passport_no": request.passport_no,
    }


def _usable_kind(kind_id: int) -> CertificateKind:
    kind = CertificateKind.objects.filter(pk=kind_id).first()
    if kind is None:
        raise InvalidState("CERTIFICATE_KIND_NOT_FOUND", "نوع الشهادة غير موجود.")
    if not kind.is_active:
        raise InvalidState(
            "CERTIFICATE_KIND_INACTIVE",
            f"نوع الشهادة «{kind.name}» موقوف الاستعمال. يعيده كبير المسجلين من أنواع الشهادات.",
        )
    return kind


def _refuse_running_twin(enrollment: Enrollment, kind: CertificateKind) -> None:
    twin = (
        CertificateRequest.objects.filter(enrollment=enrollment, kind=kind)
        .exclude(status__in=CertificateRequest.FINISHED)
        .first()
    )
    if twin is not None:
        raise Conflict(
            "CERTIFICATE_REQUEST_RUNNING",
            f"للطالب طلب «{kind.name}» جارٍ برقم {twin.number}.",
            request_id=twin.pk,
            number=twin.number,
        )


# Moving between states.


def _move(
    request: CertificateRequest,
    *,
    actor: User,
    to: str,
    office: str,
    reason: str = "",
    action: str,
    summary: str,
    data: dict[str, Any] | None = None,
    written: tuple[str, ...] = (),
) -> None:
    """The one place a request changes status: the step, the status and the audit together.

    `written` names the fields the command set on the request for this step; they
    are saved with the status, since the database holds the two in step.
    """
    before = request.status
    CertificateTransition.objects.create(
        request=request,
        from_status=before,
        to_status=to,
        office=office,
        actor=actor,
        reason=reason,
    )
    request.status = to
    request.save(update_fields=["status", *written])
    record(
        actor=actor,
        action=action,
        summary=summary,
        target=request,
        data={"from": before, "to": to, **(data or {})},
    )


def _refuse_state(request: CertificateRequest, allowed: tuple[str, ...], what: str) -> None:
    if request.status not in allowed:
        raise InvalidState(
            "CERTIFICATE_REQUEST_STATE",
            f"طلب الشهادة {request.number} {request.get_status_display()}، فلا {what}.",
            status=request.status,
        )


def _refuse_other_version(request: CertificateRequest, version: int) -> None:
    if request.version != version:
        raise Conflict(
            "CERTIFICATE_REQUEST_CHANGED",
            f"تغيّر طلب الشهادة {request.number} بعد أن فتحته: هو الآن في نسخته "
            f"{request.version}. راجعه من جديد.",
            version=request.version,
            status=request.status,
        )


# Commands.


@transaction.atomic
def submit_request(
    *, actor: User, enrollment_id: int, kind_id: int, wording: Wording, attempt_key: str
) -> CertificateRequest:
    """Open a request for a kind of certificate, with what will be printed on it."""
    scope = policy.student_files_scope(actor, write=True)
    attempt = attempts.claim(
        actor=actor,
        command=SUBMIT,
        key=attempt_key,
        payload={"enrollment_id": enrollment_id, "kind_id": kind_id, **asdict(wording)},
    )
    if attempt.replayed:
        replayed: CertificateRequest = attempt.result()
        return replayed
    enrollment = (
        students.enrollments_within(scope)
        .select_for_update(of=("self",))
        .filter(pk=enrollment_id)
        .first()
    )
    if enrollment is None:
        raise InvalidState("ENROLLMENT_NOT_FOUND", "الالتحاق غير موجود أو خارج أقسامك.")
    # A certificate says who the student is, and a file opened from a list does not yet.
    students.refuse_incomplete(enrollment.student)
    kind = _usable_kind(kind_id)
    checked = _checked(wording, kind)
    _refuse_running_twin(enrollment, kind)
    try:
        with transaction.atomic():
            request = CertificateRequest.objects.create(
                number=next_number(SUBMIT),
                enrollment=enrollment,
                kind=kind,
                created_by=actor,
                **asdict(checked),
            )
            CertificateTransition.objects.create(
                request=request,
                to_status=Status.SUBMITTED,
                office=Office.REGISTRY,
                actor=actor,
            )
    except IntegrityError:
        _refuse_running_twin(enrollment, kind)
        raise
    record(
        actor=actor,
        action=SUBMIT,
        summary=f"فتح طلب الشهادة {request.number}: «{kind.name}» للطالب {checked.name_ar}",
        target=request,
        data={"enrollment_id": enrollment.pk, "kind_id": kind.pk, **_wording(request)},
    )
    attempt.complete(request)
    return request


@transaction.atomic
def change_request(
    *, actor: User, request_id: int, version: int, wording: Wording, attempt_key: str
) -> CertificateRequest:
    """Correct what will be printed, while the request is with the registrar to prepare."""
    policy.student_files_scope(actor, write=True)
    attempt = attempts.claim(
        actor=actor,
        command=CHANGE,
        key=attempt_key,
        payload={"request_id": request_id, "version": version, **asdict(wording)},
    )
    if attempt.replayed:
        replayed: CertificateRequest = attempt.result()
        return replayed
    request = _locked(actor, request_id)
    _refuse_state(request, EDITABLE, "يُعدَّل ما سيُطبع فيه")
    _refuse_other_version(request, version)
    checked = _checked(wording, request.kind)
    before = _wording(request)
    for field, value in asdict(checked).items():
        setattr(request, field, value)
    after = _wording(request)
    if after == before:
        raise InvalidInput("NOTHING_TO_CHANGE", "لم يتغير شيء فيما سيُطبع.")
    request.version += 1
    request.save(update_fields=[*after, "version"])
    record(
        actor=actor,
        action=CHANGE,
        summary=f"عدّل ما سيُطبع في طلب الشهادة {request.number}",
        target=request,
        data={"version": request.version, "before": before, "after": after},
    )
    attempt.complete(request)
    return request


@transaction.atomic
def refer_to_finance(
    *, actor: User, request_id: int, version: int, attempt_key: str
) -> CertificateRequest:
    """Send the request to finance to check the student's dues, as it now reads.

    A request sent back to settle comes again the same way once the student has paid,
    and finance reviews it anew.
    """
    policy.student_files_scope(actor, write=True)
    attempt = attempts.claim(
        actor=actor,
        command=REFER_TO_FINANCE,
        key=attempt_key,
        payload={"request_id": request_id, "version": version},
    )
    if attempt.replayed:
        replayed: CertificateRequest = attempt.result()
        return replayed
    request = _locked(actor, request_id)
    _refuse_state(request, (Status.SUBMITTED, Status.SETTLEMENT), "يُحال إلى المالية")
    _refuse_other_version(request, version)
    again = request.status == Status.SETTLEMENT
    _move(
        request,
        actor=actor,
        to=Status.FINANCE_REVIEW,
        office=Office.REGISTRY,
        action=REFER_TO_FINANCE,
        summary=(
            f"أعاد طلب الشهادة {request.number} إلى المالية بعد السداد"
            if again
            else f"أحال طلب الشهادة {request.number} إلى المالية لخلو الطرف"
        ),
        data={"version": request.version},
    )
    attempt.complete(request)
    return request


@transaction.atomic
def cancel_request(
    *, actor: User, request_id: int, reason: str, attempt_key: str
) -> CertificateRequest:
    """Close a request that will not go on, with why. Not once its fee is due or paid."""
    policy.student_files_scope(actor, write=True)
    reason = _one_line(reason)
    if not reason:
        raise InvalidInput("REASON_REQUIRED", "اكتب سبب إلغاء الطلب.")
    if len(reason) > REASON_LENGTH:
        raise InvalidInput(
            "REASON_TOO_LONG", f"السبب {REASON_LENGTH} حرف على الأكثر.", limit=REASON_LENGTH
        )
    attempt = attempts.claim(
        actor=actor,
        command=CANCEL,
        key=attempt_key,
        payload={"request_id": request_id, "reason": reason},
    )
    if attempt.replayed:
        replayed: CertificateRequest = attempt.result()
        return replayed
    request = _locked(actor, request_id)
    _refuse_state(request, CANCELLABLE, "يُلغى")
    request.cancel_reason = reason
    _move(
        request,
        actor=actor,
        to=Status.CANCELLED,
        office=Office.REGISTRY,
        reason=reason,
        action=CANCEL,
        summary=f"ألغى طلب الشهادة {request.number}: {reason}",
        data={"reason": reason},
        written=("cancel_reason",),
    )
    attempt.complete(request)
    return request


@transaction.atomic
def refer_to_academic(
    *, actor: User, request_id: int, version: int, attempt_key: str
) -> CertificateRequest:
    """Send a cleared request to academic affairs, or send it back once completed."""
    policy.student_files_scope(actor, write=True)
    attempt = attempts.claim(
        actor=actor,
        command=REFER_TO_ACADEMIC,
        key=attempt_key,
        payload={"request_id": request_id, "version": version},
    )
    if attempt.replayed:
        replayed: CertificateRequest = attempt.result()
        return replayed
    request = _locked(actor, request_id)
    _refuse_state(
        request, (Status.CLEARED, Status.RETURNED_TO_REGISTRAR), "يُحال إلى الشؤون العلمية"
    )
    _refuse_other_version(request, version)
    again = request.status == Status.RETURNED_TO_REGISTRAR
    _move(
        request,
        actor=actor,
        to=Status.ACADEMIC_REVIEW,
        office=Office.REGISTRY,
        action=REFER_TO_ACADEMIC,
        summary=(
            f"أعاد طلب الشهادة {request.number} إلى الشؤون العلمية بعد الاستكمال"
            if again
            else f"أحال طلب الشهادة {request.number} إلى الشؤون العلمية لقرار الأهلية"
        ),
        data={"version": request.version},
    )
    attempt.complete(request)
    return request


@transaction.atomic
def decide_eligibility(
    *, actor: User, request_id: int, outcome: str, reason: str, attempt_key: str
) -> CertificateRequest:
    """Academic affairs decides on a request referred to it, for this certificate in particular.

    Eligible, it goes back to the registrar to issue the fee permit. Not yet, it
    goes back with what is to be completed. Not eligible, it closes with why.
    """
    policy.require_eligibility_reviewer(actor)
    if outcome not in OUTCOMES:
        raise InvalidInput(
            "OUTCOME_UNKNOWN", "القرار مؤهل أو يحتاج استكمالاً أو غير مؤهل.", choices=list(OUTCOMES)
        )
    reason = _one_line(reason)
    if not reason and outcome != "eligible":
        raise InvalidInput(
            "REASON_REQUIRED",
            "اكتب المطلوب استكماله." if outcome == "incomplete" else "اكتب سبب عدم الأهلية.",
        )
    if len(reason) > REASON_LENGTH:
        raise InvalidInput(
            "REASON_TOO_LONG", f"السبب {REASON_LENGTH} حرف على الأكثر.", limit=REASON_LENGTH
        )
    attempt = attempts.claim(
        actor=actor,
        command=DECIDE,
        key=attempt_key,
        payload={"request_id": request_id, "outcome": outcome, "reason": reason},
    )
    if attempt.replayed:
        replayed: CertificateRequest = attempt.result()
        return replayed
    request = (
        CertificateRequest.objects.filter(_referred_to_academic())
        .select_for_update(of=("self",))
        .filter(pk=request_id)
        .first()
    )
    if request is None:
        raise InvalidState(
            "CERTIFICATE_REQUEST_NOT_FOUND", "طلب الشهادة غير موجود أو لم يُحَل إلى الشؤون العلمية."
        )
    _refuse_state(request, (Status.ACADEMIC_REVIEW,), "يُقرَّر فيه")
    to = OUTCOMES[outcome]
    summaries = {
        "eligible": f"أثبت أهلية طلب الشهادة {request.number}",
        "incomplete": f"أعاد طلب الشهادة {request.number} للاستكمال: {reason}",
        "ineligible": f"قرر عدم أهلية طلب الشهادة {request.number}: {reason}",
    }
    _move(
        request,
        actor=actor,
        to=to,
        office=Office.ACADEMIC,
        reason=reason,
        action=DECIDE,
        summary=summaries[outcome],
        data={"outcome": outcome, "reason": reason},
    )
    attempt.complete(request)
    return request


def _locked_for_finance(actor: User, request_id: int) -> CertificateRequest:
    scope = policy.collection_scope(actor)
    requests = CertificateRequest.objects.all()
    if scope is not None:
        requests = requests.filter(enrollment__program__department_id__in=scope)
    request = (
        requests.select_for_update(of=("self",))
        .select_related("enrollment")
        .filter(pk=request_id)
        .first()
    )
    if request is None:
        raise InvalidState("CERTIFICATE_REQUEST_NOT_FOUND", "طلب الشهادة غير موجود أو خارج أقسامك.")
    return request


@transaction.atomic
def review_dues(*, actor: User, request_id: int, attempt_key: str) -> CertificateRequest:
    """Finance reads what the student still owes: nothing clears the request, anything sends
    it back to the registrar to settle in full. There is no waiver."""
    policy.collection_scope(actor)
    attempt = attempts.claim(
        actor=actor, command=REVIEW_DUES, key=attempt_key, payload={"request_id": request_id}
    )
    if attempt.replayed:
        replayed: CertificateRequest = attempt.result()
        return replayed
    request = _locked_for_finance(actor, request_id)
    _refuse_state(request, (Status.FINANCE_REVIEW,), "تُراجع مستحقاته")
    enrollment = request.enrollment
    owed = fees.owed(enrollment)
    currency = enrollment.currency_id
    outcome = DuesReview.Outcome.CLEARED if owed == 0 else DuesReview.Outcome.SETTLEMENT
    DuesReview.objects.create(
        request=request, outcome=outcome, owed=owed, currency_id=currency, reviewed_by=actor
    )
    cleared = outcome == DuesReview.Outcome.CLEARED
    _move(
        request,
        actor=actor,
        to=Status.CLEARED if cleared else Status.SETTLEMENT,
        office=Office.FINANCE,
        reason="" if cleared else f"عليه {owed} {currency}",
        action=REVIEW_DUES,
        summary=(
            f"خلو طرف لطلب الشهادة {request.number}"
            if cleared
            else f"طلب الشهادة {request.number}: على الطالب {owed} {currency}"
        ),
        data={"outcome": outcome, "owed": str(owed), "currency": currency},
    )
    attempt.complete(request)
    return request


@transaction.atomic
def issue_fee_permit(
    *,
    actor: User,
    request_id: int,
    expires_on: date,
    attempt_key: str,
    term_id: int | None = None,
) -> CertificateRequest:
    """The registrar asks for the certificate's fee once academic affairs found it eligible.

    The fee is raised on the term the registrar names, in an open year, at that
    year's fee for the kind, and the request waits on finance to confirm it was
    paid. Credit that covers the whole fee pays it, with no permit. A permit for
    it that was cancelled is issued again for the same charge, from the same state.
    """
    policy.student_files_scope(actor, write=True)
    attempt = attempts.claim(
        actor=actor,
        command=ISSUE_FEE_PERMIT,
        key=attempt_key,
        payload={
            "request_id": request_id,
            "term_id": term_id,
            "expires_on": expires_on.isoformat(),
        },
    )
    if attempt.replayed:
        replayed: CertificateRequest = attempt.result()
        return replayed
    request = _locked(actor, request_id)
    _refuse_state(request, (Status.ELIGIBLE, Status.FEE_DUE), "يصدر له إذن رسوم")
    first = request.status == Status.ELIGIBLE
    if first and term_id is None:
        raise InvalidInput("TERM_REQUIRED", "اختر الفصل الذي تُرفع عليه رسوم الشهادة.")
    fee = permits.issue_certificate_permit(
        actor=actor,
        enrollment_id=request.enrollment_id,
        kind=request.kind,
        expires_on=expires_on,
        request_number=request.number,
        term_id=term_id if first else None,
        charge_id=None if first else request.fee_charge_id,
    )
    if first:
        # The status and the charge are written together: the database holds them in step.
        request.fee_charge = fee.charge
        number = None if fee.permit is None else fee.permit.number
        _move(
            request,
            actor=actor,
            to=Status.FEE_DUE,
            office=Office.REGISTRY,
            action=ISSUE_FEE_PERMIT,
            summary=(
                f"سدّد رسوم طلب الشهادة {request.number} من رصيد الطالب"
                if number is None
                else f"أصدر إذن رسوم طلب الشهادة {request.number} برقم {number}"
            ),
            data={
                "charge_id": fee.charge.pk,
                "permit_number": number,
                "total": str(fee.charge.net),
                "currency": fee.charge.currency_id,
            },
            written=("fee_charge",),
        )
    attempt.complete(request)
    return request


@transaction.atomic
def confirm_fee(*, actor: User, request_id: int, attempt_key: str) -> CertificateRequest:
    """Finance confirms the certificate's fee was paid in full, and it is ready to print."""
    policy.collection_scope(actor)
    attempt = attempts.claim(
        actor=actor, command=CONFIRM_FEE, key=attempt_key, payload={"request_id": request_id}
    )
    if attempt.replayed:
        replayed: CertificateRequest = attempt.result()
        return replayed
    request = _locked_for_finance(actor, request_id)
    _refuse_state(request, (Status.FEE_DUE,), "يُؤكَّد سداد رسومه")
    # The database keeps a charge on every request whose fee is due.
    charge = Charge.objects.select_for_update(of=("self",)).get(certificate_request=request)
    if charge.remaining > 0:
        raise InvalidState(
            "FEE_NOT_PAID",
            f"بقي من رسوم طلب الشهادة {request.number} {charge.remaining} {charge.currency_id}."
            " تُحصَّل بإذنها أولاً.",
            remaining=str(charge.remaining),
            currency=charge.currency_id,
        )
    _move(
        request,
        actor=actor,
        to=Status.READY_TO_PRINT,
        office=Office.FINANCE,
        action=CONFIRM_FEE,
        summary=f"أكّد سداد رسوم طلب الشهادة {request.number}، فهو جاهز للطباعة",
        data={"charge_id": charge.pk, "total": str(charge.net), "currency": charge.currency_id},
    )
    attempt.complete(request)
    return request


def _ready_on(request: CertificateRequest) -> date:
    """The day finance confirmed the fee: nothing is printed before it."""
    # The tracking always ends at the request's status, so the step is there.
    step = CertificateTransition.objects.filter(
        request=request, to_status=Status.READY_TO_PRINT
    ).latest("id")
    return timezone.localdate(step.at)


def _refuse_future(day: date, what: str) -> None:
    if day > timezone.localdate():
        raise InvalidInput("DATE_IN_FUTURE", f"{what} لا يكون بعد اليوم.")


@transaction.atomic
def record_print(
    *, actor: User, request_id: int, printed_on: date, note: str, attempt_key: str
) -> CertificateRequest:
    """The registrar records that the certificate was printed outside, on which day.

    Only once its fee was confirmed paid, and on a day from then to today. What is
    recorded is kept as written.
    """
    policy.student_files_scope(actor, write=True)
    note = _one_line(note)
    if len(note) > PRINT_NOTE_LENGTH:
        raise InvalidInput(
            "NOTE_TOO_LONG",
            f"الملاحظة {PRINT_NOTE_LENGTH} حرف على الأكثر.",
            limit=PRINT_NOTE_LENGTH,
        )
    _refuse_future(printed_on, "تاريخ الطباعة")
    attempt = attempts.claim(
        actor=actor,
        command=RECORD_PRINT,
        key=attempt_key,
        payload={"request_id": request_id, "printed_on": printed_on.isoformat(), "note": note},
    )
    if attempt.replayed:
        replayed: CertificateRequest = attempt.result()
        return replayed
    request = _locked(actor, request_id)
    _refuse_state(request, (Status.READY_TO_PRINT,), "تُوثَّق طباعته")
    ready = _ready_on(request)
    if printed_on < ready:
        raise InvalidInput(
            "PRINTED_BEFORE_READY",
            f"تأكد سداد رسوم الطلب في {ready.isoformat()}، فلا يُطبع قبله.",
            ready_on=ready.isoformat(),
        )
    request.printed_on = printed_on
    request.print_note = note
    _move(
        request,
        actor=actor,
        to=Status.PRINTED,
        office=Office.REGISTRY,
        action=RECORD_PRINT,
        summary=f"وثّق طباعة طلب الشهادة {request.number} في {printed_on.isoformat()}",
        data={"printed_on": printed_on.isoformat(), "note": note},
        written=("printed_on", "print_note"),
    )
    attempt.complete(request)
    return request


@transaction.atomic
def record_delivery(
    *, actor: User, request_id: int, delivered_on: date, received_by: str, attempt_key: str
) -> CertificateRequest:
    """The registrar records who received the printed certificate, and on which day.

    The request is then delivered, and finished: nothing on it changes again.
    """
    policy.student_files_scope(actor, write=True)
    received_by = _one_line(received_by)
    if not received_by:
        raise InvalidInput("RECEIVER_REQUIRED", "اكتب اسم من استلم الشهادة.")
    if len(received_by) > NAME_LENGTH:
        raise InvalidInput(
            "RECEIVER_TOO_LONG", f"الاسم {NAME_LENGTH} حرفاً على الأكثر.", limit=NAME_LENGTH
        )
    _refuse_future(delivered_on, "تاريخ التسليم")
    attempt = attempts.claim(
        actor=actor,
        command=DELIVER,
        key=attempt_key,
        payload={
            "request_id": request_id,
            "delivered_on": delivered_on.isoformat(),
            "received_by": received_by,
        },
    )
    if attempt.replayed:
        replayed: CertificateRequest = attempt.result()
        return replayed
    request = _locked(actor, request_id)
    _refuse_state(request, (Status.PRINTED,), "تُسلَّم")
    # The database holds a day on every printed request.
    if request.printed_on is not None and delivered_on < request.printed_on:
        raise InvalidInput(
            "DELIVERED_BEFORE_PRINTED",
            f"طُبعت الشهادة في {request.printed_on.isoformat()}، فلا تُسلَّم قبله.",
            printed_on=request.printed_on.isoformat(),
        )
    request.delivered_on = delivered_on
    request.received_by = received_by
    _move(
        request,
        actor=actor,
        to=Status.DELIVERED,
        office=Office.REGISTRY,
        action=DELIVER,
        summary=(
            f"سلّم طلب الشهادة {request.number} إلى {received_by} في {delivered_on.isoformat()}"
        ),
        data={"delivered_on": delivered_on.isoformat(), "received_by": received_by},
        written=("delivered_on", "received_by"),
    )
    attempt.complete(request)
    return request
