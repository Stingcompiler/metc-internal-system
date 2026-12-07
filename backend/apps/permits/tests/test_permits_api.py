"""Permits over HTTP: what is returned, to whom, and how they are found."""

from datetime import timedelta
from decimal import Decimal
from typing import Any

import pytest
from django.db import connection
from django.test.utils import CaptureQueriesContext
from django.utils import timezone

from apps.college.models import AcademicYear, Program, Term
from apps.fees import services as fees
from apps.identity.models import User
from apps.permits import services
from apps.permits.models import Permit
from apps.permits.tests.conftest import KEY, OTHER_KEY, issue, next_week
from apps.students.models import Enrollment
from apps.students.tests.conftest import admit
from conftest import ClientFor, MakeUser

PERMITS = "/api/v1/permits/"


def permit_url(permit_id: int) -> str:
    return f"{PERMITS}{permit_id}/"


def cancel_url(permit_id: int) -> str:
    return f"{PERMITS}{permit_id}/cancel/"


def request(enrollment: Enrollment, term: Term, **changes: Any) -> dict[str, Any]:
    values: dict[str, Any] = {
        "enrollment_id": enrollment.pk,
        "term_id": term.pk,
        "expires_on": next_week().isoformat(),
        "attempt_key": KEY,
    }
    return {**values, **changes}


def numbers(response: Any) -> list[int]:
    return [row["number"] for row in response.json()["results"]]


@pytest.fixture
def sdg_registered(registrar: User, enrollment: Enrollment, first_term: Term) -> Enrollment:
    """A second student of the department, in pounds: أحمد إبراهيم مصطفى."""
    fees.register_for_term(
        actor=registrar, enrollment_id=enrollment.pk, term_id=first_term.pk, semester_no=1
    )
    return enrollment


@pytest.fixture
def ba_registered(
    chief: User, ba_program: Program, year: AcademicYear, first_term: Term
) -> Enrollment:
    """A student of another department."""
    enrollment = admit(
        chief, ba_program, year, id_document_no="119-0000-0009", name_ar="هدى الطيب عمر"
    ).enrollments.get()
    fees.register_for_term(
        actor=chief, enrollment_id=enrollment.pk, term_id=first_term.pk, semester_no=1
    )
    return enrollment


# Issuing.


@pytest.mark.django_db
def test_issuing_over_http_returns_the_permit_with_money_as_text(
    client_for: ClientFor, registrar: User, registered: Enrollment, first_term: Term
) -> None:
    response = client_for(registrar).post(
        PERMITS, request(registered, first_term, amount="120.00"), format="json"
    )

    assert response.status_code == 201, response.content
    body = response.json()
    permit = Permit.objects.get()
    assert (body["id"], body["number"]) == (permit.pk, 1)
    assert (body["kind"], body["kind_label"]) == ("individual", "فردي")
    assert (body["state"], body["state_label"]) == ("issued", "صادر")
    assert (body["currency"], body["total"]) == ("USD", "120.00")
    assert body["expires_on"] == next_week().isoformat()
    assert body["enrollment_id"] == registered.pk
    assert body["student"] == {
        "id": registered.student_id,
        "system_no": "IT-00001",
        "university_no": "",
        "name_ar": "منى خالد عبد الله",
    }
    assert (body["program_name"], body["department_name"]) == ("علوم الحاسوب", "تقانة المعلومات")
    assert body["issued_by"] == registrar.full_name
    assert (body["cancel_reason"], body["cancelled_at"], body["cancelled_by"]) == ("", None, None)
    assert [
        (line["fee_type"], line["fee_label"], line["amount"], line["term"]["half_label"])
        for line in body["lines"]
    ] == [
        ("registration", "رسوم التسجيل", "50.00", "الفصل الأول"),
        ("tuition", "رسوم الدراسة", "70.00", "الفصل الأول"),
    ]
    assert body["lines"][0]["term"]["year_name"] == "2026-2027"


@pytest.mark.django_db
def test_without_an_amount_the_permit_is_for_all_that_remains(
    client_for: ClientFor, registrar: User, registered: Enrollment, first_term: Term
) -> None:
    client = client_for(registrar)

    for payload in (request(registered, first_term), request(registered, first_term, amount=None)):
        response = client.post(PERMITS, payload, format="json")
        assert response.status_code == 201, response.content
        assert response.json()["total"] == "350.00"

    # The second arrival carried the same key and the same request: one permit.
    assert Permit.objects.count() == 1


