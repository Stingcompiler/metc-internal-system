"""The manifest a backup is checked against after a restore (ops/backup.sh, ops/restore.sh)."""

import json
import os
import shutil
import subprocess
import uuid
from collections.abc import Iterator
from pathlib import Path
from typing import Any
from unittest.mock import patch

import psycopg
import pytest
from django.core.management import CommandError, call_command
from django.db import connection

from apps.audit import manifest, pgtools
from apps.audit.models import AuditEvent
from apps.audit.services import record
from apps.identity.models import User
from apps.permits.models import Permit
from apps.students.models import Enrollment, Student

from .conftest import collect

pytestmark = pytest.mark.usefixtures("box")


def test_it_names_every_table_with_its_rows_and_the_receipts_by_currency(
    accountant: User, permit: Permit
) -> None:
    receipt = collect(accountant, permit)

    read = manifest.build()

    assert read["receipts"] == {
        "count": 1,
        "last_number": receipt.number,
        "totals": {"USD": "350.00"},
    }
    assert read["tables"]["payments_receipt"]["rows"] == 1
    # Django's own tables and the libraries' are restored too, and checked with the rest.
    assert {"django_migrations", "otp_totp_totpdevice", "payments_receiptpart"} <= set(
        read["tables"]
    )
    last = AuditEvent.objects.latest("at", "id").at
    assert read["last_event_at"] == last.isoformat()
    assert manifest.differences(read, manifest.build()) == []


def test_a_record_added_after_the_backup_is_named(accountant: User, permit: Permit) -> None:
    collect(accountant, permit)
    saved = manifest.build()

    record(actor=accountant, action="drill.extra", summary="بعد النسخة")

    found = manifest.differences(saved, manifest.build())
    assert "audit_auditevent: " in found[-1]
    assert found[-1].endswith(" restored")
    assert any(line.startswith("last_event_at: ") for line in found)


def test_a_changed_record_with_the_same_rows_is_named(registered: Enrollment) -> None:
    saved = manifest.build()

    Student.objects.filter(pk=registered.student_id).update(phone="0912000999")

    assert manifest.differences(saved, manifest.build()) == [
        "students_student: same rows, different contents"
    ]


def test_a_table_missing_on_either_side_and_another_receipt_count_are_named() -> None:
    saved = manifest.build()
    restored = json.loads(json.dumps(saved))
    restored["tables"].pop("payments_receipt")
    restored["tables"]["leftover"] = {"rows": 0, "digest": "x"}
    restored["receipts"]["count"] = 3

    found = manifest.differences(saved, restored)

    assert found == [
        "receipts: backed up {'count': 0, 'last_number': 0, 'totals': {}}, "
        "restored {'count': 3, 'last_number': 0, 'totals': {}}",
        "leftover: in the restore, not in the backup",
        "payments_receipt: in the backup, missing from the restore",
    ]


def test_a_manifest_of_another_format_is_not_compared() -> None:
    saved = {**manifest.build(), "format": 0}

    assert manifest.differences(saved, manifest.build()) == [
        "manifest format 0, this system reads 1"
    ]


