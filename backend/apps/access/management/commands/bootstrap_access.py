"""Create the first two accounts, which no grant request can create.

A grant needs someone to prepare it and someone else to approve it, so the
system starts with exactly those two people: a system administrator and a
role approver. The command refuses to run once any assignment exists.
"""

from typing import Any

from django.core.management.base import BaseCommand, CommandError, CommandParser
from django.db import transaction

from apps.access.models import Role, RoleAssignment
from apps.audit.services import record
from apps.identity.models import User


class Command(BaseCommand):
    help = "ينشئ حسابي البداية: مدير النظام ومعتمِد الأدوار. يعمل مرة واحدة فقط."

    def add_arguments(self, parser: CommandParser) -> None:
        parser.add_argument("--admin-email", required=True)
        parser.add_argument("--admin-name", required=True)
        parser.add_argument("--approver-email", required=True)
        parser.add_argument("--approver-name", required=True)

    @transaction.atomic
    def handle(self, *args: Any, **options: Any) -> None:
        if RoleAssignment.objects.exists():
            raise CommandError("التكليفات موجودة. الأدوار تُمنح الآن بطلب واعتماد فقط.")
        admin_email = str(options["admin_email"]).strip().lower()
        approver_email = str(options["approver_email"]).strip().lower()
        if admin_email == approver_email:
            raise CommandError("مدير النظام ومعتمِد الأدوار شخصان مختلفان.")

        people = [
            (admin_email, str(options["admin_name"]), Role.SYSTEM_ADMIN),
            (approver_email, str(options["approver_name"]), Role.ROLE_APPROVER),
        ]
        for email, name, role in people:
            if User.objects.filter(email=email).exists():
                raise CommandError(f"الحساب {email} موجود مسبقاً.")
            # No usable password: each person sets theirs through the login flow.
            user = User.objects.create_user(email=email, full_name=name, password=None)
            assignment = RoleAssignment.objects.create(user=user, role=role)
            record(
                actor=None,
                action="access.bootstrap",
                target=assignment,
                summary=f"تهيئة النظام: {name} بدور «{role.label}»",
            )
        self.stdout.write(self.style.SUCCESS("أُنشئ حسابا البداية."))
