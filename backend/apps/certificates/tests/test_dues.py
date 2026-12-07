"""Finance reviews a certificate request's dues: cleared when nothing is owed, sent to settle
in full otherwise, and reviewed again once the student has paid. No waiver."""

from decimal import Decimal
from typing import Any

import pytest

from apps.access.models import Role
from apps.audit.models import AuditEvent
from apps.certificates import services
from apps.certificates.models import CertificateRequest, CertificateTransition, DuesReview
from apps.certificates.tests.test_requests import (
    REQUESTS,
    db_refuses,
    key,
    refused,
    steps,
    submit,
)
from apps.college.models import CertificateKind, Department, Term
from apps.fees import services as fees
from apps.fees.models import Charge
from apps.fees.tests.conftest import fee, first_term  # noqa: F401 - fixtures shared
from apps.identity.models import User
from apps.kernel.errors import DomainError, InvalidState, NotAllowed
from apps.payments.tests import paying
from apps.payments.tests.conftest import box, collect  # noqa: F401 - fixtures shared
from apps.permits import services as permits
from apps.permits.tests.conftest import next_week
from apps.students.models import Enrollment
from apps.treasury.models import CashSession
from apps.treasury.tests.conftest import keeper, open_today  # noqa: F401 - fixtures shared
from conftest import Assign, ClientFor, MakeUser

Status = CertificateRequest.Status


@pytest.fixture
def ba_accountant(make_user: MakeUser, assign: Assign, business_department: Department) -> User:
    user = make_user("محاسب إدارة الأعمال")
    assign(user, Role.ACCOUNTANT, business_department)
    return user


@pytest.fixture
def referred(
    registrar: User, enrollment: Enrollment, transcript: CertificateKind
) -> CertificateRequest:
    request = submit(registrar, enrollment, transcript)
    return services.refer_to_finance(
        actor=registrar, request_id=request.pk, version=1, attempt_key=key()
    )


@pytest.fixture
def owing(registrar: User, enrollment: Enrollment, first_term: Term) -> Decimal:  # noqa: F811
    """The student registered in the first term and has paid nothing: returns what is owed."""
    fees.register_for_term(
        actor=registrar, enrollment_id=enrollment.pk, term_id=first_term.pk, semester_no=1
    )
    return fees.owed(enrollment)


def review(actor: User, request: CertificateRequest, **changes: Any) -> CertificateRequest:
    values: dict[str, Any] = {"request_id": request.pk, "attempt_key": key()}
    return services.review_dues(actor=actor, **{**values, **changes})


def pay(enrollment: Enrollment, amount: Decimal | None = None) -> None:
    """Pay charges as a receipt would: all that is left of them, or this much of the first."""
    charges = Charge.objects.filter(enrollment=enrollment).order_by("id")
    by = charges[0].created_by
    if amount is None:
        paying.pay(by, charges)
    else:
        paying.pay(by, [charges[0]], amount)


# Reviewing.


@pytest.mark.django_db
def test_nothing_owed_clears_the_request(
    accountant: User, enrollment: Enrollment, referred: CertificateRequest
) -> None:
    cleared = review(accountant, referred)

    assert cleared.status == Status.CLEARED
    assert services.WAITS_ON[cleared.status] == "registry"
    found = DuesReview.objects.get(request=referred)
    assert (found.outcome, found.owed, found.currency_id, found.reviewed_by) == (
        "cleared",
        Decimal("0.00"),
        enrollment.currency_id,
        accountant,
    )
    assert steps(cleared)[-1] == (Status.FINANCE_REVIEW, Status.CLEARED, "finance", "")
    assert CertificateTransition.objects.filter(request=referred).last().actor == accountant  # type: ignore[union-attr]
    event = AuditEvent.objects.get(action=services.REVIEW_DUES)
    assert event.data == {
        "from": Status.FINANCE_REVIEW,
        "to": Status.CLEARED,
        "outcome": "cleared",
        "owed": "0.00",
        "currency": enrollment.currency_id,
    }


@pytest.mark.django_db
def test_anything_owed_sends_it_back_to_settle_in_full(
    accountant: User, enrollment: Enrollment, referred: CertificateRequest, owing: Decimal
) -> None:
    sent_back = review(accountant, referred)

    assert owing > 0
    assert sent_back.status == Status.SETTLEMENT
    assert services.WAITS_ON[sent_back.status] == "registry"
    found = DuesReview.objects.get(request=referred)
    assert (found.outcome, found.owed) == ("settlement", owing)
    assert steps(sent_back)[-1] == (
        Status.FINANCE_REVIEW,
        Status.SETTLEMENT,
        "finance",
        f"عليه {owing} {enrollment.currency_id}",
    )


