"""The certificate's fee: the registrar asks for it, finance confirms it was paid.

The plan (§7): "the decision returns to the registrar, who then issues the
certificate fee permit. Finance confirms the collection, and the status 'ready
to print' appears." Built on the recorded assumptions (system design §15): the
registrar names the term the fee is raised on, in an open year, at that year's
fee for the kind; the fee is asked for in full, and credit pays it only when it
covers all of it, as for the withdrawal fee.
"""

from datetime import timedelta
from decimal import Decimal
from typing import Any

import pytest

from apps.audit.models import AuditEvent
from apps.certificates import services
from apps.certificates.models import CertificateRequest
from apps.certificates.tests.test_academic import cleared_for, decide, refer
from apps.certificates.tests.test_dues import ba_accountant  # noqa: F401 - fixture shared
from apps.certificates.tests.test_requests import REQUESTS, db_refuses, key, refused, steps
from apps.college import services as college
from apps.college.models import AcademicYear, CertificateKind, FeeType, Term
from apps.college.tests.closing import close_directly
from apps.fees import services as fees
from apps.fees.models import Charge
from apps.fees.tests.conftest import dollar_enrollment, fee, first_term  # noqa: F401
from apps.identity.models import User
from apps.kernel.errors import Conflict, InvalidInput, InvalidState, NotAllowed
from apps.payments.tests.conftest import box, collect, permit  # noqa: F401 - fixtures shared
from apps.payments.tests.paying import pay
from apps.payments.tests.test_student_credit import move, moved_to, share  # noqa: F401
from apps.permits import services as permits
from apps.permits.models import Permit
from apps.permits.tests.conftest import next_week, registered  # noqa: F401
from apps.students.models import Enrollment
from apps.treasury.models import CashSession
from apps.treasury.tests.conftest import keeper, open_today  # noqa: F401 - fixtures shared
from conftest import ClientFor

Status = CertificateRequest.Status
D = Decimal
FEE = {"SDG": D("40000.00"), "USD": D("40.00")}


def priced(chief: User, year: AcademicYear, kind: CertificateKind, **amounts: Decimal) -> None:
    college.set_certificate_fee(
        actor=chief,
        year_id=year.pk,
        certificate_kind_id=kind.pk,
        amounts={**FEE, **amounts},
    )


def eligible_for(
    registrar: User, finance: User, academic: User, enrollment: Enrollment, kind: CertificateKind
) -> CertificateRequest:
    request = cleared_for(registrar, finance, enrollment, kind)
    refer(registrar, request)
    return decide(academic, request)


def ask_fee(actor: User, request: CertificateRequest, **changes: Any) -> CertificateRequest:
    values: dict[str, Any] = {
        "request_id": request.pk,
        "expires_on": next_week(),
        "attempt_key": key(),
    }
    return services.issue_fee_permit(actor=actor, **{**values, **changes})


def confirm(actor: User, request: CertificateRequest, **changes: Any) -> CertificateRequest:
    values: dict[str, Any] = {"request_id": request.pk, "attempt_key": key()}
    return services.confirm_fee(actor=actor, **{**values, **changes})


def fee_permit(request: CertificateRequest) -> Permit:
    found = services.fee_permit(CertificateRequest.objects.get(pk=request.pk))
    assert found is not None
    return found


@pytest.fixture
def eligible(
    chief: User,
    registrar: User,
    accountant: User,
    academic: User,
    enrollment: Enrollment,
    year: AcademicYear,
    transcript: CertificateKind,
) -> CertificateRequest:
    priced(chief, year, transcript)
    return eligible_for(registrar, accountant, academic, enrollment, transcript)


@pytest.fixture
def term(year: AcademicYear) -> Term:
    return year.terms.get(half=Term.Half.SECOND)


@pytest.fixture
def fee_due(registrar: User, eligible: CertificateRequest, term: Term) -> CertificateRequest:
    return ask_fee(registrar, eligible, term_id=term.pk)


# Asking for the fee.


