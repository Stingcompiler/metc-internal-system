"""A registrar reduces one term's tuition under a delegation from academic affairs.

The plan's acceptance case: a discount on the registration fee, above the
delegation's ceiling, or on a term of a closed year is refused by the server.
"""

import threading
import time
from collections.abc import Callable
from datetime import timedelta
from decimal import Decimal
from typing import Any

import pytest
from django.db import IntegrityError, connection, transaction
from django.utils import timezone

from apps.access.models import DiscountDelegation, Role
from apps.audit.models import AuditEvent
from apps.college.models import Department, FeeType, Term
from apps.college.tests.closing import close_directly
from apps.fees import services
from apps.fees.models import Charge, Discount
from apps.identity.models import User
from apps.kernel.errors import DomainError
from apps.payments import services as payments
from apps.permits import services as permits
from apps.students.models import Enrollment, TermRegistration
from apps.treasury.models import CashSession
from conftest import Assign, ClientFor, MakeUser

KEY = "discount-attempt-key-0001"
OTHER_KEY = "discount-attempt-key-0002"


@pytest.fixture
def academic(make_user: MakeUser, assign: Assign) -> User:
    user = make_user("الشؤون العلمية")
    assign(user, Role.ACADEMIC_AFFAIRS)
    return user


def delegate(
    registrar: User, granted_by: User, ceiling: str = "50", **changes: Any
) -> DiscountDelegation:
    today = timezone.localdate()
    values: dict[str, Any] = {
        "max_percent": Decimal(ceiling),
        "valid_from": today,
        "valid_to": today + timedelta(days=30),
        "reference": "قرار الشؤون العلمية",
    }
    return DiscountDelegation.objects.create(
        registrar=registrar, granted_by=granted_by, **{**values, **changes}
    )


@pytest.fixture
def registered(registrar: User, enrollment: Enrollment, first_term: Term) -> Enrollment:
    """Tuition 600,000 pounds a year: 300,000 a term, and 50,000 registration a term."""
    services.register_for_term(
        actor=registrar, enrollment_id=enrollment.pk, term_id=first_term.pk, semester_no=1
    )
    return enrollment


def share(enrollment: Enrollment, term: Term, fee_type: str = FeeType.TUITION) -> Charge:
    return Charge.objects.get(enrollment=enrollment, term=term, fee_type=fee_type)


def discount(actor: User, charge: Charge, percent: str = "10", **changes: Any) -> Discount:
    values: dict[str, Any] = {
        "charge_id": charge.pk,
        "percent": Decimal(percent),
        "reason": "تفوّق أكاديمي",
        "attempt_key": KEY,
    }
    return services.discount_tuition(actor=actor, **{**values, **changes})


def refusal(action: Callable[[], Any]) -> str:
    with pytest.raises(DomainError) as caught:
        action()
    return caught.value.code


# The command.


@pytest.mark.django_db
def test_a_delegated_registrar_reduces_one_terms_tuition(
    registrar: User, academic: User, registered: Enrollment, first_term: Term
) -> None:
    delegation = delegate(registrar, academic)
    tuition = share(registered, first_term)

    granted = discount(registrar, tuition, "10")

    tuition.refresh_from_db()
    assert granted.amount == Decimal("30000.00")
    assert granted.delegation == delegation
    assert granted.decided_by == registrar
    assert (tuition.original, tuition.discount, tuition.net) == (
        Decimal("300000.00"),
        Decimal("30000.00"),
        Decimal("270000.00"),
    )
    statement = services.statement(registrar, registered.pk)
    assert statement.terms[0].net == Decimal("320000.00")
    event = AuditEvent.objects.get(action="fees.discount")
    assert event.data["amount"] == "30000.00"
    assert event.data["delegation_id"] == delegation.pk


@pytest.mark.django_db
def test_the_other_term_and_the_annual_figure_are_left_as_they_were(
    registrar: User, academic: User, registered: Enrollment, first_term: Term, second_term: Term
) -> None:
    delegate(registrar, academic)

    discount(registrar, share(registered, first_term), "50")

    registered.refresh_from_db()
    assert share(registered, second_term).net == Decimal("300000.00")
    assert registered.tuition_annual_net == Decimal("600000.00")