@pytest.mark.django_db
def test_once_paid_in_full_the_registrar_sends_it_again_and_it_clears(
    registrar: User,
    accountant: User,
    enrollment: Enrollment,
    referred: CertificateRequest,
    owing: Decimal,
) -> None:
    review(accountant, referred)
    pay(enrollment)

    again = services.refer_to_finance(
        actor=registrar, request_id=referred.pk, version=1, attempt_key=key()
    )
    cleared = review(accountant, referred)

    assert again.status == Status.FINANCE_REVIEW
    assert cleared.status == Status.CLEARED
    assert [step[1] for step in steps(cleared)] == [
        Status.SUBMITTED,
        Status.FINANCE_REVIEW,
        Status.SETTLEMENT,
        Status.FINANCE_REVIEW,
        Status.CLEARED,
    ]
    assert list(DuesReview.objects.order_by("id").values_list("outcome", "owed")) == [
        ("settlement", owing),
        ("cleared", Decimal("0.00")),
    ]
    referral = AuditEvent.objects.filter(action=services.REFER_TO_FINANCE).latest("id")
    assert referral.summary == f"أعاد طلب الشهادة {referred.number} إلى المالية بعد السداد"


@pytest.mark.django_db
def test_paid_in_part_it_is_sent_back_again_with_the_rest(
    registrar: User,
    accountant: User,
    enrollment: Enrollment,
    referred: CertificateRequest,
    owing: Decimal,
) -> None:
    review(accountant, referred)
    pay(enrollment, Decimal("1.00"))
    services.refer_to_finance(actor=registrar, request_id=referred.pk, version=1, attempt_key=key())

    sent_back = review(accountant, referred)

    assert sent_back.status == Status.SETTLEMENT
    assert DuesReview.objects.latest("id").owed == owing - Decimal("1.00")


@pytest.mark.django_db
def test_a_request_is_reviewed_only_when_with_finance(
    registrar: User, accountant: User, enrollment: Enrollment, transcript: CertificateKind
) -> None:
    request = submit(registrar, enrollment, transcript)

    early = refused(InvalidState, lambda: review(accountant, request))
    services.refer_to_finance(actor=registrar, request_id=request.pk, version=1, attempt_key=key())
    review(accountant, request)
    twice = refused(InvalidState, lambda: review(accountant, request))

    assert (early.code, early.state) == ("CERTIFICATE_REQUEST_STATE", {"status": Status.SUBMITTED})
    assert (twice.code, twice.state) == ("CERTIFICATE_REQUEST_STATE", {"status": Status.CLEARED})
    assert DuesReview.objects.count() == 1


@pytest.mark.django_db
def test_sent_again_with_its_key_a_review_is_written_once(
    accountant: User, referred: CertificateRequest
) -> None:
    attempt = key()

    first = review(accountant, referred, attempt_key=attempt)
    again = review(accountant, referred, attempt_key=attempt)

    assert again == first
    assert DuesReview.objects.count() == 1
    assert AuditEvent.objects.filter(action=services.REVIEW_DUES).count() == 1


@pytest.mark.django_db
def test_the_finance_manager_reviews_every_department(
    finance_manager: User, referred: CertificateRequest
) -> None:
    assert review(finance_manager, referred).status == Status.CLEARED


@pytest.mark.django_db
def test_an_accountant_of_another_department_finds_nothing(
    ba_accountant: User, referred: CertificateRequest
) -> None:
    error = refused(InvalidState, lambda: review(ba_accountant, referred))

    assert error.code == "CERTIFICATE_REQUEST_NOT_FOUND"
    assert not DuesReview.objects.exists()


@pytest.mark.django_db
@pytest.mark.parametrize("who", ["registrar", "chief", "academic"])
def test_the_registry_does_not_clear_its_own_requests(
    who: str, referred: CertificateRequest, request: pytest.FixtureRequest
) -> None:
    actor: User = request.getfixturevalue(who)

    error = refused(NotAllowed, lambda: review(actor, referred))

    assert error.code == "ROLE_REQUIRED"
    assert CertificateRequest.objects.get().status == Status.FINANCE_REVIEW


