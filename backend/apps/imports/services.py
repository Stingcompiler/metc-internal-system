"""Commands and readings on the start-up import (plan §14, design §13).

Uploading reads the template, checks every row on its own and against the
others and the system, and keeps the rows with what was found. Nothing is
written to a student file or a balance here: a batch with no problems goes on to
be tried, approved by the registry and finance, and posted.

The chief registrar uploads; the finance manager reads every batch beside them,
since the balances are finance's to approve.
"""

import hashlib
import json
import time
from collections import Counter, defaultdict
from dataclasses import dataclass
from datetime import date
from decimal import Decimal

from django.db import connection, transaction
from django.db.models import Count, Q, QuerySet, Sum
from django.utils import timezone

from apps.access import policy
from apps.access.models import Role
from apps.audit import attempts
from apps.audit.services import record
from apps.college.models import AcademicYear, Program, Term
from apps.fees import services as fees
from apps.fees.models import Charge
from apps.identity.models import User
from apps.imports import reading
from apps.imports.models import ImportBatch, ImportedStudent, ImportRow
from apps.imports.reading import Problem, Row
from apps.kernel.errors import DomainError, InvalidInput, InvalidState, NotAllowed
from apps.kernel.letters import folded
from apps.students import services as student_files
from apps.students.models import Enrollment, PriorCertificateType, Student
from apps.students.names import searchable
from apps.treasury.models import BankAccount, CashCount, CashSession, Currency
from apps.treasury.services import bank_opening

