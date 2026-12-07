"""Replacing a permit: the original stays with its reason, and the replacement points back to it.

The plan names three occasions: an instalment, a discount granted after the
permit, and a permit that expired. Each keeps the original and issues a
replacement linked to it; finance sees the replacement.
"""

import threading
from collections.abc import Callable
from datetime import timedelta
from decimal import Decimal
from typing import Any

import pytest
from django.db import IntegrityError, connection, transaction
from django.utils import timezone

from apps.access.models import DiscountDelegation, Role, RoleAssignment
from apps.audit.models import AuditEvent, DocumentCounter
from apps.college.models import Department, Term
from apps.college.tests.closing import close_directly
from apps.fees import services as fees
from apps.fees.models import Charge
from apps.identity.models import User
from apps.kernel.errors import Conflict, DomainError, NotAllowed
from apps.permits import services
from apps.permits.models import Permit, PermitLine
from apps.permits.tests.conftest import issue, lines, next_week
from apps.students.models import Enrollment
from conftest import Assign, ClientFor

REASON = "طلب الطالب السداد على قسطين"
KEY = "replace-attempt-key-0001"
OTHER_KEY = "replace-attempt-key-0002"


@pytest.fixture
def permit(registrar: User, registered: Enrollment, first_term: Term) -> Permit:
    """The plan's example: 50 registration and 300 tuition, in dollars."""
    return issue(registrar, registered, first_term)


def replace(actor: User, permit: Permit, **changes: Any) -> Permit:
    values: dict[str, Any] = {
        "permit_id": permit.pk,
        "reason": REASON,
        "expires_on": next_week() + timedelta(days=7),
        "attempt_key": KEY,
    }
    return services.replace_permit(actor=actor, **{**values, **changes})


def refusal(action: Callable[[], Any]) -> DomainError:
    with pytest.raises(DomainError) as caught, transaction.atomic():
        action()
    return caught.value


def untouched(permit: Permit) -> bool:
    permit.refresh_from_db()
    return (
        permit.status == "issued"
        and permit.cancel_reason == ""
        and Permit.objects.count() == 1
        and not AuditEvent.objects.filter(action="permits.replace").exists()
    )


def check_now() -> None:
    with connection.cursor() as cursor:
        cursor.execute("SET CONSTRAINTS ALL IMMEDIATE")
        cursor.execute("SET CONSTRAINTS ALL DEFERRED")


# What a replacement says.


@pytest.mark.django_db
def test_an_instalment_replaces_the_permit_with_a_smaller_one_that_points_back(
    registrar: User, chief: User, permit: Permit, first_term: Term
) -> None:
    replacement = replace(chief, permit, reason=f"  {REASON}  ", amount=Decimal("200.00"))

    permit.refresh_from_db()
    assert (permit.status, permit.cancel_reason, permit.cancelled_by) == (
        "replaced",
        REASON,
        chief,
    )
    assert permit.cancelled_at is not None
    assert (permit.total, lines(permit)) == (
        Decimal("350.00"),
        [("registration", Decimal("50.00")), ("tuition", Decimal("300.00"))],
    )
    assert replacement.replaces == permit
    assert permit.replaced_by == replacement
    assert (replacement.number, replacement.status, replacement.kind) == (2, "issued", "individual")
    assert (replacement.enrollment_id, replacement.year) == (permit.enrollment_id, first_term.year)
    assert (replacement.currency_id, replacement.total) == ("USD", Decimal("200.00"))
    assert replacement.expires_on == next_week() + timedelta(days=7)
    assert replacement.created_by == chief
    assert lines(replacement) == [
        ("registration", Decimal("50.00")),
        ("tuition", Decimal("150.00")),
    ]

    event = AuditEvent.objects.get(action="permits.replace")
    assert (event.actor, event.object_id) == (chief, str(replacement.pk))
    assert event.data == {
        "number": 2,
        "replaces": 1,
        "reason": REASON,
        "enrollment_id": permit.enrollment_id,
        "currency": "USD",
        "was": "350.00",
        "total": "200.00",
        "expires_on": (next_week() + timedelta(days=7)).isoformat(),
        "lines": [
            {"charge_id": line.charge_id, "amount": str(line.amount)}
            for line in replacement.lines.order_by("id")
        ],
    }
    assert "الإذن 1 بالإذن 2" in event.summary
    assert REASON in event.summary


