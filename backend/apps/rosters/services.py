"""Commands and readings on the lists of students the college uploads (2026-12-10).

Uploading reads the file, checks every line, and keeps it as a roster with what
was found. It writes nothing outside its own tables: one line is tried as
posting would write it and rolled back, so a list whose program, year, fees or
tuition would refuse every student is refused at once, with the reason. Posting
goes through the registry's and finance's own commands, a student at a time:
this module writes into no table of theirs.

A list is of new students or of old ones (2026-12-11). A new student is
registered in the first term of the admission year when the list is posted. An
old one studied since a year chosen for the list: their file opens with the
terms of the closed years since, and they are registered later, from the file.

Whoever may open a program's files uploads and posts its lists: the registrar
within their departments, the chief registrar everywhere.
"""

import hashlib
import time
from collections import Counter
from dataclasses import dataclass
from decimal import Decimal

from django.db import connection, transaction
from django.db.models import QuerySet
from django.utils import timezone

from apps.access import policy
from apps.audit.services import record
from apps.college.models import AcademicYear, Program, Term
from apps.fees import services as fees
from apps.identity.models import User
from apps.kernel.errors import DomainError, InvalidInput, InvalidState
from apps.rosters import reading
from apps.rosters.models import Roster, RosterRow
from apps.students import services as student_files
from apps.students.models import PriorCertificateType, Student
from apps.students.names import tidy

MAX_BYTES = 5 * 1024 * 1024
UPLOAD = "rosters.roster.upload"
POST = "rosters.roster.post"
CHUNK = 25
BUDGET_SECONDS = 50.0
"""A request posts for this long and answers; the next one goes on from there."""
POSTING_LOCK = 9_140_002
"""Lists are posted one at a time, so two never open the same university number."""
NAME_LIMIT = 150
NUMBER_LIMIT = 30
SHOWN = 200
"""The lines a roster shows with something to say: enough to correct a file from."""


def _within(user: User) -> QuerySet[Roster]:
    scope = policy.student_files_scope(user, write=True)
    found = Roster.objects.select_related(
        "program__department",
        "admission_year",
        "study_start_year",
        "term",
        "prior_certificate_type",
        "uploaded_by",
        "posted_by",
    )
    return found if scope is None else found.filter(program__department_id__in=scope)


def rosters_for(user: User) -> QuerySet[Roster]:
    """The lists of the programs whose files the user opens. Refused to anyone else."""
    return _within(user)


def _problem(code: str, message: str) -> dict[str, str]:
    return {"code": code, "message": message}


def _semester_problem(
    text: str, *, old: bool, last_semester: int, studied: int | None
) -> tuple[int | None, dict[str, str] | None]:
    """The semester a line says the student studies now, and what is wrong with it.

    Blank says nothing: the student studied without a break since the year their study
    began. A list of new students takes none: they all start in the first semester.
    """
    if not text:
        if old and studied is not None and studied > last_semester:
            return None, _problem(
                "CURRENT_SEMESTER_REQUIRED",
                f"منذ سنة بدء الدراسة دُرس في الكلية {studied} فصلاً، وفصول البرنامج "
                f"{last_semester}. اكتب في «{reading.SEMESTER_HEADER}» الفصل الذي يدرسه الآن.",
            )
        return None, None
    if not old:
        return None, _problem(
            "SEMESTER_FOR_OLD_ONLY",
            f"«{reading.SEMESTER_HEADER}» لقائمة الطلاب القدامى. "
            "الطالب الجديد يبدأ من الفصل الأول.",
        )
    semester = reading.semester_number(text)
    if semester is None or not 1 <= semester <= last_semester:
        return None, _problem(
            "SEMESTER_INVALID",
            f"«{reading.SEMESTER_HEADER}» رقم من 1 إلى {last_semester}، لا «{text[:20]}».",
        )
    if studied is not None and semester - 1 > studied:
        return semester, _problem(
            "SEMESTER_AHEAD_OF_YEARS",
            f"منذ سنة بدء الدراسة دُرس في الكلية {studied} فصلاً، والفصل الحالي {semester} "
            f"يحتاج {semester - 1} قبله.",
        )
    return semester, None


