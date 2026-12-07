"""A certificate request at the registrar's desk: opened, corrected, sent to finance, cancelled."""

from dataclasses import replace
from decimal import Decimal
from typing import Any

import pytest
from django.db import IntegrityError, connection, transaction
from django.utils import timezone

from apps.audit.models import AuditEvent
from apps.certificates import services
from apps.certificates.models import CertificateRequest, CertificateTransition
from apps.college import services as college
from apps.college.models import CertificateKind, FeeType
from apps.fees.models import Charge
from apps.identity.models import User
from apps.kernel.errors import Conflict, DomainError, InvalidInput, InvalidState, NotAllowed
from apps.students.models import Enrollment
from conftest import ClientFor

Status = CertificateRequest.Status
REQUESTS = "/api/v1/certificates/requests/"
WORDING = services.Wording(
    name_ar="  أحمد   إبراهيم مصطفى ",
    name_en="Ahmed  Ibrahim Mustafa",
    specialisation=" تقانة   المعلومات ",
    passport_no="p 0123456",
)
_keys = {"n": 0}


def key() -> str:
    _keys["n"] += 1
    return f"certificate-attempt-{_keys['n']:04d}"


def refused(error: type[DomainError], call: Any) -> DomainError:
    with pytest.raises(error) as caught:
        call()
    return caught.value


def db_refuses(action: Any) -> bool:
    """True when the database refuses the action, checking deferred rules as if at commit."""
    try:
        with transaction.atomic():
            action()
            with connection.cursor() as cursor:
                cursor.execute("SET CONSTRAINTS ALL IMMEDIATE")
    except IntegrityError:
        return True
    return False


def settled() -> None:
    """Check now what earlier writes in this test left for commit, as a committed setup would."""
    with connection.cursor() as cursor:
        cursor.execute("SET CONSTRAINTS ALL IMMEDIATE")
        cursor.execute("SET CONSTRAINTS ALL DEFERRED")


def submit(
    actor: User, enrollment: Enrollment, kind: CertificateKind, **changes: Any
) -> CertificateRequest:
    values: dict[str, Any] = {
        "enrollment_id": enrollment.pk,
        "kind_id": kind.pk,
        "wording": WORDING,
        "attempt_key": key(),
    }
    return services.submit_request(actor=actor, **{**values, **changes})


def steps(request: CertificateRequest) -> list[tuple[str, str, str, str]]:
    return [
        (step.from_status, step.to_status, step.office, step.reason)
        for step in CertificateTransition.objects.filter(request=request).order_by("id")
    ]


# Opening a request.


@pytest.mark.django_db
def test_the_registrar_opens_a_request_with_what_will_be_printed(
    registrar: User, enrollment: Enrollment, transcript: CertificateKind
) -> None:
    request = submit(registrar, enrollment, transcript)

    assert (request.status, request.version, request.created_by) == (Status.SUBMITTED, 1, registrar)
    assert (request.name_ar, request.name_en, request.specialisation) == (
        "أحمد إبراهيم مصطفى",
        "Ahmed Ibrahim Mustafa",
        "تقانة المعلومات",
    )
    # A transcript prints no passport, so none is kept.
    assert request.passport_no == ""
    assert steps(request) == [("", Status.SUBMITTED, "registry", "")]
    assert CertificateTransition.objects.get(request=request).actor == registrar
    event = AuditEvent.objects.get(action=services.SUBMIT)
    assert (event.actor, event.object_id) == (registrar, str(request.pk))
    assert event.data == {
        "enrollment_id": enrollment.pk,
        "kind_id": transcript.pk,
        "name_ar": "أحمد إبراهيم مصطفى",
        "name_en": "Ahmed Ibrahim Mustafa",
        "specialisation": "تقانة المعلومات",
        "passport_no": "",
    }


@pytest.mark.django_db
def test_requests_are_numbered_in_order(
    registrar: User,
    enrollment: Enrollment,
    transcript: CertificateKind,
    graduation: CertificateKind,
) -> None:
    first = submit(registrar, enrollment, transcript)
    second = submit(registrar, enrollment, graduation)

    assert second.number == first.number + 1


@pytest.mark.django_db
def test_a_kind_printed_with_the_passport_needs_its_number(
    registrar: User, enrollment: Enrollment, graduation: CertificateKind
) -> None:
    missing = refused(
        InvalidInput,
        lambda: submit(
            registrar, enrollment, graduation, wording=replace(WORDING, passport_no=" ")
        ),
    )
    request = submit(registrar, enrollment, graduation)

    assert (missing.code, "شهادة تخرج" in missing.message) == ("PASSPORT_REQUIRED", True)
    assert request.passport_no == "P0123456"