@pytest.mark.django_db
def test_an_eligible_request_is_asked_its_fee_and_waits_on_finance(
    registrar: User, enrollment: Enrollment, eligible: CertificateRequest, term: Term
) -> None:
    asked = ask_fee(registrar, eligible, term_id=term.pk)

    charge = asked.fee_charge
    assert charge is not None
    assert (charge.fee_type, charge.term, charge.net, charge.paid, charge.currency_id) == (
        FeeType.CERTIFICATE,
        term,
        D("40000.00"),
        D("0.00"),
        "SDG",
    )
    issued_permit = fee_permit(asked)
    assert (issued_permit.kind, issued_permit.total, issued_permit.status, issued_permit.year) == (
        Permit.Kind.CERTIFICATE,
        D("40000.00"),
        Permit.Status.ISSUED,
        term.year,
    )
    assert list(issued_permit.lines.values_list("charge_id", flat=True)) == [charge.pk]
    assert asked.status == Status.FEE_DUE
    assert services.WAITS_ON[asked.status] == "finance"
    assert steps(asked)[-1] == (Status.ELIGIBLE, Status.FEE_DUE, "registry", "")
    moved = AuditEvent.objects.get(action=services.ISSUE_FEE_PERMIT)
    assert moved.summary == (
        f"أصدر إذن رسوم طلب الشهادة {asked.number} برقم {issued_permit.number}"
    )
    assert moved.data["permit_number"] == issued_permit.number
    issued = AuditEvent.objects.get(action=permits.ISSUE_CERTIFICATE)
    assert f"عن «كشف درجات» بطلب الشهادة {asked.number}" in issued.summary
    assert fees.owed(enrollment) == D("40000.00")


@pytest.mark.django_db
def test_the_fee_is_the_one_of_the_terms_year_in_the_students_currency(
    chief: User,
    registrar: User,
    accountant: User,
    academic: User,
    dollar_enrollment: Enrollment,  # noqa: F811
    year: AcademicYear,
    transcript: CertificateKind,
    term: Term,
) -> None:
    priced(chief, year, transcript, USD=D("25.00"))
    request = eligible_for(registrar, accountant, academic, dollar_enrollment, transcript)

    asked = ask_fee(registrar, request, term_id=term.pk)

    assert (fee_permit(asked).total, fee_permit(asked).currency_id) == (D("25.00"), "USD")


@pytest.mark.django_db
def test_a_fee_not_set_for_the_kind_is_refused_and_nothing_is_raised(
    registrar: User,
    accountant: User,
    academic: User,
    enrollment: Enrollment,
    transcript: CertificateKind,
    term: Term,
) -> None:
    request = eligible_for(registrar, accountant, academic, enrollment, transcript)

    error = refused(InvalidState, lambda: ask_fee(registrar, request, term_id=term.pk))

    assert error.code == "CERTIFICATE_FEE_NOT_SET"
    assert CertificateRequest.objects.get().status == Status.ELIGIBLE
    assert not Charge.objects.filter(fee_type=FeeType.CERTIFICATE).exists()
    assert not Permit.objects.exists()


@pytest.mark.django_db
def test_the_first_permit_names_a_term_of_an_open_year(
    registrar: User, eligible: CertificateRequest, term: Term
) -> None:
    missing = refused(InvalidInput, lambda: ask_fee(registrar, eligible))
    unknown = refused(InvalidState, lambda: ask_fee(registrar, eligible, term_id=term.pk + 99))
    close_directly(term.year_id)
    closed = refused(InvalidState, lambda: ask_fee(registrar, eligible, term_id=term.pk))

    assert (missing.code, unknown.code, closed.code) == (
        "TERM_REQUIRED",
        "TERM_NOT_FOUND",
        "YEAR_CLOSED",
    )
    assert CertificateRequest.objects.get().status == Status.ELIGIBLE


@pytest.mark.django_db
def test_a_last_day_already_gone_is_refused(
    registrar: User, eligible: CertificateRequest, term: Term
) -> None:
    yesterday = next_week() - timedelta(days=8)

    error = refused(
        InvalidInput, lambda: ask_fee(registrar, eligible, term_id=term.pk, expires_on=yesterday)
    )

    assert error.code == "EXPIRY_IN_PAST"


@pytest.mark.django_db
def test_only_an_eligible_request_is_asked_its_fee(
    registrar: User,
    accountant: User,
    enrollment: Enrollment,
    transcript: CertificateKind,
    term: Term,
) -> None:
    cleared = cleared_for(registrar, accountant, enrollment, transcript)

    error = refused(InvalidState, lambda: ask_fee(registrar, cleared, term_id=term.pk))

    assert (error.code, error.state) == ("CERTIFICATE_REQUEST_STATE", {"status": Status.CLEARED})


@pytest.mark.django_db
def test_a_graduate_is_asked_the_fee_too(
    registrar: User, enrollment: Enrollment, eligible: CertificateRequest, term: Term
) -> None:
    Enrollment.objects.filter(pk=enrollment.pk).update(admin_status=Enrollment.Admin.GRADUATED)

    assert ask_fee(registrar, eligible, term_id=term.pk).status == Status.FEE_DUE


