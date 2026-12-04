"""Academic affairs decides whether a cleared student is eligible for this certificate.

The plan (§7): "after clearance the registrar refers the request to academic
affairs. Eligibility for this certificate in particular is confirmed, or what is
to be completed is stated. The decision returns to the registrar." Academic
affairs reads the requests referred to it and the academic data they need; the
details of the student's account stay with those who keep it.
"""

from decimal import Decimal
from typing import Any

import pytest

from apps.audit.models import AuditEvent
from apps.certificates import services
from apps.certificates.models import CertificateRequest, CertificateTransition
from apps.certificates.tests.test_dues import ba_accountant, owing, pay, review  # noqa: F401
from apps.certificates.tests.test_requests import (
    REQUESTS,
    WORDING,
    db_refuses,
    key,
    refused,
    steps,
    submit,
)
from apps.college.models import CertificateKind, Term
from apps.fees import services as fees
from apps.fees.tests.conftest import fee, first_term, second_term  # noqa: F401 - fixtures shared
from apps.identity.models import User
from apps.kernel.errors import Conflict, InvalidInput, InvalidState, NotAllowed
from apps.students.models import Enrollment
from conftest import ClientFor

Status = CertificateRequest.Status


def cleared_for(
    registrar: User, finance: User, enrollment: Enrollment, kind: CertificateKind
) -> CertificateRequest:
    request = submit(registrar, enrollment, kind)
    services.refer_to_finance(actor=registrar, request_id=request.pk, version=1, attempt_key=key())
    return review(finance, request)


def refer(actor: User, request: CertificateRequest, **changes: Any) -> CertificateRequest:
    values: dict[str, Any] = {"request_id": request.pk, "version": 1, "attempt_key": key()}
    return services.refer_to_academic(actor=actor, **{**values, **changes})


def decide(
    actor: User, request: CertificateRequest, outcome: str = "eligible", **changes: Any
) -> CertificateRequest:
    values: dict[str, Any] = {
        "request_id": request.pk,
        "outcome": outcome,
        "reason": "",
        "attempt_key": key(),
    }
    return services.decide_eligibility(actor=actor, **{**values, **changes})


@pytest.fixture
def cleared(
    registrar: User, accountant: User, enrollment: Enrollment, transcript: CertificateKind
) -> CertificateRequest:
    return cleared_for(registrar, accountant, enrollment, transcript)


@pytest.fixture
def with_academic(registrar: User, cleared: CertificateRequest) -> CertificateRequest:
    return refer(registrar, cleared)


# Referring.


@pytest.mark.django_db
def test_the_registrar_refers_a_cleared_request_to_academic_affairs(
    registrar: User, cleared: CertificateRequest
) -> None:
    referred = refer(registrar, cleared)

    assert referred.status == Status.ACADEMIC_REVIEW
    assert services.WAITS_ON[referred.status] == "academic"
    assert steps(referred)[-1] == (Status.CLEARED, Status.ACADEMIC_REVIEW, "registry", "")
    event = AuditEvent.objects.get(action=services.REFER_TO_ACADEMIC)
    assert event.summary == f"أحال طلب الشهادة {cleared.number} إلى الشؤون العلمية لقرار الأهلية"
    assert event.data == {"from": Status.CLEARED, "to": Status.ACADEMIC_REVIEW, "version": 1}


@pytest.mark.django_db
def test_only_a_cleared_request_is_referred(
    registrar: User, enrollment: Enrollment, transcript: CertificateKind
) -> None:
    request = submit(registrar, enrollment, transcript)

    error = refused(InvalidState, lambda: refer(registrar, request))

    assert (error.code, error.state) == ("CERTIFICATE_REQUEST_STATE", {"status": Status.SUBMITTED})


@pytest.mark.django_db
def test_a_referral_names_the_version_the_registrar_saw(
    registrar: User, cleared: CertificateRequest
) -> None:
    error = refused(Conflict, lambda: refer(registrar, cleared, version=2))

    assert error.code == "CERTIFICATE_REQUEST_CHANGED"
    assert CertificateRequest.objects.get().status == Status.CLEARED