@pytest.mark.django_db
@pytest.mark.parametrize(
    ("field", "value", "code"),
    [
        ("name_ar", "  ", "NAME_AR_REQUIRED"),
        ("name_ar", "ا" * 151, "NAME_AR_TOO_LONG"),
        ("name_en", "", "NAME_EN_REQUIRED"),
        ("name_en", "A" * 151, "NAME_EN_TOO_LONG"),
        ("specialisation", " ", "SPECIALISATION_REQUIRED"),
        ("specialisation", "ت" * 201, "SPECIALISATION_TOO_LONG"),
        ("passport_no", "P" * 41, "PASSPORT_TOO_LONG"),
    ],
)
def test_what_will_be_printed_is_written_and_of_reasonable_length(
    registrar: User,
    enrollment: Enrollment,
    graduation: CertificateKind,
    field: str,
    value: str,
    code: str,
) -> None:
    wording = replace(WORDING, **{field: value})

    error = refused(
        InvalidInput, lambda: submit(registrar, enrollment, graduation, wording=wording)
    )

    assert error.code == code
    assert not CertificateRequest.objects.exists()


@pytest.mark.django_db
def test_the_longest_wording_allowed_is_kept(
    registrar: User, enrollment: Enrollment, graduation: CertificateKind
) -> None:
    wording = services.Wording("ا" * 150, "A" * 150, "ت" * 200, "P" * 40)

    request = submit(registrar, enrollment, graduation, wording=wording)

    assert (len(request.name_ar), len(request.specialisation), len(request.passport_no)) == (
        150,
        200,
        40,
    )


@pytest.mark.django_db
def test_a_kind_out_of_use_or_unknown_takes_no_request(
    chief: User, registrar: User, enrollment: Enrollment, transcript: CertificateKind
) -> None:
    college.change_certificate_kind(actor=chief, kind_id=transcript.pk, is_active=False)

    stopped = refused(InvalidState, lambda: submit(registrar, enrollment, transcript))
    unknown = refused(
        InvalidState, lambda: submit(registrar, enrollment, transcript, kind_id=transcript.pk + 99)
    )

    assert (stopped.code, unknown.code) == (
        "CERTIFICATE_KIND_INACTIVE",
        "CERTIFICATE_KIND_NOT_FOUND",
    )
    assert not CertificateRequest.objects.exists()


@pytest.mark.django_db
def test_a_registrar_opens_requests_only_in_their_departments_and_the_chief_in_all(
    chief: User,
    registrar: User,
    ba_registrar: User,
    enrollment: Enrollment,
    ba_enrollment: Enrollment,
    transcript: CertificateKind,
) -> None:
    outside = refused(InvalidState, lambda: submit(ba_registrar, enrollment, transcript))
    missing = refused(
        InvalidState, lambda: submit(registrar, enrollment, transcript, enrollment_id=999_999)
    )
    by_chief = submit(chief, ba_enrollment, transcript)

    assert (outside.code, missing.code) == ("ENROLLMENT_NOT_FOUND", "ENROLLMENT_NOT_FOUND")
    assert list(CertificateRequest.objects.all()) == [by_chief]


@pytest.mark.django_db
@pytest.mark.parametrize("who", ["accountant", "finance_manager", "academic"])
def test_only_the_registry_opens_a_request(
    who: str, enrollment: Enrollment, transcript: CertificateKind, request: pytest.FixtureRequest
) -> None:
    actor: User = request.getfixturevalue(who)

    error = refused(NotAllowed, lambda: submit(actor, enrollment, transcript))

    assert error.code == "ROLE_REQUIRED"
    assert not CertificateRequest.objects.exists()


@pytest.mark.django_db
def test_one_running_request_for_each_kind_and_student(
    registrar: User,
    enrollment: Enrollment,
    transcript: CertificateKind,
    graduation: CertificateKind,
) -> None:
    first = submit(registrar, enrollment, transcript)

    twin = refused(Conflict, lambda: submit(registrar, enrollment, transcript))
    other_kind = submit(registrar, enrollment, graduation)
    services.cancel_request(
        actor=registrar, request_id=first.pk, reason="طلب الطالب", attempt_key=key()
    )
    again = submit(registrar, enrollment, transcript)

    assert (twin.code, twin.state) == (
        "CERTIFICATE_REQUEST_RUNNING",
        {"request_id": first.pk, "number": first.number},
    )
    assert other_kind.kind == graduation
    assert again.number > other_kind.number