@pytest.mark.django_db
def test_a_lost_answer_is_asked_for_again_with_the_same_key(
    client_for: ClientFor, registrar: User, registered: Enrollment, first_term: Term
) -> None:
    client = client_for(registrar)
    payload = request(registered, first_term, amount="100.00")

    first = client.post(PERMITS, payload, format="json")
    again = client.post(PERMITS, payload, format="json")

    assert (first.status_code, again.status_code) == (201, 201)
    assert again.json() == first.json()
    assert Permit.objects.count() == 1


@pytest.mark.django_db
def test_a_bad_request_names_its_fields_and_a_refusal_carries_the_state(
    client_for: ClientFor, registrar: User, registered: Enrollment, first_term: Term
) -> None:
    client = client_for(registrar)

    bad = client.post(
        PERMITS,
        {"enrollment_id": registered.pk, "term_id": first_term.pk, "amount": 120.5},
        format="json",
    )
    assert bad.status_code == 400
    assert set(bad.json()["field_errors"]) == {"expires_on", "amount", "attempt_key"}

    short = client.post(
        PERMITS, request(registered, first_term, attempt_key="short"), format="json"
    )
    assert (short.status_code, short.json()["code"]) == (400, "ATTEMPT_KEY_INVALID")

    over = client.post(PERMITS, request(registered, first_term, amount="999.00"), format="json")
    assert (over.status_code, over.json()["code"]) == (400, "AMOUNT_OUT_OF_RANGE")
    assert over.json()["current_state"] == {"due": "350.00", "currency": "USD"}

    client.post(PERMITS, request(registered, first_term), format="json")
    second = client.post(
        PERMITS, request(registered, first_term, attempt_key=OTHER_KEY), format="json"
    )
    assert (second.status_code, second.json()["code"]) == (409, "PERMIT_OPEN")
    assert second.json()["current_state"]["number"] == 1
    assert Permit.objects.count() == 1


# Cancelling.


@pytest.mark.django_db
def test_cancelling_over_http_returns_the_permit_as_it_now_stands(
    client_for: ClientFor, registrar: User, registered: Enrollment, first_term: Term
) -> None:
    client = client_for(registrar)
    permit = issue(registrar, registered, first_term)

    missing = client.post(cancel_url(permit.pk), {}, format="json")
    assert missing.status_code == 400
    assert set(missing.json()["field_errors"]) == {"reason"}

    response = client.post(cancel_url(permit.pk), {"reason": "خطأ في المبلغ"}, format="json")
    assert response.status_code == 200, response.content
    body = response.json()
    assert (body["state"], body["state_label"]) == ("cancelled", "ملغى")
    assert (body["cancel_reason"], body["cancelled_by"]) == ("خطأ في المبلغ", registrar.full_name)
    assert body["cancelled_at"] is not None

    again = client.post(cancel_url(permit.pk), {"reason": "مرة أخرى"}, format="json")
    assert (again.status_code, again.json()["code"]) == (409, "PERMIT_NOT_OPEN")
    assert again.json()["current_state"] == {"status": "cancelled"}


# Reading.


@pytest.mark.django_db
def test_permits_are_read_within_the_callers_departments(
    client_for: ClientFor,
    registrar: User,
    ba_registrar: User,
    accountant: User,
    finance_manager: User,
    chief: User,
    registered: Enrollment,
    ba_registered: Enrollment,
    first_term: Term,
) -> None:
    mine = issue(registrar, registered, first_term)
    theirs = issue(chief, ba_registered, first_term, attempt_key=OTHER_KEY)

    seen = {
        "registrar": (registrar, [mine.number]),
        "accountant": (accountant, [mine.number]),
        "ba_registrar": (ba_registrar, [theirs.number]),
        "finance_manager": (finance_manager, [theirs.number, mine.number]),
        "chief": (chief, [theirs.number, mine.number]),
    }
    for name, (user, expected) in seen.items():
        client = client_for(user)
        assert numbers(client.get(PERMITS)) == expected, name
        for permit in (mine, theirs):
            status = client.get(permit_url(permit.pk)).status_code
            assert status == (200 if permit.number in expected else 404), name

    # Outside the department a permit cannot be cancelled, and is not said to exist.
    refused = client_for(ba_registrar).post(
        cancel_url(mine.pk), {"reason": "للاختبار"}, format="json"
    )
    assert (refused.status_code, refused.json()["code"]) == (409, "PERMIT_NOT_FOUND")
    mine.refresh_from_db()
    assert mine.status == "issued"


@pytest.mark.django_db
def test_someone_with_no_part_in_student_files_reads_no_permits(
    client_for: ClientFor,
    make_user: MakeUser,
    registrar: User,
    registered: Enrollment,
    first_term: Term,
) -> None:
    permit = issue(registrar, registered, first_term)
    client = client_for(make_user("موظف بلا دور"))

    for response in (
        client.get(PERMITS),
        client.get(permit_url(permit.pk)),
        client.post(PERMITS, request(registered, first_term), format="json"),
        client.post(cancel_url(permit.pk), {"reason": "للاختبار"}, format="json"),
    ):
        assert (response.status_code, response.json()["code"]) == (403, "ROLE_REQUIRED")