@pytest.mark.django_db
def test_only_the_registry_of_the_students_department_refers(
    ba_registrar: User, accountant: User, academic: User, cleared: CertificateRequest
) -> None:
    outside = refused(InvalidState, lambda: refer(ba_registrar, cleared))
    by_finance = refused(NotAllowed, lambda: refer(accountant, cleared))
    by_academic = refused(NotAllowed, lambda: refer(academic, cleared))

    assert outside.code == "CERTIFICATE_REQUEST_NOT_FOUND"
    assert (by_finance.code, by_academic.code) == ("ROLE_REQUIRED", "ROLE_REQUIRED")
    assert CertificateRequest.objects.get().status == Status.CLEARED


@pytest.mark.django_db
def test_sent_again_with_its_key_a_referral_is_written_once(
    registrar: User, cleared: CertificateRequest
) -> None:
    attempt = key()

    first = refer(registrar, cleared, attempt_key=attempt)
    again = refer(registrar, cleared, attempt_key=attempt)

    assert again == first
    assert CertificateTransition.objects.filter(to_status=Status.ACADEMIC_REVIEW).count() == 1


# Deciding.


@pytest.mark.django_db
def test_eligible_it_goes_back_to_the_registrar_for_the_fee(
    academic: User, with_academic: CertificateRequest
) -> None:
    decided = decide(academic, with_academic, reason="  أكمل   متطلبات التخرج ")

    assert decided.status == Status.ELIGIBLE
    assert services.WAITS_ON[decided.status] == "registry"
    assert steps(decided)[-1] == (
        Status.ACADEMIC_REVIEW,
        Status.ELIGIBLE,
        "academic",
        "أكمل متطلبات التخرج",
    )
    assert CertificateTransition.objects.last().actor == academic  # type: ignore[union-attr]
    event = AuditEvent.objects.get(action=services.DECIDE)
    assert event.summary == f"أثبت أهلية طلب الشهادة {with_academic.number}"
    assert event.data == {
        "from": Status.ACADEMIC_REVIEW,
        "to": Status.ELIGIBLE,
        "outcome": "eligible",
        "reason": "أكمل متطلبات التخرج",
    }


@pytest.mark.django_db
def test_eligible_needs_no_reason(academic: User, with_academic: CertificateRequest) -> None:
    assert decide(academic, with_academic).status == Status.ELIGIBLE


@pytest.mark.django_db
def test_to_complete_it_goes_back_with_what_is_missing_and_returns_once_completed(
    registrar: User, academic: User, with_academic: CertificateRequest
) -> None:
    returned = decide(academic, with_academic, "incomplete", reason="ينقصه كشف الفصل الأخير")
    corrected = services.change_request(
        actor=registrar,
        request_id=returned.pk,
        version=1,
        wording=services.Wording(
            name_ar=WORDING.name_ar,
            name_en="Ahmed Ibrahim Moustafa",
            specialisation=WORDING.specialisation,
            passport_no=WORDING.passport_no,
        ),
        attempt_key=key(),
    )
    stale = refused(Conflict, lambda: refer(registrar, returned, version=1))
    again = refer(registrar, returned, version=2)

    assert returned.status == Status.RETURNED_TO_REGISTRAR
    assert services.WAITS_ON[Status.RETURNED_TO_REGISTRAR] == "registry"
    assert corrected.version == 2
    assert stale.code == "CERTIFICATE_REQUEST_CHANGED"
    assert again.status == Status.ACADEMIC_REVIEW
    assert [step[1] for step in steps(again)][-3:] == [
        Status.ACADEMIC_REVIEW,
        Status.RETURNED_TO_REGISTRAR,
        Status.ACADEMIC_REVIEW,
    ]
    assert steps(again)[-2][3] == "ينقصه كشف الفصل الأخير"
    referral = AuditEvent.objects.filter(action=services.REFER_TO_ACADEMIC).latest("id")
    assert referral.summary == (
        f"أعاد طلب الشهادة {returned.number} إلى الشؤون العلمية بعد الاستكمال"
    )
    decision = AuditEvent.objects.get(action=services.DECIDE)
    assert decision.summary == (
        f"أعاد طلب الشهادة {returned.number} للاستكمال: ينقصه كشف الفصل الأخير"
    )