@pytest.mark.django_db
def test_after_a_discount_the_replacement_is_for_what_remains_now(
    registrar: User,
    chief: User,
    permit: Permit,
    registered: Enrollment,
    first_term: Term,
) -> None:
    today = timezone.localdate()
    DiscountDelegation.objects.create(
        registrar=registrar,
        max_percent=Decimal("25"),
        valid_from=today,
        valid_to=today + timedelta(days=30),
        reference="قرار تجريبي",
        granted_by=chief,
    )
    tuition = Charge.objects.get(enrollment=registered, term=first_term, fee_type="tuition")
    fees.discount_tuition(
        actor=registrar,
        charge_id=tuition.pk,
        percent=Decimal("10"),
        reason="تفوّق",
        attempt_key="discount-attempt-key-0001",
    )

    replacement = replace(registrar, permit, reason="خُفّضت الدراسة بعد صدور الإذن")

    assert replacement.total == Decimal("320.00")
    assert lines(replacement) == [
        ("registration", Decimal("50.00")),
        ("tuition", Decimal("270.00")),
    ]


@pytest.mark.django_db
def test_an_expired_permit_is_replaced_with_a_new_last_day(
    registrar: User, registered: Enrollment, first_term: Term, monkeypatch: pytest.MonkeyPatch
) -> None:
    expired = issue(registrar, registered, first_term, expires_on=timezone.localdate())
    later = timezone.localdate() + timedelta(days=3)
    monkeypatch.setattr(timezone, "localdate", lambda *args, **kwargs: later)
    assert expired.state_on(later) == "expired"

    replacement = replace(
        registrar, expired, reason="انتهت صلاحيته", expires_on=later + timedelta(days=5)
    )

    assert (replacement.total, replacement.expires_on) == (expired.total, later + timedelta(days=5))
    assert replacement.state_on(later) == "issued"


@pytest.mark.django_db
def test_a_replacement_can_be_replaced_again_and_the_chain_holds(
    registrar: User, permit: Permit
) -> None:
    second = replace(registrar, permit, amount=Decimal("200.00"))
    third = replace(registrar, second, amount=Decimal("100.00"), attempt_key=OTHER_KEY)

    assert (third.replaces, second.replaces) == (second, permit)
    assert list(Permit.objects.order_by("number").values_list("status", flat=True)) == [
        "replaced",
        "replaced",
        "issued",
    ]


# What is refused.


@pytest.mark.django_db
@pytest.mark.parametrize("reason", ["", "   "])
def test_a_permit_is_not_replaced_without_a_reason(
    registrar: User, permit: Permit, reason: str
) -> None:
    assert refusal(lambda: replace(registrar, permit, reason=reason)).code == "REASON_REQUIRED"
    assert untouched(permit)


@pytest.mark.django_db
@pytest.mark.parametrize(
    ("amount", "code"),
    [
        (Decimal("0.00"), "AMOUNT_OUT_OF_RANGE"),
        (Decimal("350.01"), "AMOUNT_OUT_OF_RANGE"),
        (Decimal("10.005"), "AMOUNT_NOT_IN_CENTS"),
    ],
)
def test_an_amount_outside_what_remains_is_refused(
    registrar: User, permit: Permit, amount: Decimal, code: str
) -> None:
    assert refusal(lambda: replace(registrar, permit, amount=amount)).code == code
    assert untouched(permit)


@pytest.mark.django_db
def test_a_last_day_before_today_is_refused(registrar: User, permit: Permit) -> None:
    yesterday = timezone.localdate() - timedelta(days=1)

    assert refusal(lambda: replace(registrar, permit, expires_on=yesterday)).code == (
        "EXPIRY_IN_PAST"
    )
    assert untouched(permit)


@pytest.mark.django_db
@pytest.mark.parametrize("status", ["collected", "cancelled"])
def test_a_permit_no_longer_open_is_not_replaced(
    registrar: User, permit: Permit, collect_whole: Callable[[Permit], Permit], status: str
) -> None:
    if status == "cancelled":
        Permit.objects.filter(pk=permit.pk).update(
            status=status, cancel_reason="خطأ", cancelled_by=registrar, cancelled_at=timezone.now()
        )
    else:
        collect_whole(permit)

    refused = refusal(lambda: replace(registrar, permit))

    assert (refused.code, refused.state) == ("PERMIT_NOT_OPEN", {"status": status})
    assert Permit.objects.count() == 1


