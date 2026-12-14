"""The semester each old student studies now, corrected for many from one file (2026-12-14).

A list of old students wrote for each every term studied since their study began. Whoever
stopped on their own, or whose cohort lost a year the college studied, then stands ahead
of the semester they are in. The registry writes the university number and the current
semester a line, and this reads the file twice: once to show what it would do, and once
more, with the same file, to do it.

Nothing is kept of the file but an audit event. Every line goes through the registry's
own command, `students.correct_past_terms`, and all of them stand or none does: the first
reading rolls every correction back, and so does the second if any line is refused. A
line already at its semester is left as it is, so the same file sent twice corrects once.
"""

import hashlib
from collections import Counter
from dataclasses import asdict, dataclass, field
from typing import Any

from django.db import transaction

from apps.audit.services import record
from apps.identity.models import User
from apps.kernel.errors import Conflict, DomainError, InvalidInput
from apps.rosters import reading
from apps.students import services as student_files
from apps.students.models import Enrollment, TermRegistration

MAX_BYTES = 5 * 1024 * 1024
CORRECT = "rosters.semesters.correct"
FIRST_SEMESTER, LAST_SEMESTER = 1, 10


class State:
    CORRECT = "correct"
    """Past terms are cancelled so the student stands at the semester written."""
    SAME = "same"
    """The student stands at that semester already."""
    BLANK = "blank"
    """No semester on the line: the student is left as they are."""
    PROBLEM = "problem"


@dataclass
class Line:
    row_no: int
    university_no: str
    semester: str
    state: str
    student_id: int | None = None
    name_ar: str = ""
    program: str = ""
    standing: int | None = None
    """Past terms that count as studied before the correction."""
    cancels: int = 0
    restores: int = 0
    """Past terms an earlier correction cancelled that this one gives back."""
    problem: dict[str, str] | None = None


@dataclass
class Outcome:
    done: bool
    lines: list[Line] = field(default_factory=list)

    def count(self, state: str) -> int:
        return sum(1 for line in self.lines if line.state == state)

    def as_json(self) -> dict[str, Any]:
        return {
            "done": self.done,
            "rows": len(self.lines),
            "to_correct": self.count(State.CORRECT),
            "same": self.count(State.SAME),
            "blank": self.count(State.BLANK),
            "problems": self.count(State.PROBLEM),
            "terms_cancelled": sum(line.cancels for line in self.lines),
            "terms_restored": sum(line.restores for line in self.lines),
            "lines": [asdict(line) for line in self.lines],
        }


class _NotKept(Exception):
    """Every correction of this reading is rolled back."""


def _problem(code: str, message: str) -> dict[str, str]:
    return {"code": code, "message": message}


def _studied(enrollment: Enrollment) -> int:
    return TermRegistration.objects.studied().filter(enrollment=enrollment).count()


def _one(actor: User, line: reading.Line, repeated: Counter[str], why: tuple[str, str]) -> Line:
    number = student_files.university_number(line.number)
    found = Line(
        row_no=line.row_no, university_no=number[:60], semester=line.semester[:20], state=""
    )

    def wrong(code: str, message: str) -> Line:
        found.state, found.problem = State.PROBLEM, _problem(code, message)
        return found

    if not number:
        return wrong("UNIVERSITY_NO_REQUIRED", f"«{reading.NUMBER_HEADER}» فارغ.")
    if repeated[number] > 1:
        return wrong(
            "NUMBER_REPEATED", f"الرقم الجامعي {number} مكرر في الملف {repeated[number]} مرات."
        )
    enrollments = list(
        student_files.enrollments_to_write(actor)
        .select_related("student", "program")
        .filter(student__university_no=number)
        .order_by("pk")
    )
    if not enrollments:
        return wrong("STUDENT_NOT_FOUND", f"لا طالب بالرقم الجامعي {number} ضمن أقسامك.")
    found.student_id = enrollments[0].student_id
    found.name_ar = enrollments[0].student.name_ar
    if len(enrollments) > 1:
        return wrong(
            "SEVERAL_ENROLLMENTS",
            "للطالب أكثر من التحاق. صحّح فصله الحالي من ملفه.",
        )
    enrollment = enrollments[0]
    found.program = enrollment.program.name
    found.standing = _studied(enrollment)
    if not line.semester:
        found.state = State.BLANK
        return found
    if not (line.semester.isascii() and line.semester.isdigit()) or not (
        FIRST_SEMESTER <= int(line.semester) <= LAST_SEMESTER
    ):
        return wrong(
            "SEMESTER_INVALID",
            f"«{reading.SEMESTER_HEADER}» رقم فصل دراسي، مثل 5. المكتوب: {line.semester}.",
        )
    try:
        with transaction.atomic():
            student_files.correct_past_terms(
                actor=actor,
                enrollment_id=enrollment.pk,
                current_semester=int(line.semester),
                reason=why[0],
                reference=why[1],
            )
    except DomainError as refusal:
        if refusal.code == "NOTHING_TO_CORRECT":
            found.state = State.SAME
            return found
        return wrong(refusal.code, refusal.message)
    found.state = State.CORRECT
    change = found.standing - _studied(enrollment)
    found.cancels, found.restores = max(change, 0), max(-change, 0)
    return found