@pytest.mark.django_db
def test_not_eligible_it_closes_with_why(academic: User, with_academic: CertificateRequest) -> None:
    closed = decide(academic, with_academic, "ineligible", reason="لم يستوفِ ساعات البرنامج")

    assert closed.status == Status.CLOSED_INELIGIBLE
    assert services.WAITS_ON[closed.status] is None
    assert steps(closed)[-1][3] == "لم يستوفِ ساعات البرنامج"
    assert AuditEvent.objects.get(action=services.DECIDE).summary == (
        f"قرر عدم أهلية طلب الشهادة {with_academic.number}: لم يستوفِ ساعات البرنامج"
    )
    # Closed, the table keeps it as it was left.
    assert db_refuses(
        lambda: CertificateRequest.objects.filter(pk=closed.pk).update(name_en="Changed")
    )


@pytest.mark.django_db
@pytest.mark.parametrize(
    ("outcome", "reason", "code"),
    [
        ("incomplete", "   ", "REASON_REQUIRED"),
        ("ineligible", "", "REASON_REQUIRED"),
        ("eligible", "س" * 501, "REASON_TOO_LONG"),
        ("waived", "", "OUTCOME_UNKNOWN"),
    ],
)
def test_a_decision_without_what_it_needs_is_refused(
    academic: User, with_academic: CertificateRequest, outcome: str, reason: str, code: str
) -> None:
    error = refused(InvalidInput, lambda: decide(academic, with_academic, outcome, reason=reason))

    assert error.code == code
    assert CertificateRequest.objects.get().status == Status.ACADEMIC_REVIEW


@pytest.mark.django_db
def test_a_request_is_decided_once_and_only_when_with_academic_affairs(
    registrar: User, academic: User, cleared: CertificateRequest
) -> None:
    unseen = refused(InvalidState, lambda: decide(academic, cleared))
    refer(registrar, cleared)
    decide(academic, cleared)
    twice = refused(InvalidState, lambda: decide(academic, cleared))

    assert unseen.code == "CERTIFICATE_REQUEST_NOT_FOUND"
    assert (twice.code, twice.state) == ("CERTIFICATE_REQUEST_STATE", {"status": Status.ELIGIBLE})


@pytest.mark.django_db
@pytest.mark.parametrize("who", ["registrar", "chief", "accountant", "finance_manager"])
def test_only_academic_affairs_decides(
    who: str, with_academic: CertificateRequest, request: pytest.FixtureRequest
) -> None:
    actor: User = request.getfixturevalue(who)

    error = refused(NotAllowed, lambda: decide(actor, with_academic))

    assert error.code == "ROLE_REQUIRED"
    assert CertificateRequest.objects.get().status == Status.ACADEMIC_REVIEW


@pytest.mark.django_db
def test_sent_again_with_its_key_a_decision_is_written_once(
    academic: User, with_academic: CertificateRequest
) -> None:
    attempt = key()

    first = decide(academic, with_academic, attempt_key=attempt)
    again = decide(academic, with_academic, attempt_key=attempt)

    assert again == first
    assert AuditEvent.objects.filter(action=services.DECIDE).count() == 1


# What academic affairs reads.


@pytest.mark.django_db
def test_academic_affairs_reads_what_was_referred_in_every_department_and_nothing_else(
    registrar: User,
    ba_registrar: User,
    accountant: User,
    finance_manager: User,
    academic: User,
    enrollment: Enrollment,
    ba_enrollment: Enrollment,
    transcript: CertificateKind,
    graduation: CertificateKind,
) -> None:
    it = refer(registrar, cleared_for(registrar, accountant, enrollment, transcript))
    ba = refer(ba_registrar, cleared_for(ba_registrar, finance_manager, ba_enrollment, transcript))
    cleared_only = cleared_for(registrar, accountant, enrollment, graduation)
    decide(academic, it)

    assert set(services.requests_for(academic)) == {it, ba}
    assert cleared_only not in services.requests_for(academic)