@pytest.mark.django_db
def test_sent_again_with_its_key_a_request_is_opened_once(
    registrar: User, enrollment: Enrollment, transcript: CertificateKind
) -> None:
    attempt = key()
    first = submit(registrar, enrollment, transcript, attempt_key=attempt)

    again = submit(registrar, enrollment, transcript, attempt_key=attempt)
    reused = refused(
        Conflict,
        lambda: submit(
            registrar,
            enrollment,
            transcript,
            attempt_key=attempt,
            wording=replace(WORDING, name_en="Ahmed I. Mustafa"),
        ),
    )

    assert again == first
    assert reused.code == "ATTEMPT_KEY_REUSED"
    assert CertificateRequest.objects.count() == 1
    assert CertificateTransition.objects.count() == 1
    assert AuditEvent.objects.filter(action=services.SUBMIT).count() == 1


# Correcting what will be printed.


@pytest.mark.django_db
def test_the_registrar_corrects_the_wording_while_preparing_it(
    registrar: User, enrollment: Enrollment, graduation: CertificateKind
) -> None:
    request = submit(registrar, enrollment, graduation)
    corrected = replace(WORDING, name_en="Ahmed Ibrahim Moustafa", passport_no="P0123457")

    changed = services.change_request(
        actor=registrar, request_id=request.pk, version=1, wording=corrected, attempt_key=key()
    )

    assert (changed.version, changed.name_en, changed.passport_no) == (
        2,
        "Ahmed Ibrahim Moustafa",
        "P0123457",
    )
    assert steps(changed) == [("", Status.SUBMITTED, "registry", "")]
    event = AuditEvent.objects.get(action=services.CHANGE)
    assert event.data["version"] == 2
    assert event.data["before"]["name_en"] == "Ahmed Ibrahim Mustafa"
    assert event.data["after"]["name_en"] == "Ahmed Ibrahim Moustafa"


@pytest.mark.django_db
def test_sent_again_with_its_key_a_correction_is_made_once(
    registrar: User, enrollment: Enrollment, graduation: CertificateKind
) -> None:
    request = submit(registrar, enrollment, graduation)
    corrected = replace(WORDING, name_en="Ahmed Ibrahim Moustafa")
    attempt = key()

    def correct(wording: services.Wording) -> CertificateRequest:
        return services.change_request(
            actor=registrar, request_id=request.pk, version=1, wording=wording, attempt_key=attempt
        )

    first = correct(corrected)
    # The answer was lost on the way: the page still shows version 1 and sends it again.
    again = correct(corrected)
    reused = refused(Conflict, lambda: correct(replace(WORDING, name_en="Ahmad Mustafa")))

    assert again == first
    assert (again.version, again.name_en) == (2, "Ahmed Ibrahim Moustafa")
    assert reused.code == "ATTEMPT_KEY_REUSED"
    request.refresh_from_db()
    assert (request.version, request.name_en) == (2, "Ahmed Ibrahim Moustafa")
    assert AuditEvent.objects.filter(action=services.CHANGE).count() == 1


@pytest.mark.django_db
def test_a_correction_needs_the_version_shown_and_a_change(
    registrar: User, enrollment: Enrollment, transcript: CertificateKind
) -> None:
    request = submit(registrar, enrollment, transcript)

    stale = refused(
        Conflict,
        lambda: services.change_request(
            actor=registrar,
            request_id=request.pk,
            version=2,
            wording=replace(WORDING, name_en="Ahmed"),
            attempt_key=key(),
        ),
    )
    same = refused(
        InvalidInput,
        lambda: services.change_request(
            actor=registrar, request_id=request.pk, version=1, wording=WORDING, attempt_key=key()
        ),
    )

    assert (stale.code, stale.state) == (
        "CERTIFICATE_REQUEST_CHANGED",
        {"version": 1, "status": Status.SUBMITTED},
    )
    assert same.code == "NOTHING_TO_CHANGE"
    assert CertificateRequest.objects.get().version == 1


