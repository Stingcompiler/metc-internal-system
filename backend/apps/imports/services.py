"""Commands and readings on the start-up import (plan §14, design §13).

Uploading reads the template, checks every row on its own and against the
others and the system, and keeps the rows with what was found. Nothing is
written to a student file or a balance here: a batch with no problems goes on to
be tried, approved by the registry and finance, and posted.

The chief registrar uploads; the finance manager reads every batch beside them,
since the balances are finance's to approve.
"""

import hashlib
from collections import Counter, defaultdict
from dataclasses import dataclass
from decimal import Decimal

from django.db import transaction
from django.db.models import QuerySet

from apps.access import policy
from apps.access.models import Role
from apps.audit.services import record
from apps.college.models import AcademicYear, Program, Term
from apps.identity.models import User
from apps.imports import reading
from apps.imports.models import ImportBatch, ImportRow
from apps.imports.reading import Problem, Row
from apps.kernel.errors import InvalidInput, NotAllowed
from apps.kernel.letters import folded
from apps.students.models import PriorCertificateType, Student
from apps.students.names import searchable
from apps.treasury.models import Currency

MAX_BYTES = 5 * 1024 * 1024
UPLOAD = "imports.batch.upload"
ACTIVE = "نشط"

STUDENTS = ImportRow.Sheet.STUDENTS.value
CHARGES = ImportRow.Sheet.CHARGES.value
BANKS = ImportRow.Sheet.BANKS.value
CASH = ImportRow.Sheet.CASH.value


def _id_number(text: str) -> str:
    """An identity number as the student file stores it: no spaces, capitals, Western digits."""
    return searchable(text).replace(" ", "").upper()


def can_read(user: User) -> bool:
    return policy.has_role(user, Role.CHIEF_REGISTRAR) or policy.has_role(
        user, Role.FINANCE_MANAGER
    )


def batches_for(user: User) -> QuerySet[ImportBatch]:
    if not can_read(user):
        raise NotAllowed("ROLE_REQUIRED", "الاستيراد لكبير المسجلين والمدير المالي.")
    return ImportBatch.objects.select_related("uploaded_by")


# Checking rows against each other and the system.


@dataclass
class _Lookups:
    programs: dict[tuple[str, str], Program]
    years: dict[int, AcademicYear]
    terms: dict[tuple[int, int], Term]
    certificates: dict[str, PriorCertificateType]
    currencies: set[str]
    on_file: set[str]

    @classmethod
    def load(cls, students: list[Row]) -> "_Lookups":
        wanted = {_id_number(row.values.get("id_document_no", "")) for row in students}
        return cls(
            programs={
                (program.department.code.upper(), folded(program.name)): program
                for program in Program.objects.select_related("department")
            },
            years={year.start_year: year for year in AcademicYear.objects.all()},
            terms={
                (term.year.start_year, int(term.half)): term
                for term in Term.objects.select_related("year")
            },
            certificates={
                key: kind
                for kind in PriorCertificateType.objects.filter(is_active=True)
                for key in (folded(kind.name), kind.code.lower())
            },
            currencies=set(Currency.objects.filter(is_active=True).values_list("code", flat=True)),
            on_file=set(
                Student.objects.filter(id_document_no__in=wanted).values_list(
                    "id_document_no", flat=True
                )
            ),
        )


def _fail(row: Row, column: str, code: str, message: str) -> None:
    row.problems.append(Problem(column, code, message))


def _warn(row: Row, column: str, code: str, message: str) -> None:
    row.warnings.append(Problem(column, code, message))