@pytest.mark.django_db
def test_the_amount_is_rounded_half_up_to_the_cent(
    registrar: User, academic: User, enrollment: Enrollment, first_term: Term
) -> None:
    delegate(registrar, academic, "100")
    # A share of 250.00: 0.01% of it is 0.025, which rounds up, not to the even cent.
    tuition = Charge.objects.create(
        enrollment=enrollment,
        term=first_term,
        fee_type=FeeType.TUITION,
        currency_id=enrollment.currency_id,
        original=Decimal("250.00"),
        net=Decimal("250.00"),
        created_by=registrar,
    )

    granted = discount(registrar, tuition, "0.01")

    assert granted.amount == Decimal("0.03")


@pytest.mark.django_db
def test_a_percent_too_small_to_take_a_cent_is_refused(
    registrar: User, academic: User, enrollment: Enrollment, first_term: Term
) -> None:
    delegate(registrar, academic)
    tuition = Charge.objects.create(
        enrollment=enrollment,
        term=first_term,
        fee_type=FeeType.TUITION,
        currency_id=enrollment.currency_id,
        original=Decimal("10.00"),
        net=Decimal("10.00"),
        created_by=registrar,
    )

    assert refusal(lambda: discount(registrar, tuition, "0.01")) == "DISCOUNT_TOO_SMALL"


@pytest.mark.django_db
def test_the_whole_term_may_be_discounted_within_a_full_delegation(
    registrar: User, academic: User, registered: Enrollment, first_term: Term
) -> None:
    delegate(registrar, academic, "100")

    discount(registrar, share(registered, first_term), "100")

    assert share(registered, first_term).net == Decimal("0.00")


# The plan's three refusals.


@pytest.mark.django_db
def test_the_registration_share_is_never_discounted(
    registrar: User, academic: User, registered: Enrollment, first_term: Term
) -> None:
    delegate(registrar, academic)
    registration = share(registered, first_term, FeeType.REGISTRATION)

    assert refusal(lambda: discount(registrar, registration)) == "NOT_TUITION"
    registration.refresh_from_db()
    assert registration.discount == 0
    assert not Discount.objects.exists()


@pytest.mark.django_db
def test_a_discount_above_the_ceiling_is_refused(
    registrar: User, academic: User, registered: Enrollment, first_term: Term
) -> None:
    delegate(registrar, academic, "25")
    tuition = share(registered, first_term)

    assert refusal(lambda: discount(registrar, tuition, "25.01")) == "ABOVE_DELEGATION"
    assert discount(registrar, tuition, "25").amount == Decimal("75000.00")


@pytest.mark.django_db
def test_a_term_of_a_closed_year_is_not_discounted(
    registrar: User, academic: User, registered: Enrollment, first_term: Term
) -> None:
    delegate(registrar, academic)
    close_directly(first_term.year_id)

    assert refusal(lambda: discount(registrar, share(registered, first_term))) == "YEAR_CLOSED"
    assert not Discount.objects.exists()


@pytest.mark.django_db
@pytest.mark.parametrize("percent", ["0", "-1", "100.01", "12.345"])
def test_the_discount_is_a_percent_in_cents(
    registrar: User, academic: User, registered: Enrollment, first_term: Term, percent: str
) -> None:
    delegate(registrar, academic, "100")

    assert refusal(lambda: discount(registrar, share(registered, first_term), percent)) == (
        "PERCENT_INVALID"
    )


@pytest.mark.django_db
def test_the_reason_is_required(
    registrar: User, academic: User, registered: Enrollment, first_term: Term
) -> None:
    delegate(registrar, academic)

    assert refusal(lambda: discount(registrar, share(registered, first_term), reason=" ")) == (
        "REASON_REQUIRED"
    )


# Who may.


