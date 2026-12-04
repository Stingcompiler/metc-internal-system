"""The kinds of expense: rows finance keeps, never code, and never deleted."""

from typing import Any

import pytest
from django.db import IntegrityError, transaction

from apps.audit.models import AuditEvent
from apps.expenses import services
from apps.expenses.models import ExpenseType
from apps.identity.models import User
from apps.kernel.errors import Conflict, DomainError, InvalidInput, InvalidState, NotAllowed
from conftest import ClientFor

TYPES = "/api/v1/expenses/types/"


def refused(error: type[DomainError], call: Any) -> DomainError:
    with pytest.raises(error) as caught:
        call()
    return caught.value


def db_refuses(action: Any) -> bool:
    try:
        with transaction.atomic():
            action()
    except IntegrityError:
        return True
    return False


# Adding a kind.


@pytest.mark.django_db
def test_the_finance_manager_adds_a_kind_of_expense(finance_manager: User) -> None:
    kind = services.add_expense_type(actor=finance_manager, name="  صيانة   المباني ")

    assert (kind.name, kind.is_active, kind.created_by) == ("صيانة المباني", True, finance_manager)
    event = AuditEvent.objects.get(action="expenses.type.add")
    assert (event.actor, event.object_id, event.data) == (
        finance_manager,
        str(kind.pk),
        {"name": "صيانة المباني"},
    )


@pytest.mark.django_db
@pytest.mark.parametrize("who", ["keeper", "accountant"])
def test_only_the_finance_manager_adds_a_kind(who: str, request: pytest.FixtureRequest) -> None:
    actor: User = request.getfixturevalue(who)

    error = refused(NotAllowed, lambda: services.add_expense_type(actor=actor, name="وقود"))

    assert error.code == "ROLE_REQUIRED"
    assert not ExpenseType.objects.exists()
    assert not AuditEvent.objects.filter(action="expenses.type.add").exists()


@pytest.mark.django_db
def test_a_kind_sent_again_is_told_it_exists_and_nothing_changes(finance_manager: User) -> None:
    first = services.add_expense_type(actor=finance_manager, name="Fuel")

    error = refused(
        Conflict, lambda: services.add_expense_type(actor=finance_manager, name=" fuel ")
    )

    assert error.code == "EXPENSE_TYPE_EXISTS"
    assert error.state == {"expense_type_id": first.pk}
    assert ExpenseType.objects.count() == 1
    assert AuditEvent.objects.filter(action="expenses.type.add").count() == 1


@pytest.mark.django_db
@pytest.mark.parametrize(("name", "code"), [("   ", "NAME_REQUIRED"), ("س" * 121, "NAME_TOO_LONG")])
def test_a_kind_needs_a_name_of_reasonable_length(
    finance_manager: User, name: str, code: str
) -> None:
    error = refused(
        InvalidInput, lambda: services.add_expense_type(actor=finance_manager, name=name)
    )

    assert error.code == code
    assert not ExpenseType.objects.exists()


@pytest.mark.django_db
def test_a_name_of_exactly_the_limit_is_taken(finance_manager: User) -> None:
    kind = services.add_expense_type(actor=finance_manager, name="س" * 120)

    assert len(kind.name) == 120


# Changing a kind.


@pytest.mark.django_db
def test_a_kind_is_renamed_and_put_out_of_use_and_back(finance_manager: User) -> None:
    kind = services.add_expense_type(actor=finance_manager, name="قرطاسيه")

    renamed = services.change_expense_type(actor=finance_manager, type_id=kind.pk, name="قرطاسية")
    stopped = services.change_expense_type(actor=finance_manager, type_id=kind.pk, is_active=False)

    assert (renamed.name, stopped.is_active) == ("قرطاسية", False)
    events = list(AuditEvent.objects.filter(action="expenses.type.change").order_by("id"))
    assert [event.data for event in events] == [
        {
            "before": {"name": "قرطاسيه", "is_active": True},
            "after": {"name": "قرطاسية", "is_active": True},
        },
        {
            "before": {"name": "قرطاسية", "is_active": True},
            "after": {"name": "قرطاسية", "is_active": False},
        },
    ]

    services.change_expense_type(actor=finance_manager, type_id=kind.pk, is_active=True)
    kind.refresh_from_db()
    assert kind.is_active


@pytest.mark.django_db
def test_a_change_that_changes_nothing_writes_nothing(finance_manager: User) -> None:
    kind = services.add_expense_type(actor=finance_manager, name="وقود")

    services.change_expense_type(
        actor=finance_manager, type_id=kind.pk, name=" وقود ", is_active=True
    )

    assert not AuditEvent.objects.filter(action="expenses.type.change").exists()


@pytest.mark.django_db
def test_a_kind_is_not_renamed_to_another_kinds_name(finance_manager: User) -> None:
    fuel = services.add_expense_type(actor=finance_manager, name="Fuel")
    rent = services.add_expense_type(actor=finance_manager, name="Rent")

    error = refused(
        Conflict,
        lambda: services.change_expense_type(actor=finance_manager, type_id=rent.pk, name="FUEL"),
    )

    assert error.state == {"expense_type_id": fuel.pk}
    rent.refresh_from_db()
    assert rent.name == "Rent"


