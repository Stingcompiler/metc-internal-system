"""Academic affairs delegates tuition discounts to a registrar, up to a ceiling, for a period."""

import threading
from collections.abc import Callable
from datetime import date, timedelta
from decimal import Decimal
from typing import Any

import pytest
from django.db import IntegrityError, connection, transaction
from django.utils import timezone

from apps.access import policy, services
from apps.access.models import DiscountDelegation, Role
from apps.audit.models import AuditEvent
from apps.college.models import Department
from apps.identity.models import User
from apps.kernel.errors import DomainError
from conftest import Assign, ClientFor, MakeUser


def today() -> date:
    return timezone.localdate()


@pytest.fixture
def academic(make_user: MakeUser, assign: Assign) -> User:
    user = make_user("الشؤون العلمية")
    assign(user, Role.ACADEMIC_AFFAIRS)
    return user


@pytest.fixture
def registrar(make_user: MakeUser, assign: Assign, it_department: Department) -> User:
    user = make_user("مسجل التقانة")
    assign(user, Role.REGISTRAR, it_department)
    return user


def grant(actor: User, registrar: User, **changes: Any) -> DiscountDelegation:
    values: dict[str, Any] = {
        "registrar_id": registrar.pk,
        "max_percent": Decimal("25"),
        "valid_from": today(),
        "valid_to": today() + timedelta(days=30),
        "reference": "قرار الشؤون العلمية ٧",
    }
    return services.grant_discount_delegation(actor=actor, **{**values, **changes})


def refusal(action: Callable[[], Any]) -> str:
    with pytest.raises(DomainError) as caught:
        action()
    return caught.value.code


# Granting.


@pytest.mark.django_db
def test_academic_affairs_delegates_and_the_registrar_may_then_discount(
    academic: User, registrar: User
) -> None:
    assert not policy.can_discount(registrar)

    delegation = grant(academic, registrar)

    assert delegation.max_percent == Decimal("25")
    assert delegation.granted_by == academic
    assert policy.can_discount(registrar)
    assert "discounts.grant" in policy.permissions_for(registrar)
    assert "discounts.delegate" in policy.permissions_for(academic)
    assert "discounts.delegate" not in policy.permissions_for(registrar)
    event = AuditEvent.objects.get(action="access.discount_delegated")
    assert event.actor == academic
    assert event.data["max_percent"] == "25"


@pytest.mark.django_db
@pytest.mark.parametrize("role", [Role.CHIEF_REGISTRAR, Role.REGISTRAR, Role.FINANCE_MANAGER])
def test_only_academic_affairs_delegates(
    make_user: MakeUser, assign: Assign, registrar: User, role: str
) -> None:
    other = make_user("غير الشؤون العلمية")
    assign(other, role, None)

    assert refusal(lambda: grant(other, registrar)) == "ROLE_REQUIRED"
    assert not DiscountDelegation.objects.exists()


@pytest.mark.django_db
def test_a_chief_registrar_may_be_delegated(
    make_user: MakeUser, assign: Assign, academic: User
) -> None:
    chief = make_user("كبير المسجلين")
    assign(chief, Role.CHIEF_REGISTRAR)

    grant(academic, chief)

    assert policy.can_discount(chief)


@pytest.mark.django_db
def test_only_a_registrar_is_delegated(
    make_user: MakeUser, assign: Assign, academic: User, it_department: Department
) -> None:
    clerk = make_user("محاسب")
    assign(clerk, Role.ACCOUNTANT, it_department)

    assert refusal(lambda: grant(academic, clerk)) == "NOT_A_REGISTRAR"


@pytest.mark.django_db
def test_no_one_delegates_to_oneself(
    assign: Assign, academic: User, it_department: Department
) -> None:
    assign(academic, Role.REGISTRAR, it_department)

    assert refusal(lambda: grant(academic, academic)) == "SELF_DELEGATION"


@pytest.mark.django_db
@pytest.mark.parametrize("percent", ["0", "-5", "100.01", "12.345"])
def test_the_ceiling_is_a_percent_in_cents(academic: User, registrar: User, percent: str) -> None:
    assert refusal(lambda: grant(academic, registrar, max_percent=Decimal(percent))) == (
        "PERCENT_INVALID"
    )


