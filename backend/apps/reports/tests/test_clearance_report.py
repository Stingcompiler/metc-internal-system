"""Clearance and certificate fees (plan §7, finance): what finance found when it reviewed a
certificate request, nothing owed or something, and each certificate fee: still to be paid,
paid and not yet confirmed, and confirmed. By kind and in each currency apart, every number
opening the reviews or the requests it is made of."""

from datetime import datetime, timedelta
from decimal import Decimal
from typing import Any

import pytest
from django.db.models import F
from django.utils import timezone

from apps.certificates import services as certificates
from apps.certificates.models import CertificateRequest, CertificateTransition
from apps.certificates.tests.test_academic import cleared_for, decide, refer
from apps.certificates.tests.test_delivery import record_print
from apps.certificates.tests.test_dues import review
from apps.certificates.tests.test_fee import ask_fee, confirm, priced
from apps.certificates.tests.test_requests import key, submit
from apps.college import services as college
from apps.college.models import AcademicYear, CertificateKind, Program, Term
from apps.fees.models import Charge
from apps.identity.models import User
from apps.kernel.errors import NotAllowed
from apps.payments.tests.conftest import ba_accountant  # noqa: F401 - a fixture
from apps.reports import services
from apps.students.models import Enrollment
from apps.students.tests.conftest import admit
from conftest import ClientFor

D = Decimal
REPORT = "/api/v1/reports/clearance/"
REVIEWS = "/api/v1/reports/clearance/reviews/"
FEES = "/api/v1/reports/clearance/fees/"


def charge_of(request: CertificateRequest) -> Charge:
    return Charge.objects.get(certificate_request=request)


def eligible(
    registrar: User,
    finance: User,
    academic: User,
    enrollment: Enrollment,
    kind: CertificateKind,
    term: Term,
) -> CertificateRequest:
    """Cleared by finance, found eligible, and asked its fee."""
    request = cleared_for(registrar, finance, enrollment, kind)
    refer(registrar, request)
    decide(academic, request)
    return ask_fee(registrar, request, term_id=term.pk)


@pytest.fixture
def statement(chief: User) -> CertificateKind:
    return college.add_certificate_kind(actor=chief, name="إفادة")


@pytest.fixture
def requests(
    chief: User,
    registrar: User,
    finance_manager: User,
    academic: User,
    year: AcademicYear,
    program: Program,
    enrollment: Enrollment,
    dollar_enrollment: Enrollment,
    ba_enrollment: Enrollment,
    transcript: CertificateKind,
    statement: CertificateKind,
) -> dict[str, CertificateRequest]:
    """Today, six reviews and four transcript fees at each stage:

    - an IT student's fee in pounds, 15,000 of its 40,000 paid;
    - another IT student's fee in pounds, nothing of it paid;
    - a business student's fee in pounds, paid in full and not confirmed;
    - an IT student's fee in dollars, paid and confirmed, then a statement cleared for her;
    - and the first student, owing the transcript's fee, sent to settle for a statement.
    """
    priced(chief, year, transcript)
    term = year.terms.get(half=Term.Half.SECOND)
    unpaid = eligible(registrar, finance_manager, academic, enrollment, transcript, term)
    Charge.objects.filter(pk=charge_of(unpaid).pk).update(paid=D("15000.00"))
    another = admit(
        registrar,
        program,
        year,
        id_document_no="P5800001",
        name_ar="طالب الشهادة الثاني",
        name_en="Second Certificate Student",
    ).enrollments.get()
    second = eligible(registrar, finance_manager, academic, another, transcript, term)

    unconfirmed = eligible(chief, finance_manager, academic, ba_enrollment, transcript, term)
    Charge.objects.filter(pk=charge_of(unconfirmed).pk).update(paid=F("net"))

    confirmed = eligible(registrar, finance_manager, academic, dollar_enrollment, transcript, term)
    Charge.objects.filter(pk=charge_of(confirmed).pk).update(paid=F("net"))
    confirm(finance_manager, confirmed)
    dollar_statement = cleared_for(registrar, finance_manager, dollar_enrollment, statement)

    owing = submit(registrar, enrollment, statement)
    certificates.refer_to_finance(
        actor=registrar, request_id=owing.pk, version=1, attempt_key=key()
    )
    settlement = review(finance_manager, owing)
    return {
        "unpaid": unpaid,
        "second": second,
        "unconfirmed": unconfirmed,
        "confirmed": confirmed,
        "settlement": settlement,
        "dollar_statement": dollar_statement,
    }