@pytest.mark.django_db
def test_a_kind_keeps_its_own_name_in_another_case(finance_manager: User) -> None:
    kind = services.add_expense_type(actor=finance_manager, name="fuel")

    services.change_expense_type(actor=finance_manager, type_id=kind.pk, name="Fuel")

    kind.refresh_from_db()
    assert kind.name == "Fuel"


@pytest.mark.django_db
def test_only_the_finance_manager_changes_a_kind(finance_manager: User, keeper: User) -> None:
    kind = services.add_expense_type(actor=finance_manager, name="وقود")

    error = refused(
        NotAllowed,
        lambda: services.change_expense_type(actor=keeper, type_id=kind.pk, is_active=False),
    )

    assert error.code == "ROLE_REQUIRED"
    kind.refresh_from_db()
    assert kind.is_active


@pytest.mark.django_db
def test_a_change_names_what_changes(finance_manager: User) -> None:
    kind = services.add_expense_type(actor=finance_manager, name="وقود")

    error = refused(
        InvalidInput, lambda: services.change_expense_type(actor=finance_manager, type_id=kind.pk)
    )
    missing = refused(
        InvalidState,
        lambda: services.change_expense_type(actor=finance_manager, type_id=kind.pk + 1, name="س"),
    )

    assert (error.code, missing.code) == ("NOTHING_TO_CHANGE", "EXPENSE_TYPE_NOT_FOUND")


# Reading.


@pytest.mark.django_db
def test_those_who_spend_read_the_kinds_in_use_first(
    finance_manager: User, keeper: User, accountant: User
) -> None:
    # By name alone the stopped kind would come first.
    stopped = services.add_expense_type(actor=finance_manager, name="Alpha")
    gamma = services.add_expense_type(actor=finance_manager, name="Gamma")
    beta = services.add_expense_type(actor=finance_manager, name="Beta")
    services.change_expense_type(actor=finance_manager, type_id=stopped.pk, is_active=False)

    assert list(services.expense_types_for(keeper)) == [beta, gamma, stopped]
    error = refused(NotAllowed, lambda: list(services.expense_types_for(accountant)))
    assert error.code == "ROLE_REQUIRED"


# What the database holds on its own.


@pytest.mark.django_db
def test_the_database_holds_one_kind_per_name_in_any_case(finance_manager: User) -> None:
    ExpenseType.objects.create(name="Fuel", created_by=finance_manager)

    assert db_refuses(lambda: ExpenseType.objects.create(name="FUEL", created_by=finance_manager))


@pytest.mark.django_db
@pytest.mark.parametrize("name", ["", " وقود", "وقود "])
def test_the_database_refuses_an_empty_or_padded_name(finance_manager: User, name: str) -> None:
    assert db_refuses(lambda: ExpenseType.objects.create(name=name, created_by=finance_manager))


# Over HTTP.


@pytest.mark.django_db
def test_the_kinds_over_http(client_for: ClientFor, finance_manager: User, keeper: User) -> None:
    manager = client_for(finance_manager)

    added = manager.post(TYPES, {"name": "صيانة"}, format="json")
    again = manager.post(TYPES, {"name": "صيانة"}, format="json")
    stopped = manager.patch(f"{TYPES}{added.json()['id']}/", {"is_active": False}, format="json")
    read = client_for(keeper).get(TYPES)
    missing = manager.patch(
        f"{TYPES}{added.json()['id'] + 1}/", {"is_active": False}, format="json"
    )

    assert added.status_code == 201, added.content
    assert added.json() | {"created_at": None} == {
        "id": added.json()["id"],
        "name": "صيانة",
        "is_active": True,
        "created_by": "المدير المالي",
        "created_at": None,
    }
    assert (again.status_code, again.json()["code"]) == (409, "EXPENSE_TYPE_EXISTS")
    assert (stopped.status_code, stopped.json()["is_active"]) == (200, False)
    assert [row["name"] for row in read.json()] == ["صيانة"]
    assert missing.status_code == 404


@pytest.mark.django_db
def test_a_twin_written_between_the_check_and_the_insert_is_told_it_exists(
    finance_manager: User, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Two managers adding the same name at once: the database settles it, as a conflict."""
    twin = ExpenseType.objects.create(name="وقود", created_by=finance_manager)
    checks = iter([None])
    real = services._refuse_twin

    def late(name: str, *, other_than: int | None = None) -> None:
        if next(checks, "again") is None:
            return
        real(name, other_than=other_than)

    monkeypatch.setattr(services, "_refuse_twin", late)

    error = refused(Conflict, lambda: services.add_expense_type(actor=finance_manager, name="وقود"))

    assert error.state == {"expense_type_id": twin.pk}
    assert ExpenseType.objects.count() == 1