@pytest.mark.django_db
def test_a_permit_held_is_dealt_with_first(
    registrar: User, fee_due: CertificateRequest, term: Term
) -> None:
    error = refused(Conflict, lambda: ask_fee(registrar, fee_due))

    assert error.code == "PERMIT_OPEN"
    assert Permit.objects.count() == 1


@pytest.mark.django_db
def test_a_cancelled_permit_is_issued_again_for_the_same_charge(
    registrar: User, fee_due: CertificateRequest
) -> None:
    first = fee_permit(fee_due)
    permits.cancel_permit(actor=registrar, permit_id=first.pk, reason="أضاعه الطالب")
    transitions = len(steps(fee_due))

    again = ask_fee(registrar, fee_due)

    second = fee_permit(again)
    assert second.pk != first.pk
    assert (second.kind, second.total) == (Permit.Kind.CERTIFICATE, first.total)
    assert list(second.lines.values_list("charge_id", flat=True)) == [fee_due.fee_charge_id]
    assert Charge.objects.filter(fee_type=FeeType.CERTIFICATE).count() == 1
    assert again.status == Status.FEE_DUE
    assert len(steps(again)) == transitions


@pytest.mark.django_db
def test_replaced_the_permit_asks_for_the_same_fee_in_full(
    registrar: User, fee_due: CertificateRequest
) -> None:
    original = fee_permit(fee_due)

    def replace(**changes: Any) -> Permit:
        values: dict[str, Any] = {
            "permit_id": original.pk,
            "reason": "انتهت مدته",
            "expires_on": next_week() + timedelta(days=7),
            "attempt_key": key(),
        }
        return permits.replace_permit(actor=registrar, **{**values, **changes})

    smaller = refused(InvalidInput, lambda: replace(amount=D("100.00")))
    replacement = replace()

    assert smaller.code == "CERTIFICATE_FEE_IN_FULL"
    assert (replacement.kind, replacement.total, replacement.replaces) == (
        Permit.Kind.CERTIFICATE,
        original.total,
        original,
    )
    assert list(replacement.lines.values_list("charge_id", flat=True)) == [fee_due.fee_charge_id]
    assert fee_permit(fee_due) == replacement


@pytest.mark.django_db
def test_a_request_whose_fee_is_due_is_not_cancelled(
    registrar: User, fee_due: CertificateRequest
) -> None:
    error = refused(
        InvalidState,
        lambda: services.cancel_request(
            actor=registrar, request_id=fee_due.pk, reason="عدل عنه", attempt_key=key()
        ),
    )

    assert error.code == "CERTIFICATE_REQUEST_STATE"


@pytest.mark.django_db
def test_sent_again_with_its_key_one_charge_and_one_permit_are_written(
    registrar: User, eligible: CertificateRequest, term: Term
) -> None:
    first = ask_fee(registrar, eligible, term_id=term.pk, attempt_key="certificate-fee-0001")
    again = ask_fee(registrar, eligible, term_id=term.pk, attempt_key="certificate-fee-0001")

    assert again == first
    assert Charge.objects.filter(fee_type=FeeType.CERTIFICATE).count() == 1
    assert Permit.objects.count() == 1
    assert AuditEvent.objects.filter(action=services.ISSUE_FEE_PERMIT).count() == 1


@pytest.mark.django_db
def test_only_the_registry_of_the_students_department_asks_the_fee(
    ba_registrar: User,
    accountant: User,
    academic: User,
    eligible: CertificateRequest,
    term: Term,
) -> None:
    outside = refused(InvalidState, lambda: ask_fee(ba_registrar, eligible, term_id=term.pk))
    by_finance = refused(NotAllowed, lambda: ask_fee(accountant, eligible, term_id=term.pk))
    by_academic = refused(NotAllowed, lambda: ask_fee(academic, eligible, term_id=term.pk))

    assert outside.code == "CERTIFICATE_REQUEST_NOT_FOUND"
    assert (by_finance.code, by_academic.code) == ("ROLE_REQUIRED", "ROLE_REQUIRED")
    assert CertificateRequest.objects.get().status == Status.ELIGIBLE


# Credit.


@pytest.fixture
def with_credit(
    registrar: User,
    accountant: User,
    permit: Permit,  # noqa: F811
    registered: Enrollment,  # noqa: F811
    moved_to: Enrollment,  # noqa: F811
    first_term: Term,  # noqa: F811
    box: CashSession,  # noqa: F811
) -> Enrollment:
    """A student who owes nothing and holds 300 dollars of credit, moved from a paid term."""
    collect(accountant, permit)
    move(registrar, share(registered, first_term, FeeType.TUITION), moved_to)
    assert fees.credit_balance(moved_to) == D("300.00")
    return moved_to