@pytest.mark.django_db
def test_once_with_finance_the_wording_no_longer_changes(
    registrar: User, enrollment: Enrollment, transcript: CertificateKind
) -> None:
    request = submit(registrar, enrollment, transcript)
    services.refer_to_finance(actor=registrar, request_id=request.pk, version=1, attempt_key=key())

    error = refused(
        InvalidState,
        lambda: services.change_request(
            actor=registrar,
            request_id=request.pk,
            version=1,
            wording=replace(WORDING, name_en="Ahmed"),
            attempt_key=key(),
        ),
    )

    assert (error.code, error.state) == (
        "CERTIFICATE_REQUEST_STATE",
        {"status": Status.FINANCE_REVIEW},
    )


@pytest.mark.django_db
def test_a_correction_outside_the_registrars_departments_finds_nothing(
    ba_registrar: User, registrar: User, enrollment: Enrollment, transcript: CertificateKind
) -> None:
    request = submit(registrar, enrollment, transcript)

    error = refused(
        InvalidState,
        lambda: services.change_request(
            actor=ba_registrar,
            request_id=request.pk,
            version=1,
            wording=replace(WORDING, name_en="Ahmed"),
            attempt_key=key(),
        ),
    )

    assert error.code == "CERTIFICATE_REQUEST_NOT_FOUND"


# Sending it to finance.


@pytest.mark.django_db
def test_the_registrar_sends_the_request_to_finance(
    registrar: User, enrollment: Enrollment, transcript: CertificateKind
) -> None:
    request = submit(registrar, enrollment, transcript)
    attempt = key()

    referred = services.refer_to_finance(
        actor=registrar, request_id=request.pk, version=1, attempt_key=attempt
    )
    again = services.refer_to_finance(
        actor=registrar, request_id=request.pk, version=1, attempt_key=attempt
    )

    assert again == referred
    assert referred.status == Status.FINANCE_REVIEW
    assert services.WAITS_ON[referred.status] == "finance"
    assert steps(referred) == [
        ("", Status.SUBMITTED, "registry", ""),
        (Status.SUBMITTED, Status.FINANCE_REVIEW, "registry", ""),
    ]
    event = AuditEvent.objects.get(action=services.REFER_TO_FINANCE)
    assert event.data == {"from": Status.SUBMITTED, "to": Status.FINANCE_REVIEW, "version": 1}


@pytest.mark.django_db
def test_a_request_is_sent_to_finance_once_and_as_shown(
    registrar: User, enrollment: Enrollment, transcript: CertificateKind
) -> None:
    request = submit(registrar, enrollment, transcript)

    stale = refused(
        Conflict,
        lambda: services.refer_to_finance(
            actor=registrar, request_id=request.pk, version=2, attempt_key=key()
        ),
    )
    services.refer_to_finance(actor=registrar, request_id=request.pk, version=1, attempt_key=key())
    twice = refused(
        InvalidState,
        lambda: services.refer_to_finance(
            actor=registrar, request_id=request.pk, version=1, attempt_key=key()
        ),
    )

    assert (stale.code, twice.code) == ("CERTIFICATE_REQUEST_CHANGED", "CERTIFICATE_REQUEST_STATE")
    assert CertificateTransition.objects.filter(request=request).count() == 2


@pytest.mark.django_db
@pytest.mark.parametrize("who", ["ba_registrar", "accountant"])
def test_only_the_registry_of_the_department_sends_it(
    who: str,
    registrar: User,
    enrollment: Enrollment,
    transcript: CertificateKind,
    request: pytest.FixtureRequest,
) -> None:
    actor: User = request.getfixturevalue(who)
    written = submit(registrar, enrollment, transcript)

    with pytest.raises(DomainError):
        services.refer_to_finance(actor=actor, request_id=written.pk, version=1, attempt_key=key())

    assert CertificateRequest.objects.get().status == Status.SUBMITTED


# Cancelling it.


@pytest.mark.django_db
def test_the_registrar_cancels_a_request_with_why(
    registrar: User, enrollment: Enrollment, transcript: CertificateKind
) -> None:
    request = submit(registrar, enrollment, transcript)
    services.refer_to_finance(actor=registrar, request_id=request.pk, version=1, attempt_key=key())

    cancelled = services.cancel_request(
        actor=registrar, request_id=request.pk, reason="  عدل   الطالب عن طلبه ", attempt_key=key()
    )

    assert (cancelled.status, cancelled.cancel_reason) == (Status.CANCELLED, "عدل الطالب عن طلبه")
    assert services.WAITS_ON[cancelled.status] is None
    assert steps(cancelled)[-1] == (
        Status.FINANCE_REVIEW,
        Status.CANCELLED,
        "registry",
        "عدل الطالب عن طلبه",
    )
    event = AuditEvent.objects.get(action=services.CANCEL)
    assert event.data == {
        "from": Status.FINANCE_REVIEW,
        "to": Status.CANCELLED,
        "reason": "عدل الطالب عن طلبه",
    }