def rows(found: list[services.ClearanceCount]) -> list[tuple[Any, ...]]:
    return [
        (
            row.kind_name,
            row.currency,
            row.cleared,
            row.settlement,
            row.owed,
            row.unpaid,
            row.remaining,
            row.unconfirmed,
            row.unconfirmed_amount,
            row.confirmed,
            row.confirmed_amount,
        )
        for row in found
    ]


@pytest.mark.django_db
def test_each_kind_counts_its_reviews_and_its_fees_at_each_stage_in_each_currency(
    finance_manager: User, requests: dict[str, CertificateRequest]
) -> None:
    today = timezone.localdate()
    found = services.clearance(finance_manager, since=today, until=today)

    # Each currency apart, its kinds by name.
    assert rows(found.rows) == [
        # A statement asked of the student who owes the transcript's 40,000 less 15,000.
        ("إفادة", "SDG", 0, 1, D("25000.00"), 0, D("0.00"), 0, D("0.00"), 0, D("0.00")),
        ("كشف درجات", "SDG", 3, 0, D("0.00"), 2, D("65000.00"), 1, D("40000.00"), 0, D("0.00")),
        ("إفادة", "USD", 1, 0, D("0.00"), 0, D("0.00"), 0, D("0.00"), 0, D("0.00")),
        ("كشف درجات", "USD", 1, 0, D("0.00"), 0, D("0.00"), 0, D("0.00"), 1, D("40.00")),
    ]
    assert rows(found.totals) == [
        ("", "SDG", 3, 1, D("25000.00"), 2, D("65000.00"), 1, D("40000.00"), 0, D("0.00")),
        ("", "USD", 2, 0, D("0.00"), 0, D("0.00"), 0, D("0.00"), 1, D("40.00")),
    ]


@pytest.mark.django_db
def test_the_days_narrow_the_reviews_and_the_confirmed_fees_not_what_waits_today(
    finance_manager: User, requests: dict[str, CertificateRequest]
) -> None:
    tomorrow = timezone.localdate() + timedelta(days=1)
    found = services.clearance(finance_manager, since=tomorrow, until=None)

    assert rows(found.rows) == [
        ("كشف درجات", "SDG", 0, 0, D("0.00"), 2, D("65000.00"), 1, D("40000.00"), 0, D("0.00")),
    ]
    yesterday = tomorrow - timedelta(days=2)
    earlier = services.clearance(finance_manager, since=None, until=yesterday)
    assert [(row.cleared, row.settlement, row.confirmed) for row in earlier.rows] == [(0, 0, 0)]
    # A fee confirmed today is no longer one to confirm.
    assert (
        services.clearance_fees(finance_manager, "unconfirmed", since=None, until=None).get()
        == requests["unconfirmed"]
    )


@pytest.mark.django_db
def test_an_accountant_counts_the_requests_of_their_departments(
    accountant: User,
    ba_accountant: User,  # noqa: F811
    registrar: User,
    requests: dict[str, CertificateRequest],
) -> None:
    today = timezone.localdate()
    theirs = services.clearance(accountant, since=today, until=today)
    assert [(row.kind_name, row.currency, row.cleared, row.unconfirmed) for row in theirs.rows] == [
        ("إفادة", "SDG", 0, 0),
        ("كشف درجات", "SDG", 2, 0),
        ("إفادة", "USD", 1, 0),
        ("كشف درجات", "USD", 1, 0),
    ]
    business = services.clearance(ba_accountant, since=today, until=today)
    assert [(row.kind_name, row.cleared, row.unconfirmed) for row in business.rows] == [
        ("كشف درجات", 1, 1)
    ]
    assert list(services.clearance_fees(ba_accountant, "unpaid", since=None, until=None)) == []
    with pytest.raises(NotAllowed):
        services.clearance(registrar, since=today, until=today)
    with pytest.raises(NotAllowed):
        services.clearance_reviews(registrar, since=today, until=today)
    with pytest.raises(NotAllowed):
        services.clearance_fees(registrar, "unpaid", since=today, until=today)


@pytest.mark.django_db
def test_the_department_narrows_the_report(
    finance_manager: User,
    ba_enrollment: Enrollment,
    requests: dict[str, CertificateRequest],
) -> None:
    today = timezone.localdate()
    department = ba_enrollment.program.department_id
    found = services.clearance(finance_manager, since=today, until=today, department_id=department)
    assert [(row.kind_name, row.cleared, row.unconfirmed) for row in found.rows] == [
        ("كشف درجات", 1, 1)
    ]


