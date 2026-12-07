"""Issue a password setup code from the server, for an account no one inside can reset.

    docker compose exec backend python manage.py account_setup_code \\
        --email … --reason "أول دخول"

Used for the first sign-in of the two accounts `bootstrap_access` creates, and for an
administrator or a role approver who lost a password or a phone: inside the system one
administrator cannot reset those accounts alone. The code is printed once, works for a
day, and stops working when used. What is recorded is who ran the command and why,
never the code.
"""

import getpass
from typing import Any

from django.core.management.base import BaseCommand, CommandError, CommandParser

from apps.access import accounts
from apps.kernel.errors import DomainError


class Command(BaseCommand):
    help = "يصدر رمز وضع كلمة المرور لحساب من الخادم، ويسجّل من أصدره ولماذا."

    def add_arguments(self, parser: CommandParser) -> None:
        parser.add_argument("--email", required=True)
        parser.add_argument("--reason", required=True)
        parser.add_argument(
            "--reset-second-factor",
            action="store_true",
            help="يزيل المصادقة الثنائية المفقودة أيضاً.",
        )

    def handle(self, *args: Any, **options: Any) -> None:
        try:
            code = accounts.issue_setup_code_on_server(
                email=str(options["email"]),
                reason=str(options["reason"]),
                operator=getpass.getuser(),
                reset_second_factor=bool(options["reset_second_factor"]),
            )
        except DomainError as refused:
            raise CommandError(refused.message) from None
        self.stdout.write("رمز وضع كلمة المرور، صالح 24 ساعة ولمرة واحدة:")
        self.stdout.write(code)