def _check_students(rows: list[Row], found: _Lookups) -> None:
    keys = Counter(row.key for row in rows if row.key)
    ids = Counter(_id_number(row.values["id_document_no"]) for row in rows)
    people: dict[tuple[str, str], set[str]] = defaultdict(set)
    for row in rows:
        people[(folded(row.values["name_ar"]), row.values["birth_date"])].add(row.key)
    for row in rows:
        values = row.values
        if row.key and keys[row.key] > 1:
            _fail(row, "المفتاح", "KEY_REPEATED", f"المفتاح {row.key} مكرر في ورقة الطلاب.")
        number = _id_number(values["id_document_no"])
        if number and ids[number] > 1:
            _fail(row, "رقم الهوية", "ID_REPEATED", f"رقم الهوية {number} لأكثر من طالب.")
        if number in found.on_file:
            _fail(
                row,
                "رقم الهوية",
                "STUDENT_EXISTS",
                f"رقم الهوية {number} لطالب له ملف في النظام من قبل.",
            )
        same = people[(folded(values["name_ar"]), values["birth_date"])]
        if values["name_ar"] and len(same) > 1:
            others = "، ".join(sorted(same - {row.key}))
            _warn(
                row,
                "الاسم بالعربية",
                "POSSIBLE_DUPLICATE",
                f"الاسم وتاريخ الميلاد نفسهما للمفتاح {others}. تأكد أنهما طالبان.",
            )
        department = values["department"].upper()
        if values["program"] and (department, folded(values["program"])) not in found.programs:
            _fail(
                row,
                "البرنامج",
                "PROGRAM_NOT_FOUND",
                f"لا برنامج «{values['program']}» في القسم {values['department']}.",
            )
        certificate = values["prior_certificate"]
        if certificate and (
            folded(certificate) not in found.certificates
            and certificate.lower() not in found.certificates
        ):
            _fail(
                row,
                "نوع الشهادة السابقة",
                "CERTIFICATE_TYPE_NOT_FOUND",
                f"لا نوع شهادة «{certificate}» في النظام.",
            )
        for field, header in (
            ("admission_year", "عام القبول"),
            ("study_start_year", "عام بدء الدراسة"),
            ("last_year", "عام آخر قيد"),
        ):
            if values[field].isdigit() and int(values[field]) not in found.years:
                _fail(row, header, "YEAR_NOT_FOUND", f"العام {values[field]} غير مفتوح في النظام.")
        last = (values["last_year"], values["last_half"])
        if (
            all(part.isdigit() for part in last)
            and int(values["last_year"]) in found.years
            and (int(last[0]), int(last[1])) not in found.terms
        ):
            _fail(row, "نصف العام", "TERM_NOT_FOUND", "فصل آخر قيد غير موجود في النظام.")
        if values["status"] and searchable(values["status"]) != searchable(ACTIVE):
            _warn(
                row,
                "الحالة",
                "STATUS_AFTER_POSTING",
                f"حالته «{values['status']}»: يُستورد نشطاً، وتُوثَّق حالته بقرارها بعد الترحيل.",
            )


def _check_charges(rows: list[Row], students: list[Row], found: _Lookups) -> None:
    by_key = {row.key: row for row in students if row.key}
    lines = Counter(
        (row.key, row.values["year"], row.values["half"], row.values["fee_type"]) for row in rows
    )
    semesters: dict[tuple[str, str, str], set[str]] = defaultdict(set)
    for row in rows:
        semesters[(row.key, row.values["year"], row.values["half"])].add(row.values["semester_no"])
    for row in rows:
        values = row.values
        student = by_key.get(row.key)
        if row.key and student is None:
            _fail(row, "المفتاح", "KEY_UNKNOWN", f"لا طالب بالمفتاح {row.key} في ورقة الطلاب.")
        if lines[(row.key, values["year"], values["half"], values["fee_type"])] > 1:
            _fail(row, "الرسم", "LINE_REPEATED", "الرسم نفسه للفصل نفسه في أكثر من سطر.")
        if values["owed"] and Decimal(values["owed"]) == 0:
            _fail(row, "المستحق", "OWED_REQUIRED", "المستحق أكبر من صفر.")
        if (
            values["owed"]
            and values["paid"]
            and not row.problems
            and Decimal(values["paid"]) > Decimal(values["owed"])
        ):
            _fail(row, "المسدد", "PAID_ABOVE_OWED", "المسدد أكبر من المستحق.")
        if (
            values["year"].isdigit()
            and values["half"].isdigit()
            and (int(values["year"]), int(values["half"])) not in found.terms
        ):
            _fail(row, "العام", "TERM_NOT_FOUND", "هذا الفصل غير موجود في النظام.")
        if len(semesters[(row.key, values["year"], values["half"])]) > 1:
            _fail(
                row,
                "الفصل الدراسي",
                "SEMESTER_DIFFERS",
                "أسطر الفصل نفسه لهذا الطالب تذكر فصولاً دراسية مختلفة.",
            )
        elif (
            student is not None
            and (student.values["last_year"], student.values["last_half"])
            == (values["year"], values["half"])
            and student.values["last_semester_no"] != values["semester_no"]
        ):
            _fail(
                row,
                "الفصل الدراسي",
                "SEMESTER_DIFFERS",
                "الفصل الدراسي غير فصل آخر قيد في ورقة الطلاب للفصل نفسه.",
            )


def _check_money(rows: list[Row], found: _Lookups, *, sheet: str) -> None:
    def place(row: Row) -> tuple[str, ...]:
        if sheet == BANKS:
            return (folded(row.values["bank_name"]), row.values["account_no"].replace(" ", ""))
        return (row.values["currency"].upper(),)

    seen = Counter(place(row) for row in rows)
    for row in rows:
        currency = row.values["currency"].upper()
        row.values["currency"] = currency
        if currency and currency not in found.currencies:
            _fail(row, "العملة", "CURRENCY_UNKNOWN", f"لا عملة نشطة بالرمز {currency}.")
        if seen[place(row)] > 1:
            _fail(row, "العملة", "LINE_REPEATED", "السطر نفسه مكرر في الورقة.")