@pytest.mark.django_db
def test_finance_does_not_send_a_request_back_to_itself(
    accountant: User, referred: CertificateRequest, owing: Decimal
) -> None:
    review(accountant, referred)

    with pytest.raises(DomainError):
        services.refer_to_finance(
            actor=accountant, request_id=referred.pk, version=1, attempt_key=key()
        )


@pytest.mark.django_db
def test_the_whole_way_settled_with_a_permit_collected_then_cleared(
    registrar: User,
    accountant: User,
    enrollment: Enrollment,
    referred: CertificateRequest,
    owing: Decimal,
    box: CashSession,  # noqa: F811
) -> None:
    review(accountant, referred)
    permit = permits.issue_settlement_permit(
        actor=registrar, enrollment_id=enrollment.pk, expires_on=next_week(), attempt_key=key()
    )
    collect(accountant, permit, attempt_key=key())
    services.refer_to_finance(actor=registrar, request_id=referred.pk, version=1, attempt_key=key())

    cleared = review(accountant, referred)

    assert permit.total == owing
    assert cleared.status == Status.CLEARED
    assert fees.owed(enrollment) == 0


# The table refuses these even when a command is bypassed.


@pytest.mark.django_db
def test_a_review_is_never_rewritten_and_its_outcome_follows_what_was_owed(
    accountant: User, enrollment: Enrollment, referred: CertificateRequest
) -> None:
    review(accountant, referred)
    rows = DuesReview.objects.all()

    def write(**changes: Any) -> None:
        values: dict[str, Any] = {
            "request": referred,
            "outcome": "cleared",
            "owed": Decimal("0.00"),
            "currency_id": enrollment.currency_id,
            "reviewed_by": accountant,
        }
        DuesReview.objects.create(**{**values, **changes})

    assert db_refuses(rows.delete)
    assert db_refuses(lambda: rows.update(owed=Decimal("5.00"), outcome="settlement"))
    assert db_refuses(lambda: write(owed=Decimal("5.00")))
    assert db_refuses(lambda: write(outcome="settlement"))
    assert not db_refuses(lambda: write(outcome="settlement", owed=Decimal("5.00")))


# Over HTTP.


@pytest.mark.django_db
def test_a_review_over_http_shows_what_was_owed(
    client_for: ClientFor,
    accountant: User,
    enrollment: Enrollment,
    referred: CertificateRequest,
    owing: Decimal,
) -> None:
    client = client_for(accountant)
    before = client.get(f"{REQUESTS}{referred.pk}/").json()["dues"]

    response = client.post(
        f"{REQUESTS}{referred.pk}/review-dues/", {"attempt_key": key()}, format="json"
    )

    assert before is None
    assert response.status_code == 200, response.content
    shown = response.json()
    assert (shown["status"], shown["waits_on"]) == ("settlement", "registry")
    assert shown["dues"] == {
        "outcome": "settlement",
        "outcome_label": "عليه مستحقات",
        "owed": f"{owing:.2f}",
        "currency": enrollment.currency_id,
        "reviewed_by": accountant.full_name,
        "reviewed_at": shown["dues"]["reviewed_at"],
    }
    assert client.get(REQUESTS).json()["results"][0]["dues"]["owed"] == f"{owing:.2f}"


@pytest.mark.django_db
def test_over_http_the_registry_is_answered_403_and_another_department_404(
    client_for: ClientFor, registrar: User, ba_accountant: User, referred: CertificateRequest
) -> None:
    url = f"{REQUESTS}{referred.pk}/review-dues/"

    by_registrar = client_for(registrar).post(url, {"attempt_key": key()}, format="json")
    by_outsider = client_for(ba_accountant).post(url, {"attempt_key": key()}, format="json")

    assert (by_registrar.status_code, by_outsider.status_code) == (403, 404)
    assert not DuesReview.objects.exists()


@pytest.mark.django_db
def test_over_http_a_request_shows_its_latest_review(
    client_for: ClientFor,
    registrar: User,
    accountant: User,
    enrollment: Enrollment,
    referred: CertificateRequest,
    owing: Decimal,
) -> None:
    review(accountant, referred)
    pay(enrollment)
    services.refer_to_finance(actor=registrar, request_id=referred.pk, version=1, attempt_key=key())
    review(accountant, referred)

    shown = client_for(registrar).get(f"{REQUESTS}{referred.pk}/").json()

    assert (shown["dues"]["outcome"], shown["dues"]["owed"]) == ("cleared", "0.00")