@pytest.mark.django_db
def test_without_a_delegation_in_force_there_is_no_discount(
    registrar: User, academic: User, registered: Enrollment, first_term: Term
) -> None:
    tuition = share(registered, first_term)
    yesterday = timezone.localdate() - timedelta(days=1)

    assert refusal(lambda: discount(registrar, tuition)) == "NO_DELEGATION"
    delegate(registrar, academic, valid_from=yesterday - timedelta(days=5), valid_to=yesterday)
    assert refusal(lambda: discount(registrar, tuition)) == "NO_DELEGATION"
    tomorrow = timezone.localdate() + timedelta(days=1)
    delegate(registrar, academic, valid_from=tomorrow, valid_to=tomorrow)
    assert refusal(lambda: discount(registrar, tuition)) == "NO_DELEGATION"


@pytest.mark.django_db
def test_a_withdrawn_delegation_grants_nothing(
    registrar: User, academic: User, registered: Enrollment, first_term: Term
) -> None:
    delegation = delegate(registrar, academic)
    DiscountDelegation.objects.filter(pk=delegation.pk).update(
        revoked_at=timezone.now(), revoked_by=academic, revoke_reason="سحب"
    )

    assert refusal(lambda: discount(registrar, share(registered, first_term))) == "NO_DELEGATION"


@pytest.mark.django_db
def test_another_registrars_delegation_does_not_count(
    make_user: MakeUser,
    assign: Assign,
    it_department: Department,
    registrar: User,
    academic: User,
    registered: Enrollment,
    first_term: Term,
) -> None:
    colleague = make_user("مسجل آخر")
    assign(colleague, Role.REGISTRAR, it_department)
    delegate(colleague, academic)

    assert refusal(lambda: discount(registrar, share(registered, first_term))) == "NO_DELEGATION"


@pytest.mark.django_db
def test_a_registrar_outside_the_department_does_not_reach_the_charge(
    make_user: MakeUser,
    assign: Assign,
    business_department: Department,
    academic: User,
    registered: Enrollment,
    first_term: Term,
) -> None:
    outsider = make_user("مسجل إدارة الأعمال")
    assign(outsider, Role.REGISTRAR, business_department)
    delegate(outsider, academic)

    assert refusal(lambda: discount(outsider, share(registered, first_term))) == (
        "CHARGE_NOT_FOUND"
    )


@pytest.mark.django_db
def test_finance_does_not_discount(
    accountant: User, academic: User, registered: Enrollment, first_term: Term
) -> None:
    assert refusal(lambda: discount(accountant, share(registered, first_term))) == "ROLE_REQUIRED"


# Once, and only once.


@pytest.mark.django_db
def test_sent_again_with_the_same_key_it_answers_with_the_first_discount(
    registrar: User, academic: User, registered: Enrollment, first_term: Term
) -> None:
    delegate(registrar, academic)
    tuition = share(registered, first_term)

    first = discount(registrar, tuition)
    again = discount(registrar, tuition)

    assert again.pk == first.pk
    assert Discount.objects.count() == 1
    assert share(registered, first_term).net == Decimal("270000.00")


@pytest.mark.django_db
def test_a_second_discount_on_the_same_term_is_refused(
    registrar: User, academic: User, registered: Enrollment, first_term: Term
) -> None:
    delegate(registrar, academic)
    tuition = share(registered, first_term)
    discount(registrar, tuition)

    assert refusal(lambda: discount(registrar, tuition, "20", attempt_key=OTHER_KEY)) == (
        "ALREADY_DISCOUNTED"
    )
    assert share(registered, first_term).net == Decimal("270000.00")


@pytest.mark.django_db
def test_the_same_key_for_another_request_is_refused(
    registrar: User, academic: User, registered: Enrollment, first_term: Term
) -> None:
    delegate(registrar, academic)
    tuition = share(registered, first_term)
    discount(registrar, tuition)

    assert refusal(lambda: discount(registrar, tuition, "20")) == "ATTEMPT_KEY_REUSED"