def check(rows: list[Row]) -> None:
    """Add to each row what it means against the other rows and the system."""
    by_sheet: dict[str, list[Row]] = defaultdict(list)
    for row in rows:
        by_sheet[row.sheet].append(row)
    found = _Lookups.load(by_sheet[STUDENTS])
    _check_students(by_sheet[STUDENTS], found)
    _check_charges(by_sheet[CHARGES], by_sheet[STUDENTS], found)
    _check_money(by_sheet[BANKS], found, sheet=BANKS)
    _check_money(by_sheet[CASH], found, sheet=CASH)


# Commands.


@transaction.atomic
def upload(*, actor: User, file_name: str, content: bytes, reference: str) -> ImportBatch:
    """Read a filled template, check it, and keep it as a batch with what was found.

    Writes nothing outside the import's own tables. Uploading the same file
    again makes another batch: the checks read the system as it is now.
    """
    policy.require_role(actor, Role.CHIEF_REGISTRAR)
    reference = " ".join(reference.split())
    if not reference:
        raise InvalidInput(
            "REFERENCE_REQUIRED", "اكتب مستند المصدر: السجلات التي أُخذ منها القالب وتاريخها."
        )
    if len(reference) > 200:
        raise InvalidInput("REFERENCE_TOO_LONG", "مستند المصدر ٢٠٠ حرف على الأكثر.")
    if len(content) > MAX_BYTES:
        raise InvalidInput("FILE_TOO_LARGE", "الملف أكبر من ٥ ميغابايت.")
    try:
        found = reading.read(content)
    except reading.Unreadable:
        raise InvalidInput(
            "FILE_UNREADABLE", "الملف ليس قالب Excel (xlsx). نزّل القالب واملأه ثم ارفعه."
        ) from None
    check(found.rows)
    problems = bool(found.problems) or any(row.problems for row in found.rows)
    batch = ImportBatch.objects.create(
        file_name=" ".join(file_name.split())[:200] or "قالب",
        file_sha256=hashlib.sha256(content).hexdigest(),
        reference=reference,
        status=ImportBatch.Status.PROBLEMS if problems else ImportBatch.Status.READY,
        uploaded_by=actor,
    )
    whole: dict[str, list[dict[str, str]]] = defaultdict(list)
    for sheet, problem in found.problems:
        whole[sheet].append(problem.as_json())
    ImportRow.objects.bulk_create(
        [
            ImportRow(batch=batch, sheet=sheet, row_no=0, problems=listed)
            for sheet, listed in whole.items()
        ]
        + [
            ImportRow(
                batch=batch,
                sheet=row.sheet,
                row_no=row.row_no,
                key=row.key[:60],
                values=row.values,
                problems=[problem.as_json() for problem in row.problems],
                warnings=[warning.as_json() for warning in row.warnings],
            )
            for row in found.rows
        ]
    )
    counts = Counter(row.sheet for row in found.rows)
    record(
        actor=actor,
        action=UPLOAD,
        summary=f"رفع قالب بيانات بدء التشغيل «{batch.file_name}»: {batch.get_status_display()}",
        target=batch,
        data={
            "file_sha256": batch.file_sha256,
            "status": batch.status,
            "rows": dict(counts),
            "rows_with_problems": sum(1 for row in found.rows if row.problems)
            + len(found.problems),
        },
    )
    return batch


# Reading.


@dataclass(frozen=True)
class Summary:
    rows: dict[str, int]
    with_problems: int
    with_warnings: int
    students_by_department: dict[str, int]


def summary(batch: ImportBatch) -> Summary:
    rows = list(batch.rows.all())
    counts = Counter(row.sheet for row in rows if row.row_no > 0)
    departments = Counter(
        row.values.get("department", "").upper()
        for row in rows
        if row.sheet == STUDENTS and row.row_no > 0
    )
    return Summary(
        rows={sheet: counts.get(sheet, 0) for sheet in ImportRow.Sheet.values},
        with_problems=sum(1 for row in rows if row.problems),
        with_warnings=sum(1 for row in rows if row.warnings),
        students_by_department=dict(sorted(departments.items())),
    )


def flagged(batch: ImportBatch) -> QuerySet[ImportRow]:
    """The rows that have something to say, in the order of the file."""
    return batch.rows.exclude(problems=[], warnings=[]).order_by("sheet", "row_no")
