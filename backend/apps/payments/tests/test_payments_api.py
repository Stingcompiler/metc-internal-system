"""Collecting and receipts over HTTP: what is returned, to whom, and how they are found."""

from datetime import date
from decimal import Decimal
from typing import Any

import pytest
from django.db import connection
from django.test.utils import CaptureQueriesContext

from apps.college.models import AcademicYear, Program, Term
from apps.fees import services as fees
from apps.identity.models import User
from apps.payments.models import Receipt
from apps.payments.tests.conftest import KEY, OTHER_KEY, collect
from apps.permits.models import Permit
from apps.permits.tests.conftest import issue
from apps.students.models import Enrollment
from apps.students.tests.conftest import admit
from apps.treasury import services as treasury
from apps.treasury.tests.conftest import stand_in
from conftest import ClientFor

pytestmark = pytest.mark.usefixtures("box")

RECEIPTS = "/api/v1/payments/receipts/"


def receipt_url(receipt_id: int) -> str:
    return f"{RECEIPTS}{receipt_id}/"


def request(permit: Permit, amount: Any = "350.00", **changes: Any) -> dict[str, Any]:
    values: dict[str, Any] = {
        "permit_id": permit.pk,
        "parts": [{"method": "cash", "currency": "USD", "amount": amount}],
        "attempt_key": KEY,
    }
    return {**values, **changes}


def numbers(response: Any) -> list[int]:
    return [row["number"] for row in response.json()["results"]]


@pytest.fixture
def ba_permit(chief: User, ba_program: Program, year: AcademicYear, first_term: Term) -> Permit:
    """A permit for a student of another department, in pounds."""
    enrollment = admit(
        chief, ba_program, year, id_document_no="119-0000-0009", name_ar="هدى الطيب عمر"
    ).enrollments.get()
    fees.register_for_term(
        actor=chief, enrollment_id=enrollment.pk, term_id=first_term.pk, semester_no=1
    )
    return issue(chief, enrollment, first_term)


# Collecting.


@pytest.mark.django_db
def test_collecting_over_http_returns_the_receipt_and_what_remains(
    client_for: ClientFor, accountant: User, permit: Permit
) -> None:
    response = client_for(accountant).post(RECEIPTS, request(permit), format="json")

    assert response.status_code == 201
    body = response.json()
    assert (body["number"], body["permit_number"], body["currency"]) == (1, permit.number, "USD")
    assert (body["total"], body["source"], body["received_by"]) == (
        "350.00",
        "direct",
        accountant.full_name,
    )
    assert body["student"]["name_ar"] == "منى خالد عبد الله"
    assert body["parts"] == [
        {
            "method": "cash",
            "method_label": "نقد",
            "currency": "USD",
            "amount": "350.00",
            "bank_account_id": None,
            "bank_account": None,
            "reference": "",
            "rate_id": None,
            "rate": None,
            "equivalent": None,
        }
    ]
    assert (body["credited"], body["change"]) == ("0.00", None)
    assert [
        (row["fee_type"], row["amount"], row["term"]["half"]) for row in body["allocations"]
    ] == [
        ("registration", "50.00", 1),
        ("tuition", "300.00", 1),
    ]
    # The second term's 350, raised with the first registration, is still owed.
    assert body["remaining_now"] == "350.00"


@pytest.mark.django_db
def test_a_transfer_over_http_names_its_account_reference_and_what_it_credited(
    client_for: ClientFor, accountant: User, finance_manager: User, permit: Permit
) -> None:
    account = treasury.open_bank_account(
        actor=finance_manager,
        new=treasury.NewBankAccount(
            bank_name="بنك الخرطوم",
            account_name="حساب الدولار",
            account_no="7001",
            currency="USD",
            opening_balance=Decimal("0"),
            opening_date=date(2026, 11, 30),
        ),
        attempt_key="bank-account-key-usd1",
    )
    parts = [
        {"method": "cash", "currency": "USD", "amount": "100.00"},
        {
            "method": "bank",
            "currency": "USD",
            "amount": "300.00",
            "bank_account_id": account.pk,
            "reference": "ft-2611-0001",
        },
    ]
    response = client_for(accountant).post(RECEIPTS, request(permit, parts=parts), format="json")

    assert response.status_code == 201
    body = response.json()
    assert (body["total"], body["credited"]) == ("350.00", "50.00")
    assert body["parts"] == [
        {
            "method": "cash",
            "method_label": "نقد",
            "currency": "USD",
            "amount": "100.00",
            "bank_account_id": None,
            "bank_account": None,
            "reference": "",
            "rate_id": None,
            "rate": None,
            "equivalent": None,
        },
        {
            "method": "bank",
            "method_label": "تحويل بنكي",
            "currency": "USD",
            "amount": "300.00",
            "bank_account_id": account.pk,
            "bank_account": "بنك الخرطوم · حساب الدولار (USD)",
            "reference": "FT-2611-0001",
            "rate_id": None,
            "rate": None,
            "equivalent": None,
        },
    ]
    assert client_for(accountant).get(receipt_url(body["id"])).json() == body