@pytest.mark.django_db
def test_a_replay_after_the_department_was_withdrawn_is_refused(
    registrar: User, academic: User, registered: Enrollment, first_term: Term
) -> None:
    delegate(registrar, academic)
    tuition = share(registered, first_term)
    discount(registrar, tuition)
    registrar.role_assignments.update(revoked_at=timezone.now(), revoke_reason="نُقل")

    assert refusal(lambda: discount(registrar, tuition)) == "ROLE_REQUIRED"


@pytest.mark.django_db
def test_a_replay_after_moving_to_another_department_is_refused(
    assign: Assign,
    business_department: Department,
    registrar: User,
    academic: User,
    registered: Enrollment,
    first_term: Term,
) -> None:
    delegate(registrar, academic)
    tuition = share(registered, first_term)
    discount(registrar, tuition)
    registrar.role_assignments.update(revoked_at=timezone.now(), revoke_reason="نُقل")
    assign(registrar, Role.REGISTRAR, business_department)

    assert refusal(lambda: discount(registrar, tuition)) == "CHARGE_NOT_FOUND"


@pytest.mark.django_db(transaction=True)
def test_two_discounts_of_one_term_at_once_grant_one(
    make_user: MakeUser,
    assign: Assign,
    it_department: Department,
    registrar: User,
    academic: User,
    registered: Enrollment,
    first_term: Term,
) -> None:
    colleague = make_user("مسجل آخر")
    assign(colleague, Role.REGISTRAR, it_department)
    delegate(registrar, academic)
    delegate(colleague, academic)
    tuition = share(registered, first_term)
    barrier = threading.Barrier(2)
    outcomes: list[str] = []

    def reduce(actor: User, percent: str) -> None:
        try:
            barrier.wait(timeout=10)
            discount(actor, tuition, percent)
            outcomes.append("granted")
        except DomainError as error:
            outcomes.append(error.code)
        finally:
            connection.close()

    calls = ((registrar, "10"), (colleague, "20"))
    threads = [threading.Thread(target=reduce, args=call) for call in calls]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=30)

    assert sorted(outcomes) == ["ALREADY_DISCOUNTED", "granted"]
    granted = Discount.objects.get()
    assert share(registered, first_term).discount == granted.amount


@pytest.mark.django_db(transaction=True)
def test_a_discount_waits_for_a_withdrawal_under_way_and_then_finds_no_delegation(
    registrar: User, academic: User, registered: Enrollment, first_term: Term
) -> None:
    delegation = delegate(registrar, academic)
    tuition = share(registered, first_term)
    held = threading.Event()
    outcomes: list[str] = []

    def withdraw() -> None:
        try:
            with transaction.atomic():
                DiscountDelegation.objects.select_for_update().get(pk=delegation.pk)
                held.set()
                time.sleep(0.5)
                DiscountDelegation.objects.filter(pk=delegation.pk).update(
                    revoked_at=timezone.now(), revoked_by=academic, revoke_reason="سحب"
                )
        finally:
            connection.close()

    def reduce() -> None:
        try:
            held.wait(timeout=10)
            discount(registrar, tuition)
            outcomes.append("granted")
        except DomainError as error:
            outcomes.append(error.code)
        finally:
            connection.close()

    threads = [threading.Thread(target=withdraw), threading.Thread(target=reduce)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=30)

    assert outcomes == ["NO_DELEGATION"]
    assert not Discount.objects.exists()


# What was paid, and the permit already issued.


@pytest.mark.django_db
def test_a_discount_below_what_was_paid_is_refused(
    registrar: User, academic: User, registered: Enrollment, first_term: Term
) -> None:
    delegate(registrar, academic)
    tuition = share(registered, first_term)
    Charge.objects.filter(pk=tuition.pk).update(paid=Decimal("280000.00"))

    assert refusal(lambda: discount(registrar, tuition, "10")) == "PAID_BEYOND_DISCOUNT"
    assert discount(registrar, tuition, "5").amount == Decimal("15000.00")


