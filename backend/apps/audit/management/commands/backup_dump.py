"""Dump the database and its manifest from one snapshot, for ops/backup.sh."""

import json
import os
import subprocess
from pathlib import Path
from typing import Any

from django.core.management.base import BaseCommand, CommandError, CommandParser
from django.db import connection, transaction
from psycopg.conninfo import make_conninfo

from apps.audit import manifest, pgtools


def _conninfo() -> tuple[str, dict[str, str]]:
    """Where pg_dump connects, by this command's own settings, and the environment it runs in.

    The password goes in the environment, not on the command line, where anyone on the
    machine who lists its processes reads it (F-042).
    """
    settings = connection.settings_dict
    given = {
        "dbname": settings["NAME"],
        "user": settings.get("USER"),
        "host": settings.get("HOST"),
        "port": str(settings["PORT"]) if settings.get("PORT") else None,
    }
    env = dict(os.environ)
    if settings.get("PASSWORD"):
        env["PGPASSWORD"] = str(settings["PASSWORD"])
    return make_conninfo(**{key: value for key, value in given.items() if value}), env


class Command(BaseCommand):
    help = (
        "يكتب في المجلد المعطى نسخة القاعدة (database.dump) وبيانها (manifest.json) "
        "من لقطة واحدة، فيقولان اللحظة نفسها ولو رُحِّلت إيصالات أثناءه."
    )

    def add_arguments(self, parser: CommandParser) -> None:
        parser.add_argument("folder", type=Path)

    def handle(self, *args: Any, **options: Any) -> None:
        folder: Path = options["folder"]
        try:
            pg_dump = pgtools.matching("pg_dump")
        except pgtools.ToolProblem as problem:
            raise CommandError(str(problem)) from problem
        folder.mkdir(parents=True, exist_ok=True)
        with transaction.atomic(), connection.cursor() as cursor:
            # The first statement of the transaction fixes its snapshot; pg_dump reads the same.
            cursor.execute("set transaction isolation level repeatable read, read only")
            cursor.execute("select pg_export_snapshot()")
            (snapshot,) = cursor.fetchone()
            conninfo, env = _conninfo()
            # The arguments are built here, not read from anyone, and no shell runs them.
            subprocess.run(  # noqa: S603
                [
                    pg_dump,
                    "--format=custom",
                    "--no-owner",
                    "--no-privileges",
                    f"--snapshot={snapshot}",
                    f"--file={folder / 'database.dump'}",
                    conninfo,
                ],
                check=True,
                env=env,
            )
            read = manifest.build()
        (folder / "manifest.json").write_text(
            json.dumps(read, ensure_ascii=False, indent=2, sort_keys=True), encoding="utf-8"
        )
        self.stdout.write(f"{folder / 'database.dump'}: الإيصالات {read['receipts']['count']}")