def _semester_note(
    text: str, *, old: bool, last_semester: int, studied: int | None
) -> dict[str, str] | None:
    """What a blank semester means when the years since hold the whole program.

    The line is taken: a student whose every semester is behind them may have graduated.
    But the file it opens can follow with no term, and the registrar is told so (decision
    of 2026-12-16, L3-004).
    """
    if text or not old or studied is None or studied != last_semester:
        return None
    return _problem(
        "HISTORY_FILLS_PROGRAM",
        f"منذ سنة بدء الدراسة دُرس في الكلية {studied} فصلاً، وهي فصول البرنامج كلها. "
        "يُفتح الملف بها فصولاً سابقة، ولا يُقيَّد صاحبه في فصل بعدها. إن كان يدرس الآن "
        f"فاكتب في «{reading.SEMESTER_HEADER}» الفصل الذي يدرسه.",
    )


def _checked(
    lines: list[reading.Line],
    *,
    old: bool = False,
    last_semester: int = 10,
    studied: int | None = None,
) -> list[RosterRow]:
    """Each line as a row, with what is wrong with it on its own and beside the others.

    For a list of old students, `studied` is how many terms the college studied since
    the year their study began: what a semester written on a line is checked against.
    """
    numbers = Counter(
        number for line in lines if (number := student_files.university_number(line.number))
    )
    rows = []
    for line in lines:
        name = tidy(line.name)
        number = student_files.university_number(line.number)
        problems = []
        if not name:
            problems.append(_problem("NAME_REQUIRED", f"«{reading.NAME_HEADER}» فارغ."))
        elif len(name) > NAME_LIMIT:
            problems.append(_problem("TEXT_TOO_LONG", f"الاسم أطول من {NAME_LIMIT} حرفاً."))
        if not number:
            problems.append(_problem("UNIVERSITY_NO_REQUIRED", f"«{reading.NUMBER_HEADER}» فارغ."))
        elif len(number) > NUMBER_LIMIT:
            problems.append(
                _problem("TEXT_TOO_LONG", f"الرقم الجامعي أطول من {NUMBER_LIMIT} حرفاً.")
            )
        elif numbers[number] > 1:
            problems.append(
                _problem(
                    "NUMBER_REPEATED",
                    f"الرقم الجامعي {number} مكرر في القائمة {numbers[number]} مرات.",
                )
            )
        semester, wrong = _semester_problem(
            line.semester, old=old, last_semester=last_semester, studied=studied
        )
        if wrong is not None:
            problems.append(wrong)
        note = _semester_note(line.semester, old=old, last_semester=last_semester, studied=studied)
        rows.append(
            RosterRow(
                row_no=line.row_no,
                name_ar=name[:200],
                university_no=number[:60],
                current_semester=semester,
                problems=problems,
                notes=[note] if note is not None else [],
            )
        )
    return rows


class _TrialOver(Exception):
    """Raised to roll back the one student written to try the list."""


def _open(actor: User, roster: Roster, row: RosterRow) -> Student:
    # The table gives a list of old students the year their study began and no term,
    # and a list of new ones the term they are registered in and no such year.
    if roster.study_start_year_id is not None:
        return student_files.open_listed_old_file(
            actor=actor,
            program_id=roster.program_id,
            admission_year_id=roster.admission_year_id,
            study_start_year_id=roster.study_start_year_id,
            name_ar=row.name_ar,
            university_no=row.university_no,
            prior_certificate_type_id=roster.prior_certificate_type_id,
            tuition_annual=roster.tuition_annual,
            current_semester=row.current_semester,
        )
    if roster.term_id is None:
        raise InvalidState("ROSTER_KIND_UNKNOWN", "القائمة بلا فصل قيد ولا سنة بدء دراسة.")
    return fees.admit_listed_student(
        actor=actor,
        term_id=roster.term_id,
        program_id=roster.program_id,
        admission_year_id=roster.admission_year_id,
        name_ar=row.name_ar,
        university_no=row.university_no,
        prior_certificate_type_id=roster.prior_certificate_type_id,
        tuition_annual=roster.tuition_annual,
    )


