"""Dump the database and its manifest from one snapshot, for ops/backup.sh."""

import json
import subprocess
from pathlib import Path
from typing import Any

from django.core.management.base import BaseCommand, CommandError, CommandParser
from django.db import connection, transaction
from psycopg.conninfo import make_conninfo

from apps.audit import manifest, pgtools


def _conninfo() -> str:
    """Where pg_dump connects: the database this command reads, by the same settings."""
    settings = connection.settings_dict
    given = {
        "dbname": settings["NAME"],
        "user": settings.get("USER"),
        "password": settings.get("PASSWORD"),
        "host": settings.get("HOST"),
        "port": str(settings["PORT"]) if settings.get("PORT") else None,
    }
    return make_conninfo(**{key: value for key, value in given.items() if value})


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
            # The arguments are built here, not read from anyone, and no shell runs them.
            subprocess.run(  # noqa: S603
                [
                    pg_dump,
                    "--format=custom",
                    "--no-owner",
                    "--no-privileges",
                    f"--snapshot={snapshot}",
                    f"--file={folder / 'database.dump'}",
                    _conninfo(),
                ],
                check=True,
            )
            read = manifest.build()
        (folder / "manifest.json").write_text(
            json.dumps(read, ensure_ascii=False, indent=2, sort_keys=True), encoding="utf-8"
        )
        self.stdout.write(f"{folder / 'database.dump'}: الإيصالات {read['receipts']['count']}")