@pytest.mark.django_db
def test_credit_that_covers_the_fee_pays_it_with_no_permit(
    chief: User,
    registrar: User,
    accountant: User,
    academic: User,
    with_credit: Enrollment,
    year: AcademicYear,
    transcript: CertificateKind,
    term: Term,
) -> None:
    priced(chief, year, transcript)
    request = eligible_for(registrar, accountant, academic, with_credit, transcript)

    asked = ask_fee(registrar, request, term_id=term.pk)

    assert services.fee_permit(asked) is None
    assert asked.fee_charge is not None
    assert asked.fee_charge.remaining == 0
    assert fees.credit_balance(with_credit) == D("260.00")
    assert asked.status == Status.FEE_DUE
    assert AuditEvent.objects.get(action=services.ISSUE_FEE_PERMIT).summary == (
        f"سدّد رسوم طلب الشهادة {asked.number} من رصيد الطالب"
    )
    assert confirm(accountant, asked).status == Status.READY_TO_PRINT


@pytest.mark.django_db
def test_credit_short_of_the_fee_is_left_and_the_permit_asks_for_it_all(
    chief: User,
    registrar: User,
    accountant: User,
    academic: User,
    with_credit: Enrollment,
    year: AcademicYear,
    transcript: CertificateKind,
    term: Term,
) -> None:
    priced(chief, year, transcript, USD=D("400.00"))
    request = eligible_for(registrar, accountant, academic, with_credit, transcript)

    asked = ask_fee(registrar, request, term_id=term.pk)

    assert fee_permit(asked).total == D("400.00")
    assert fees.credit_balance(with_credit) == D("300.00")


@pytest.mark.django_db
def test_replaced_with_credit_short_the_permit_still_asks_for_it_all(
    chief: User,
    registrar: User,
    accountant: User,
    academic: User,
    with_credit: Enrollment,
    year: AcademicYear,
    transcript: CertificateKind,
    term: Term,
) -> None:
    priced(chief, year, transcript, USD=D("400.00"))
    request = eligible_for(registrar, accountant, academic, with_credit, transcript)
    original = fee_permit(ask_fee(registrar, request, term_id=term.pk))

    replacement = permits.replace_permit(
        actor=registrar,
        permit_id=original.pk,
        reason="انتهت مدته",
        expires_on=next_week(),
        attempt_key=key(),
    )

    assert replacement.total == D("400.00")
    assert fees.credit_balance(with_credit) == D("300.00")


# Confirming it was paid.


@pytest.mark.django_db
def test_finance_confirms_the_fee_paid_and_it_is_ready_to_print(
    accountant: User,
    fee_due: CertificateRequest,
    box: CashSession,  # noqa: F811
) -> None:
    collect(accountant, fee_permit(fee_due))

    ready = confirm(accountant, fee_due)

    assert ready.status == Status.READY_TO_PRINT
    assert services.WAITS_ON[ready.status] == "registry"
    assert steps(ready)[-1] == (Status.FEE_DUE, Status.READY_TO_PRINT, "finance", "")
    event = AuditEvent.objects.get(action=services.CONFIRM_FEE)
    assert event.summary == f"أكّد سداد رسوم طلب الشهادة {ready.number}، فهو جاهز للطباعة"
    assert event.data["total"] == "40000.00"


@pytest.mark.django_db
def test_a_fee_not_paid_in_full_is_not_confirmed(
    accountant: User, fee_due: CertificateRequest
) -> None:
    due = Charge.objects.get(certificate_request=fee_due)
    pay(accountant, [due], due.net - 1)

    error = refused(InvalidState, lambda: confirm(accountant, fee_due))

    assert (error.code, error.state["remaining"]) == ("FEE_NOT_PAID", "1.00")
    assert CertificateRequest.objects.get().status == Status.FEE_DUE


@pytest.mark.django_db
def test_only_a_request_whose_fee_is_due_is_confirmed(
    accountant: User, eligible: CertificateRequest
) -> None:
    error = refused(InvalidState, lambda: confirm(accountant, eligible))

    assert (error.code, error.state) == ("CERTIFICATE_REQUEST_STATE", {"status": Status.ELIGIBLE})


