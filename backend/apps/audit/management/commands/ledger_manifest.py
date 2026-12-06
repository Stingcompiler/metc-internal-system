"""Print the manifest of the database, or check the database against a saved one."""

import json
from pathlib import Path
from typing import Any

from django.core.management.base import BaseCommand, CommandError, CommandParser

from apps.audit import manifest


class Command(BaseCommand):
    help = (
        "يطبع بيان القاعدة: عدد صفوف كل جدول وبصمته، والإيصالات وسندات الصرف وآخر حدث تدقيق. "
        "ومع --compare يطابق القاعدة ببيان محفوظ ويفشل عند أي اختلاف."
    )

    def add_arguments(self, parser: CommandParser) -> None:
        parser.add_argument("--compare", type=Path, help="بيان محفوظ مع النسخة الاحتياطية")

    def handle(self, *args: Any, **options: Any) -> None:
        actual = manifest.build()
        saved: Path | None = options["compare"]
        if saved is None:
            self.stdout.write(json.dumps(actual, ensure_ascii=False, indent=2, sort_keys=True))
            return
        expected = json.loads(saved.read_text(encoding="utf-8"))
        found = manifest.differences(expected, actual)
        if found:
            raise CommandError("لا تطابق القاعدة النسخة:\n" + "\n".join(found))
        receipts = actual["receipts"]
        self.stdout.write(
            f"تطابق: الجداول {len(actual['tables'])}، والإيصالات {receipts['count']} "
            f"آخرها رقم {receipts['last_number']}، وآخر حدث تدقيق {actual['last_event_at']}"
        )