@pytest.mark.django_db
def test_a_replaced_permit_is_not_replaced_twice(registrar: User, permit: Permit) -> None:
    replace(registrar, permit)

    refused = refusal(lambda: replace(registrar, permit, attempt_key=OTHER_KEY))

    assert (refused.code, refused.state) == ("PERMIT_NOT_OPEN", {"status": "replaced"})
    assert Permit.objects.count() == 2


@pytest.mark.django_db
def test_a_student_no_longer_active_gets_no_replacement(registrar: User, permit: Permit) -> None:
    Enrollment.objects.filter(pk=permit.enrollment_id).update(admin_status="frozen")

    assert refusal(lambda: replace(registrar, permit)).code == "ENROLLMENT_NOT_ACTIVE"
    assert untouched(permit)


@pytest.mark.django_db
def test_a_closed_year_is_closed_to_replacement(registrar: User, permit: Permit) -> None:
    close_directly(permit.year_id)

    assert refusal(lambda: replace(registrar, permit)).code == "YEAR_CLOSED"
    assert untouched(permit)


@pytest.mark.django_db
def test_a_registrar_of_another_department_is_told_the_permit_is_not_there(
    ba_registrar: User, permit: Permit
) -> None:
    assert refusal(lambda: replace(ba_registrar, permit)).code == "PERMIT_NOT_FOUND"
    assert untouched(permit)


@pytest.mark.django_db
def test_finance_does_not_replace_permits(
    accountant: User, finance_manager: User, permit: Permit
) -> None:
    for actor in (accountant, finance_manager):
        refused = refusal(lambda actor=actor: replace(actor, permit))  # type: ignore[misc]
        assert isinstance(refused, NotAllowed)
        assert refused.code == "ROLE_REQUIRED"
    assert untouched(permit)


# One key, one replacement.


@pytest.mark.django_db
def test_the_same_key_answers_with_the_same_replacement(registrar: User, permit: Permit) -> None:
    first = replace(registrar, permit, amount=Decimal("200.00"))

    again = replace(registrar, permit, amount=Decimal("200"))

    assert again == first
    assert Permit.objects.count() == 2
    assert AuditEvent.objects.filter(action="permits.replace").count() == 1
    assert DocumentCounter.objects.get(document_type="permit").last_number == 2


@pytest.mark.django_db
def test_the_same_key_for_a_different_replacement_is_refused(
    registrar: User, permit: Permit
) -> None:
    replace(registrar, permit, amount=Decimal("200.00"))

    refused = refusal(lambda: replace(registrar, permit, amount=Decimal("100.00")))

    assert isinstance(refused, Conflict)
    assert refused.code == "ATTEMPT_KEY_REUSED"
    assert Permit.objects.count() == 2


@pytest.mark.django_db
def test_an_answer_is_not_repeated_to_someone_moved_to_another_department(
    registrar: User, permit: Permit, assign: Assign, business_department: Department
) -> None:
    replace(registrar, permit)
    RoleAssignment.objects.filter(user=registrar).update(
        revoked_at=timezone.now(), revoke_reason="نُقل إلى قسم آخر"
    )
    assign(registrar, Role.REGISTRAR, business_department)

    assert refusal(lambda: replace(registrar, permit)).code == "PERMIT_NOT_FOUND"
    assert Permit.objects.count() == 2


@pytest.mark.django_db(transaction=True)
def test_two_replacements_at_once_leave_one(
    registrar: User, chief: User, registered: Enrollment, first_term: Term
) -> None:
    permit = issue(registrar, registered, first_term)
    barrier = threading.Barrier(2)
    outcomes: list[object] = []

    def run(actor: User, key: str) -> None:
        try:
            barrier.wait(timeout=10)
            outcomes.append(replace(actor, permit, attempt_key=key).number)
        except DomainError as refused:
            outcomes.append(refused.code)
        finally:
            connection.close()

    threads = [
        threading.Thread(target=run, args=(registrar, KEY)),
        threading.Thread(target=run, args=(chief, OTHER_KEY)),
    ]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=30)

    assert sorted(outcomes, key=str) == [2, "PERMIT_NOT_OPEN"]
    assert Permit.objects.filter(status="issued").count() == 1
    assert Permit.objects.filter(status="replaced").count() == 1


