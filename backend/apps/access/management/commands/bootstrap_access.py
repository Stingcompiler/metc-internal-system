"""Create the first accounts, which no grant request can create.

A grant needs someone to prepare it and someone else to approve it, so the system starts
with those two people: a system administrator and a role approver, given together. Or,
by the developer's decision of 2026-12-12, the administrator alone first, granting
directly (FEATURE_DIRECT_GRANTS), and the approver later by the same command.

The administrator is created only while no assignment exists. The approver alone is
created only once an administrator exists and no one has ever held the approver's role:
after that the role flows through request and approval like any other.
"""

from typing import Any

from django.core.management.base import BaseCommand, CommandError, CommandParser
from django.db import transaction

from apps.access.models import Role, RoleAssignment
from apps.audit.services import record
from apps.identity.models import User


def _person(options: dict[str, Any], who: str, label: str) -> tuple[str, str] | None:
    email = str(options.get(f"{who}_email") or "").strip().lower()
    name = str(options.get(f"{who}_name") or "").strip()
    if not email and not name:
        return None
    if not email or not name:
        raise CommandError(f"{label}: البريد والاسم معاً.")
    return email, name


class Command(BaseCommand):
    help = (
        "ينشئ حسابي البداية: مدير النظام ومعتمِد الأدوار، معاً أو مدير النظام أولاً "
        "والمعتمِد بعده. لا يعمل بعد ذلك."
    )

    def add_arguments(self, parser: CommandParser) -> None:
        parser.add_argument("--admin-email")
        parser.add_argument("--admin-name")
        parser.add_argument("--approver-email")
        parser.add_argument("--approver-name")

    @transaction.atomic
    def handle(self, *args: Any, **options: Any) -> None:
        admin = _person(options, "admin", "مدير النظام")
        approver = _person(options, "approver", "معتمِد الأدوار")
        if admin is None and approver is None:
            raise CommandError("سمِّ مدير النظام، أو معتمِد الأدوار، أو كليهما.")
        if admin and approver and admin[0] == approver[0]:
            raise CommandError("مدير النظام ومعتمِد الأدوار شخصان مختلفان.")

        if admin is not None:
            if RoleAssignment.objects.exists():
                raise CommandError("التكليفات موجودة. الأدوار تُمنح الآن بطلب واعتماد فقط.")
        else:
            if RoleAssignment.objects.filter(role=Role.ROLE_APPROVER).exists():
                raise CommandError("لمعتمِد الأدوار تكليف سابق. الدور يُمنح الآن بطلب واعتماد.")
            if not RoleAssignment.objects.filter(
                role=Role.SYSTEM_ADMIN, revoked_at__isnull=True
            ).exists():
                raise CommandError("لا مدير نظام بعد. ابدأ به، أو بالاثنين معاً.")

        people = [
            (person, role)
            for person, role in ((admin, Role.SYSTEM_ADMIN), (approver, Role.ROLE_APPROVER))
            if person is not None
        ]
        for (email, name), role in people:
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
        made = "، ".join(str(role.label) for _, role in people)
        self.stdout.write(self.style.SUCCESS(f"أُنشئ: {made}."))