def _try_one(actor: User, roster: Roster, rows: list[RosterRow]) -> None:
    """Write the first new student as posting would, and take it back.

    What refuses that student for the list's sake (a closed year, no fee set, a
    tuition out of range) refuses every other, so it is said now.
    """
    on_file = set(
        Student.objects.filter(
            university_no__in=[row.university_no for row in rows if not row.problems]
        ).values_list("university_no", flat=True)
    )
    fresh = next(
        (row for row in rows if not row.problems and row.university_no not in on_file), None
    )
    if fresh is None:
        return
    try:
        with transaction.atomic():
            _open(actor, roster, fresh)
            raise _TrialOver
    except _TrialOver:
        pass


@transaction.atomic
def upload(
    *,
    actor: User,
    file_name: str,
    content: bytes,
    program_id: int,
    admission_year_id: int,
    prior_certificate_type_id: int,
    tuition_annual: Decimal,
    kind: str = Roster.Kind.NEW,
    study_start_year_id: int | None = None,
) -> Roster:
    """Read a list of students, check it, and keep it as a roster with what was found.

    Writes nothing outside the roster's own tables. Uploading the same file
    again makes another roster: the checks read the system as it is now, and a
    student who has a file by then is left as they are. A list of old students
    names the year their study began, and that year and those after it must be
    closed years the system holds: their terms become each student's history.
    """
    if kind not in Roster.Kind.values:
        raise InvalidInput("ROSTER_KIND_UNKNOWN", "نوع القائمة: طلاب جدد أو طلاب قدامى.")
    if kind == Roster.Kind.NEW and study_start_year_id is not None:
        raise InvalidInput(
            "STUDY_START_NOT_FOR_NEW",
            "سنة بدء الدراسة لقائمة الطلاب القدامى. الطالب الجديد يبدأ في عام قبوله.",
        )
    scope = policy.student_files_scope(actor, write=True)
    programs = Program.objects.select_related("department")
    if scope is not None:
        programs = programs.filter(department_id__in=scope)
    program = programs.filter(pk=program_id).first()
    if program is None:
        raise InvalidState("PROGRAM_NOT_FOUND", "البرنامج غير موجود ضمن أقسامك.")
    year = AcademicYear.objects.filter(pk=admission_year_id).first()
    if year is None:
        raise InvalidState("YEAR_NOT_FOUND", "دفعة القبول غير موجودة.")
    term = None
    study_start_year = None
    studied: int | None = None
    if kind == Roster.Kind.NEW:
        term = Term.objects.filter(year=year, half=Term.Half.FIRST).first()
        if term is None:
            raise InvalidState("TERM_NOT_FOUND", f"لا فصل أول في العام {year}.")
    else:
        if study_start_year_id is None:
            raise InvalidInput("STUDY_START_REQUIRED", "اختر سنة بدء الدراسة لطلاب القائمة.")
        study_start_year = AcademicYear.objects.filter(pk=study_start_year_id).first()
        if study_start_year is None:
            raise InvalidState("YEAR_NOT_FOUND", "سنة بدء الدراسة غير موجودة.")
        if study_start_year.start_year < year.start_year:
            raise InvalidInput("STUDY_BEFORE_ADMISSION", "عام بدء الدراسة لا يسبق عام القبول.")
        # Said here as well as by the trial below, which tries nothing when every
        # student of the list has a file already.
        studied = len(student_files.past_terms_since(study_start_year))
    certificate = PriorCertificateType.objects.filter(pk=prior_certificate_type_id).first()
    if certificate is None:
        raise InvalidState("CERTIFICATE_TYPE_NOT_FOUND", "نوع الشهادة السابقة غير موجود.")
    if tuition_annual <= 0:
        raise InvalidInput("TUITION_NOT_POSITIVE", "الرسوم الدراسية السنوية أكبر من صفر.")
    if len(content) > MAX_BYTES:
        raise InvalidInput("FILE_TOO_LARGE", "الملف أكبر من 5 ميغابايت. قسّمه إلى قوائم أصغر.")
    try:
        lines = reading.read(content)
    except reading.Unreadable:
        raise InvalidInput(
            "FILE_UNREADABLE", "الملف ليس ملف Excel (xlsx). احفظ القائمة بصيغة xlsx ثم ارفعها."
        ) from None
    except reading.NoColumns:
        raise InvalidInput(
            "COLUMNS_NOT_FOUND",
            f"لا عمودان بعنواني «{reading.NAME_HEADER}» و«{reading.NUMBER_HEADER}» في السطور "
            "الأولى من الملف. سمِّ العمودين بهما ثم ارفع القائمة.",
        ) from None
    except reading.TooLong:
        raise InvalidInput(
            "TOO_MANY_ROWS",
            f"القائمة أكثر من {reading.MAX_ROWS} سطر. قسّمها إلى قوائم أصغر.",
            limit=reading.MAX_ROWS,
        ) from None
    if not lines:
        raise InvalidInput("LIST_EMPTY", "لا طالب في القائمة: لا سطر تحت العنوانين.")
    rows = _checked(
        lines,
        old=kind == Roster.Kind.OLD,
        last_semester=program.last_semester_no,
        studied=studied,
    )
    roster = Roster(
        kind=kind,
        program=program,
        admission_year=year,
        study_start_year=study_start_year,
        term=term,
        prior_certificate_type=certificate,
        currency_id=certificate.currency_id,
        tuition_annual=tuition_annual,
        file_name=" ".join(file_name.split())[:200] or "قائمة",
        file_sha256=hashlib.sha256(content).hexdigest(),
        status=(
            Roster.Status.PROBLEMS if any(row.problems for row in rows) else Roster.Status.READY
        ),
        uploaded_by=actor,
    )
    _try_one(actor, roster, rows)
    roster.save()
    for row in rows:
        row.roster = roster
    RosterRow.objects.bulk_create(rows)
    record(
        actor=actor,
        action=UPLOAD,
        summary=(
            f"رفع قائمة {roster.get_kind_display()} «{roster.file_name}» "
            f"لبرنامج {program.name} دفعة {year}: "
            f"{len(rows)} سطراً، {roster.get_status_display()}"
        ),
        target=roster,
        data={
            "file_sha256": roster.file_sha256,
            "status": roster.status,
            "kind": roster.kind,
            "program_id": program.pk,
            "admission_year_id": year.pk,
            "study_start_year_id": study_start_year.pk if study_start_year else None,
            "prior_certificate_type_id": certificate.pk,
            "currency": roster.currency_id,
            "tuition_annual": str(roster.tuition_annual),
            "rows": len(rows),
            "rows_with_problems": sum(1 for row in rows if row.problems),
        },
    )
    return roster