@pytest.mark.django_db
def test_a_ceiling_of_the_whole_is_allowed(academic: User, registrar: User) -> None:
    assert grant(academic, registrar, max_percent=Decimal("100")).max_percent == 100


@pytest.mark.django_db
def test_the_period_runs_forward_and_is_not_over(academic: User, registrar: User) -> None:
    yesterday = today() - timedelta(days=1)

    assert refusal(lambda: grant(academic, registrar, valid_to=yesterday)) == "PERIOD_INVALID"
    assert (
        refusal(
            lambda: grant(
                academic, registrar, valid_from=yesterday - timedelta(days=9), valid_to=yesterday
            )
        )
        == "PERIOD_PAST"
    )


@pytest.mark.django_db
def test_the_reference_is_required(academic: User, registrar: User) -> None:
    assert refusal(lambda: grant(academic, registrar, reference="  ")) == "REFERENCE_REQUIRED"


@pytest.mark.django_db
def test_a_second_delegation_over_the_same_days_is_refused_until_the_first_is_withdrawn(
    academic: User, registrar: User
) -> None:
    first = grant(academic, registrar)

    assert (
        refusal(
            lambda: grant(
                academic,
                registrar,
                valid_from=today() + timedelta(days=30),
                valid_to=today() + timedelta(days=60),
            )
        )
        == "DELEGATION_OVERLAP"
    )

    services.revoke_discount_delegation(actor=academic, delegation_id=first.pk, reason="سقف جديد")
    second = grant(academic, registrar, max_percent=Decimal("40"))
    assert second.max_percent == 40


@pytest.mark.django_db
def test_the_next_period_may_follow_the_last_day(academic: User, registrar: User) -> None:
    grant(academic, registrar)

    later = grant(
        academic,
        registrar,
        valid_from=today() + timedelta(days=31),
        valid_to=today() + timedelta(days=60),
    )

    assert later.pk is not None


@pytest.mark.django_db(transaction=True)
def test_two_grants_at_once_leave_one_delegation(
    make_user: MakeUser, assign: Assign, it_department: Department
) -> None:
    first, second = make_user("شؤون علمية ١"), make_user("شؤون علمية ٢")
    assign(first, Role.ACADEMIC_AFFAIRS)
    assign(second, Role.ACADEMIC_AFFAIRS)
    clerk = make_user("مسجل")
    assign(clerk, Role.REGISTRAR, it_department)
    barrier = threading.Barrier(2)
    outcomes: list[str] = []

    def delegate(actor: User) -> None:
        try:
            barrier.wait(timeout=10)
            grant(actor, clerk)
            outcomes.append("granted")
        except DomainError as error:
            outcomes.append(error.code)
        finally:
            connection.close()

    threads = [threading.Thread(target=delegate, args=(actor,)) for actor in (first, second)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=30)

    assert sorted(outcomes) == ["DELEGATION_OVERLAP", "granted"]
    assert DiscountDelegation.objects.filter(registrar=clerk).count() == 1


# Withdrawing.


@pytest.mark.django_db
def test_withdrawing_ends_the_delegation_and_keeps_it(academic: User, registrar: User) -> None:
    delegation = grant(academic, registrar)

    services.revoke_discount_delegation(
        actor=academic, delegation_id=delegation.pk, reason="انتهاء الحاجة"
    )

    delegation.refresh_from_db()
    assert delegation.revoked_by == academic
    assert delegation.revoke_reason == "انتهاء الحاجة"
    assert not policy.can_discount(registrar)
    assert AuditEvent.objects.filter(action="access.discount_delegation_revoked").count() == 1
    assert (
        refusal(
            lambda: services.revoke_discount_delegation(
                actor=academic, delegation_id=delegation.pk, reason="مرة ثانية"
            )
        )
        == "DELEGATION_ALREADY_REVOKED"
    )


