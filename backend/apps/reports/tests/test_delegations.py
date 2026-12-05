"""Academic affairs' report (plan §7): the delegations to reduce tuition in force, and what
was used of each. Each use opens the reductions made under it."""

from datetime import timedelta
from decimal import Decimal
from typing import Any

import pytest
from django.utils import timezone

from apps.access import services as access
from apps.access.models import DiscountDelegation
from apps.college.models import FeeType, Term
from apps.fees import services as fees
from apps.fees.models import Charge
from apps.identity.models import User
from apps.reports import services
from apps.students.models import Enrollment
from apps.students.tests.conftest import admit
from conftest import ClientFor, MakeUser

REPORT = "/api/v1/reports/discount-delegations/"
_keys = {"n": 0}


def key() -> str:
    _keys["n"] += 1
    return f"report-discount-{_keys['n']:04d}"


def delegate(
    academic: User, registrar: User, ceiling: str = "50", **changes: Any
) -> DiscountDelegation:
    today = timezone.localdate()
    values: dict[str, Any] = {
        "registrar_id": registrar.pk,
        "max_percent": Decimal(ceiling),
        "valid_from": today,
        "valid_to": today + timedelta(days=30),
        "reference": "قرار الشؤون العلمية ١٢",
    }
    return access.grant_discount_delegation(actor=academic, **{**values, **changes})


def tuition(registrar: User, enrollment: Enrollment, term: Term) -> Charge:
    fees.register_for_term(
        actor=registrar, enrollment_id=enrollment.pk, term_id=term.pk, semester_no=1
    )
    return Charge.objects.get(enrollment=enrollment, term=term, fee_type=FeeType.TUITION)


def reduce(registrar: User, charge: Charge, percent: str, reason: str = "تفوّق أكاديمي") -> None:
    fees.discount_tuition(
        actor=registrar,
        charge_id=charge.pk,
        percent=Decimal(percent),
        reason=reason,
        attempt_key=key(),
    )


def another_student(registrar: User, enrollment: Enrollment) -> Enrollment:
    """A second student in the same program and year, paying in pounds too."""
    student = admit(
        registrar,
        enrollment.program,
        enrollment.admission_year,
        id_document_no="S2200002",
        name_ar="عمر يوسف أحمد",
        name_en="Omar Yousif Ahmed",
    )
    return student.enrollments.get()


def part(charge: Charge, percent: str) -> Decimal:
    return (charge.original * Decimal(percent) / 100).quantize(Decimal("0.01"))


@pytest.mark.django_db
def test_each_delegation_says_what_was_reduced_under_it(
    academic: User,
    registrar: User,
    ba_registrar: User,
    enrollment: Enrollment,
    dollar_enrollment: Enrollment,
    ba_enrollment: Enrollment,
    first_term: Term,
) -> None:
    delegation = delegate(academic, registrar, "30")
    pounds = tuition(registrar, enrollment, first_term)
    more_pounds = tuition(registrar, another_student(registrar, enrollment), first_term)
    dollars = tuition(registrar, dollar_enrollment, first_term)
    reduce(registrar, pounds, "20")
    reduce(registrar, more_pounds, "5")
    reduce(registrar, dollars, "10")
    # Another registrar's reductions, under their own delegation, are theirs alone.
    other = delegate(academic, ba_registrar, "40")
    reduce(ba_registrar, tuition(ba_registrar, ba_enrollment, first_term), "25")

    uses = {one.delegation: one for one in services.delegation_use(academic)}
    use = uses[delegation.pk]

    assert (use.delegation, use.registrar_name, use.max_percent) == (
        delegation.pk,
        registrar.full_name,
        Decimal("30.00"),
    )
    assert (use.state, use.used_count, use.highest_percent) == ("in_force", 3, Decimal("20.00"))
    # Each currency summed on its own, never added to another.
    assert pounds.currency_id != dollars.currency_id
    assert sorted((one.currency, one.amount) for one in use.used) == sorted(
        [
            (pounds.currency_id, part(pounds, "20") + part(more_pounds, "5")),
            (dollars.currency_id, part(dollars, "10")),
        ]
    )
    assert (uses[other.pk].used_count, uses[other.pk].highest_percent) == (1, Decimal("25.00"))
    assert use.reference == "قرار الشؤون العلمية ١٢"
    assert use.granted_by_name == academic.full_name


@pytest.mark.django_db
def test_an_unused_delegation_says_so(academic: User, registrar: User) -> None:
    delegate(academic, registrar)

    [use] = services.delegation_use(academic)

    assert (use.used_count, use.highest_percent, use.used) == (0, None, [])