@pytest.mark.django_db
def test_sent_again_with_its_key_a_request_is_cancelled_once(
    registrar: User, enrollment: Enrollment, transcript: CertificateKind
) -> None:
    request = submit(registrar, enrollment, transcript)
    attempt = key()

    def cancel(reason: str) -> CertificateRequest:
        return services.cancel_request(
            actor=registrar, request_id=request.pk, reason=reason, attempt_key=attempt
        )

    first = cancel("عدل الطالب عن طلبه")
    # A cancelled request is not cancelled again, yet the same attempt is answered as before.
    again = cancel("  عدل   الطالب عن طلبه ")
    reused = refused(Conflict, lambda: cancel("خطأ في النوع"))

    assert again == first
    assert (again.status, again.cancel_reason) == (Status.CANCELLED, "عدل الطالب عن طلبه")
    assert reused.code == "ATTEMPT_KEY_REUSED"
    assert steps(again) == [
        ("", Status.SUBMITTED, "registry", ""),
        (Status.SUBMITTED, Status.CANCELLED, "registry", "عدل الطالب عن طلبه"),
    ]
    assert AuditEvent.objects.filter(action=services.CANCEL).count() == 1


@pytest.mark.django_db
def test_a_cancel_needs_a_reason_and_a_running_request(
    registrar: User, enrollment: Enrollment, transcript: CertificateKind
) -> None:
    request = submit(registrar, enrollment, transcript)

    blank = refused(
        InvalidInput,
        lambda: services.cancel_request(
            actor=registrar, request_id=request.pk, reason="  ", attempt_key=key()
        ),
    )
    long = refused(
        InvalidInput,
        lambda: services.cancel_request(
            actor=registrar, request_id=request.pk, reason="س" * 501, attempt_key=key()
        ),
    )
    services.cancel_request(actor=registrar, request_id=request.pk, reason="خطأ", attempt_key=key())
    twice = refused(
        InvalidState,
        lambda: services.cancel_request(
            actor=registrar, request_id=request.pk, reason="مرة أخرى", attempt_key=key()
        ),
    )

    assert (blank.code, long.code, twice.code) == (
        "REASON_REQUIRED",
        "REASON_TOO_LONG",
        "CERTIFICATE_REQUEST_STATE",
    )
    assert CertificateTransition.objects.filter(request=request).count() == 2


@pytest.mark.django_db
def test_a_reader_outside_the_registry_is_refused_before_their_reason_is_read(
    registrar: User, accountant: User, enrollment: Enrollment, transcript: CertificateKind
) -> None:
    request = submit(registrar, enrollment, transcript)

    error = refused(
        NotAllowed,
        lambda: services.cancel_request(
            actor=accountant, request_id=request.pk, reason=" ", attempt_key=key()
        ),
    )

    assert error.code == "ROLE_REQUIRED"


@pytest.mark.django_db
def test_a_request_past_its_fee_is_not_cancelled(
    registrar: User, enrollment: Enrollment, transcript: CertificateKind
) -> None:
    request = submit(registrar, enrollment, transcript)
    for to in (Status.FINANCE_REVIEW, Status.CLEARED, Status.ACADEMIC_REVIEW, Status.ELIGIBLE):
        _step(request, registrar, to)
    # Once its fee is due the request holds the charge raised for it.
    request.fee_charge = Charge.objects.create(
        enrollment=enrollment,
        term=enrollment.admission_year.terms.get(half=1),
        fee_type=FeeType.CERTIFICATE,
        currency_id=enrollment.currency_id,
        original=Decimal("40.00"),
        net=Decimal("40.00"),
        created_by=registrar,
    )
    _step(request, registrar, Status.FEE_DUE)

    error = refused(
        InvalidState,
        lambda: services.cancel_request(
            actor=registrar, request_id=request.pk, reason="خطأ", attempt_key=key()
        ),
    )

    assert (error.code, error.state) == ("CERTIFICATE_REQUEST_STATE", {"status": Status.FEE_DUE})