@pytest.mark.django_db
def test_withdrawing_needs_a_reason_and_academic_affairs(
    make_user: MakeUser, assign: Assign, academic: User, registrar: User
) -> None:
    delegation = grant(academic, registrar)
    chief = make_user("كبير المسجلين")
    assign(chief, Role.CHIEF_REGISTRAR)

    assert (
        refusal(
            lambda: services.revoke_discount_delegation(
                actor=academic, delegation_id=delegation.pk, reason=" "
            )
        )
        == "REASON_REQUIRED"
    )
    assert (
        refusal(
            lambda: services.revoke_discount_delegation(
                actor=chief, delegation_id=delegation.pk, reason="سبب"
            )
        )
        == "ROLE_REQUIRED"
    )
    assert (
        refusal(
            lambda: services.revoke_discount_delegation(
                actor=academic, delegation_id=delegation.pk + 1, reason="سبب"
            )
        )
        == "DELEGATION_NOT_FOUND"
    )


@pytest.mark.django_db
def test_a_delegation_is_in_force_only_within_its_days(academic: User, registrar: User) -> None:
    grant(
        academic,
        registrar,
        valid_from=today() + timedelta(days=1),
        valid_to=today() + timedelta(days=5),
    )

    assert not policy.can_discount(registrar)
    assert DiscountDelegation.objects.in_force(today() + timedelta(days=5)).count() == 1
    assert DiscountDelegation.objects.in_force(today() + timedelta(days=6)).count() == 0


@pytest.mark.django_db
def test_a_registrar_who_lost_the_role_may_not_discount(
    academic: User, registrar: User, assign: Assign
) -> None:
    grant(academic, registrar)
    registrar.role_assignments.update(revoked_at=timezone.now(), revoke_reason="نُقل")

    assert not policy.can_discount(registrar)


# Reading.


@pytest.mark.django_db
def test_academic_affairs_and_the_chief_registrar_see_every_delegation_a_registrar_own(
    make_user: MakeUser,
    assign: Assign,
    academic: User,
    registrar: User,
    it_department: Department,
    client_for: ClientFor,
) -> None:
    other = make_user("مسجل آخر")
    assign(other, Role.REGISTRAR, it_department)
    chief = make_user("كبير المسجلين")
    assign(chief, Role.CHIEF_REGISTRAR, mfa=True)
    mine = grant(academic, registrar)
    grant(academic, other)

    def listed(user: User) -> list[int]:
        response = client_for(user).get("/api/v1/access/discount-delegations/")
        assert response.status_code == 200, response.content
        return sorted(row["id"] for row in response.json()["results"])

    assert len(listed(academic)) == 2
    assert len(listed(chief)) == 2
    assert listed(registrar) == [mine.pk]
    one = client_for(academic).get(
        "/api/v1/access/discount-delegations/", {"registrar": registrar.pk}
    )
    assert [row["id"] for row in one.json()["results"]] == [mine.pk]


@pytest.mark.django_db
def test_the_list_says_which_delegation_is_in_force(
    academic: User, registrar: User, client_for: ClientFor
) -> None:
    live = grant(academic, registrar)
    services.revoke_discount_delegation(actor=academic, delegation_id=live.pk, reason="سبب")
    later = grant(academic, registrar)

    rows = client_for(academic).get("/api/v1/access/discount-delegations/").json()["results"]
    in_force = client_for(academic).get(
        "/api/v1/access/discount-delegations/", {"in_force": "true"}
    )

    assert {row["id"]: row["in_force"] for row in rows} == {live.pk: False, later.pk: True}
    assert [row["id"] for row in in_force.json()["results"]] == [later.pk]
    assert rows[0]["max_percent"] == "25.00"


@pytest.mark.django_db
def test_granting_through_the_api_takes_the_percent_as_text(
    academic: User, registrar: User, client_for: ClientFor
) -> None:
    body = {
        "registrar_id": registrar.pk,
        "valid_from": today().isoformat(),
        "valid_to": today().isoformat(),
        "reference": "قرار",
    }
    client = client_for(academic)

    as_number = client.post(
        "/api/v1/access/discount-delegations/", {**body, "max_percent": 25}, format="json"
    )
    as_text = client.post(
        "/api/v1/access/discount-delegations/", {**body, "max_percent": "25"}, format="json"
    )

    assert as_number.status_code == 400
    assert as_text.status_code == 201, as_text.content
    assert as_text.json()["registrar"]["id"] == registrar.pk