def test_the_command_prints_the_manifest_and_checks_the_database_against_one(
    accountant: User, permit: Permit, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    collect(accountant, permit)
    call_command("ledger_manifest")
    printed = json.loads(capsys.readouterr().out)
    saved = tmp_path / "manifest.json"
    saved.write_text(json.dumps(printed), encoding="utf-8")

    call_command("ledger_manifest", compare=saved)
    assert "تطابق: " in capsys.readouterr().out

    record(actor=accountant, action="drill.extra", summary="بعد النسخة")
    with pytest.raises(CommandError, match="audit_auditevent: "):
        call_command("ledger_manifest", compare=saved)


@pytest.fixture
def restored_database(transactional_db: None) -> Iterator[str]:
    """An empty database beside the test one, for a dump to be restored into."""
    name = f"metc_restore_{uuid.uuid4().hex[:8]}"
    with connection.cursor() as cursor:
        cursor.execute(f'create database "{name}"')
    try:
        yield name
    finally:
        with connection.cursor() as cursor:
            cursor.execute(f'drop database if exists "{name}" with (force)')


def _url(name: str) -> str:
    settings: dict[str, Any] = connection.settings_dict
    user = settings.get("USER") or ""
    password = f":{settings['PASSWORD']}" if settings.get("PASSWORD") else ""
    at = "@" if user else ""
    host = settings.get("HOST") or ""
    port = f":{settings['PORT']}" if settings.get("PORT") else ""
    return f"postgres://{user}{password}{at}{host}{port}/{name}"


def _tool(name: str) -> str:
    found = shutil.which(name)
    assert found is not None, f"{name} is needed to restore a dump"
    return found


@pytest.mark.django_db(transaction=True)
def test_a_dump_restored_elsewhere_matches_the_manifest_taken_with_it(
    accountant: User,
    permit: Permit,
    tmp_path: Path,
    restored_database: str,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    collect(accountant, permit)
    run = subprocess.run

    def written_meanwhile(*args: Any, **kwargs: Any) -> Any:
        # Another clerk's work lands between the snapshot and the dump: neither holds it.
        with psycopg.connect(_url(connection.settings_dict["NAME"]), autocommit=True) as other:
            other.execute(
                "insert into audit_auditevent (action, object_type, object_id, summary, data, at)"
                " values ('backup.meanwhile', '', '', 'أثناء النسخ', '{}', now())"
            )
        return run(*args, **kwargs)

    with monkeypatch.context() as patched:
        patched.setattr(subprocess, "run", written_meanwhile)
        call_command("backup_dump", tmp_path)
    saved = json.loads((tmp_path / "manifest.json").read_text(encoding="utf-8"))
    assert saved["receipts"]["count"] == 1
    events = AuditEvent.objects.count()
    assert saved["tables"]["audit_auditevent"]["rows"] == events - 1

    target = _url(restored_database)
    # The commands and their arguments are the test's own, and no shell runs them.
    subprocess.run(  # noqa: S603
        [
            pgtools.matching("pg_restore"),
            "--no-owner",
            "--no-privileges",
            "--exit-on-error",
            f"--dbname={target}",
            str(tmp_path / "database.dump"),
        ],
        check=True,
    )
    backend = Path(__file__).resolve().parents[3]
    checked = subprocess.run(  # noqa: S603
        [
            _tool("uv"),
            "run",
            "--frozen",
            "python",
            "manage.py",
            "ledger_manifest",
            "--compare",
            str(tmp_path / "manifest.json"),
        ],
        cwd=backend,
        env={**os.environ, "DATABASE_URL": target},
        capture_output=True,
        text=True,
    )
    assert checked.returncode == 0, checked.stderr
    assert "الإيصالات 1" in checked.stdout


def _fake_tool(folder: Path, name: str, says: str) -> None:
    folder.mkdir(exist_ok=True)
    tool = folder / name
    tool.write_text(f"#!/bin/sh\necho '{says}'\n", encoding="utf-8")
    tool.chmod(0o755)


def test_a_dump_tool_of_another_postgresql_is_refused_before_anything_is_written(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # A newer pg_dump writes settings the server's own version cannot restore.
    newer = pgtools.server_major() + 1
    _fake_tool(tmp_path / "bin", "pg_dump", f"pg_dump (PostgreSQL) {newer}.1")
    monkeypatch.setenv("PG_BIN", str(tmp_path / "bin"))

    with pytest.raises(CommandError, match="PG_BIN"):
        call_command("backup_dump", tmp_path / "out")

    assert not (tmp_path / "out").exists()


def test_the_tools_are_taken_from_pg_bin_when_it_is_set(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    server = pgtools.server_major()
    _fake_tool(tmp_path / "bin", "pg_restore", f"pg_restore (PostgreSQL) {server}.4 (Debian)")
    monkeypatch.setenv("PG_BIN", str(tmp_path / "bin"))

    assert pgtools.matching("pg_restore") == str(tmp_path / "bin" / "pg_restore")
    with pytest.raises(pgtools.ToolProblem, match="PG_BIN"):
        pgtools.matching("pg_dump")


@pytest.mark.django_db
def test_the_dump_takes_its_password_from_the_environment_not_its_command_line(
    settings: Any,
) -> None:
    """F-042: a process's arguments are read by anyone on the machine who lists processes."""
    from apps.audit.management.commands.backup_dump import _conninfo

    with patch.dict(connection.settings_dict, {"PASSWORD": "a/synthetic+secret"}):
        conninfo, env = _conninfo()

    assert "a/synthetic+secret" not in conninfo
    assert "password" not in conninfo
    assert env["PGPASSWORD"] == "a/synthetic+secret"