MAX_BYTES = 5 * 1024 * 1024
UPLOAD = "imports.batch.upload"
TRY = "imports.batch.try"
APPROVE = "imports.batch.approve"
POST = "imports.batch.post"
REGISTRY = "registry"
FINANCE = "finance"
CHUNK = 50
BUDGET_SECONDS = 50.0
"""How long one request tries or posts: under the server's two minutes. The screen asks again."""
POSTING_LOCK = 9_140_001
"""One posting at a time across batches, so two batches never post one key together."""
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
    university_on_file: set[str]
    posted: dict[str, ImportedStudent]
    """Keys of these rows posted by an earlier batch, with the file each opened."""

    def certificate(self, name: str) -> PriorCertificateType | None:
        return self.certificates.get(folded(name)) or self.certificates.get(name.lower())

    @classmethod
    def load(cls, students: list[Row]) -> "_Lookups":
        wanted = {_id_number(row.values.get("id_document_no", "")) for row in students}
        universities = {_id_number(row.values.get("university_no", "")) for row in students}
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
            university_on_file=set(
                Student.objects.filter(university_no__in=universities - {""}).values_list(
                    "university_no", flat=True
                )
            ),
            posted={
                imported.key: imported
                for imported in ImportedStudent.objects.filter(
                    key__in=[row.key for row in students if row.key]
                ).select_related("enrollment__student")
            },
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
    universities = Counter(_id_number(row.values.get("university_no", "")) for row in rows)
    for row in rows:
        values = row.values
        if row.key and keys[row.key] > 1:
            _fail(row, "المفتاح", "KEY_REPEATED", f"المفتاح {row.key} مكرر في ورقة الطلاب.")
        number = _id_number(values["id_document_no"])
        if number and ids[number] > 1:
            _fail(row, "رقم الهوية", "ID_REPEATED", f"رقم الهوية {number} لأكثر من طالب.")
        university = _id_number(values.get("university_no", ""))
        if university and universities[university] > 1:
            _fail(
                row,
                "الرقم الجامعي",
                "UNIVERSITY_NO_REPEATED",
                f"الرقم الجامعي {university} لأكثر من طالب.",
            )
        if row.key in found.posted:
            continue  # its file is open already: what changed is said by _check_posted
        if university in found.university_on_file:
            _fail(
                row,
                "الرقم الجامعي",
                "UNIVERSITY_NO_TAKEN",
                f"الرقم الجامعي {university} لطالب له ملف في النظام من قبل.",
            )
        # A line with no identity number is refused for that, not for matching the files
        # opened from a list, which have none yet either.
        if number and number in found.on_file:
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
        if certificate and found.certificate(certificate) is None:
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
            if values[field].isdecimal() and int(values[field]) not in found.years:
                _fail(row, header, "YEAR_NOT_FOUND", f"العام {values[field]} غير مفتوح في النظام.")
        last = (values["last_year"], values["last_half"])
        if (
            all(part.isdecimal() for part in last)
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
            _fail(row, "نوع الرسوم", "LINE_REPEATED", "نوع الرسوم نفسه للفصل نفسه في أكثر من سطر.")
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
            values["year"].isdecimal()
            and values["half"].isdecimal()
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
    _check_posted(by_sheet[STUDENTS], by_sheet[CHARGES], found)


def fingerprint(student: dict[str, str], charges: list[dict[str, str]]) -> str:
    """The student's line and their charge lines, as posting took them, in one hash."""
    lines = sorted(json.dumps(line, sort_keys=True, ensure_ascii=False) for line in charges)
    body = json.dumps({"student": student, "charges": lines}, sort_keys=True, ensure_ascii=False)
    return hashlib.sha256(body.encode()).hexdigest()


def _check_posted(students: list[Row], charges: list[Row], found: _Lookups) -> None:
    """A key posted before is left as it is: say so, and say if its lines have changed since."""
    by_key: dict[str, list[dict[str, str]]] = defaultdict(list)
    for row in charges:
        by_key[row.key].append(row.values)
    for row in students:
        imported = found.posted.get(row.key)
        if imported is None:
            continue
        system_no = imported.enrollment.student.system_no
        if fingerprint(row.values, by_key[row.key]) == imported.values_sha256:
            _warn(
                row,
                "المفتاح",
                "ALREADY_POSTED",
                f"رُحِّل من قبل بالملف {system_no}، ولا يُرحَّل ثانية.",
            )
        else:
            _warn(
                row,
                "المفتاح",
                "POSTED_AND_CHANGED",
                f"رُحِّل من قبل بالملف {system_no}، وتغيّرت أسطره منذ ذلك. لا يغيّره الاستيراد: "
                "يُصحَّح في ملفه بأوامره.",
            )


# Commands.


def require_uploader(actor: User) -> None:
    """Asked before the sent file is read at all."""
    policy.require_role(actor, Role.CHIEF_REGISTRAR)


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
        raise InvalidInput("REFERENCE_TOO_LONG", "مستند المصدر 200 حرف على الأكثر.")
    if len(content) > MAX_BYTES:
        raise InvalidInput("FILE_TOO_LARGE", "الملف أكبر من 5 ميغابايت. قسّمه إلى ملفات أصغر.")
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


# Trying, approving and posting.


class _TrialOver(Exception):
    """Raised inside a savepoint once a student is measured, to take back what was written."""


def _batch(batch_id: int, *, lock: bool = False) -> ImportBatch:
    batches = ImportBatch.objects.select_for_update() if lock else ImportBatch.objects
    batch = batches.filter(pk=batch_id).first()
    if batch is None:
        raise InvalidState("BATCH_NOT_FOUND", "دفعة الاستيراد غير موجودة.")
    return batch


def _student_rows(batch: ImportBatch) -> QuerySet[ImportRow]:
    return batch.rows.filter(sheet=STUDENTS, row_no__gt=0)


def _charges_of(batch: ImportBatch, keys: list[str]) -> dict[str, list[ImportRow]]:
    found: dict[str, list[ImportRow]] = defaultdict(list)
    for row in batch.rows.filter(sheet=CHARGES, key__in=keys).order_by("row_no"):
        found[row.key].append(row)
    return found


def _open(
    actor: User, batch: ImportBatch, row: ImportRow, charges: list[ImportRow], found: _Lookups
) -> Enrollment:
    """Open one student's file and balance through the registry's and finance's commands."""
    values = {name: value or "" for name, value in row.values.items()}
    program = found.programs.get((values["department"].upper(), folded(values["program"])))
    if program is None:
        raise InvalidState(
            "PROGRAM_NOT_FOUND",
            f"لا برنامج «{values['program']}» في النظام."
            " أضفه من «البرامج وتعرفتها» أو صحّح اسمه في الملف.",
        )
    certificate = found.certificate(values["prior_certificate"])
    if certificate is None:
        raise InvalidState("CERTIFICATE_TYPE_NOT_FOUND", "نوع الشهادة السابقة غير موجود.")
    admission = _year(found, values["admission_year"])
    start = _year(found, values.get("study_start_year") or values["admission_year"])
    studied = {
        _term(found, values["last_year"], values["last_half"]): int(values["last_semester_no"])
    }
    for line in charges:
        term = _term(found, line.values["year"], line.values["half"])
        studied[term] = int(line.values["semester_no"])
    enrollment = student_files.open_imported_file(
        actor=actor,
        program_id=program.pk,
        admission_year_id=admission.pk,
        study_start_year_id=start.pk,
        identity={
            "name_ar": values["name_ar"],
            "name_en": values["name_en"],
            "birth_date": date.fromisoformat(values["birth_date"]),
            "nationality": values["nationality"],
            "id_document_kind": values["id_document_kind"],
            "id_document_no": values["id_document_no"],
            "university_no": values.get("university_no", ""),
        },
        contact={
            name: values.get(name, "")
            for name in (
                "phone",
                "email",
                "guardian_name",
                "guardian_phone",
                "guardian_address",
                "guardian_occupation",
            )
        },
        prior_certificate_type_id=certificate.pk,
        prior_certificate_date=date.fromisoformat(values["prior_certificate_date"]),
        tuition_annual_base=Decimal(values["tuition_annual_base"]),
        entry_discount=Decimal(values.get("entry_discount") or "0"),
        registrations=[(term.pk, semester) for term, semester in studied.items()],
        admission_path=values.get("admission_path") or Enrollment.Path.REGULAR,
        prior_qualification=values.get("prior_qualification", ""),
        entry_level_no=int(values.get("entry_level_no") or 1),
        entry_decision_reference=values.get("entry_decision_reference", ""),
    )
    lines = [
        fees.OpeningLine(
            term_id=_term(found, line.values["year"], line.values["half"]).pk,
            fee_type=line.values["fee_type"],
            owed=Decimal(line.values["owed"]),
            paid=Decimal(line.values.get("paid") or "0"),
        )
        for line in charges
    ]
    credit = Decimal(values.get("credit") or "0")
    if lines or credit:
        fees.open_balance(
            actor=actor,
            enrollment=enrollment,
            reference=batch.reference,
            lines=lines,
            credit=credit,
        )
    return enrollment


def _year(found: _Lookups, start_year: str) -> AcademicYear:
    year = found.years.get(int(start_year))
    if year is None:
        raise InvalidState(
            "YEAR_NOT_FOUND",
            f"العام {start_year} غير مفتوح في النظام. افتحه من «الأعوام والرسوم» أو صحّح الملف.",
        )
    return year


def _term(found: _Lookups, start_year: str, half: str) -> Term:
    term = found.terms.get((int(start_year), int(half)))
    if term is None:
        raise InvalidState("TERM_NOT_FOUND", f"الفصل {half} من العام {start_year} غير موجود.")
    return term


def _measure(enrollment: Enrollment) -> dict[str, str]:
    """What the system now holds for a file the import opened, as the differences add it up.

    No system number: a trial takes each back, so every trial gets the same one.
    """
    held = Charge.objects.filter(enrollment=enrollment, origin=Charge.Origin.OPENING).aggregate(
        owed=Sum("net"), paid=Sum("paid")
    )
    zero = Decimal("0.00")
    return {
        "department": enrollment.program.department.code,
        "currency": enrollment.currency_id,
        "owed": str(held["owed"] or zero),
        "paid": str(held["paid"] or zero),
        "credit": str(fees.credit_balance(enrollment)),
    }


def _refused(error: DomainError, *, step: str) -> dict[str, str]:
    return Problem("", error.code, f"{step}: {error.message}").as_json()


def _imported_before(rows: list[ImportRow]) -> dict[str, ImportedStudent]:
    return {
        imported.key: imported
        for imported in ImportedStudent.objects.filter(
            key__in=[row.key for row in rows]
        ).select_related("enrollment__student")
    }


def _skipped(imported: ImportedStudent) -> dict[str, str | bool | int]:
    return {
        "skipped": True,
        "system_no": imported.enrollment.student.system_no,
        "batch_id": imported.batch_id,
    }


def try_batch(*, actor: User, batch_id: int) -> ImportBatch:
    """Write each student as posting would, measure what was written, and take it back.

    The real commands run with the real checks, so a trial refuses what posting
    would refuse, and the differences add up what posting would write. Each
    part of the batch is its own transaction: a request works for a while and
    returns, and asking again goes on from the students not tried yet. A trial
    that ends with a refusal leaves the batch with problems: the file is
    corrected and uploaded again.
    """
    policy.require_role(actor, Role.CHIEF_REGISTRAR)
    batch = _batch(batch_id)
    if batch.status != ImportBatch.Status.READY:
        raise InvalidState(
            "BATCH_NOT_READY",
            f"الدفعة «{batch.get_status_display()}»: تُجرَّب الدفعة الجاهزة للتجربة وحدها.",
            status=batch.status,
        )
    started = time.monotonic()
    while _try_some(actor, batch_id) and time.monotonic() - started < BUDGET_SECONDS:
        pass
    return _batch(batch_id)


@transaction.atomic
def _try_some(actor: User, batch_id: int) -> bool:
    """Try the next students. False once there are none left and the trial is closed."""
    batch = _batch(batch_id, lock=True)
    if batch.status != ImportBatch.Status.READY:
        return False
    rows = list(_student_rows(batch).filter(tried__isnull=True).order_by("row_no")[:CHUNK])
    if not rows:
        _close_trial(actor, batch)
        return False
    found = _Lookups.load([])
    charges = _charges_of(batch, [row.key for row in rows])
    before = _imported_before(rows)
    for row in rows:
        if row.key in before:
            row.tried = _skipped(before[row.key])
            continue
        try:
            with transaction.atomic():
                row.tried = _measure(_open(actor, batch, row, charges[row.key], found))
                raise _TrialOver
        except _TrialOver:
            pass
        except DomainError as error:
            row.tried = {"problem": error.code}
            row.problems = [*row.problems, _refused(error, step="رفضته التجربة")]
    ImportRow.objects.bulk_update(rows, ["tried", "problems"])
    return True


def _close_trial(actor: User, batch: ImportBatch) -> None:
    counts = progress(batch)
    refused = counts.tried_refused > 0
    batch.status = ImportBatch.Status.PROBLEMS if refused else ImportBatch.Status.TRIED
    batch.tried_at = timezone.now()
    batch.save(update_fields=["status", "tried_at"])
    record(
        actor=actor,
        action=TRY,
        summary=(
            f"اكتملت تجربة «{batch.file_name}»: "
            f"رفضت {counts.tried_refused} من {counts.students} طالباً"
            if refused
            else f"اكتملت تجربة «{batch.file_name}» دون رفض: {counts.students} طالباً"
        ),
        target=batch,
        data={"status": batch.status, **counts.as_json()},
    )


@transaction.atomic
def approve(*, actor: User, batch_id: int, part: str, attempt_key: str) -> ImportBatch:
    """Approve a tried batch: the registry's counts, or finance's balances.

    The chief registrar approves the counts and the finance manager the
    balances, and they are two people. With both, the batch may be posted.
    """
    if part not in (REGISTRY, FINANCE):
        raise InvalidInput("PART_UNKNOWN", "يُعتمد أحد الجزأين: الأعداد أو الأرصدة.")
    policy.require_role(actor, Role.CHIEF_REGISTRAR if part == REGISTRY else Role.FINANCE_MANAGER)
    attempt = attempts.claim(
        actor=actor,
        command=APPROVE,
        key=attempt_key,
        payload={"batch_id": batch_id, "part": part},
    )
    if attempt.replayed:
        replayed: ImportBatch = attempt.result()
        return replayed
    batch = _batch(batch_id, lock=True)
    if batch.status != ImportBatch.Status.TRIED:
        raise InvalidState(
            "BATCH_NOT_TRIED",
            f"الدفعة «{batch.get_status_display()}»: يُعتمد ما اكتملت تجربته دون رفض.",
            status=batch.status,
        )
    mine, other = (
        ("registry_approved", "finance_approved")
        if part == REGISTRY
        else ("finance_approved", "registry_approved")
    )
    if getattr(batch, f"{mine}_at") is not None:
        raise InvalidState("ALREADY_APPROVED", "اعتُمد هذا الجزء من الدفعة من قبل.")
    if getattr(batch, f"{other}_by_id") == actor.pk:
        raise NotAllowed(
            "SAME_APPROVER", "اعتمد الجزء الآخر من الدفعة. يعتمد الأعداد والأرصدة شخصان."
        )
    setattr(batch, f"{mine}_by", actor)
    setattr(batch, f"{mine}_at", timezone.now())
    if getattr(batch, f"{other}_at") is not None:
        batch.status = ImportBatch.Status.APPROVED
    batch.save(update_fields=["status", f"{mine}_by", f"{mine}_at"])
    record(
        actor=actor,
        action=APPROVE,
        summary=(
            f"اعتماد {'أعداد' if part == REGISTRY else 'أرصدة'} «{batch.file_name}»"
            + (": معتمدة للترحيل" if batch.status == ImportBatch.Status.APPROVED else "")
        ),
        target=batch,
        data={"part": part, "status": batch.status},
    )
    attempt.complete(batch)
    return batch


def post_batch(*, actor: User, batch_id: int) -> ImportBatch:
    """Post an approved batch: each student's file and opening balance, for good.

    Each part is its own transaction, and each key is posted once: asking
    again goes on from the students not posted yet, and a key an earlier
    batch posted is left as it is. A student the commands refuse now, though
    the trial passed, is left out with the reason; a corrected file posts them
    later. The batch is posted once every student has an outcome.
    """
    policy.require_role(actor, Role.CHIEF_REGISTRAR)
    batch = _batch(batch_id)
    if batch.status == ImportBatch.Status.POSTED:
        raise InvalidState("BATCH_POSTED", "رُحِّلت الدفعة من قبل ولا تُرحَّل ثانية.")
    if batch.status != ImportBatch.Status.APPROVED:
        raise InvalidState(
            "BATCH_NOT_APPROVED",
            "تُرحَّل الدفعة بعد اعتماد أعدادها وأرصدتها.",
            status=batch.status,
        )
    started = time.monotonic()
    while _post_some(actor, batch_id) and time.monotonic() - started < BUDGET_SECONDS:
        pass
    return _batch(batch_id)


@transaction.atomic
def _post_some(actor: User, batch_id: int) -> bool:
    """Post the next students. False once there are none left and the batch is posted."""
    with connection.cursor() as cursor:
        cursor.execute("SELECT pg_advisory_xact_lock(%s)", [POSTING_LOCK])
    batch = _batch(batch_id, lock=True)
    if batch.status != ImportBatch.Status.APPROVED:
        return False
    rows = list(_student_rows(batch).filter(posted__isnull=True).order_by("row_no")[:CHUNK])
    if not rows:
        _close_posting(actor, batch)
        return False
    found = _Lookups.load([])
    charges = _charges_of(batch, [row.key for row in rows])
    before = _imported_before(rows)
    for row in rows:
        if row.key in before:
            row.posted = _skipped(before[row.key])
            continue
        try:
            with transaction.atomic():
                enrollment = _open(actor, batch, row, charges[row.key], found)
                ImportedStudent.objects.create(
                    key=row.key,
                    batch=batch,
                    row=row,
                    enrollment=enrollment,
                    values_sha256=fingerprint(
                        row.values, [line.values for line in charges[row.key]]
                    ),
                    posted_by=actor,
                )
                row.posted = {
                    **_measure(enrollment),
                    "system_no": enrollment.student.system_no,
                    "enrollment_id": enrollment.pk,
                    "student_id": enrollment.student_id,
                }
        except DomainError as error:
            row.posted = {"problem": error.code}
            row.problems = [*row.problems, _refused(error, step="رفضه الترحيل")]
    ImportRow.objects.bulk_update(rows, ["posted", "problems"])
    return True


def _close_posting(actor: User, batch: ImportBatch) -> None:
    counts = progress(batch)
    batch.status = ImportBatch.Status.POSTED
    batch.posted_by = actor
    batch.posted_at = timezone.now()
    batch.save(update_fields=["status", "posted_by", "posted_at"])
    record(
        actor=actor,
        action=POST,
        summary=(
            f"رُحِّلت «{batch.file_name}»: {counts.posted} ملفاً"
            + (f"، ورُفض {counts.posted_refused}" if counts.posted_refused else "")
            + (f"، ورُحِّل {counts.skipped} من قبل" if counts.skipped else "")
        ),
        target=batch,
        data=counts.as_json(),
    )


@dataclass(frozen=True)
class Progress:
    students: int
    tried: int
    tried_refused: int
    posted: int
    posted_refused: int
    skipped: int
    """Keys an earlier batch posted, left as they are."""

    def as_json(self) -> dict[str, int]:
        return {
            "students": self.students,
            "tried": self.tried,
            "tried_refused": self.tried_refused,
            "posted": self.posted,
            "posted_refused": self.posted_refused,
            "skipped": self.skipped,
        }


def progress(batch: ImportBatch) -> Progress:
    counts = _student_rows(batch).aggregate(
        n_students=Count("pk"),
        n_tried=Count("pk", filter=Q(tried__isnull=False)),
        n_tried_refused=Count("pk", filter=Q(tried__has_key="problem")),
        n_posted=Count(
            "pk",
            filter=Q(posted__isnull=False)
            & ~Q(posted__has_key="problem")
            & ~Q(posted__has_key="skipped"),
        ),
        n_posted_refused=Count("pk", filter=Q(posted__has_key="problem")),
        n_skipped=Count("pk", filter=Q(posted__has_key="skipped") | Q(tried__has_key="skipped")),
    )
    return Progress(**{name.removeprefix("n_"): count for name, count in counts.items()})


# The differences: the file beside what the system holds.


COUNT = "count"
MONEY = "money"


@dataclass(frozen=True)
class Difference:
    group: str
    """students, money, banks or cash."""
    label: str
    kind: str
    """count or money."""
    currency: str
    file: Decimal
    system: Decimal | None
    """None where the system holds nothing to set beside the file."""

    @property
    def difference(self) -> Decimal | None:
        return None if self.system is None else self.system - self.file


@dataclass(frozen=True)
class Differences:
    basis: str
    """tried before posting, posted after: which outcome the system column adds up."""
    lines: list[Difference]


MONEY_LABELS = (("owed", "المستحق"), ("paid", "المسدد"), ("credit", "الرصيد الدائن"))


def differences(actor: User, batch_id: int) -> Differences:
    """The file's counts and sums beside what the trial or the posting wrote.

    Students by department, and owed, paid and credit by currency, from the
    students the batch brings that no earlier batch posted. Each bank line
    beside the opening balance of its account in the system, and the cash
    beside the first opening count of the cash box: those to the finance manager
    alone, who approves the balances (F-079).
    """
    batch = batches_for(actor).filter(pk=batch_id).first()
    if batch is None:
        raise InvalidState("BATCH_NOT_FOUND", "دفعة الاستيراد غير موجودة.")
    basis = "posted" if batch.status == ImportBatch.Status.POSTED else "tried"
    rows = list(batch.rows.filter(row_no__gt=0).order_by("sheet", "row_no"))
    students = [row for row in rows if row.sheet == STUDENTS]
    found = _Lookups.load([])
    keys = {
        row.key
        for row in students
        if not (getattr(row, basis) or {}).get("skipped") and not (row.tried or {}).get("skipped")
    }
    currency_of = {}
    for row in students:
        certificate = found.certificate(row.values.get("prior_certificate", ""))
        currency_of[row.key] = certificate.currency_id if certificate else ""

    file_counts: Counter[str] = Counter()
    file_money: dict[tuple[str, str], Decimal] = defaultdict(Decimal)
    system_counts: Counter[str] = Counter()
    system_money: dict[tuple[str, str], Decimal] = defaultdict(Decimal)
    for row in students:
        if row.key not in keys:
            continue
        currency = currency_of[row.key]
        file_counts[row.values.get("department", "").upper()] += 1
        file_money[(currency, "credit")] += Decimal(row.values.get("credit") or "0")
        outcome = getattr(row, basis) or {}
        if "department" in outcome:
            system_counts[outcome["department"]] += 1
            for field, _ in MONEY_LABELS:
                system_money[(outcome["currency"], field)] += Decimal(outcome[field])
    for row in rows:
        if row.sheet == CHARGES and row.key in keys:
            currency = currency_of.get(row.key, "")
            file_money[(currency, "owed")] += Decimal(row.values.get("owed") or "0")
            file_money[(currency, "paid")] += Decimal(row.values.get("paid") or "0")

    lines = [
        Difference(
            "students",
            department,
            COUNT,
            "",
            Decimal(file_counts[department]),
            Decimal(system_counts[department]),
        )
        for department in sorted(set(file_counts) | set(system_counts))
    ]
    currencies = sorted({currency for currency, _ in file_money} | {c for c, _ in system_money})
    lines += [
        Difference(
            "money",
            label,
            MONEY,
            currency,
            file_money[(currency, field)],
            system_money[(currency, field)],
        )
        for currency in currencies
        for field, label in MONEY_LABELS
    ]
    if policy.has_role(actor, Role.FINANCE_MANAGER):
        lines += _bank_lines([row for row in rows if row.sheet == BANKS])
        lines += _cash_lines([row for row in rows if row.sheet == CASH])
    return Differences(basis=basis, lines=lines)


def _bank_lines(rows: list[ImportRow]) -> list[Difference]:
    accounts = {
        (folded(account.bank_name), account.account_no.replace(" ", "")): account
        for account in BankAccount.objects.all()
    }
    lines = []
    for row in rows:
        values = row.values
        number = values.get("account_no", "").replace(" ", "")
        account = accounts.get((folded(values.get("bank_name", "")), number))
        # What the account opened with, not what it held that evening: a deposit of the
        # opening day would hide a difference between the file and the opening (review
        # 2026-12-29, finding 03). An account opened with nothing shows zero; one the
        # system does not have shows nothing.
        held = (
            bank_opening(account)
            if account is not None and account.currency_id == values.get("currency")
            else None
        )
        lines.append(
            Difference(
                "banks",
                f"{values.get('bank_name', '')} {number}",
                MONEY,
                values.get("currency", ""),
                Decimal(values.get("balance") or "0"),
                held,
            )
        )
    return lines


def _cash_lines(rows: list[ImportRow]) -> list[Difference]:
    # The first opening of the box: since it opens at any time (#294) a day may have two.
    first = CashSession.objects.order_by("opened_at", "id").first()
    counted = (
        {
            count.currency_id: count.counted
            for count in first.counts.filter(kind=CashCount.Kind.OPENING)
        }
        if first is not None
        else {}
    )
    return [
        Difference(
            "cash",
            "الخزينة",
            MONEY,
            row.values.get("currency", ""),
            Decimal(row.values.get("balance") or "0"),
            counted.get(row.values.get("currency", "")),
        )
        for row in rows
    ]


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