@pytest.mark.django_db
def test_only_finance_of_the_students_department_confirms(
    registrar: User,
    academic: User,
    ba_accountant: User,  # noqa: F811
    finance_manager: User,
    fee_due: CertificateRequest,
) -> None:
    pay(finance_manager, Charge.objects.filter(certificate_request=fee_due))

    outside = refused(InvalidState, lambda: confirm(ba_accountant, fee_due))
    by_registry = refused(NotAllowed, lambda: confirm(registrar, fee_due))
    by_academic = refused(NotAllowed, lambda: confirm(academic, fee_due))

    assert outside.code == "CERTIFICATE_REQUEST_NOT_FOUND"
    assert (by_registry.code, by_academic.code) == ("ROLE_REQUIRED", "ROLE_REQUIRED")
    assert confirm(finance_manager, fee_due).status == Status.READY_TO_PRINT


@pytest.mark.django_db
def test_sent_again_with_its_key_a_confirmation_is_written_once(
    accountant: User, fee_due: CertificateRequest
) -> None:
    pay(accountant, Charge.objects.filter(certificate_request=fee_due))

    first = confirm(accountant, fee_due, attempt_key="certificate-confirm-0001")
    again = confirm(accountant, fee_due, attempt_key="certificate-confirm-0001")

    assert again == first
    assert AuditEvent.objects.filter(action=services.CONFIRM_FEE).count() == 1
    assert len(steps(first)) == len(steps(again))


# The table refuses these even when a command is bypassed.


@pytest.mark.django_db
def test_a_request_keeps_its_fee_and_holds_one_only_once_it_is_due(
    registrar: User, enrollment: Enrollment, fee_due: CertificateRequest, term: Term
) -> None:
    charge = fee_due.fee_charge
    assert charge is not None
    other = Charge.objects.create(
        enrollment=enrollment,
        term=term,
        fee_type=FeeType.CERTIFICATE,
        currency_id=charge.currency_id,
        original=charge.original,
        net=charge.net,
        created_by=registrar,
    )
    rows = CertificateRequest.objects.filter(pk=fee_due.pk)

    assert db_refuses(lambda: rows.update(fee_charge=other))
    assert db_refuses(lambda: rows.update(fee_charge=None))
    assert db_refuses(lambda: rows.update(status=Status.ELIGIBLE))
    assert not db_refuses(lambda: rows.update(fee_charge=charge))


@pytest.mark.django_db
def test_a_request_before_its_fee_holds_no_charge(
    registrar: User, enrollment: Enrollment, eligible: CertificateRequest, term: Term
) -> None:
    charge = Charge.objects.create(
        enrollment=enrollment,
        term=term,
        fee_type=FeeType.CERTIFICATE,
        currency_id="SDG",
        original=D("40000.00"),
        net=D("40000.00"),
        created_by=registrar,
    )

    assert db_refuses(
        lambda: CertificateRequest.objects.filter(pk=eligible.pk).update(fee_charge=charge)
    )


# Over HTTP.


@pytest.mark.django_db
@pytest.mark.usefixtures("box")
def test_over_http_the_fee_is_asked_shown_and_confirmed(
    client_for: ClientFor,
    registrar: User,
    accountant: User,
    academic: User,
    eligible: CertificateRequest,
    term: Term,
) -> None:
    asked = client_for(registrar).post(
        f"{REQUESTS}{eligible.pk}/fee-permit/",
        {"term_id": term.pk, "expires_on": str(next_week()), "attempt_key": key()},
        format="json",
    )
    collect(accountant, fee_permit(eligible))
    confirmed = client_for(accountant).post(
        f"{REQUESTS}{eligible.pk}/confirm-fee/", {"attempt_key": key()}, format="json"
    )
    seen_by_academic = client_for(academic).get(f"{REQUESTS}{eligible.pk}/").json()

    assert asked.status_code == 200, asked.content
    shown = asked.json()
    assert (shown["status"], shown["waits_on"]) == ("fee_due", "finance")
    fee_shown = shown["fee"]
    assert (fee_shown["total"], fee_shown["paid"], fee_shown["currency"]) == (
        "40000.00",
        "0.00",
        "SDG",
    )
    assert (fee_shown["permit_status"], fee_shown["term"]) == ("issued", str(term))
    assert fee_shown["permit_number"] == fee_permit(eligible).number
    assert confirmed.status_code == 200, confirmed.content
    assert confirmed.json()["status"] == "ready_to_print"
    # Academic affairs follows the request, but not what was paid.
    assert (
        seen_by_academic["fee"]["total"],
        seen_by_academic["fee"]["paid"],
        seen_by_academic["fee"]["currency"],
    ) == (None, None, None)


@pytest.mark.django_db
def test_over_http_a_request_before_its_fee_shows_none(
    client_for: ClientFor, registrar: User, eligible: CertificateRequest
) -> None:
    shown = client_for(registrar).get(f"{REQUESTS}{eligible.pk}/").json()

    assert shown["fee"] is None