# What the database refuses on its own.


def _refused(action: Callable[[], Any]) -> bool:
    try:
        with transaction.atomic():
            action()
    except IntegrityError:
        return True
    return False


@pytest.mark.django_db
def test_the_database_keeps_one_delegation_a_day_and_its_terms_fixed(
    academic: User, registrar: User
) -> None:
    delegation = grant(academic, registrar)

    def overlapping() -> None:
        DiscountDelegation.objects.create(
            registrar=registrar,
            max_percent=10,
            valid_from=today() + timedelta(days=3),
            valid_to=today() + timedelta(days=4),
            reference="ثانٍ",
            granted_by=academic,
        )

    def to_oneself() -> None:
        DiscountDelegation.objects.create(
            registrar=academic,
            max_percent=10,
            valid_from=today(),
            valid_to=today(),
            reference="لنفسه",
            granted_by=academic,
        )

    def raise_ceiling() -> None:
        DiscountDelegation.objects.filter(pk=delegation.pk).update(max_percent=90)

    def remove() -> None:
        DiscountDelegation.objects.filter(pk=delegation.pk).delete()

    def withdraw_without_reason() -> None:
        DiscountDelegation.objects.filter(pk=delegation.pk).update(
            revoked_at=timezone.now(), revoked_by=academic
        )

    assert _refused(overlapping)
    assert _refused(to_oneself)
    assert _refused(raise_ceiling)
    assert _refused(remove)
    assert _refused(withdraw_without_reason)

    DiscountDelegation.objects.filter(pk=delegation.pk).update(
        revoked_at=timezone.now(), revoked_by=academic, revoke_reason="سبب"
    )

    def change_after_withdrawal() -> None:
        DiscountDelegation.objects.filter(pk=delegation.pk).update(revoke_reason="سبب آخر")

    assert _refused(change_after_withdrawal)
    overlapping()  # Once the first is withdrawn, the same days may be delegated again.


# Whom to delegate to.

REGISTRARS = "/api/v1/access/discount-delegations/registrars/"


@pytest.mark.django_db
def test_academic_affairs_chooses_among_those_who_write_student_files(
    academic: User,
    registrar: User,
    make_user: MakeUser,
    assign: Assign,
    it_department: Department,
    business_department: Department,
    client_for: ClientFor,
) -> None:
    # Two departments for one registrar, named once each.
    assign(registrar, Role.REGISTRAR, business_department)
    # All departments through one role, whatever another role adds.
    chief = make_user("كبير المسجلين")
    assign(chief, Role.CHIEF_REGISTRAR)
    assign(chief, Role.REGISTRAR, business_department)
    accountant = make_user("محاسب التقانة")
    assign(accountant, Role.ACCOUNTANT, it_department)
    gone = make_user("مسجل غادر")
    assign(gone, Role.REGISTRAR, it_department)
    gone.is_active = False
    gone.save()
    ended = make_user("مسجل انتهى تكليفه")
    assign(
        ended,
        Role.REGISTRAR,
        it_department,
        ends_at=timezone.now() - timedelta(days=1),
        starts_at=timezone.now() - timedelta(days=30),
    )
    # Academic affairs that also registers is not offered to itself.
    assign(academic, Role.REGISTRAR, it_department)

    response = client_for(academic).get(REGISTRARS)

    assert response.status_code == 200, response.content
    assert sorted((one["full_name"], one["departments"]) for one in response.json()) == [
        ("كبير المسجلين", []),
        ("مسجل التقانة", ["إدارة الأعمال", "تقانة المعلومات"]),
    ]


@pytest.mark.django_db
def test_only_who_delegates_reads_whom_to_delegate_to(
    registrar: User,
    make_user: MakeUser,
    assign: Assign,
    business_department: Department,
    client_for: ClientFor,
) -> None:
    assign(make_user("مسجل الأعمال"), Role.REGISTRAR, business_department)

    response = client_for(registrar).get(REGISTRARS)

    assert response.status_code == 403
    assert policy.delegable_registrars(registrar) == []
