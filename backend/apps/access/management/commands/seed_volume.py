from typing import Any

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError, CommandParser

from apps.access import volume


class Command(BaseCommand):
    help = (
        "يضيف إلى البيانات الاصطناعية طلاباً بحجم الكلية: قبول وقيد في الفصل الأول وإصدار "
        "جماعي وتحصيل نصف الأذونات، بأوامر المكاتب نفسها. للتطوير فقط، وعلى بذرة جديدة."
    )

    def add_arguments(self, parser: CommandParser) -> None:
        parser.add_argument("--students", type=int, default=3000)

    def handle(self, *args: Any, **options: Any) -> None:
        if not settings.DEBUG:
            raise CommandError("هذا الأمر للتطوير فقط، ولا يعمل دون DJANGO_DEBUG.")
        if options["students"] < 1:
            raise CommandError("عدد الطلاب موجب.")
        try:
            filled = volume.fill(options["students"])
        except RuntimeError as problem:
            raise CommandError("في العام المفتوح طلاب. ابدأ ببذرة جديدة (make seed).") from problem
        self.stdout.write(
            self.style.SUCCESS(
                f"الطلاب {filled.students}، والأذونات {filled.permits}، والإيصالات "
                f"{filled.receipts}. الإصدار الجماعي استغرق {filled.batch_seconds:.1f} ث."
            )
        )