@pytest.mark.django_db
def test_a_discount_that_covers_what_is_left_completes_the_term(
    registrar: User, academic: User, registered: Enrollment, first_term: Term
) -> None:
    delegate(registrar, academic)
    Charge.objects.filter(pk=share(registered, first_term, FeeType.REGISTRATION).pk).update(
        paid=Decimal("50000.00")
    )
    Charge.objects.filter(pk=share(registered, first_term).pk).update(paid=Decimal("270000.00"))
    TermRegistration.objects.filter(enrollment=registered).update(
        payment_status=TermRegistration.Payment.REGISTERED
    )

    discount(registrar, share(registered, first_term), "10")

    registration = TermRegistration.objects.get(enrollment=registered, term=first_term)
    assert registration.payment_status == TermRegistration.Payment.FULLY_REGISTERED


@pytest.mark.django_db
def test_a_permit_issued_before_the_discount_is_refused_at_the_counter(
    registrar: User,
    academic: User,
    accountant: User,
    chief: User,
    registered: Enrollment,
    first_term: Term,
) -> None:
    delegate(registrar, academic)
    permit = permits.issue_permit(
        actor=registrar,
        enrollment_id=registered.pk,
        term_id=first_term.pk,
        expires_on=timezone.localdate() + timedelta(days=7),
        attempt_key="permit-before-discount-01",
    )
    discount(registrar, share(registered, first_term))
    CashSession.objects.create(business_date=timezone.localdate(), opened_by=chief)

    assert (
        refusal(
            lambda: payments.collect(
                actor=accountant,
                permit_id=permit.pk,
                parts=[payments.Part(method="cash", currency="SDG", amount=permit.total)],
                attempt_key="collect-after-discount-01",
            )
        )
        == "CHARGE_CHANGED"
    )


# Through the API.


@pytest.mark.django_db
def test_the_endpoint_answers_with_the_statement_after_the_discount(
    registrar: User,
    academic: User,
    registered: Enrollment,
    first_term: Term,
    client_for: ClientFor,
) -> None:
    delegate(registrar, academic)
    tuition = share(registered, first_term)
    url = f"/api/v1/fees/charges/{tuition.pk}/discount/"
    client = client_for(registrar)

    as_number = client.post(
        url, {"percent": 10, "reason": "تفوّق", "attempt_key": KEY}, format="json"
    )
    response = client.post(
        url, {"percent": "10", "reason": "تفوّق", "attempt_key": KEY}, format="json"
    )

    assert as_number.status_code == 400
    assert response.status_code == 201, response.content
    charges = {row["id"]: row for row in response.json()["terms"][0]["charges"]}
    assert charges[tuition.pk]["net"] == "270000.00"
    assert charges[tuition.pk]["discount_given"]["percent"] == "10.00"
    assert charges[tuition.pk]["discount_given"]["decided_by"]["id"] == registrar.pk
    registration = share(registered, first_term, FeeType.REGISTRATION)
    assert charges[registration.pk]["discount_given"] is None


@pytest.mark.django_db
def test_the_endpoint_refuses_above_the_ceiling_as_forbidden(
    registrar: User,
    academic: User,
    registered: Enrollment,
    first_term: Term,
    client_for: ClientFor,
) -> None:
    delegate(registrar, academic, "5")
    tuition = share(registered, first_term)

    response = client_for(registrar).post(
        f"/api/v1/fees/charges/{tuition.pk}/discount/",
        {"percent": "10", "reason": "تفوّق", "attempt_key": KEY},
        format="json",
    )

    assert response.status_code == 403
    assert response.json()["code"] == "ABOVE_DELEGATION"


# What the database refuses on its own.


def check_now() -> None:
    with connection.cursor() as cursor:
        cursor.execute("SET CONSTRAINTS ALL IMMEDIATE")
        cursor.execute("SET CONSTRAINTS ALL DEFERRED")


def _refused(action: Callable[[], Any]) -> bool:
    try:
        with transaction.atomic():
            action()
            check_now()
    except IntegrityError:
        return True
    return False