@pytest.mark.django_db
def test_finance_finds_a_permit_by_its_number_or_by_the_student(
    client_for: ClientFor,
    registrar: User,
    accountant: User,
    registered: Enrollment,
    sdg_registered: Enrollment,
    first_term: Term,
) -> None:
    first = issue(registrar, registered, first_term)  # 1: منى خالد عبد الله, IT-00001
    issue(registrar, sdg_registered, first_term, attempt_key=OTHER_KEY)  # 2: أحمد إبراهيم مصطفى
    services.cancel_permit(actor=registrar, permit_id=first.pk, reason="خطأ في المبلغ")
    issue(registrar, registered, first_term, attempt_key="permit-attempt-key-0003")  # 3: منى
    client = client_for(accountant)

    def found(text: str) -> list[int]:
        return numbers(client.get(PERMITS, {"q": text}))

    assert found("") == [3, 2, 1]
    # No student's number holds a 3: only the permit's own number finds it.
    assert found("3") == [3]
    # 1 is a permit's number and part of IT-00001: the permit so numbered comes first.
    assert found("1") == [1, 3]
    assert found("2") == [2]
    assert found("منى") == [3, 1]
    assert found("ibrahim") == [2]
    assert found("IT-00001") == [3, 1]
    assert found("  منى خالد ") == [3, 1]
    assert found("777") == []
    assert found("لا أحد") == []
    # A number no permit could carry finds nothing, and is no fault of the request.
    assert found("9" * 40) == []


@pytest.mark.django_db
def test_permits_are_narrowed_to_an_enrollment_and_to_a_state(
    client_for: ClientFor,
    registrar: User,
    registered: Enrollment,
    sdg_registered: Enrollment,
    first_term: Term,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    client = client_for(registrar)
    today = timezone.localdate()
    cancelled = issue(registrar, registered, first_term, amount=Decimal("50.00"))
    client.post(cancel_url(cancelled.pk), {"reason": "خطأ في المبلغ"}, format="json")
    issue(registrar, registered, first_term, attempt_key=OTHER_KEY, expires_on=today)  # 2
    issue(
        registrar,
        sdg_registered,
        first_term,
        attempt_key="permit-attempt-key-0003",
        expires_on=today + timedelta(days=30),
    )  # 3

    def listed(**params: Any) -> list[int]:
        return numbers(client.get(PERMITS, params))

    assert listed(enrollment=registered.pk) == [2, 1]
    assert listed(enrollment=sdg_registered.pk) == [3]
    assert listed(enrollment="abc") == [3, 2, 1]
    assert listed(state="cancelled") == [1]
    assert listed(state="issued") == [3, 2]
    assert listed(state="expired") == []
    assert listed(state="collected") == []
    assert listed(state="unknown") == [3, 2, 1]
    assert listed(state="issued", enrollment=registered.pk) == [2]

    def state_of(number: int) -> tuple[str, str]:
        body = client.get(permit_url(Permit.objects.get(number=number).pk)).json()
        return body["state"], body["state_label"]

    # On its last day a permit is still collected.
    assert state_of(2) == ("issued", "صادر")

    # Eight days on, every last day but the third permit's has passed.
    later = today + timedelta(days=8)
    monkeypatch.setattr(timezone, "localdate", lambda: later)
    assert listed(state="issued") == [3]
    assert listed(state="expired") == [2]
    assert listed(state="cancelled") == [1]
    assert state_of(2) == ("expired", "منتهي الصلاحية")
    # A cancelled permit stays cancelled however old it grows.
    assert state_of(1) == ("cancelled", "ملغى")
    assert state_of(3) == ("issued", "صادر")


@pytest.mark.django_db
def test_listing_many_permits_costs_the_same_few_queries(
    client_for: ClientFor,
    chief: User,
    program: Program,
    year: AcademicYear,
    registered: Enrollment,
    first_term: Term,
) -> None:
    client = client_for(chief)
    issue(chief, registered, first_term)
    with CaptureQueriesContext(connection) as few:
        client.get(PERMITS)
    for serial in range(2, 8):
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
        issue(chief, other, first_term, attempt_key=f"permit-attempt-key-10{serial:02d}")

    with CaptureQueriesContext(connection) as many:
        response = client.get(PERMITS)

    assert response.json()["count"] == 7
    assert len(many) == len(few)