def _step(request: CertificateRequest, actor: User, to: str) -> None:
    """A step the commands of later changes take, written directly for what follows it."""
    with transaction.atomic():
        CertificateTransition.objects.create(
            request=request,
            from_status=request.status,
            to_status=to,
            office="registry",
            actor=actor,
        )
        request.status = to
        request.save(update_fields=["status", "fee_charge"])


# Reading.


@pytest.mark.django_db
def test_each_reads_the_requests_of_their_departments(
    chief: User,
    registrar: User,
    ba_registrar: User,
    accountant: User,
    finance_manager: User,
    enrollment: Enrollment,
    ba_enrollment: Enrollment,
    transcript: CertificateKind,
) -> None:
    it_request = submit(registrar, enrollment, transcript)
    ba_request = submit(ba_registrar, ba_enrollment, transcript)

    assert list(services.requests_for(registrar)) == [it_request]
    assert list(services.requests_for(ba_registrar)) == [ba_request]
    assert list(services.requests_for(accountant)) == [it_request]
    assert list(services.requests_for(finance_manager)) == [ba_request, it_request]
    assert list(services.requests_for(chief)) == [ba_request, it_request]


@pytest.mark.django_db
def test_academic_affairs_reads_none_until_requests_are_sent_to_it(
    registrar: User, academic: User, enrollment: Enrollment, transcript: CertificateKind
) -> None:
    submit(registrar, enrollment, transcript)

    assert not services.requests_for(academic).exists()


# The tables refuse these even when a command is bypassed.


@pytest.mark.django_db
def test_a_request_is_never_removed_and_what_names_it_never_changes(
    registrar: User,
    chief: User,
    enrollment: Enrollment,
    ba_enrollment: Enrollment,
    transcript: CertificateKind,
    graduation: CertificateKind,
) -> None:
    request = submit(registrar, enrollment, transcript)
    rows = CertificateRequest.objects.filter(pk=request.pk)

    assert db_refuses(rows.delete)
    assert db_refuses(lambda: rows.update(number=request.number + 1))
    assert db_refuses(lambda: rows.update(enrollment=ba_enrollment))
    assert db_refuses(lambda: rows.update(kind=graduation))
    assert db_refuses(lambda: rows.update(created_by=chief))
    assert db_refuses(lambda: rows.update(created_at=timezone.now()))
    rows.update(version=3)
    assert db_refuses(lambda: rows.update(version=2))


@pytest.mark.django_db
def test_a_finished_request_is_not_touched_again(
    registrar: User, enrollment: Enrollment, transcript: CertificateKind
) -> None:
    request = submit(registrar, enrollment, transcript)
    services.cancel_request(actor=registrar, request_id=request.pk, reason="خطأ", attempt_key=key())
    rows = CertificateRequest.objects.filter(pk=request.pk)

    assert db_refuses(lambda: rows.update(name_en="Someone Else"))


@pytest.mark.django_db
def test_the_tracking_is_never_rewritten_and_each_step_follows_the_last(
    registrar: User, enrollment: Enrollment, transcript: CertificateKind
) -> None:
    request = submit(registrar, enrollment, transcript)
    steps_ = CertificateTransition.objects.filter(request=request)

    assert db_refuses(steps_.delete)
    assert db_refuses(lambda: steps_.update(reason="أعيدت كتابته"))

    def skip_a_step() -> None:
        CertificateTransition.objects.create(
            request=request,
            from_status=Status.FINANCE_REVIEW,
            to_status=Status.CLEARED,
            office="finance",
            actor=registrar,
        )
        CertificateRequest.objects.filter(pk=request.pk).update(status=Status.CLEARED)

    assert db_refuses(skip_a_step)


@pytest.mark.django_db
def test_no_status_changes_without_the_step_that_explains_it(
    registrar: User, enrollment: Enrollment, transcript: CertificateKind
) -> None:
    request = submit(registrar, enrollment, transcript)
    settled()
    rows = CertificateRequest.objects.filter(pk=request.pk)

    def step_only() -> None:
        CertificateTransition.objects.create(
            request=request,
            from_status=Status.SUBMITTED,
            to_status=Status.FINANCE_REVIEW,
            office="registry",
            actor=registrar,
        )

    assert db_refuses(lambda: rows.update(status=Status.FINANCE_REVIEW))
    assert db_refuses(step_only)
    assert not db_refuses(lambda: _step(request, registrar, Status.FINANCE_REVIEW))