def _roster(actor: User, roster_id: int, *, lock: bool = False) -> Roster:
    found = _within(actor)
    if lock:
        found = Roster.objects.select_for_update().filter(pk__in=found.values("pk"))
    roster = found.filter(pk=roster_id).first()
    if roster is None:
        raise InvalidState("ROSTER_NOT_FOUND", "القائمة غير موجودة ضمن أقسامك.")
    return roster


def post_roster(*, actor: User, roster_id: int) -> Roster:
    """Post a clean list: each line's file and, for a new student, the first term's registration.

    Each part is its own transaction, and each line is posted once: asking
    again goes on from the lines not posted yet. A student who has a file by
    the same university number is left as they are. A student the commands
    refuse is left out with the reason. The roster is posted once every line
    has an outcome.
    """
    roster = _roster(actor, roster_id)
    if roster.status == Roster.Status.POSTED:
        raise InvalidState("ROSTER_POSTED", "رُحِّلت القائمة من قبل ولا تُرحَّل ثانية.")
    if roster.status != Roster.Status.READY:
        raise InvalidState(
            "ROSTER_HAS_PROBLEMS",
            "في القائمة سطور فيها أخطاء. صحّح الملف وارفعه قائمة جديدة.",
            status=roster.status,
        )
    started = time.monotonic()
    while _post_some(actor, roster_id) and time.monotonic() - started < BUDGET_SECONDS:
        pass
    return _roster(actor, roster_id)


