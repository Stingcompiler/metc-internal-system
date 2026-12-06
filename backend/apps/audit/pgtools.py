"""The PostgreSQL client tools a backup runs, of the database server's own major version.

A newer pg_dump writes settings an older server does not know, and its dump then fails to
restore there. The tools are taken from PG_BIN when it is set, otherwise from PATH, and a
tool of another major version is refused before anything is written.
"""

import os
import re
import shutil
import subprocess

from django.db import connection


class ToolProblem(Exception):
    """The tool is missing, or is not of the server's major version."""


def _find(name: str) -> str:
    folder = os.environ.get("PG_BIN")
    found = shutil.which(name, path=folder) if folder else shutil.which(name)
    if found is None:
        where = f"PG_BIN={folder}" if folder else "PATH"
        raise ToolProblem(f"{name} غير موجود في {where}.")
    return found


def major_of(path: str) -> int:
    # The path was found above and is run with one fixed argument, without a shell.
    said = subprocess.run(  # noqa: S603
        [path, "--version"], capture_output=True, text=True, check=True
    ).stdout
    found = re.search(r"\(PostgreSQL\)\s+(\d+)", said)
    if found is None:
        raise ToolProblem(f"{path} لا يقول نسخته: {said.strip()}")
    return int(found.group(1))


def server_major() -> int:
    with connection.cursor() as cursor:
        cursor.execute("show server_version_num")
        (number,) = cursor.fetchone()
    return int(number) // 10000


def matching(name: str) -> str:
    """The path of the tool, once its major version is the server's."""
    path = _find(name)
    client, server = major_of(path), server_major()
    if client != server:
        raise ToolProblem(
            f"{name} من PostgreSQL {client} والخادم {server}: "
            f"عيّن PG_BIN إلى مجلد أدوات النسخة {server}."
        )
    return path
