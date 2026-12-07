"""Create or refresh the database role the running system connects with.

    APP_DATABASE_PASSWORD=… python manage.py app_db_role [--role metc_app]

Run as the owner of the tables, after `migrate`, on every deploy (ops/deploy.sh). The
system itself then connects as this role, which reads and writes rows and nothing more:
it owns no table, so it cannot empty one with TRUNCATE, switch a trigger off, drop one,
or create anything. The triggers that keep posted records answer it like anyone else.
The owner's password stays with the deploy and never reaches the running containers.
"""

import os
from typing import Any

from django.core.management.base import BaseCommand, CommandError, CommandParser
from django.db import connection, transaction
from psycopg import sql

ROWS = sql.SQL("select, insert, update, delete")


class Command(BaseCommand):
    help = "ينشئ دور قاعدة البيانات الذي يتصل به النظام العامل، بلا ملكية ولا TRUNCATE."

    def add_arguments(self, parser: CommandParser) -> None:
        parser.add_argument("--role", default="metc_app")

    @transaction.atomic
    def handle(self, *args: Any, **options: Any) -> None:
        name = str(options["role"])
        password = os.environ.get("APP_DATABASE_PASSWORD", "")
        if len(password) < 16:
            raise CommandError("APP_DATABASE_PASSWORD is not set, or shorter than 16 characters.")
        role = sql.Identifier(name)
        with connection.cursor() as cursor:
            cursor.execute("select current_user, current_database()")
            owner, database = cursor.fetchone()
            if name == owner:
                raise CommandError(
                    "The application role must not be the owner this command runs as."
                )
            cursor.execute("select rolsuper from pg_roles where rolname = %s", [name])
            found = cursor.fetchone()
            if found and found[0]:
                raise CommandError(f"{name} is a superuser: it cannot be the application role.")
            verb = sql.SQL("alter role") if found else sql.SQL("create role")
            cursor.execute(
                sql.SQL(
                    "{} {} login password {} nosuperuser nocreatedb nocreaterole"
                    " noreplication nobypassrls"
                ).format(verb, role, sql.Literal(password))
            )
            for statement in (
                "grant connect on database {database} to {role}",
                "grant usage on schema public to {role}",
                "revoke create on schema public from {role}",
                "revoke all on all tables in schema public from {role}",
                "grant {rows} on all tables in schema public to {role}",
                "grant usage, select on all sequences in schema public to {role}",
                # Tables a later migration adds, created by this same owner.
                "alter default privileges in schema public grant {rows} on tables to {role}",
                "alter default privileges in schema public"
                " grant usage, select on sequences to {role}",
            ):
                cursor.execute(
                    sql.SQL(statement).format(
                        role=role, rows=ROWS, database=sql.Identifier(database)
                    )
                )
        self.stdout.write(f"{name}: rows only, on every table of {database}.")