@pytest.mark.django_db
def test_in_force_only_leaves_out_the_withdrawn_and_the_ended(
    academic: User, registrar: User, ba_registrar: User
) -> None:
    today = timezone.localdate()
    # A delegation that ran its course: past days cannot be granted, so it is written as it was.
    ended = DiscountDelegation.objects.create(
        registrar=registrar,
        granted_by=academic,
        max_percent=Decimal("20"),
        valid_from=today - timedelta(days=60),
        valid_to=today - timedelta(days=31),
        reference="قرار سابق",
    )
    # Withdrawn before its first day: withdrawn all the same.
    withdrawn = delegate(academic, ba_registrar, valid_from=today + timedelta(days=5))
    access.revoke_discount_delegation(
        actor=academic, delegation_id=withdrawn.pk, reason="انتهى الغرض"
    )
    # Today is its last day, and it is still in force.
    current = delegate(academic, registrar, valid_from=today, valid_to=today)
    upcoming = delegate(academic, ba_registrar, valid_from=today + timedelta(days=10))

    every = services.delegation_use(academic)
    in_force = services.delegation_use(academic, in_force_only=True)

    # The latest first: by first day, then the latest granted.
    assert [one.delegation for one in every] == [upcoming.pk, withdrawn.pk, current.pk, ended.pk]
    assert [one.delegation for one in in_force] == [current.pk]
    assert [one.state for one in every] == ["upcoming", "revoked", "in_force", "ended"]
    assert every[1].revoke_reason == "انتهى الغرض"
    assert every[1].revoked_at is not None


@pytest.mark.django_db
def test_a_registrar_sees_only_their_own_and_academic_affairs_and_the_chief_see_all(
    academic: User,
    registrar: User,
    ba_registrar: User,
    chief: User,
    make_user: MakeUser,
) -> None:
    mine = delegate(academic, registrar)
    theirs = delegate(academic, ba_registrar)

    def seen(user: User) -> list[int]:
        return sorted(one.delegation for one in services.delegation_use(user))

    assert seen(registrar) == [mine.pk]
    assert seen(ba_registrar) == [theirs.pk]
    assert seen(academic) == sorted([mine.pk, theirs.pk])
    assert seen(chief) == sorted([mine.pk, theirs.pk])
    assert seen(make_user("بلا دور")) == []
    assert services.discounts_under(ba_registrar, mine.pk) is None


@pytest.mark.django_db
def test_each_use_opens_the_reductions_made_under_it(
    academic: User,
    registrar: User,
    enrollment: Enrollment,
    first_term: Term,
    client_for: ClientFor,
    ba_registrar: User,
    ba_enrollment: Enrollment,
) -> None:
    delegation = delegate(academic, registrar)
    charge = tuition(registrar, enrollment, first_term)
    reduce(registrar, charge, "15", reason="ظروف أسرية")
    reduce(registrar, tuition(registrar, another_student(registrar, enrollment), first_term), "5")
    # Under another delegation: not listed under this one.
    delegate(academic, ba_registrar)
    reduce(ba_registrar, tuition(ba_registrar, ba_enrollment, first_term), "25")
    path = f"{REPORT}{delegation.pk}/discounts/"

    response = client_for(academic).get(path)

    assert response.status_code == 200, response.content
    # The latest first.
    latest, row = response.json()
    assert latest["percent"] == "5.00"
    student = enrollment.student
    assert (row["student"], row["system_no"], row["student_name"]) == (
        student.pk,
        student.system_no,
        student.name_ar,
    )
    assert (row["percent"], row["reason"], row["currency"]) == (
        "15.00",
        "ظروف أسرية",
        charge.currency_id,
    )
    assert row["term"] == str(first_term)
    assert row["decided_by_name"] == registrar.full_name
    assert client_for(ba_registrar).get(path).status_code == 404


@pytest.mark.django_db
def test_over_http_with_amounts_as_text(
    academic: User,
    registrar: User,
    enrollment: Enrollment,
    first_term: Term,
    client_for: ClientFor,
) -> None:
    delegate(academic, registrar)
    reduce(registrar, tuition(registrar, enrollment, first_term), "10")

    every = client_for(academic).get(REPORT)
    in_force = client_for(academic).get(REPORT, {"in_force": "true"})

    assert every.status_code == 200, every.content
    body = every.json()
    assert body["in_force_only"] is False
    assert in_force.json()["in_force_only"] is True
    [use] = body["delegations"]
    assert isinstance(use["used"][0]["amount"], str)
    assert (use["max_percent"], use["highest_percent"]) == ("50.00", "10.00")