@pytest.mark.django_db
def test_pounds_taken_on_a_dollar_permit_over_http_carry_their_rate_and_the_change(
    client_for: ClientFor, accountant: User, finance_manager: User, keeper: User, permit: Permit
) -> None:
    rate = treasury.set_rate(actor=finance_manager, currency="USD", rate=Decimal("2500"))
    quoted = client_for(accountant).get(f"/api/v1/payments/permits/{permit.pk}/quote/?currency=sdg")
    assert quoted.status_code == 200
    assert quoted.json() == {
        "permit_id": permit.pk,
        "permit_currency": "USD",
        "permit_total": "350.00",
        "currency": "SDG",
        "amount": "875000.00",
        "rate_id": rate.pk,
        "rate": "2500.000000",
        "rate_currency": "USD",
        "effective_at": quoted.json()["effective_at"],
    }

    # 900,000 pounds are 360 dollars: 10 over, handed back in dollars from the box.
    stand_in(permit)
    treasury.take_cash(
        actor=keeper,
        session=treasury.lock_todays_session(),
        document=permit,
        currency="USD",
        amount=Decimal("20.00"),
    )
    parts = [{"method": "cash", "currency": "SDG", "amount": "900000.00"}]
    response = client_for(accountant).post(
        RECEIPTS,
        request(permit, parts=parts, rate_id=rate.pk, change_currency="USD"),
        format="json",
    )

    assert response.status_code == 201, response.content
    body = response.json()
    assert body["parts"][0] | {"method_label": None} == {
        "method": "cash",
        "method_label": None,
        "currency": "SDG",
        "amount": "900000.00",
        "bank_account_id": None,
        "bank_account": None,
        "reference": "",
        "rate_id": rate.pk,
        "rate": "2500.000000",
        "equivalent": "360.00",
    }
    assert body["change"] == {
        "currency": "USD",
        "amount": "10.00",
        "rate_id": None,
        "rate": None,
        "equivalent": "10.00",
    }
    assert client_for(accountant).get(receipt_url(body["id"])).json() == body


@pytest.mark.django_db
def test_a_stale_rate_over_http_answers_409_with_the_one_in_force(
    client_for: ClientFor, accountant: User, finance_manager: User, permit: Permit
) -> None:
    old = treasury.set_rate(actor=finance_manager, currency="USD", rate=Decimal("2500"))
    newer = treasury.set_rate(actor=finance_manager, currency="USD", rate=Decimal("2600"))
    parts = [{"method": "cash", "currency": "SDG", "amount": "875000.00"}]

    response = client_for(accountant).post(
        RECEIPTS, request(permit, parts=parts, rate_id=old.pk), format="json"
    )

    assert response.status_code == 409, response.content
    assert response.json()["code"] == "RATE_CHANGED"
    assert response.json()["current_state"]["rate_id"] == newer.pk


@pytest.mark.django_db
def test_a_part_worth_nothing_over_http_answers_400_and_not_a_server_error(
    client_for: ClientFor, accountant: User, finance_manager: User, permit: Permit
) -> None:
    rate = treasury.set_rate(actor=finance_manager, currency="USD", rate=Decimal("2500"))
    parts = [
        {"method": "cash", "currency": "USD", "amount": "350.00"},
        {"method": "cash", "currency": "SDG", "amount": "10.00"},
    ]

    response = client_for(accountant).post(
        RECEIPTS, request(permit, parts=parts, rate_id=rate.pk), format="json"
    )

    assert response.status_code == 400, response.content
    assert response.json()["code"] == "PART_TOO_SMALL"
    assert not Receipt.objects.exists()


@pytest.mark.django_db
def test_a_quote_outside_the_callers_departments_finds_no_permit(
    client_for: ClientFor, accountant: User, ba_permit: Permit
) -> None:
    response = client_for(accountant).get(
        f"/api/v1/payments/permits/{ba_permit.pk}/quote/?currency=SDG"
    )

    # As collecting it answers: the permit is not found, with no word of what it holds.
    assert response.status_code == 409
    assert response.json()["code"] == "PERMIT_NOT_FOUND"


@pytest.mark.django_db
def test_a_transfer_without_its_account_answers_what_is_missing(
    client_for: ClientFor, accountant: User, permit: Permit
) -> None:
    parts = [{"method": "bank", "currency": "USD", "amount": "350.00", "reference": "FT-1"}]
    response = client_for(accountant).post(RECEIPTS, request(permit, parts=parts), format="json")

    assert response.status_code == 400
    assert response.json()["code"] == "BANK_ACCOUNT_REQUIRED"


@pytest.mark.django_db
def test_an_amount_sent_as_a_json_number_is_refused(
    client_for: ClientFor, accountant: User, permit: Permit
) -> None:
    response = client_for(accountant).post(RECEIPTS, request(permit, 350), format="json")

    assert response.status_code == 400
    assert "parts.0.amount" in response.json()["field_errors"]