def correct_semesters(
    *,
    actor: User,
    file_name: str,
    content: bytes,
    reason: str,
    reference: str,
    confirm: bool = False,
) -> Outcome:
    """Read a file of current semesters and say what it corrects; with `confirm`, correct.

    Without `confirm` nothing is written. With it, every line is corrected or none: a file
    with a refused line is answered as the first reading answers it, `done` false.
    """
    student_files.enrollments_to_write(actor)  # asked before the file is read
    reason, reference = " ".join(reason.split()), " ".join(reference.split())
    if not reason:
        raise InvalidInput("REASON_REQUIRED", "اكتب سبب تصحيح الفصل الحالي.")
    if not reference:
        raise InvalidInput("REFERENCE_REQUIRED", "اكتب مرجع التصحيح: رقم الكشف أو القرار.")
    if len(content) > MAX_BYTES:
        raise InvalidInput("FILE_TOO_LARGE", "الملف أكبر من 5 ميغابايت. قسّمه إلى ملفات أصغر.")
    try:
        lines = reading.read(content, semesters=True)
    except reading.Unreadable:
        raise InvalidInput(
            "FILE_UNREADABLE", "الملف ليس ملف Excel (xlsx). احفظه بصيغة xlsx ثم ارفعه."
        ) from None
    except reading.NoColumns:
        raise InvalidInput(
            "COLUMNS_NOT_FOUND",
            f"لا عمودان بعنواني «{reading.NUMBER_HEADER}» و«{reading.SEMESTER_HEADER}» في "
            "السطور الأولى من الملف. سمِّ العمودين بهما ثم ارفع الملف.",
        ) from None
    except reading.TooLong:
        raise InvalidInput(
            "TOO_MANY_ROWS",
            f"الملف أكثر من {reading.MAX_ROWS} سطر. قسّمه إلى ملفات أصغر.",
            limit=reading.MAX_ROWS,
        ) from None
    if not lines:
        raise InvalidInput("LIST_EMPTY", "لا طالب في الملف: لا سطر تحت العنوانين.")
    repeated = Counter(
        number for line in lines if (number := student_files.university_number(line.number))
    )
    outcome = Outcome(done=False)
    try:
        with transaction.atomic():
            outcome.lines = [_one(actor, line, repeated, (reason, reference)) for line in lines]
            if not confirm or outcome.count(State.PROBLEM):
                raise _NotKept
            if confirm and not outcome.count(State.CORRECT):
                raise Conflict(
                    "NOTHING_TO_CORRECT", "لا طالب في الملف يُصحَّح فصله: كلهم في فصولهم المكتوبة."
                )
            record(
                actor=actor,
                action=CORRECT,
                summary=(
                    f"تصحيح الفصل الحالي من ملف «{' '.join(file_name.split())[:200] or 'ملف'}»: "
                    f"{outcome.count(State.CORRECT)} طالباً، "
                    f"{sum(line.cancels for line in outcome.lines)} فصلاً سابقاً أُلغي، "
                    f"{sum(line.restores for line in outcome.lines)} أُعيد"
                ),
                data={
                    "file_sha256": hashlib.sha256(content).hexdigest(),
                    "rows": len(outcome.lines),
                    "corrected": outcome.count(State.CORRECT),
                    "same": outcome.count(State.SAME),
                    "blank": outcome.count(State.BLANK),
                    "reason": reason,
                    "reference": reference,
                    "students": [
                        {"student_id": line.student_id, "semester": int(line.semester)}
                        for line in outcome.lines
                        if line.state == State.CORRECT
                    ],
                },
            )
            outcome.done = True
    except _NotKept:
        pass
    return outcome
