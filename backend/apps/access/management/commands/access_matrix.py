"""Print the declared access matrix as the document kept under docs/."""

from typing import Any

from django.core.management.base import BaseCommand

from apps.access import matrix


class Command(BaseCommand):
    help = "يطبع مصفوفة الصلاحيات المعلنة بصيغة Markdown."

    def handle(self, *args: Any, **options: Any) -> None:
        self.stdout.write(matrix.render(), ending="")
