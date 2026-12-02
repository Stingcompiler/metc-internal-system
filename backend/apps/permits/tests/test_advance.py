"""A permit for both terms of a year: the plan's detailed permit that pays two terms at once.

It is issued from the first term. The second term's charges were raised with
the first term's registration, so they can be paid before the student moves on.
"""

from collections.abc import Callable
from decimal import Decimal
from typing import Any

import pytest
from django.db import transaction
from django.db.models import F

from apps.audit.models import AuditEvent
from apps.college.models import Term
from apps.fees.models import Charge
from apps.identity.models import User
from apps.kernel.errors import DomainError
from apps.permits import services
from apps.permits.models import Permit
from apps.permits.tests.conftest import KEY, issue, next_week
from apps.students.models import Enrollment
from conftest import ClientFor


def refusal(action: Callable[[], Any]) -> DomainError:
    with pytest.raises(DomainError) as caught, transaction.atomic():
        action()
    return caught.value


def by_term(permit: Permit) -> list[tuple[int, str, Decimal]]:
    """Each line as (term half, fee type, amount), in the order written."""
    return [
        (line.charge.term.half, line.charge.fee_type, line.amount)
        for line in permit.lines.order_by("id")
    ]


@pytest.mark.django_db
def test_a_permit_for_two_terms_covers_both_in_the_order_they_are_collected(
    registrar: User, registered: Enrollment, first_term: Term, second_term: Term
) -> None:
    permit = issue(registrar, registered, first_term, advance=True)

    assert (permit.kind, permit.total, permit.currency_id) == ("advance", Decimal("700.00"), "USD")
    assert by_term(permit) == [
        (1, "registration", Decimal("50.00")),
        (1, "tuition", Decimal("300.00")),
        (2, "registration", Decimal("50.00")),
        (2, "tuition", Decimal("300.00")),
    ]
    event = AuditEvent.objects.get(action="permits.issue")
    assert (event.data["kind"], event.data["term_ids"]) == (
        "advance",
        [first_term.pk, second_term.pk],
    )
    assert "فصلان مقدماً" in event.summary


@pytest.mark.django_db
def test_a_smaller_amount_covers_the_first_term_and_reaches_into_the_second(
    registrar: User, registered: Enrollment, first_term: Term
) -> None:
    permit = issue(registrar, registered, first_term, advance=True, amount=Decimal("400.00"))

    assert by_term(permit) == [
        (1, "registration", Decimal("50.00")),
        (1, "tuition", Decimal("300.00")),
        (2, "registration", Decimal("50.00")),
    ]


@pytest.mark.django_db
@pytest.mark.parametrize("amount", ["350.00", "100.00", "700.01"])
def test_an_amount_that_stops_short_of_the_second_term_or_passes_both_is_refused(
    registrar: User, registered: Enrollment, first_term: Term, amount: str
) -> None:
    refused = refusal(
        lambda: issue(registrar, registered, first_term, advance=True, amount=Decimal(amount))
    )

    assert refused.code == "AMOUNT_OUT_OF_RANGE"
    assert refused.state == {"due": "700.00", "currency": "USD", "floor": "350.00"}
    assert not Permit.objects.exists()


@pytest.mark.django_db
def test_with_the_first_term_paid_it_is_for_the_second_alone(
    registrar: User, registered: Enrollment, first_term: Term
) -> None:
    Charge.objects.filter(enrollment=registered, term=first_term).update(paid=F("net"))

    permit = issue(registrar, registered, first_term, advance=True)

    assert by_term(permit) == [
        (2, "registration", Decimal("50.00")),
        (2, "tuition", Decimal("300.00")),
    ]


@pytest.mark.django_db
def test_with_the_second_term_paid_there_is_nothing_ahead(
    registrar: User, registered: Enrollment, first_term: Term, second_term: Term
) -> None:
    Charge.objects.filter(enrollment=registered, term=second_term).update(paid=F("net"))

    assert refusal(lambda: issue(registrar, registered, first_term, advance=True)).code == (
        "NOTHING_DUE_AHEAD"
    )
    assert issue(registrar, registered, first_term).total == Decimal("350.00")


@pytest.mark.django_db
def test_it_is_issued_from_the_first_term_only(
    registrar: User, registered: Enrollment, second_term: Term
) -> None:
    assert refusal(lambda: issue(registrar, registered, second_term, advance=True)).code == (
        "ADVANCE_FROM_FIRST_TERM"
    )
    assert not Permit.objects.exists()


@pytest.mark.django_db
def test_one_key_is_for_one_kind_of_permit(
    registrar: User, registered: Enrollment, first_term: Term
) -> None:
    issue(registrar, registered, first_term)

    assert refusal(lambda: issue(registrar, registered, first_term, advance=True)).code == (
        "ATTEMPT_KEY_REUSED"
    )


@pytest.mark.django_db
def test_its_replacement_is_for_both_terms_too(
    registrar: User, registered: Enrollment, first_term: Term
) -> None:
    permit = issue(registrar, registered, first_term, advance=True)

    replacement = services.replace_permit(
        actor=registrar,
        permit_id=permit.pk,
        reason="طلب الطالب السداد على دفعتين",
        expires_on=next_week(),
        amount=Decimal("500.00"),
        attempt_key="replace-attempt-key-0001",
    )

    assert replacement.kind == "advance"
    assert by_term(replacement) == [
        (1, "registration", Decimal("50.00")),
        (1, "tuition", Decimal("300.00")),
        (2, "registration", Decimal("50.00")),
        (2, "tuition", Decimal("100.00")),
    ]


@pytest.mark.django_db
def test_the_endpoint_issues_it_when_asked(
    client_for: ClientFor,
    registrar: User,
    registered: Enrollment,
    first_term: Term,
    second_term: Term,
) -> None:
    response = client_for(registrar).post(
        "/api/v1/permits/",
        {
            "enrollment_id": registered.pk,
            "term_id": first_term.pk,
            "expires_on": next_week().isoformat(),
            "advance": True,
            "attempt_key": KEY,
        },
        format="json",
    )

    assert response.status_code == 201
    body = response.json()
    assert (body["kind"], body["kind_label"], body["total"]) == (
        "advance",
        "فصلان مقدماً",
        "700.00",
    )
    terms = [line["term"]["id"] for line in body["lines"]]
    assert terms == [first_term.pk, first_term.pk, second_term.pk, second_term.pk]


@pytest.mark.django_db
def test_with_the_first_term_paid_its_replacement_is_for_the_second(
    registrar: User, registered: Enrollment, first_term: Term
) -> None:
    """Found trying it by hand: the replacement took the second term for the first."""
    Charge.objects.filter(enrollment=registered, term=first_term).update(paid=F("net"))
    permit = issue(registrar, registered, first_term, advance=True)

    replacement = services.replace_permit(
        actor=registrar,
        permit_id=permit.pk,
        reason="طلب الطالب السداد على دفعتين",
        expires_on=next_week(),
        amount=Decimal("100.00"),
        attempt_key="replace-attempt-key-0001",
    )

    assert by_term(replacement) == [
        (2, "registration", Decimal("50.00")),
        (2, "tuition", Decimal("50.00")),
    ]