@pytest.mark.django_db
def test_a_request_without_its_first_step_is_refused(
    registrar: User, enrollment: Enrollment, transcript: CertificateKind
) -> None:
    def bare(**changes: Any) -> CertificateRequest:
        return CertificateRequest.objects.create(
            number=1,
            enrollment=enrollment,
            kind=transcript,
            name_ar="أحمد",
            name_en="Ahmed",
            specialisation="تقانة",
            created_by=registrar,
            **changes,
        )

    def tracked(**changes: Any) -> None:
        request = bare(**changes)
        CertificateTransition.objects.create(
            request=request, to_status=Status.SUBMITTED, office="registry", actor=registrar
        )

    assert db_refuses(bare)
    assert db_refuses(lambda: tracked(version=0))
    assert not db_refuses(tracked)


@pytest.mark.django_db
def test_the_table_keeps_one_running_request_and_tidy_wording(
    registrar: User, enrollment: Enrollment, transcript: CertificateKind
) -> None:
    request = submit(registrar, enrollment, transcript)
    rows = CertificateRequest.objects.filter(pk=request.pk)

    def twin() -> None:
        twin = CertificateRequest.objects.create(
            number=request.number + 1,
            enrollment=enrollment,
            kind=transcript,
            name_ar="أحمد",
            name_en="Ahmed",
            specialisation="تقانة",
            created_by=registrar,
        )
        CertificateTransition.objects.create(
            request=twin, to_status=Status.SUBMITTED, office="registry", actor=registrar
        )

    assert db_refuses(twin)
    assert db_refuses(lambda: rows.update(name_ar=""))
    assert db_refuses(lambda: rows.update(name_en=" Ahmed"))
    assert db_refuses(lambda: rows.update(specialisation="تقانة "))
    assert db_refuses(lambda: rows.update(passport_no=" P1"))
    assert db_refuses(lambda: rows.update(cancel_reason="سبب بلا إلغاء"))
    assert db_refuses(lambda: rows.update(version=0))


@pytest.mark.django_db
def test_a_cancelled_request_carries_its_reason(
    registrar: User, enrollment: Enrollment, transcript: CertificateKind
) -> None:
    request = submit(registrar, enrollment, transcript)

    def cancel_without_why() -> None:
        CertificateTransition.objects.create(
            request=request,
            from_status=Status.SUBMITTED,
            to_status=Status.CANCELLED,
            office="registry",
            actor=registrar,
        )
        CertificateRequest.objects.filter(pk=request.pk).update(status=Status.CANCELLED)

    assert db_refuses(cancel_without_why)


# Over HTTP.


def body(**changes: Any) -> dict[str, Any]:
    values: dict[str, Any] = {
        "name_ar": "أحمد إبراهيم مصطفى",
        "name_en": "Ahmed Ibrahim Mustafa",
        "specialisation": "تقانة المعلومات",
        "passport_no": "",
        "attempt_key": key(),
    }
    return {**values, **changes}


@pytest.mark.django_db
def test_a_request_over_http(
    client_for: ClientFor, registrar: User, enrollment: Enrollment, transcript: CertificateKind
) -> None:
    client = client_for(registrar)

    opened = client.post(
        REQUESTS, body(enrollment=enrollment.pk, kind=transcript.pk), format="json"
    )
    url = f"{REQUESTS}{opened.json()['id']}/"
    changed = client.patch(url, body(version=1, name_en="Ahmed I. Mustafa"), format="json")
    referred = client.post(
        f"{url}refer-to-finance/", {"version": 2, "attempt_key": key()}, format="json"
    )
    listed = client.get(REQUESTS, {"status": Status.FINANCE_REVIEW})
    others = client.get(REQUESTS, {"status": Status.SUBMITTED})
    by_enrollment = client.get(REQUESTS, {"enrollment": enrollment.pk})

    assert opened.status_code == 201, opened.content
    shown = opened.json()
    assert (shown["status"], shown["status_label"], shown["waits_on"], shown["waits_on_label"]) == (
        "submitted",
        "قيد إعداد المسجل",
        "registry",
        "التسجيل",
    )
    assert (shown["kind_name"], shown["needs_passport"], shown["program"]) == (
        "كشف درجات",
        False,
        enrollment.program.name,
    )
    assert [step["to_status"] for step in shown["transitions"]] == ["submitted"]
    assert changed.status_code == 200, changed.content
    assert (changed.json()["version"], changed.json()["name_en"]) == (2, "Ahmed I. Mustafa")
    assert referred.status_code == 200, referred.content
    assert (referred.json()["waits_on"], referred.json()["waits_on_label"]) == (
        "finance",
        "المالية",
    )
    step = referred.json()["transitions"][-1]
    assert (step["from_label"], step["to_label"], step["office_label"], step["actor"]) == (
        "قيد إعداد المسجل",
        "بانتظار خلو الطرف",
        "التسجيل",
        registrar.full_name,
    )
    assert [row["id"] for row in listed.json()["results"]] == [shown["id"]]
    assert others.json()["results"] == []
    assert [row["number"] for row in by_enrollment.json()["results"]] == [shown["number"]]


