"""Paper receipts over HTTP: posting one, resending it, and who reads what."""

from datetime import timedelta
from typing import Any

import pytest
from django.utils import timezone

from apps.identity.models import User
from apps.payments.models import EmergencyReceipt
from apps.permits.models import Permit
from apps.students.models import Enrollment
from apps.treasury.models import CashSession, MoneyMovement
from apps.treasury.tests.conftest import open_today
from conftest import ClientFor

PAPERS = "/api/v1/payments/emergency-receipts/"
KEY = "paper-attempt-key-0001"
OTHER_KEY = "paper-attempt-key-0002"


def body(**changes: Any) -> dict[str, Any]:
    values: dict[str, Any] = {
        "paper_number": "B-0001",
        "business_date": timezone.localdate().isoformat(),
        "currency": "USD",
        "amount": "350.00",
        "attempt_key": KEY,
    }
    return {**values, **changes}


@pytest.fixture
def box(keeper: User) -> CashSession:
    return open_today(keeper)


@pytest.mark.django_db
def test_posting_a_paper_over_http_returns_what_it_became(
    client_for: ClientFor, accountant: User, permit: Permit, box: CashSession
) -> None:
    response = client_for(accountant).post(
        PAPERS, body(written_permit=permit.number, written_name="منى"), format="json"
    )

    assert response.status_code == 201
    posted = response.json()
    assert (posted["paper_number"], posted["outcome"], posted["outcome_label"]) == (
        "B-0001",
        "allocated",
        "خُصص للإذن",
    )
    assert (posted["amount"], posted["currency"], posted["session_id"]) == ("350.00", "USD", box.pk)
    assert (posted["permit_number"], posted["receipt_number"], posted["credit_id"]) == (
        permit.number,
        1,
        None,
    )
    assert posted["student"]["name_ar"] == "منى خالد عبد الله"
    assert (posted["reason"], posted["posted_by"]) == ("", accountant.full_name)


@pytest.mark.django_db
def test_resending_with_the_same_key_returns_the_same_paper_and_takes_no_more_cash(
    client_for: ClientFor, accountant: User, box: CashSession
) -> None:
    client = client_for(accountant)
    first = client.post(PAPERS, body(written_name="منى"), format="json")
    again = client.post(PAPERS, body(written_name="منى"), format="json")

    assert (first.status_code, again.status_code) == (201, 201)
    assert again.json()["id"] == first.json()["id"]
    assert MoneyMovement.objects.count() == 1


@pytest.mark.django_db
def test_a_paper_posted_before_answers_409_naming_what_it_became(
    client_for: ClientFor, accountant: User, box: CashSession
) -> None:
    client = client_for(accountant)
    first = client.post(PAPERS, body(written_name="منى"), format="json").json()

    again = client.post(PAPERS, body(attempt_key=OTHER_KEY, written_name="منى عمر"), format="json")

    assert again.status_code == 409
    assert again.json()["code"] == "PAPER_RECEIPT_POSTED"
    assert again.json()["current_state"] == {"emergency_id": first["id"], "outcome": "held"}


@pytest.mark.django_db
def test_a_day_whose_box_was_never_opened_answers_409(
    client_for: ClientFor, accountant: User, box: CashSession
) -> None:
    day = (timezone.localdate() - timedelta(days=3)).isoformat()

    response = client_for(accountant).post(
        PAPERS, body(business_date=day, written_name="منى"), format="json"
    )

    assert response.status_code == 409
    assert (response.json()["code"], response.json()["current_state"]) == (
        "NO_SESSION_ON_DAY",
        {"day": day},
    )


@pytest.mark.django_db
def test_a_paper_without_who_paid_answers_400(
    client_for: ClientFor, accountant: User, box: CashSession
) -> None:
    response = client_for(accountant).post(PAPERS, body(), format="json")

    assert (response.status_code, response.json()["code"]) == (400, "WHO_PAID_REQUIRED")
    assert not EmergencyReceipt.objects.exists()


@pytest.mark.django_db
@pytest.mark.parametrize("who", ["registrar", "keeper"])
def test_only_who_collects_posts_and_reads_paper_receipts(
    client_for: ClientFor, who: str, box: CashSession, request: pytest.FixtureRequest
) -> None:
    client = client_for(request.getfixturevalue(who))

    posted = client.post(PAPERS, body(written_name="منى"), format="json")
    listed = client.get(PAPERS)

    assert (posted.status_code, posted.json()["code"]) == (403, "ROLE_REQUIRED")
    assert listed.status_code == 403


@pytest.mark.django_db
def test_each_lists_their_departments_papers_and_those_of_no_student(
    client_for: ClientFor,
    accountant: User,
    ba_accountant: User,
    permit: Permit,
    registered: Enrollment,
    box: CashSession,
) -> None:
    mine = client_for(accountant)
    allocated = mine.post(PAPERS, body(written_permit=permit.number), format="json").json()
    nobody = mine.post(
        PAPERS,
        body(paper_number="B-0002", attempt_key=OTHER_KEY, written_name="منى", amount="20.00"),
        format="json",
    ).json()
    credited = mine.post(
        PAPERS,
        body(
            paper_number="B-0003",
            attempt_key="paper-attempt-key-0003",
            written_student_no=registered.student.system_no,
            amount="30.00",
        ),
        format="json",
    ).json()
    theirs = client_for(ba_accountant)

    def ids(client: Any, query: str = "") -> list[int]:
        return [row["id"] for row in client.get(PAPERS + query).json()["results"]]

    assert credited["outcome"] == "credited"
    assert ids(mine) == [credited["id"], nobody["id"], allocated["id"]]
    assert ids(mine, "?outcome=unsettled") == [credited["id"], nobody["id"]]
    assert ids(mine, "?outcome=held") == [nobody["id"]]
    assert ids(mine, "?outcome=allocated") == [allocated["id"]]
    assert ids(theirs) == [nobody["id"]]
    assert theirs.get(f"{PAPERS}{allocated['id']}/").status_code == 404
    assert theirs.get(f"{PAPERS}{nobody['id']}/").json()["written_name"] == "منى"