@pytest.mark.django_db
def test_a_lost_answer_asked_again_with_its_key_returns_the_same_receipt(
    client_for: ClientFor, accountant: User, permit: Permit
) -> None:
    client = client_for(accountant)
    first = client.post(RECEIPTS, request(permit), format="json")
    again = client.post(RECEIPTS, request(permit), format="json")
    other = client.post(RECEIPTS, request(permit, attempt_key=OTHER_KEY), format="json")

    assert (first.status_code, again.status_code) == (201, 201)
    assert again.json()["id"] == first.json()["id"]
    assert (other.status_code, other.json()["code"]) == (409, "PERMIT_COLLECTED")
    assert other.json()["current_state"]["receipt_number"] == 1


@pytest.mark.django_db
def test_a_mismatch_answers_with_what_the_permit_expects(
    client_for: ClientFor, accountant: User, permit: Permit
) -> None:
    response = client_for(accountant).post(RECEIPTS, request(permit, "300.00"), format="json")

    assert (response.status_code, response.json()["code"]) == (400, "TOTAL_MISMATCH")


@pytest.mark.django_db
@pytest.mark.parametrize("who", ["registrar", "keeper"])
def test_only_finance_collects_and_reads_receipts(
    client_for: ClientFor, who: str, permit: Permit, request: pytest.FixtureRequest
) -> None:
    client = client_for(request.getfixturevalue(who))

    posted = client.post(RECEIPTS, {**_body(permit)}, format="json")
    listed = client.get(RECEIPTS)

    assert (posted.status_code, posted.json()["code"]) == (403, "ROLE_REQUIRED")
    assert listed.status_code == 403


def _body(permit: Permit) -> dict[str, Any]:
    return request(permit)


# Reading.


@pytest.mark.django_db
def test_receipts_are_listed_latest_first_and_found_by_number_permit_or_student(
    client_for: ClientFor,
    accountant: User,
    finance_manager: User,
    registrar: User,
    registered: Enrollment,
    first_term: Term,
    ba_permit: Permit,
) -> None:
    first = issue(registrar, registered, first_term, amount=Decimal("50.00"))
    collect(accountant, first)
    rest = issue(registrar, registered, first_term, attempt_key="permit-attempt-key-0009")
    collect(accountant, rest, attempt_key=OTHER_KEY)
    collect(finance_manager, ba_permit, attempt_key="receipt-attempt-key-0003")
    client = client_for(finance_manager)

    assert numbers(client.get(RECEIPTS)) == [3, 2, 1]
    # Permits 1, 2 and 3 were collected by receipts 3, 1 and 2. Digits may match a
    # student's number as well, so what the paper shows comes first.
    assert (ba_permit.number, first.number, rest.number) == (1, 2, 3)
    assert numbers(client.get(RECEIPTS, {"q": "1"}))[:2] == [1, 3]
    assert numbers(client.get(RECEIPTS, {"q": "2"}))[:2] == [2, 1]
    assert numbers(client.get(RECEIPTS, {"q": "هدى"})) == [3]
    assert numbers(client.get(RECEIPTS, {"permit": first.pk})) == [1]
    assert numbers(client.get(RECEIPTS, {"enrollment": registered.pk})) == [2, 1]
    # An accountant of the IT department does not see the business student's receipt.
    assert numbers(client_for(accountant).get(RECEIPTS)) == [2, 1]


@pytest.mark.django_db
def test_a_receipt_outside_the_callers_departments_answers_as_if_it_did_not_exist(
    client_for: ClientFor, accountant: User, finance_manager: User, ba_permit: Permit
) -> None:
    receipt = collect(finance_manager, ba_permit)

    assert client_for(accountant).get(receipt_url(receipt.pk)).status_code == 404
    assert client_for(finance_manager).get(receipt_url(receipt.pk)).status_code == 200


@pytest.mark.django_db
def test_listing_receipts_takes_the_same_queries_however_many_there_are(
    client_for: ClientFor,
    finance_manager: User,
    chief: User,
    program: Program,
    year: AcademicYear,
    first_term: Term,
    permit: Permit,
) -> None:
    client = client_for(finance_manager)
    collect(finance_manager, permit)
    with CaptureQueriesContext(connection) as few:
        client.get(RECEIPTS)
    for serial in range(2, 6):
        other = admit(
            chief,
            program,
            year,
            id_document_no=f"119-0000-00{serial:02d}",
            name_en=f"Student Number {'abcdefgh'[serial]}",
        ).enrollments.get()
        fees.register_for_term(
            actor=chief, enrollment_id=other.pk, term_id=first_term.pk, semester_no=1
        )
        held = issue(chief, other, first_term, attempt_key=f"permit-attempt-key-01{serial:02d}")
        collect(
            finance_manager,
            held,
            attempt_key=f"receipt-attempt-key-01{serial:02d}",
        )
    with CaptureQueriesContext(connection) as many:
        response = client.get(RECEIPTS)

    assert len(response.json()["results"]) == 5
    assert len(many) == len(few)