@pytest.mark.django_db
def test_over_http_the_list_narrows_to_one_enrollment(
    client_for: ClientFor,
    chief: User,
    registrar: User,
    enrollment: Enrollment,
    ba_enrollment: Enrollment,
    transcript: CertificateKind,
) -> None:
    it_request = submit(registrar, enrollment, transcript)
    ba_request = submit(chief, ba_enrollment, transcript)
    client = client_for(chief)

    every = client.get(REQUESTS).json()["results"]
    one = client.get(REQUESTS, {"enrollment": ba_enrollment.pk}).json()["results"]

    assert [row["id"] for row in every] == [ba_request.pk, it_request.pk]
    assert [row["id"] for row in one] == [ba_request.pk]


@pytest.mark.django_db
def test_a_request_cancelled_over_http(
    client_for: ClientFor, registrar: User, enrollment: Enrollment, transcript: CertificateKind
) -> None:
    request = submit(registrar, enrollment, transcript)

    response = client_for(registrar).post(
        f"{REQUESTS}{request.pk}/cancel/", {"reason": "خطأ", "attempt_key": key()}, format="json"
    )

    assert response.status_code == 200, response.content
    assert (response.json()["status"], response.json()["cancel_reason"]) == ("cancelled", "خطأ")
    assert (response.json()["waits_on"], response.json()["waits_on_label"]) == ("", "")
    assert response.json()["transitions"][-1]["reason"] == "خطأ"


@pytest.mark.django_db
def test_over_http_another_departments_request_is_not_found(
    client_for: ClientFor,
    registrar: User,
    ba_registrar: User,
    enrollment: Enrollment,
    transcript: CertificateKind,
) -> None:
    request = submit(registrar, enrollment, transcript)
    client = client_for(ba_registrar)
    url = f"{REQUESTS}{request.pk}/"

    read = client.get(url)
    changed = client.patch(url, body(version=1, name_en="Ahmed"), format="json")
    referred = client.post(
        f"{url}refer-to-finance/", {"version": 1, "attempt_key": key()}, format="json"
    )
    cancelled = client.post(f"{url}cancel/", {"reason": "خطأ", "attempt_key": key()}, format="json")
    listed = client.get(REQUESTS)

    assert [r.status_code for r in (read, changed, referred, cancelled)] == [404, 404, 404, 404]
    assert listed.json()["results"] == []
    assert CertificateRequest.objects.get().status == Status.SUBMITTED


@pytest.mark.django_db
def test_over_http_a_reader_outside_the_registry_is_answered_403_when_writing(
    client_for: ClientFor,
    registrar: User,
    accountant: User,
    enrollment: Enrollment,
    transcript: CertificateKind,
) -> None:
    request = submit(registrar, enrollment, transcript)
    client = client_for(accountant)

    read = client.get(f"{REQUESTS}{request.pk}/")
    opened = client.post(
        REQUESTS, body(enrollment=enrollment.pk, kind=transcript.pk), format="json"
    )
    referred = client.post(
        f"{REQUESTS}{request.pk}/refer-to-finance/",
        {"version": 1, "attempt_key": key()},
        format="json",
    )

    assert read.status_code == 200
    assert (opened.status_code, referred.status_code) == (403, 403)
    assert CertificateRequest.objects.count() == 1


@pytest.mark.django_db
def test_over_http_academic_affairs_finds_nothing_not_yet_sent_to_it(
    client_for: ClientFor,
    registrar: User,
    academic: User,
    enrollment: Enrollment,
    transcript: CertificateKind,
) -> None:
    request = submit(registrar, enrollment, transcript)
    client = client_for(academic)

    listed = client.get(REQUESTS)
    one = client.get(f"{REQUESTS}{request.pk}/")

    assert (listed.status_code, listed.json()["results"]) == (200, [])
    assert one.status_code == 404
