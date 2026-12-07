"""Write a filled start-up template from the college this database holds, with synthetic people.

For trying the import by hand and for the end-to-end test. Every name and number
is made up; the program, year and certificate are read from the database, so the
file passes the checks there. `--broken` names a program that does not exist on
the first line, so the upload finds a problem to correct.
"""

from pathlib import Path
from typing import Any

from django.core.management.base import BaseCommand, CommandError, CommandParser
from openpyxl import Workbook

from apps.college.models import AcademicYear, Program, Term
from apps.imports.template import SHEETS
from apps.students.models import PriorCertificateType

NAMES = (
    ("آمنة الطيب عثمان", "Amna Altayeb Osman"),
    ("مصعب حسن إبراهيم", "Musab Hassan Ibrahim"),
    ("رفيدة عمر صالح", "Rufaida Omer Salih"),
    ("أواب محمد الحسن", "Awab Mohamed Alhassan"),
    ("هبة الله آدم يوسف", "Hibatallah Adam Yousif"),
)


class Command(BaseCommand):
    help = "Write a filled start-up template with synthetic students, for trying the import."

    def add_arguments(self, parser: CommandParser) -> None:
        parser.add_argument("--out", required=True, help="Where to write the xlsx file.")
        parser.add_argument("--students", type=int, default=3, help="How many students.")
        parser.add_argument(
            "--prefix", default="SAMPLE", help="Starts each key and identity number."
        )
        parser.add_argument(
            "--broken", action="store_true", help="Name a missing program on the first line."
        )

    def handle(self, *args: Any, **options: Any) -> None:
        program = Program.objects.select_related("department").order_by("id").first()
        term = (
            Term.objects.filter(half=Term.Half.FIRST, year__in=AcademicYear.objects.all())
            .select_related("year")
            .order_by("-year__start_year")
            .first()
        )
        certificate = PriorCertificateType.objects.filter(code="sudanese").first()
        if program is None or term is None or certificate is None:
            raise CommandError("The database needs a program, a year with terms, and certificates.")
        prefix = options["prefix"]
        year = term.year.start_year
        students: list[dict[str, Any]] = []
        charges: list[dict[str, Any]] = []
        for n in range(1, options["students"] + 1):
            key = f"{prefix}-{n:03d}"
            name_ar, name_en = NAMES[(n - 1) % len(NAMES)]
            students.append(
                {
                    "key": key,
                    "department": program.department.code,
                    "program": "برنامج غير موجود" if options["broken"] and n == 1 else program.name,
                    "name_ar": f"{name_ar} {n}" if n > len(NAMES) else name_ar,
                    "name_en": name_en,
                    "birth_date": f"{10 + n % 18:02d}/03/2005",
                    "nationality": "سودانية",
                    "id_document_kind": "الرقم الوطني",
                    "id_document_no": f"{prefix}{n:06d}",
                    "phone": f"0912{n:06d}",
                    "guardian_name": "ولي أمر تجريبي",
                    "guardian_phone": f"0123{n:06d}",
                    "prior_certificate": certificate.name,
                    "prior_certificate_date": "30/06/2024",
                    "admission_year": year,
                    "tuition_annual_base": "600000",
                    "last_year": year,
                    "last_half": 1,
                    "last_semester_no": 1,
                    "credit": "25000" if n == 2 else "",
                }
            )
            charges += [
                {
                    "key": key,
                    "year": year,
                    "half": 1,
                    "semester_no": 1,
                    "fee_type": "رسوم التسجيل",
                    "owed": "50000",
                    "paid": "50000",
                },
                {
                    "key": key,
                    "year": year,
                    "half": 1,
                    "semester_no": 1,
                    "fee_type": "رسوم الدراسة",
                    "owed": "300000",
                    "paid": str(100000 * (n % 3)),
                },
            ]
        lines = {
            "students": students,
            "charges": charges,
            "banks": [
                {
                    "bank_name": "بنك تجريبي",
                    "account_no": f"{prefix}-BANK",
                    "currency": "SDG",
                    "balance": "1000000",
                }
            ],
            "cash": [{"currency": "SDG", "balance": "50000"}],
        }
        book = Workbook()
        for sheet, (title, columns) in SHEETS.items():
            out = book.create_sheet(title)
            out.sheet_view.rightToLeft = True
            out.append([column.header for column in columns])
            for line in lines[sheet]:
                out.append([line.get(column.field) for column in columns])
        book.remove(book.worksheets[0])
        path = Path(options["out"])
        book.save(path)
        self.stdout.write(f"{path} · {len(students)} students · {program} · {term.year.name}")