# Through the API.


@pytest.mark.django_db
def test_the_endpoint_replaces_and_each_side_names_the_other(
    client_for: ClientFor, registrar: User, accountant: User, permit: Permit
) -> None:
    response = client_for(registrar).post(
        f"/api/v1/permits/{permit.pk}/replace/",
        {
            "reason": REASON,
            "expires_on": next_week().isoformat(),
            "amount": "200.00",
            "attempt_key": KEY,
        },
        format="json",
    )

    assert response.status_code == 201
    body = response.json()
    assert (body["number"], body["total"], body["state"]) == (2, "200.00", "issued")
    assert body["replaces"] == {"id": permit.pk, "number": 1}
    assert body["replaced_by"] is None

    original = client_for(accountant).get(f"/api/v1/permits/{permit.pk}/").json()
    assert (original["state"], original["cancel_reason"]) == ("replaced", REASON)
    assert original["replaced_by"] == {"id": body["id"], "number": 2}


@pytest.mark.django_db
def test_the_endpoint_refuses_a_number_for_an_amount(
    client_for: ClientFor, registrar: User, permit: Permit
) -> None:
    response = client_for(registrar).post(
        f"/api/v1/permits/{permit.pk}/replace/",
        {
            "reason": REASON,
            "expires_on": next_week().isoformat(),
            "amount": 200,
            "attempt_key": KEY,
        },
        format="json",
    )

    assert response.status_code == 400
    assert untouched(permit)


# What the database keeps, whatever writes to it.


class _Accepted(Exception):
    pass


def _refused(action: Callable[[], Any]) -> str:
    """The database's refusal, or empty when it let the write through. Nothing is kept."""
    try:
        with transaction.atomic():
            action()
            check_now()
            raise _Accepted
    except IntegrityError as error:
        return str(error)
    except _Accepted:
        return ""


@pytest.mark.django_db
def test_the_database_keeps_a_replacement_tied_to_its_original(
    registrar: User, permit: Permit, first_term: Term, enrollment: Enrollment
) -> None:
    fees.register_for_term(
        actor=registrar, enrollment_id=enrollment.pk, term_id=first_term.pk, semester_no=1
    )

    def write(original: Permit, **changes: Any) -> None:
        values: dict[str, Any] = {
            "number": 90,
            "enrollment": original.enrollment,
            "year": original.year,
            "currency_id": original.currency_id,
            "total": Decimal("50.00"),
            "kind": original.kind,
            "expires_on": next_week(),
            "replaces": original,
            "created_by": registrar,
        }
        made = Permit.objects.create(**{**values, **changes})
        charge = Charge.objects.filter(enrollment=made.enrollment).earliest("pk")
        PermitLine.objects.create(permit=made, charge=charge, amount=made.total)

    def mark(original: Permit, **changes: Any) -> None:
        values: dict[str, Any] = {
            "status": "replaced",
            "cancel_reason": "للاختبار",
            "cancelled_by": registrar,
            "cancelled_at": timezone.now(),
        }
        Permit.objects.filter(pk=original.pk).update(**{**values, **changes})

    def replaced_then(**changes: Any) -> Callable[[], None]:
        def action() -> None:
            mark(permit)
            write(permit, **changes)

        return action

    # Each refusal is the rule it is about, not another that happens to fire.
    assert "which is issued, not replaced" in _refused(lambda: write(permit))
    assert "nothing replaces it" in _refused(lambda: mark(permit))
    assert "permits_permit_ended_with_reason" in _refused(lambda: mark(permit, cancel_reason=""))
    other = {"enrollment": enrollment, "currency_id": enrollment.currency_id}
    assert "another enrollment, year or kind" in _refused(replaced_then(**other))
    assert "another enrollment, year or kind" in _refused(replaced_then(kind="advance"))
    # Written as the command writes it, the database accepts it.
    assert _refused(replaced_then()) == ""

    replacement = replace(registrar, permit)
    # Which permit it replaces never changes, nor is the replaced one changed again.
    assert "is never changed" in _refused(
        lambda: Permit.objects.filter(pk=replacement.pk).update(replaces=None)
    )
    assert "is not changed again" in _refused(
        lambda: Permit.objects.filter(pk=permit.pk).update(cancel_reason="سبب آخر")
    )
