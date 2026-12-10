"""Write a list of synthetic students as the college would send one: a name and a number a line.

For trying the upload by hand and for the end-to-end test. Every name and number
is made up. The file opens with a title above its headers and carries a column
the upload does not read, as a list kept by hand would. `--broken` leaves the
name of the second student empty, so the upload finds a line to correct.
"""

from pathlib import Path
from typing import Any

from django.core.management.base import BaseCommand, CommandParser
from openpyxl import Workbook

from apps.rosters.reading import NAME_HEADER, NUMBER_HEADER

NAMES = (
    "آمنة الطيب عثمان",
    "مصعب حسن إبراهيم",
    "رفيدة عمر صالح",
    "أواب محمد الحسن",
    "هبة الله آدم يوسف",
)


class Command(BaseCommand):
    help = "Write a list of synthetic students, for trying the upload of a list."

    def add_arguments(self, parser: CommandParser) -> None:
        parser.add_argument("--out", required=True, help="Where to write the xlsx file.")
        parser.add_argument("--students", type=int, default=3, help="How many students.")
        parser.add_argument("--prefix", default="SAMPLE", help="Starts each university number.")
        parser.add_argument(
            "--broken", action="store_true", help="Leave the second student's name empty."
        )

    def handle(self, *args: Any, **options: Any) -> None:
        book = Workbook()
        sheet = book.create_sheet("المقبولون", 0)
        book.remove(book.worksheets[1])
        sheet.sheet_view.rightToLeft = True
        sheet.append(["قائمة اصطناعية للتجربة"])
        sheet.append([])
        sheet.append(["م", NUMBER_HEADER, NAME_HEADER, "ملاحظات"])
        for index in range(options["students"]):
            name = f"{NAMES[index % len(NAMES)]} {options['prefix']}"
            if options["broken"] and index == 1:
                name = ""
            sheet.append([index + 1, f"{options['prefix']}-{index + 1:03}", name, ""])
        out = Path(options["out"])
        book.save(out)
        self.stdout.write(f"wrote {options['students']} students to {out}")