@pytest.mark.django_db
def test_the_database_keeps_the_charge_and_its_discount_together_and_fixed(
    registrar: User, academic: User, registered: Enrollment, first_term: Term
) -> None:
    delegation = delegate(registrar, academic)
    tuition = share(registered, first_term)
    # Run the checks still waiting from the registration, so each refusal below is its own.
    check_now()

    def reduce_without_record() -> None:
        Charge.objects.filter(pk=tuition.pk).update(
            discount=Decimal("1000.00"), net=Decimal("299000.00")
        )

    def record_without_reducing() -> None:
        Discount.objects.create(
            charge=tuition,
            percent=Decimal("10"),
            amount=Decimal("30000.00"),
            delegation=delegation,
            reason="سبب",
            decided_by=registrar,
        )

    assert _refused(reduce_without_record)
    assert _refused(record_without_reducing)

    granted = discount(registrar, tuition)
    check_now()

    def change() -> None:
        Discount.objects.filter(pk=granted.pk).update(percent=Decimal("5"))

    def remove() -> None:
        Discount.objects.filter(pk=granted.pk).delete()

    assert _refused(change)
    assert _refused(remove)


def written_directly(
    tuition: Charge,
    delegation: DiscountDelegation,
    by: User,
    percent: str = "10",
    amount: str | None = None,
    **record: Any,
) -> Callable[[], None]:
    """The charge reduced and its discount recorded together, as a faulty command would."""
    reduced = Decimal(amount or tuition.original * Decimal(percent) / 100)

    def write() -> None:
        Discount.objects.create(
            charge=tuition,
            percent=Decimal(percent),
            amount=reduced,
            delegation=delegation,
            reason="سبب",
            decided_by=by,
            **record,
        )
        Charge.objects.filter(pk=tuition.pk).update(
            discount=reduced, net=tuition.original - reduced
        )
        check_now()

    return write


def refused_as(match: str, write: Callable[[], None]) -> None:
    with pytest.raises(IntegrityError, match=match), transaction.atomic():
        write()


@pytest.mark.django_db
def test_the_database_grants_no_discount_outside_its_delegation(
    make_user: MakeUser,
    registrar: User,
    academic: User,
    registered: Enrollment,
    first_term: Term,
) -> None:
    # Review finding F-013: the plan refuses a discount beyond the delegation's ceiling or
    # days, and the database held only to the registration share and to the amount written.
    delegation = delegate(registrar, academic, ceiling="30")
    tuition = share(registered, first_term)
    check_now()
    yesterday = timezone.now() - timedelta(days=1)

    refused_as(
        "above the 30.00 percent of its delegation",
        written_directly(tuition, delegation, registrar, "50"),
    )
    refused_as(
        "outside the days of its delegation",
        written_directly(tuition, delegation, registrar, decided_at=yesterday),
    )
    refused_as(
        "by the registrar the delegation was given to",
        written_directly(tuition, delegation, make_user("مسجل آخر")),
    )
    refused_as(
        "is 30000.00, not 1.00",
        written_directly(tuition, delegation, registrar, amount="1.00"),
    )

    assert not Discount.objects.exists()
    # Within the delegation, the same direct write is taken.
    written_directly(tuition, delegation, registrar)()
    assert Discount.objects.get().amount == Decimal("30000.00")


@pytest.mark.django_db
def test_the_database_grants_no_discount_under_a_withdrawn_delegation(
    registrar: User, academic: User, registered: Enrollment, first_term: Term
) -> None:
    delegation = delegate(registrar, academic)
    DiscountDelegation.objects.filter(pk=delegation.pk).update(
        revoked_at=timezone.now() - timedelta(minutes=5), revoked_by=academic, revoke_reason="سحب"
    )
    tuition = share(registered, first_term)
    check_now()

    refused_as("was withdrawn", written_directly(tuition, delegation, registrar))

    assert not Discount.objects.exists()


@pytest.mark.django_db
def test_the_database_grants_no_discount_on_a_term_of_a_closed_year(
    registrar: User, academic: User, registered: Enrollment, first_term: Term
) -> None:
    delegation = delegate(registrar, academic)
    tuition = share(registered, first_term)
    check_now()
    close_directly(first_term.year_id)

    refused_as("of a closed year", written_directly(tuition, delegation, registrar))

    assert not Discount.objects.exists()
