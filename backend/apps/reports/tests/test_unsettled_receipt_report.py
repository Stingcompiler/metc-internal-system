"""Paper receipts not settled (plan §7, finance): the student's credit held for review and
the money held until the student is known, each with its age and who posted it."""

from datetime import timedelta
from decimal import Decimal
from typing import Any

import pytest
from django.utils import timezone

from apps.identity.models import User
from apps.kernel.errors import NotAllowed
from apps.payments import services as payments
from apps.payments.models import EmergencyReceipt
from apps.payments.tests.conftest import ba_accountant, permit  # noqa: F401
from apps.permits.models import Permit
from apps.permits.tests.conftest import registered  # noqa: F401
from apps.reports import services
from apps.students.models import Enrollment
from apps.treasury import services as treasury
from apps.treasury.tests.conftest import keeper, open_today  # noqa: F401
from conftest import ClientFor

D = Decimal
REPORT = "/api/v1/reports/unsettled-receipts/"


def post(actor: User, number: str, day: Any, **paper: Any) -> EmergencyReceipt:
    values: dict[str, Any] = {"currency": "USD", "amount": D("350.00")}
    return payments.post_emergency_receipt(
        actor=actor,
        paper=payments.Paper(paper_number=number, business_date=day, **{**values, **paper}),
        attempt_key=f"report-paper-{number}",
    )


@pytest.fixture
def papers(
    keeper: User,  # noqa: F811
    accountant: User,
    permit: Permit,  # noqa: F811
    registered: Enrollment,  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
) -> dict[str, EmergencyReceipt]:
    """Four days ago a paper named the permit before it was issued, so it is the student's
    credit, and a name alone held 75.50 dollars. Today pounds for a dollar student and 20
    dollars by a name alone were held, and a paper collected its permit. Today's papers
    are numbered before the earlier ones, as a second book would be."""
    day = timezone.localdate() - timedelta(days=4)
    student = registered.student.system_no
    # Four days ago, as that day went: its box opened, took its papers and was counted.
    # A box stays open 24 hours and no longer, so the papers of a day are posted in it.
    really = timezone.localdate
    with monkeypatch.context() as then:
        # The day of a given moment stays its own; only "today" is four days back.
        then.setattr(timezone, "localdate", lambda at=None: really(at) if at else day)
        earlier = open_today(keeper)
        credited = post(
            accountant, "B-0001", day, written_permit=permit.number, written_student_no=student
        )
        named = post(accountant, "B-0002", day, amount=D("75.50"), written_name="منى")
        treasury.close_session(
            actor=keeper,
            session_id=earlier.pk,
            counts=[treasury.Count("SDG", D("0.00")), treasury.Count("USD", D("425.50"))],
        )
    open_today(keeper, usd="425.50")
    today = timezone.localdate()
    pounds = post(accountant, "A-0003", today, currency="SDG", written_student_no=student)
    allocated = post(accountant, "A-0004", today, written_permit=permit.number)
    later = post(accountant, "A-0005", today, amount=D("20.00"), written_name="خالد")
    return {
        "credited": credited,
        "named": named,
        "pounds": pounds,
        "allocated": allocated,
        "later": later,
    }


@pytest.mark.django_db
def test_what_was_not_settled_by_outcome_and_currency(
    accountant: User, papers: dict[str, EmergencyReceipt]
) -> None:
    assert [papers[name].outcome for name in papers] == [
        "credited",
        "held",
        "held",
        "allocated",
        "held",
    ]
    found = services.unsettled_receipts(accountant)
    four_days_ago = timezone.localdate() - timedelta(days=4)

    assert [
        (row.outcome, row.currency, row.papers, row.amount, row.oldest) for row in found.totals
    ] == [
        ("credited", "USD", 1, D("350.00"), four_days_ago),
        ("held", "SDG", 1, D("350.00"), timezone.localdate()),
        ("held", "USD", 2, D("95.50"), four_days_ago),
    ]
    # The oldest first, and what collected its permit is not here.
    assert found.papers == [
        papers["credited"],
        papers["named"],
        papers["pounds"],
        papers["later"],
    ]


@pytest.mark.django_db
def test_each_reads_the_papers_of_their_departments_and_those_of_no_student(
    accountant: User,
    ba_accountant: User,  # noqa: F811
    finance_manager: User,
    registrar: User,
    papers: dict[str, EmergencyReceipt],
) -> None:
    assert len(services.unsettled_receipts(finance_manager).papers) == 4
    other = services.unsettled_receipts(ba_accountant)
    assert other.papers == [papers["named"], papers["later"]]
    assert [(row.outcome, row.currency, row.papers) for row in other.totals] == [("held", "USD", 2)]
    with pytest.raises(NotAllowed):
        services.unsettled_receipts(registrar)


@pytest.mark.django_db
def test_the_report_over_the_api(
    client_for: ClientFor,
    accountant: User,
    registrar: User,
    registered: Enrollment,  # noqa: F811
    papers: dict[str, EmergencyReceipt],
) -> None:
    body = client_for(accountant).get(REPORT).json()
    four_days_ago = timezone.localdate() - timedelta(days=4)

    assert body["totals"][0] == {
        "outcome": "credited",
        "outcome_label": "رصيد للطالب قيد المراجعة",
        "currency": "USD",
        "papers": 1,
        "amount": "350.00",
        "oldest": four_days_ago.isoformat(),
    }
    first, named, pounds, _ = body["papers"]
    student = registered.student
    assert {key: first[key] for key in first if key != "posted_at"} == {
        "id": papers["credited"].pk,
        "paper_number": "B-0001",
        "business_date": four_days_ago.isoformat(),
        "age": 4,
        "currency": "USD",
        "amount": "350.00",
        "outcome": "credited",
        "outcome_label": "رصيد للطالب قيد المراجعة",
        "reason": "PERMIT_NOT_ISSUED_YET",
        "student": {
            "id": student.pk,
            "system_no": student.system_no,
            "university_no": student.university_no,
            "name_ar": student.name_ar,
        },
        "written_student_no": student.system_no,
        "written_name": "",
        "posted_by": accountant.full_name,
    }
    assert (named["student"], named["written_name"], named["reason"]) == (
        None,
        "منى",
        "STUDENT_UNKNOWN",
    )
    assert (pounds["age"], pounds["outcome_label"], pounds["reason"]) == (
        0,
        "قيد التعريف",
        "CURRENCY_DIFFERS",
    )
    assert client_for(registrar).get(REPORT).status_code == 403
