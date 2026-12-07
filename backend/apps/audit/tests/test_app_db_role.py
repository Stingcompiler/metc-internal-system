"""The role the running system connects with keeps the records and cannot unmake their guards.

Row triggers refuse a change to a posted record, but not TRUNCATE, and the owner of a
table can switch its triggers off. So the application is not the owner (review F-031).
"""

import secrets
from collections.abc import Iterator

import pytest
from django.core.management import call_command
from django.core.management.base import CommandError
from django.db import IntegrityError, ProgrammingError, connection, transaction

from apps.audit.models import AuditEvent
from apps.audit.services import record


@pytest.fixture
def app_role(db: None, monkeypatch: pytest.MonkeyPatch) -> Iterator[str]:
    # Roles belong to the whole server, so each test names its own; creating one is
    # undone with the test's transaction.
    name = f"metc_app_test_{secrets.token_hex(4)}"
    monkeypatch.setenv("APP_DATABASE_PASSWORD", secrets.token_urlsafe(24))
    call_command("app_db_role", role=name)
    yield name
    with connection.cursor() as cursor:
        cursor.execute("reset role")


def _as(role: str, statement: str) -> None:
    with transaction.atomic(), connection.cursor() as cursor:
        cursor.execute(f'set local role "{role}"')
        cursor.execute(statement)


def test_the_application_role_does_the_daily_work(app_role: str) -> None:
    record(actor=None, action="test.kept", summary="سطر")

    _as(
        app_role,
        "insert into audit_auditevent (action, object_type, object_id, summary, data, at)"
        " values ('test.written', '', '', 'سطر', '{}', now())",
    )
    _as(app_role, "select count(*) from payments_receipt")
    _as(app_role, "select nextval(pg_get_serial_sequence('audit_auditevent', 'id'))")

    assert AuditEvent.objects.filter(action="test.written").count() == 1


@pytest.mark.parametrize(
    "statement",
    [
        "truncate audit_auditevent",
        "truncate payments_receipt cascade",
        "alter table audit_auditevent disable trigger all",
        "drop trigger audit_event_no_update_or_delete on audit_auditevent",
        "drop table audit_auditevent",
        "create table public.scratch (id int)",
        "alter table audit_auditevent owner to current_user",
    ],
)
def test_the_application_role_cannot_empty_a_record_or_unmake_its_guard(
    app_role: str, statement: str
) -> None:
    record(actor=None, action="test.kept", summary="سطر")

    with pytest.raises(ProgrammingError, match=r"permission denied|must be owner"):
        _as(app_role, statement)

    assert AuditEvent.objects.filter(action="test.kept").count() == 1


def test_the_guards_still_answer_the_application_role(app_role: str) -> None:
    record(actor=None, action="test.kept", summary="سطر")

    with pytest.raises(IntegrityError, match="append-only"):
        _as(app_role, "delete from audit_auditevent")

    assert AuditEvent.objects.filter(action="test.kept").count() == 1


def test_a_table_added_later_is_granted_without_running_the_command_again(app_role: str) -> None:
    with connection.cursor() as cursor:
        cursor.execute("create table later_table (id int)")

    _as(app_role, "insert into later_table values (1)")
    with pytest.raises(ProgrammingError, match="permission denied"):
        _as(app_role, "truncate later_table")


def test_running_it_again_changes_the_password_and_nothing_else(
    app_role: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("APP_DATABASE_PASSWORD", secrets.token_urlsafe(24))
    call_command("app_db_role", role=app_role)

    with pytest.raises(ProgrammingError, match="permission denied"):
        _as(app_role, "truncate audit_auditevent")


@pytest.mark.django_db
def test_it_refuses_to_run_without_a_password_or_for_the_owner_itself(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.delenv("APP_DATABASE_PASSWORD", raising=False)
    with pytest.raises(CommandError):
        call_command("app_db_role", role="metc_app_test_nopass")
    monkeypatch.setenv("APP_DATABASE_PASSWORD", "x" * 24)
    with connection.cursor() as cursor:
        cursor.execute("select current_user")
        owner = cursor.fetchone()[0]
    with pytest.raises(CommandError):
        call_command("app_db_role", role=owner)