@pytest.mark.django_db
def test_academic_affairs_reads_the_students_terms_but_not_what_was_owed(
    client_for: ClientFor,
    registrar: User,
    accountant: User,
    academic: User,
    enrollment: Enrollment,
    transcript: CertificateKind,
    first_term: Term,  # noqa: F811
    second_term: Term,  # noqa: F811
    owing: Decimal,  # noqa: F811
) -> None:
    fees.register_for_term(
        actor=registrar, enrollment_id=enrollment.pk, term_id=second_term.pk, semester_no=2
    )
    request = submit(registrar, enrollment, transcript)
    fees_owed_before = fees.owed(enrollment)
    services.refer_to_finance(actor=registrar, request_id=request.pk, version=1, attempt_key=key())
    review(accountant, request)
    pay(enrollment)
    services.refer_to_finance(actor=registrar, request_id=request.pk, version=1, attempt_key=key())
    review(accountant, request)
    refer(registrar, request)

    seen_by_academic = client_for(academic).get(f"{REQUESTS}{request.pk}/").json()
    seen_by_registry = client_for(registrar).get(f"{REQUESTS}{request.pk}/").json()
    listed = client_for(academic).get(REQUESTS).json()["results"][0]

    settling = next(s for s in seen_by_academic["transitions"] if s["to_status"] == "settlement")
    assert settling["reason"] == ""
    assert (seen_by_academic["dues"]["owed"], seen_by_academic["dues"]["currency"]) == (None, None)
    assert (listed["dues"]["owed"], listed["dues"]["outcome"]) == (None, "cleared")
    in_registry = next(s for s in seen_by_registry["transitions"] if s["to_status"] == "settlement")
    assert in_registry["reason"] == f"عليه {fees_owed_before} {enrollment.currency_id}"
    assert seen_by_registry["dues"]["owed"] == "0.00"
    assert seen_by_academic["registrations"][0] == {
        "year": first_term.year.name,
        "half": 1,
        "half_label": first_term.get_half_display(),
        "semester_no": 1,
        "level_no": 1,
        "kind": "regular",
        "kind_label": "عادي",
        "academic_decision": "approved",
        "academic_decision_label": "معتمد",
    }
    assert [(t["half"], t["semester_no"]) for t in seen_by_academic["registrations"]] == [
        (1, 1),
        (2, 2),
    ]
    assert seen_by_academic["admin_status"] == "active"


# Over HTTP.


@pytest.mark.django_db
def test_over_http_the_referral_and_the_decision(
    client_for: ClientFor, registrar: User, academic: User, cleared: CertificateRequest
) -> None:
    url = f"{REQUESTS}{cleared.pk}/"

    referred = client_for(registrar).post(
        f"{url}refer-to-academic/", {"version": 1, "attempt_key": key()}, format="json"
    )
    decided = client_for(academic).post(
        f"{url}decide/",
        {"outcome": "incomplete", "reason": "ينقصه كشف", "attempt_key": key()},
        format="json",
    )

    assert referred.status_code == 200, referred.content
    assert referred.json()["waits_on"] == "academic"
    assert decided.status_code == 200, decided.content
    assert (decided.json()["status"], decided.json()["waits_on"]) == (
        "returned_to_registrar",
        "registry",
    )


@pytest.mark.django_db
def test_over_http_a_role_with_no_part_in_a_command_is_answered_403(
    client_for: ClientFor,
    registrar: User,
    academic: User,
    with_academic: CertificateRequest,
    enrollment: Enrollment,
    graduation: CertificateKind,
) -> None:
    url = f"{REQUESTS}{with_academic.pk}/"
    # One academic affairs does not read: refused for the role, not as missing.
    unseen = submit(registrar, enrollment, graduation)

    by_registrar = client_for(registrar).post(
        f"{url}decide/", {"outcome": "eligible", "attempt_key": key()}, format="json"
    )
    academic_client = client_for(academic)
    cancel = academic_client.post(
        f"{url}cancel/", {"reason": "لا", "attempt_key": key()}, format="json"
    )
    dues = academic_client.post(f"{url}review-dues/", {"attempt_key": key()}, format="json")
    cancel_unseen = academic_client.post(
        f"{REQUESTS}{unseen.pk}/cancel/", {"reason": "لا", "attempt_key": key()}, format="json"
    )
    read_unseen = academic_client.get(f"{REQUESTS}{unseen.pk}/")

    assert (by_registrar.status_code, cancel.status_code, dues.status_code) == (403, 403, 403)
    assert (cancel_unseen.status_code, read_unseen.status_code) == (403, 404)
    assert CertificateRequest.objects.get(pk=with_academic.pk).status == Status.ACADEMIC_REVIEW
    assert CertificateRequest.objects.get(pk=unseen.pk).status == Status.SUBMITTED
