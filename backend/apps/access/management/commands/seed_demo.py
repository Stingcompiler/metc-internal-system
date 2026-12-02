from typing import Any

from django.conf import settings
from django.core.management import call_command
from django.core.management.base import BaseCommand, CommandError, CommandParser

from apps.access import seed


class Command(BaseCommand):
    help = "ينشئ بيانات اصطناعية للتطوير والاختبارات الشاملة. يعمل في وضع التطوير فقط."

    def add_arguments(self, parser: CommandParser) -> None:
        parser.add_argument(
            "--reset", action="store_true", help="يمسح كل بيانات القاعدة أولاً ثم ينشئها من جديد."
        )
        parser.add_argument(
            "--e2e",
            action="store_true",
            help="يوسّع نافذة رموز المصادقة حتى يدخل المستخدم نفسه مرات متتابعة في الاختبار.",
        )

    def handle(self, *args: Any, **options: Any) -> None:
        if not settings.DEBUG:
            raise CommandError("هذا الأمر للتطوير فقط، ولا يعمل دون DJANGO_DEBUG.")
        if options["reset"]:
            call_command("flush", interactive=False, verbosity=0)
        elif seed.has_data():
            raise CommandError("في القاعدة بيانات. استعمل --reset لمسحها وإعادة الإنشاء.")
        created = seed.seed(code_window_steps=20 if options["e2e"] else 1)
        self.stdout.write(
            self.style.SUCCESS(
                f"الحسابات {created['accounts']}، الأقسام {created['departments']}، "
                f"البرامج {created['programs']}، والعام {seed.OPEN_YEAR} مفتوح. "
                f"كلمة المرور المشتركة في apps/access/seed.py."
            )
        )