@pytest.mark.django_db
def test_the_report_and_what_is_behind_it_over_the_api(
    client_for: ClientFor,
    finance_manager: User,
    registrar: User,
    enrollment: Enrollment,
    ba_enrollment: Enrollment,
    transcript: CertificateKind,
    statement: CertificateKind,
    requests: dict[str, CertificateRequest],
) -> None:
    client = client_for(finance_manager)
    today = timezone.localdate().isoformat()
    body = client.get(REPORT).json()

    assert (body["since"], body["until"], body["department"]) == (today, today, None)
    assert body["rows"][1] == {
        "kind": transcript.pk,
        "kind_name": "كشف درجات",
        "currency": "SDG",
        "cleared": 3,
        "settlement": 0,
        "owed": "0.00",
        "unpaid": 2,
        "remaining": "65000.00",
        "unconfirmed": 1,
        "unconfirmed_amount": "40000.00",
        "confirmed": 0,
        "confirmed_amount": "0.00",
    }
    assert body["totals"][0]["kind"] == 0
    business = client.get(REPORT, {"department": ba_enrollment.program.department_id}).json()
    assert [(row["kind_name"], row["cleared"]) for row in business["rows"]] == [("كشف درجات", 1)]

    # The reviews behind the statement's settlement.
    settled = client.get(
        REVIEWS, {"kind": str(statement.pk), "outcome": "settlement", "currency": "SDG"}
    ).json()
    request = requests["settlement"]
    assert settled["count"] == 1
    row = settled["results"][0]
    assert row["request"] == {
        "id": request.pk,
        "number": request.number,
        "student": {
            "id": enrollment.student_id,
            "system_no": enrollment.student.system_no,
            "university_no": enrollment.student.university_no,
            "name_ar": enrollment.student.name_ar,
        },
        "department_name": enrollment.program.department.name,
        "kind_name": "إفادة",
    }
    assert (row["outcome"], row["outcome_label"], row["owed"], row["currency"]) == (
        "settlement",
        "عليه مستحقات",
        "25000.00",
        "SDG",
    )
    assert row["reviewed_by"] == finance_manager.full_name
    cleared = client.get(REVIEWS, {"outcome": "cleared"}).json()
    assert [one["request"]["id"] for one in cleared["results"]] == [
        requests["unpaid"].pk,
        requests["second"].pk,
        requests["unconfirmed"].pk,
        requests["confirmed"].pk,
        requests["dollar_statement"].pk,
    ]
    assert client.get(REVIEWS, {"currency": "USD"}).json()["count"] == 2
    assert client.get(REVIEWS, {"kind": transcript.pk}).json()["count"] == 4

    # The requests behind a fee, with what is left of it and since when it waits.
    unpaid = client.get(
        FEES, {"stage": "unpaid", "kind": str(transcript.pk), "currency": "SDG"}
    ).json()
    # The longest waiting first.
    assert [one["id"] for one in unpaid["results"]] == [
        requests["unpaid"].pk,
        requests["second"].pk,
    ]
    fee = unpaid["results"][0]
    assert (fee["id"], fee["currency"], fee["amount"], fee["remaining"]) == (
        requests["unpaid"].pk,
        "SDG",
        "40000.00",
        "25000.00",
    )
    asked = CertificateTransition.objects.get(
        request=requests["unpaid"], to_status=CertificateRequest.Status.FEE_DUE
    )
    assert datetime.fromisoformat(fee["since"]) == asked.at
    assert (
        client.get(FEES, {"stage": "unconfirmed", "kind": str(statement.pk)}).json()["count"] == 0
    )
    # Printed since, it is still dated by its confirmation.
    record_print(registrar, requests["confirmed"])
    confirmed = client.get(FEES, {"stage": "confirmed"}).json()
    assert [(one["id"], one["currency"], one["remaining"]) for one in confirmed["results"]] == [
        (requests["confirmed"].pk, "USD", "0.00")
    ]
    confirmed_at = CertificateTransition.objects.get(
        request=requests["confirmed"], to_status=CertificateRequest.Status.READY_TO_PRINT
    ).at
    assert datetime.fromisoformat(confirmed["results"][0]["since"]) == confirmed_at
    tomorrow = (timezone.localdate() + timedelta(days=1)).isoformat()
    assert client.get(FEES, {"stage": "confirmed", "from": tomorrow}).json()["count"] == 0
    assert client.get(FEES, {"stage": "unconfirmed", "currency": "USD"}).json()["count"] == 0
    refused = client.get(FEES, {"stage": "printed"})
    assert (refused.status_code, refused.json()["code"]) == (400, "INVALID_STAGE")
    assert client_for(registrar).get(REPORT).status_code == 403
    assert client_for(registrar).get(REVIEWS).status_code == 403
    assert client_for(registrar).get(FEES, {"stage": "unpaid"}).status_code == 403