@transaction.atomic
def _post_some(actor: User, roster_id: int) -> bool:
    """Post the next lines. False once there are none left and the roster is posted."""
    with connection.cursor() as cursor:
        cursor.execute("SELECT pg_advisory_xact_lock(%s)", [POSTING_LOCK])
    roster = _roster(actor, roster_id, lock=True)
    if roster.status != Roster.Status.READY:
        return False
    rows = list(roster.rows.filter(outcome="").order_by("row_no")[:CHUNK])
    if not rows:
        _close(actor, roster)
        return False
    on_file = dict(
        Student.objects.filter(university_no__in=[row.university_no for row in rows]).values_list(
            "university_no", "pk"
        )
    )
    for row in rows:
        if row.university_no in on_file:
            row.outcome = RosterRow.Outcome.ON_FILE
            row.student_id = on_file[row.university_no]
            continue
        try:
            with transaction.atomic():
                row.student = _open(actor, roster, row)
                row.outcome = RosterRow.Outcome.OPENED
        except DomainError as error:
            row.student = None
            row.outcome = RosterRow.Outcome.REFUSED
            row.refusal = _problem(error.code, error.message)
    RosterRow.objects.bulk_update(rows, ["outcome", "student", "refusal"])
    return True


def _close(actor: User, roster: Roster) -> None:
    counts = summary(roster)
    roster.status = Roster.Status.POSTED
    roster.posted_by = actor
    roster.posted_at = timezone.now()
    roster.save(update_fields=["status", "posted_by", "posted_at"])
    record(
        actor=actor,
        action=POST,
        summary=(
            f"رُحِّلت قائمة «{roster.file_name}»: {counts.opened} ملفاً"
            + (f"، ولـ{counts.on_file} ملف من قبل" if counts.on_file else "")
            + (f"، ورُفض {counts.refused}" if counts.refused else "")
        ),
        target=roster,
        data=counts.as_json(),
    )


@dataclass(frozen=True)
class Summary:
    rows: int
    with_problems: int
    with_notes: int
    """The lines taken with something said on them."""
    on_file: int
    """Before posting: the lines whose student has a file now. After: those left as they were."""
    opened: int
    refused: int
    left: int
    """The clean lines posting has not reached yet."""

    def as_json(self) -> dict[str, int]:
        return {
            "rows": self.rows,
            "with_problems": self.with_problems,
            "with_notes": self.with_notes,
            "on_file": self.on_file,
            "opened": self.opened,
            "refused": self.refused,
            "left": self.left,
        }


def summary(roster: Roster) -> Summary:
    rows = list(roster.rows.values_list("university_no", "problems", "outcome"))
    outcomes = Counter(outcome for _, _, outcome in rows)
    waiting = [number for number, problems, outcome in rows if not outcome and not problems]
    with_notes = roster.rows.exclude(notes=[]).count()
    found_now = (
        Student.objects.filter(university_no__in=waiting).count()
        if waiting and roster.status != Roster.Status.POSTED
        else 0
    )
    return Summary(
        rows=len(rows),
        with_problems=sum(1 for _, problems, _ in rows if problems),
        with_notes=with_notes,
        on_file=outcomes[RosterRow.Outcome.ON_FILE] + found_now,
        opened=outcomes[RosterRow.Outcome.OPENED],
        refused=outcomes[RosterRow.Outcome.REFUSED],
        left=len(waiting) - found_now,
    )


def flagged(roster: Roster, reader: User) -> list[RosterRow]:
    """The lines that have something to say, in the order of the file: the first of them.

    A line found on the file of a student outside the reader's departments says so without
    naming that file, as admission does (`_refuse_a_twin`): what is kept is not changed.
    """
    rows = list(
        roster.rows.exclude(problems=[], notes=[], outcome__in=["", RosterRow.Outcome.OPENED])
        .select_related("student")
        .order_by("row_no")[:SHOWN]
    )
    named = {row.student_id for row in rows if row.student_id is not None}
    readable = set(
        student_files.students_for(reader).filter(pk__in=named).values_list("pk", flat=True)
    )
    for row in rows:
        if row.student_id is not None and row.student_id not in readable:
            row.student = None
    return rows
