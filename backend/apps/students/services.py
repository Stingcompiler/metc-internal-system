"""Commands of the registry on the student file.

Each command reads the actor's departments from the database now, checks state
while holding a row lock, writes the change with its audit row in one
transaction, and either completes or raises a DomainError.

None of these creates a financial document, so none takes an attempt key:
sending one twice either changes nothing or is refused as a clean conflict that
names the file already there.
"""

import re
from collections.abc import Iterable
from datetime import date
from decimal import Decimal
from typing import Any

from django.core.exceptions import ValidationError
from django.core.validators import validate_email
from django.db import IntegrityError, transaction
from django.db.models import Exists, OuterRef, Q, QuerySet, Subquery
from django.db.models.lookups import Exact, In, IsNull
from django.utils import timezone

from apps.access import policy
from apps.audit.numbering import next_number
from apps.audit.services import record
from apps.college.models import AcademicYear, Program, ProgramTariff, Term
from apps.identity.models import User
from apps.kernel.errors import Conflict, InvalidInput, InvalidState, NotAllowed
from apps.kernel.money import MONEY_PLACES
from apps.students.models import (
    FIRST_LEVEL,
    FIRST_SEMESTER,
    LAST_LEVEL,
    LAST_SEMESTER,
    Enrollment,
    ExternalExaminee,
    PriorCertificateType,
    PromotionDecision,
    RegistrationCorrection,
    StatusDecision,
    Student,
    TermRegistration,
    TuitionCorrection,
)
from apps.students.names import searchable, tidy

_PHONE = re.compile(r"\+?[0-9]{7,15}")
_PHONE_FILLER = re.compile(r"[\s\-()]")

CONTACT_FIELDS: tuple[str, ...] = (
    "phone",
    "email",
    "guardian_name",
    "guardian_phone",
    "guardian_address",
    "guardian_occupation",
)
IDENTITY_FIELDS: tuple[str, ...] = (
    "name_ar",
    "name_en",
    "birth_date",
    "nationality",
    "id_document_kind",
    "id_document_no",
    "university_no",
)


# Reading within scope.


def _within(scope: set[int] | None) -> QuerySet[Enrollment]:
    enrollments = Enrollment.objects.all()
    return enrollments if scope is None else enrollments.filter(program__department_id__in=scope)


def _students_within(scope: set[int] | None) -> QuerySet[Student]:
    students = Student.objects.all()
    if scope is None:
        return students
    return students.filter(Exists(_within(scope).filter(student=OuterRef("pk"))))


def enrollments_within(scope: set[int] | None) -> QuerySet[Enrollment]:
    """Enrollments in these departments, for a module that works out its own scope."""
    return _within(scope)


def enrollments_for(user: User) -> QuerySet[Enrollment]:
    """Enrollments in the departments whose student files the user may read."""
    return _within(policy.student_files_scope(user)).select_related(
        "program__department", "admission_year", "study_start_year"
    )


def enrollments_to_write(user: User) -> QuerySet[Enrollment]:
    """Enrollments the user may act on. A command locks its enrollment through this."""
    return _within(policy.student_files_scope(user, write=True))


def writes_file_of(user: User, student: Student) -> bool:
    """Whether the user writes this student's file: the registry, in its departments.

    A reader who does not is shown the file without its identity and contacts (F-081).
    """
    try:
        writable = enrollments_to_write(user)
    except NotAllowed:
        return False
    return writable.filter(student=student).exists()


def students_for(user: User) -> QuerySet[Student]:
    """Students with an enrollment in the user's departments. Use it instead of Student.objects."""
    return _students_within(policy.student_files_scope(user)).select_related(
        "prior_certificate_type"
    )


def search(students: QuerySet[Student], text: str) -> QuerySet[Student]:
    """Narrow to students matching every word typed: part of a name, or of either number."""
    for word in searchable(text).split():
        students = students.filter(
            Q(name_search__contains=word)
            | Q(system_no__icontains=word)
            | Q(university_no__icontains=word)
        )
    return students


# The list of students and how it narrows. The same filters serve the list itself and the
# lists built over it by a module above (what is owed, in `fees`).

# How the last term studied stands: paid enough to register, not yet, or no term at all.
REGISTRATIONS = ("registered", "unregistered", "none")


def _current(field: str) -> Subquery:
    """A field of an enrollment's last term studied, or nothing if none."""
    return Subquery(
        TermRegistration.objects.studied()
        .filter(enrollment=OuterRef("pk"))
        .order_by("-term__year__start_year", "-term__half")
        .values(field)[:1]
    )


def listed(user: User, params: Any) -> tuple[QuerySet[Student], QuerySet[Enrollment]]:
    """The students a list shows, and the enrollments each row shows, narrowed by `params`.

    Every filter narrows the enrollments, and the students to those with one left: a student
    with two enrollments shows only the one that matches. A value the system does not know
    narrows nothing. `year` is the year of admission; `study_year`, `semester` and
    `registration` read the last term studied, the one the row shows. `q` is searched last,
    on the students.
    """
    enrollments = enrollments_for(user)
    narrowed = False
    for name, field in (
        ("department", "program__department_id"),
        ("program", "program_id"),
        ("year", "admission_year_id"),
    ):
        value = params.get(name)
        if value and value.isdecimal():
            enrollments = enrollments.filter(**{field: int(value)})
            narrowed = True
    for name, field in (("study_year", "term__year_id"), ("semester", "semester_no")):
        value = params.get(name)
        if value and value.isdecimal():
            enrollments = enrollments.filter(Exact(_current(field), int(value)))
            narrowed = True
    state = params.get("status")
    if state in Enrollment.Admin.values:
        enrollments = enrollments.filter(admin_status=state)
        narrowed = True
    registration = params.get("registration")
    if registration in REGISTRATIONS:
        payment = _current("payment_status")
        if registration == "registered":
            paid = [TermRegistration.Payment.REGISTERED, TermRegistration.Payment.FULLY_REGISTERED]
            enrollments = enrollments.filter(In(payment, paid))
        elif registration == "unregistered":
            enrollments = enrollments.filter(Exact(payment, TermRegistration.Payment.UNREGISTERED))
        else:
            enrollments = enrollments.filter(IsNull(payment, True))
        narrowed = True
    students = students_for(user)
    if narrowed:
        students = students.filter(pk__in=enrollments.values("student_id"))
    return search(students, params.get("q", "")), enrollments


# Checks shared by the commands.


def _number(text: str) -> str:
    """A document or university number as stored: no spaces, capitals, Western digits."""
    return searchable(text).replace(" ", "").upper()


def university_number(text: str) -> str:
    """A university number as a file stores it, for whoever looks a student up by it."""
    return _number(text)


def _phone(text: str, *, whose: str) -> str:
    plain = _PHONE_FILLER.sub("", searchable(text))
    if not _PHONE.fullmatch(plain):
        raise InvalidInput(
            "PHONE_INVALID", f"اكتب هاتف {whose} بالأرقام، من 7 إلى 15 رقماً.", whose=whose
        )
    return plain


def _required(text: str, *, code: str, message: str) -> str:
    cleaned = tidy(text)
    if not cleaned:
        raise InvalidInput(code, message)
    return cleaned


def _contact(values: dict[str, str]) -> dict[str, str]:
    email = values["email"].strip().lower()
    if email:
        try:
            validate_email(email)
        except ValidationError:
            raise InvalidInput("EMAIL_INVALID", "البريد الإلكتروني غير صحيح.") from None
    return {
        "phone": _phone(values["phone"], whose="الطالب"),
        "email": email,
        "guardian_name": _required(
            values["guardian_name"], code="GUARDIAN_REQUIRED", message="اكتب اسم ولي الأمر."
        ),
        "guardian_phone": _phone(values["guardian_phone"], whose="ولي الأمر"),
        "guardian_address": tidy(values["guardian_address"]),
        "guardian_occupation": tidy(values["guardian_occupation"]),
    }


def _identity(values: dict[str, Any]) -> dict[str, Any]:
    if values["id_document_kind"] not in Student.IdDocument.values:
        raise InvalidInput("UNKNOWN_ID_DOCUMENT", "نوع إثبات الهوية غير معروف.")
    birth_date: date = values["birth_date"]
    if birth_date >= timezone.localdate():
        raise InvalidInput("BIRTH_DATE_NOT_PAST", "تاريخ الميلاد يجب أن يكون في الماضي.")
    id_document_no = _number(values["id_document_no"])
    if not id_document_no:
        raise InvalidInput("ID_DOCUMENT_REQUIRED", "اكتب رقم الهوية أو الجواز.")
    return {
        "name_ar": _required(
            values["name_ar"], code="NAME_REQUIRED", message="اكتب اسم الطالب بالعربية."
        ),
        "name_en": _required(
            values["name_en"], code="NAME_REQUIRED", message="اكتب اسم الطالب بالإنجليزية."
        ),
        "birth_date": birth_date,
        "nationality": _required(
            values["nationality"], code="NATIONALITY_REQUIRED", message="اكتب جنسية الطالب."
        ),
        "id_document_kind": values["id_document_kind"],
        "id_document_no": id_document_no,
        "university_no": _number(values["university_no"]),
    }


def _name_search(identity: dict[str, Any]) -> str:
    # An incomplete file may have no English name yet: the Arabic one alone is searched.
    return f"{searchable(identity['name_ar'])} {searchable(identity['name_en'])}".strip()


def _refuse_a_twin(
    identity: dict[str, Any], *, scope: set[int] | None, other_than: int | None = None
) -> None:
    """Refuse an identity document or a university number that another file already holds.

    The file is named only to an actor who may open it. Otherwise the refusal says
    it exists elsewhere, and no more.
    """
    others = Student.objects.exclude(pk=other_than) if other_than else Student.objects.all()
    checks = []
    # An incomplete file has no identity document yet, and two of those are not twins.
    if identity["id_document_no"]:
        checks.append(("id_document_no", "STUDENT_EXISTS", "رقم الهوية أو الجواز"))
    if identity["university_no"]:
        checks.append(("university_no", "UNIVERSITY_NO_TAKEN", "الرقم الجامعي"))
    for field, code, label in checks:
        twin = others.filter(**{field: identity[field]}).first()
        if twin is None:
            continue
        if _students_within(scope).filter(pk=twin.pk).exists():
            raise Conflict(
                code,
                f"{label} مسجَّل للطالب {twin.name_ar} ({twin.system_no}).",
                student_id=twin.pk,
                system_no=twin.system_no,
            )
        raise Conflict(code, f"{label} مسجَّل لطالب في قسم آخر. راجع كبير المسجلين.")


def _docs(*, complete: bool, note: str) -> tuple[str, str]:
    if complete:
        return Enrollment.Docs.COMPLETE, ""
    return Enrollment.Docs.PENDING, _required(
        note, code="DOCS_NOTE_REQUIRED", message="اكتب المستند الناقص."
    )


def _lock_student(actor: User, student_id: int) -> Student:
    scope = policy.student_files_scope(actor, write=True)
    try:
        return _students_within(scope).select_for_update(of=("self",)).get(pk=student_id)
    except Student.DoesNotExist:
        raise InvalidState("STUDENT_NOT_FOUND", "ملف الطالب غير موجود أو خارج أقسامك.") from None


def _as_text(values: dict[str, Any]) -> dict[str, str]:
    return {
        name: value.isoformat() if isinstance(value, date) else str(value or "")
        for name, value in values.items()
    }


def refuse_incomplete(student: Student) -> None:
    """Refuse what needs to know who the student is, while their file does not say.

    A file opened from a list holds a name and a university number. The student
    is registered, charged and collected from as any other; what is written from
    the identity (a certificate, a correction of it) waits until the registrar
    completes the file.
    """
    if student.incomplete:
        raise InvalidState(
            "FILE_INCOMPLETE",
            f"بيانات ملف الطالب {student.name_ar} ({student.system_no}) ناقصة. "
            "أكملها أولاً من «إكمال البيانات» في ملفه.",
            student_id=student.pk,
        )


# Commands.


@transaction.atomic
def admit_student(
    *,
    actor: User,
    program_id: int,
    admission_year_id: int,
    name_ar: str,
    name_en: str,
    birth_date: date,
    nationality: str,
    id_document_kind: str,
    id_document_no: str,
    phone: str,
    guardian_name: str,
    guardian_phone: str,
    prior_certificate_type_id: int,
    prior_certificate_date: date,
    university_no: str = "",
    email: str = "",
    guardian_address: str = "",
    guardian_occupation: str = "",
    admission_path: str = Enrollment.Path.REGULAR,
    prior_qualification: str = "",
    entry_level_no: int = FIRST_LEVEL,
    entry_decision_reference: str = "",
    docs_complete: bool = True,
    docs_note: str = "",
    tuition_annual: Decimal | None = None,
) -> Student:
    """Open a file for a new student and enroll them in a program.

    The currency comes from the kind of certificate. The annual tuition is the
    one the registrar types for this student (2026-12-10: the college prices
    each student by hand); the program's tariff for the admission year is only
    offered as a starting value, and stands in when a caller sends none. Both
    are copied into the enrollment and stay as they are whatever the tariff
    becomes later.
    """
    scope = policy.student_files_scope(actor, write=True)
    identity = _identity(
        {
            "name_ar": name_ar,
            "name_en": name_en,
            "birth_date": birth_date,
            "nationality": nationality,
            "id_document_kind": id_document_kind,
            "id_document_no": id_document_no,
            "university_no": university_no,
        }
    )
    contact = _contact(
        {
            "phone": phone,
            "email": email,
            "guardian_name": guardian_name,
            "guardian_phone": guardian_phone,
            "guardian_address": guardian_address,
            "guardian_occupation": guardian_occupation,
        }
    )
    if not identity["birth_date"] < prior_certificate_date <= timezone.localdate():
        raise InvalidInput(
            "CERTIFICATE_DATE_OUT_OF_RANGE",
            "تاريخ الشهادة السابقة يكون بعد الميلاد ولا يتجاوز اليوم.",
        )
    if admission_path not in Enrollment.Path.values:
        raise InvalidInput("UNKNOWN_ADMISSION_PATH", "مسار الالتحاق غير معروف.")
    prior_qualification = tidy(prior_qualification)
    entry_decision_reference = tidy(entry_decision_reference)
    if admission_path == Enrollment.Path.REGULAR:
        if entry_level_no != FIRST_LEVEL:
            raise InvalidInput(
                "ENTRY_LEVEL_NEEDS_A_DECISION",
                "القبول الجديد يبدأ من المستوى الأول. مستوى أعلى يكون للمحوَّل أو طالب التجسير.",
            )
    elif not prior_qualification or not entry_decision_reference:
        raise InvalidInput(
            "TRANSFER_NOT_DOCUMENTED",
            "اكتب المؤهل السابق ومرجع القرار للمحوَّل وطالب التجسير.",
        )
    docs_status, docs_note = _docs(complete=docs_complete, note=docs_note)
    if tuition_annual is not None:
        _check_tuition(tuition_annual)
    return _open_new_file(
        actor=actor,
        scope=scope,
        identity=identity,
        contact=contact,
        prior_certificate_type_id=prior_certificate_type_id,
        prior_certificate_date=prior_certificate_date,
        program_id=program_id,
        admission_year_id=admission_year_id,
        admission_path=admission_path,
        prior_qualification=prior_qualification,
        entry_level_no=entry_level_no,
        entry_decision_reference=entry_decision_reference,
        docs_status=docs_status,
        docs_note=docs_note,
        tuition_annual=tuition_annual,
        incomplete=False,
    )


def _open_new_file(
    *,
    actor: User,
    scope: set[int] | None,
    identity: dict[str, Any],
    contact: dict[str, str],
    prior_certificate_type_id: int,
    prior_certificate_date: date | None,
    program_id: int,
    admission_year_id: int,
    admission_path: str,
    prior_qualification: str,
    entry_level_no: int,
    entry_decision_reference: str,
    docs_status: str,
    docs_note: str,
    tuition_annual: Decimal | None,
    incomplete: bool,
) -> Student:
    """Write a new student's file and enrollment, once who they are has been checked.

    Shared by the admission form, which knows all of the student, and by a list
    of names and university numbers, which opens the file incomplete.
    """
    try:
        program = _programs_within(scope).get(pk=program_id)
    except Program.DoesNotExist:
        raise InvalidState("PROGRAM_NOT_FOUND", "البرنامج غير موجود أو خارج أقسامك.") from None
    if not program.is_active or not program.department.is_active:
        raise InvalidState("PROGRAM_INACTIVE", "البرنامج أو قسمه غير نشط. اختر برنامجاً نشطاً.")
    highest_level = (program.last_semester_no + 1) // 2
    if not FIRST_LEVEL <= entry_level_no <= min(LAST_LEVEL, highest_level):
        raise InvalidInput(
            "ENTRY_LEVEL_OUT_OF_RANGE",
            f"مستوى الدخول في هذا البرنامج من {FIRST_LEVEL} إلى {min(LAST_LEVEL, highest_level)}.",
            highest_level=min(LAST_LEVEL, highest_level),
        )
    # The year is locked so that closing it and admitting into it never run side by side.
    try:
        year = AcademicYear.objects.select_for_update().get(pk=admission_year_id)
    except AcademicYear.DoesNotExist:
        raise InvalidState("YEAR_NOT_FOUND", "العام الدراسي غير موجود.") from None
    if not year.is_open:
        raise InvalidState(
            "YEAR_CLOSED", f"العام {year.name} مغلق ولا يقبل طلاباً جدداً.", status=year.status
        )
    certificate = PriorCertificateType.objects.filter(
        pk=prior_certificate_type_id, is_active=True
    ).first()
    if certificate is None:
        raise InvalidState("CERTIFICATE_TYPE_NOT_FOUND", "نوع الشهادة السابقة غير موجود.")
    currency = certificate.currency_id
    tariff = ProgramTariff.objects.filter(
        program=program, cohort_year=year, currency_id=currency
    ).first()
    if tuition_annual is None:
        if tariff is None:
            raise InvalidInput(
                "TUITION_REQUIRED",
                f"اكتب الرسوم الدراسية السنوية للطالب: لا تعرفة لـ«{program.name}» "
                f"في دفعة {year.name} تُؤخذ منها.",
                program_id=program.pk,
                cohort_year_id=year.pk,
            )
        tuition_annual = tariff.annual_amount

    _refuse_a_twin(identity, scope=scope)
    department = program.department
    # Taken last: the counter stays locked until this command ends, and a refusal
    # after this point rolls the number back with everything else.
    serial = next_number("student", department.code)
    try:
        with transaction.atomic():
            student = Student.objects.create(
                system_no=f"{department.code}-{serial:05d}",
                name_search=_name_search(identity),
                prior_certificate_type=certificate,
                prior_certificate_date=prior_certificate_date,
                incomplete=incomplete,
                created_by=actor,
                **identity,
                **contact,
            )
    except IntegrityError:
        # Another registrar opened the same file between the check and the insert.
        _refuse_a_twin(identity, scope=scope)
        raise
    enrollment = Enrollment.objects.create(
        student=student,
        program=program,
        admission_year=year,
        study_start_year=year,
        admission_path=admission_path,
        prior_qualification=prior_qualification,
        entry_level_no=entry_level_no,
        entry_decision_reference=entry_decision_reference,
        currency_id=currency,
        tuition_annual_base=tuition_annual,
        tuition_annual_net=tuition_annual,
        docs_status=docs_status,
        docs_note=docs_note,
        created_by=actor,
    )
    record(
        actor=actor,
        action="students.student.admit",
        summary=f"فتح ملف الطالب {student.name_ar} ({student.system_no}) في «{program.name}»"
        + (" من قائمة، ببيانات ناقصة" if incomplete else ""),
        target=student,
        data={
            "enrollment_id": enrollment.pk,
            "program_id": program.pk,
            "department": department.code,
            "admission_year": year.name,
            "admission_path": admission_path,
            "incomplete": incomplete,
            "certificate_type": certificate.code,
            "currency": currency,
            "tuition_annual": str(tuition_annual),
            # Beside it, the tariff it was typed against, when there was one.
            "tariff_annual": str(tariff.annual_amount) if tariff else None,
            "docs_status": docs_status,
        },
    )
    return student


@transaction.atomic
def _listed_identity(*, name_ar: str, name_en: str, university_no: str) -> dict[str, Any]:
    """Who a line of a list says the student is: a name and a university number, no more."""
    number = _number(university_no)
    if not number:
        raise InvalidInput(
            "UNIVERSITY_NO_REQUIRED", "اكتب الرقم الجامعي: به يُعرف ملف الطالب قبل إكماله."
        )
    name_ar = _required(name_ar, code="NAME_REQUIRED", message="اكتب اسم الطالب بالعربية.")
    name_en = tidy(name_en)
    for text, limit, label in (
        (name_ar, 150, "الاسم بالعربية"),
        (name_en, 150, "الاسم بالإنجليزية"),
        (number, 30, "الرقم الجامعي"),
    ):
        if len(text) > limit:
            raise InvalidInput("TEXT_TOO_LONG", f"{label} أطول من {limit} حرفاً.", limit=limit)
    return {
        "name_ar": name_ar,
        "name_en": name_en,
        "birth_date": None,
        "nationality": "",
        "id_document_kind": "",
        "id_document_no": "",
        "university_no": number,
    }


def open_listed_file(
    *,
    actor: User,
    program_id: int,
    admission_year_id: int,
    name_ar: str,
    university_no: str,
    prior_certificate_type_id: int,
    tuition_annual: Decimal | None = None,
    name_en: str = "",
) -> Student:
    """Open a new student's file from a line of a list: a name and a university number.

    The college's lists hold no more (2026-12-10), so the file is opened
    incomplete: no identity document, no birth date, no way to reach the student
    or a guardian, and no certificate date. The kind of certificate and the
    annual tuition are chosen once for the whole list, since the first decides
    the currency and the second what a term makes due. The university number is
    required: it is all that tells this student from another, and what a list
    sent again finds the file by.

    The admission documents stand as complete, since the college has admitted
    the student; the registrar marks them pending by the usual command if one is
    missing. The registrar completes the file with `complete_file`.
    """
    scope = policy.student_files_scope(actor, write=True)
    identity = _listed_identity(name_ar=name_ar, name_en=name_en, university_no=university_no)
    if tuition_annual is not None:
        _check_tuition(tuition_annual)
    return _open_new_file(
        actor=actor,
        scope=scope,
        identity=identity,
        contact=dict.fromkeys(CONTACT_FIELDS, ""),
        prior_certificate_type_id=prior_certificate_type_id,
        prior_certificate_date=None,
        program_id=program_id,
        admission_year_id=admission_year_id,
        admission_path=Enrollment.Path.REGULAR,
        prior_qualification="",
        entry_level_no=FIRST_LEVEL,
        entry_decision_reference="",
        docs_status=Enrollment.Docs.COMPLETE,
        docs_note="",
        tuition_annual=tuition_annual,
        incomplete=True,
    )


@transaction.atomic
def complete_file(
    *,
    actor: User,
    student_id: int,
    name_ar: str,
    name_en: str,
    birth_date: date,
    nationality: str,
    id_document_kind: str,
    id_document_no: str,
    university_no: str,
    phone: str,
    guardian_name: str,
    guardian_phone: str,
    prior_certificate_date: date,
    email: str = "",
    guardian_address: str = "",
    guardian_occupation: str = "",
) -> Student:
    """Write the rest of a file opened from a list, once, when the student is there to ask.

    Everything the admission form asks is asked here and checked the same way.
    The kind of certificate is not: it was chosen for the list and has priced
    the student since. The file is then as any other, corrected by the usual
    commands, and never incomplete again. The same completion sent twice is
    answered with the file as it stands.
    """
    student = _lock_student(actor, student_id)
    scope = policy.student_files_scope(actor, write=True)
    identity = _identity(
        {
            "name_ar": name_ar,
            "name_en": name_en,
            "birth_date": birth_date,
            "nationality": nationality,
            "id_document_kind": id_document_kind,
            "id_document_no": id_document_no,
            "university_no": university_no,
        }
    )
    contact = _contact(
        {
            "phone": phone,
            "email": email,
            "guardian_name": guardian_name,
            "guardian_phone": guardian_phone,
            "guardian_address": guardian_address,
            "guardian_occupation": guardian_occupation,
        }
    )
    if not identity["birth_date"] < prior_certificate_date <= timezone.localdate():
        raise InvalidInput(
            "CERTIFICATE_DATE_OUT_OF_RANGE",
            "تاريخ الشهادة السابقة يكون بعد الميلاد ولا يتجاوز اليوم.",
        )
    after: dict[str, Any] = {
        **identity,
        **contact,
        "prior_certificate_date": prior_certificate_date,
    }
    if not student.incomplete:
        if all(getattr(student, name) == value for name, value in after.items()):
            return student
        raise InvalidState(
            "FILE_ALREADY_COMPLETE",
            "بيانات هذا الملف مكتملة. عدّلها من «تصحيح البيانات» أو «بيانات الاتصال».",
        )
    if not identity["university_no"]:
        raise InvalidInput(
            "UNIVERSITY_NO_REQUIRED",
            "الرقم الجامعي يبقى في الملف: به تعرف القائمة أن الطالب له ملف.",
        )
    _refuse_a_twin(identity, scope=scope, other_than=student.pk)
    before = {name: getattr(student, name) for name in ("name_ar", "name_en", "university_no")}
    for name, value in after.items():
        setattr(student, name, value)
    student.name_search = _name_search(identity)
    student.incomplete = False
    try:
        with transaction.atomic():
            student.save(update_fields=[*after, "name_search", "incomplete"])
    except IntegrityError:
        _refuse_a_twin(identity, scope=scope, other_than=student.pk)
        raise
    record(
        actor=actor,
        action="students.student.complete",
        summary=f"أكمل بيانات ملف الطالب {student.name_ar} ({student.system_no})",
        target=student,
        data={"before": before, "after": _as_text(after)},
    )
    return student


def _check_tuition(amount: Decimal) -> None:
    """A tuition the registrar typed: more than nothing, to the cent at most."""
    if not amount.is_finite() or amount <= 0:
        raise InvalidInput("TUITION_NOT_POSITIVE", "الرسوم الدراسية السنوية أكبر من صفر.")
    exponent = amount.as_tuple().exponent
    if not isinstance(exponent, int) or exponent < -MONEY_PLACES:
        raise InvalidInput("TUITION_PLACES", "اكتب الرسوم الدراسية بخانتين عشريتين على الأكثر.")


# Correcting a tuition for the terms not yet charged (2026-12-10).

# An enrollment that has ended raises no charge again, so its tuition is not corrected.
_TUITION_CORRECTABLE = (
    Enrollment.Admin.ACTIVE,
    Enrollment.Admin.FROZEN,
    Enrollment.Admin.FINANCIALLY_SUSPENDED,
)


@transaction.atomic
def correct_tuition(
    *,
    actor: User,
    enrollment_id: int,
    tuition_annual: Decimal,
    reason: str,
    reference: str = "",
) -> TuitionCorrection:
    """Correct the annual tuition a registrar typed, for the terms not yet charged.

    The charges raised from now on take the corrected amount, less the entry
    discount the enrollment keeps. Charges raised already stay as they are: a
    wrong one is corrected by a counter document (a discount, a relief). The
    enrollment keeps what its admission fixed; the correction is a row of its own
    with what the tuition was and what it became, never changed or removed.

    It writes no financial document, so it takes no attempt key: sent twice, the
    second finds the tuition already at that amount and is refused.
    """
    _check_tuition(tuition_annual)
    reason = " ".join(reason.split())
    reference = " ".join(reference.split())
    if not reason:
        raise InvalidInput("REASON_REQUIRED", "اكتب سبب تصحيح الرسوم.")
    try:
        enrollment = (
            enrollments_to_write(actor)
            .select_for_update(of=("self",))
            .select_related("student", "program")
            .get(pk=enrollment_id)
        )
    except Enrollment.DoesNotExist:
        raise InvalidState("ENROLLMENT_NOT_FOUND", "الالتحاق غير موجود أو خارج أقسامك.") from None
    if enrollment.admin_status not in _TUITION_CORRECTABLE:
        raise InvalidState(
            "ENROLLMENT_ENDED",
            f"حالة الطالب «{enrollment.get_admin_status_display()}»، فلا تُنشأ له بنود تُصحَّح رسومها.",
            admin_status=enrollment.admin_status,
        )
    base, net = enrollment.tuition_now
    if tuition_annual == base:
        raise Conflict(
            "TUITION_UNCHANGED",
            f"الرسوم الدراسية السنوية {base} {enrollment.currency_id} الآن، فلا تصحيح.",
            tuition_annual=str(base),
        )
    discount = base - net
    if tuition_annual < discount:
        raise InvalidInput(
            "TUITION_BELOW_DISCOUNT",
            f"الرسوم أقل من تخفيض الدخول ({discount} {enrollment.currency_id}).",
            entry_discount=str(discount),
        )
    correction = TuitionCorrection.objects.create(
        enrollment=enrollment,
        from_base=base,
        from_net=net,
        tuition_annual_base=tuition_annual,
        tuition_annual_net=tuition_annual - discount,
        reason=reason,
        reference=reference,
        corrected_by=actor,
    )
    student = enrollment.student
    record(
        actor=actor,
        action="students.tuition.correct",
        summary=(
            f"صحّح الرسوم الدراسية السنوية للطالب {student.name_ar} ({student.system_no}) "
            f"في «{enrollment.program.name}» من {base} إلى {tuition_annual} "
            f"{enrollment.currency_id} للفصول التي لم تُنشأ بنودها"
        ),
        target=enrollment,
        data={
            "correction_id": correction.pk,
            "currency": enrollment.currency_id,
            "from_base": str(base),
            "from_net": str(net),
            "tuition_annual_base": str(correction.tuition_annual_base),
            "tuition_annual_net": str(correction.tuition_annual_net),
            "reason": reason,
            "reference": reference,
        },
    )
    return correction


IMPORT = "students.student.import"


def open_imported_file(
    *,
    actor: User,
    program_id: int,
    admission_year_id: int,
    study_start_year_id: int,
    identity: dict[str, Any],
    contact: dict[str, str],
    prior_certificate_type_id: int,
    prior_certificate_date: date,
    tuition_annual_base: Decimal,
    entry_discount: Decimal,
    registrations: list[tuple[int, int]],
    admission_path: str = Enrollment.Path.REGULAR,
    prior_qualification: str = "",
    entry_level_no: int = FIRST_LEVEL,
    entry_decision_reference: str = "",
    docs_status: str = Enrollment.Docs.COMPLETE,
    docs_note: str = "",
    action: str = IMPORT,
    origin: str = "من بيانات بدء التشغيل",
) -> Enrollment:
    """Open the file of a student the college already had, as its records stood at start-up.

    The terms the student studied are given as (term, semester) pairs, written
    as historical registrations; the next one the system opens follows the
    latest. The year of admission may be closed, and the annual tuition is the
    one the college charged the student, not a tariff in the system. The
    student is active: any other standing is recorded afterwards by its own
    decision, on its own reference.

    Called by the import's posting command, inside its transaction: that command
    holds the permission, the approvals and the audit of the batch. The file
    gets its system number here, as an admission does.
    """
    scope = policy.student_files_scope(actor, write=True)
    identity = _identity(identity)
    contact = _contact(contact)
    if not identity["birth_date"] < prior_certificate_date <= timezone.localdate():
        raise InvalidInput(
            "CERTIFICATE_DATE_OUT_OF_RANGE",
            "تاريخ الشهادة السابقة يكون بعد الميلاد ولا يتجاوز اليوم.",
        )
    return _open_file_with_history(
        actor=actor,
        scope=scope,
        program_id=program_id,
        admission_year_id=admission_year_id,
        study_start_year_id=study_start_year_id,
        identity=identity,
        contact=contact,
        prior_certificate_type_id=prior_certificate_type_id,
        prior_certificate_date=prior_certificate_date,
        tuition_annual_base=tuition_annual_base,
        entry_discount=entry_discount,
        registrations=registrations,
        admission_path=admission_path,
        prior_qualification=prior_qualification,
        entry_level_no=entry_level_no,
        entry_decision_reference=entry_decision_reference,
        docs_status=docs_status,
        docs_note=docs_note,
        action=action,
        origin=origin,
        incomplete=False,
    )


def _open_file_with_history(
    *,
    actor: User,
    scope: set[int] | None,
    program_id: int,
    admission_year_id: int,
    study_start_year_id: int,
    identity: dict[str, Any],
    contact: dict[str, str],
    prior_certificate_type_id: int,
    prior_certificate_date: date | None,
    tuition_annual_base: Decimal,
    entry_discount: Decimal,
    registrations: list[tuple[int, int]],
    admission_path: str,
    prior_qualification: str,
    entry_level_no: int,
    entry_decision_reference: str,
    docs_status: str,
    docs_note: str,
    action: str,
    origin: str,
    incomplete: bool,
) -> Enrollment:
    """Write the file, the enrollment and the terms studied, once who the student is was checked.

    Shared by the records the college had at start-up and the old student's
    form, which know all of the student, and by a list of old students, which
    opens the file incomplete.
    """
    if admission_path not in Enrollment.Path.values:
        raise InvalidInput("UNKNOWN_ADMISSION_PATH", "مسار الالتحاق غير معروف.")
    prior_qualification = tidy(prior_qualification)
    entry_decision_reference = tidy(entry_decision_reference)
    if admission_path == Enrollment.Path.REGULAR and entry_level_no != FIRST_LEVEL:
        raise InvalidInput(
            "ENTRY_LEVEL_NEEDS_A_DECISION",
            "القبول الجديد يبدأ من المستوى الأول. مستوى أعلى يكون للمحوَّل أو طالب التجسير.",
        )
    if admission_path != Enrollment.Path.REGULAR and not (
        prior_qualification and entry_decision_reference
    ):
        raise InvalidInput(
            "TRANSFER_NOT_DOCUMENTED",
            "اكتب المؤهل السابق ومرجع القرار للمحوَّل وطالب التجسير.",
        )
    if not (tuition_annual_base > 0 and 0 <= entry_discount <= tuition_annual_base):
        raise InvalidInput(
            "TUITION_INVALID",
            "رسوم الدراسة السنوية أكبر من صفر، وتخفيض الدخول بين صفر وهي.",
        )
    try:
        program = _programs_within(scope).select_related("department").get(pk=program_id)
    except Program.DoesNotExist:
        raise InvalidState("PROGRAM_NOT_FOUND", "البرنامج غير موجود أو خارج أقسامك.") from None
    highest_level = min(LAST_LEVEL, (program.last_semester_no + 1) // 2)
    if not FIRST_LEVEL <= entry_level_no <= highest_level:
        raise InvalidInput(
            "ENTRY_LEVEL_OUT_OF_RANGE",
            f"مستوى الدخول في هذا البرنامج من {FIRST_LEVEL} إلى {highest_level}.",
            highest_level=highest_level,
        )
    years = AcademicYear.objects.in_bulk([admission_year_id, study_start_year_id])
    admission_year = years.get(admission_year_id)
    study_start_year = years.get(study_start_year_id)
    if admission_year is None or study_start_year is None:
        raise InvalidState("YEAR_NOT_FOUND", "العام الدراسي غير موجود.")
    if study_start_year.start_year < admission_year.start_year:
        raise InvalidInput("STUDY_BEFORE_ADMISSION", "عام بدء الدراسة لا يسبق عام القبول.")
    certificate = PriorCertificateType.objects.filter(
        pk=prior_certificate_type_id, is_active=True
    ).first()
    if certificate is None:
        raise InvalidState("CERTIFICATE_TYPE_NOT_FOUND", "نوع الشهادة السابقة غير موجود.")

    terms = Term.objects.select_related("year").in_bulk([term for term, _ in registrations])
    if len(terms) != len(registrations) or len({term for term, _ in registrations}) != len(
        registrations
    ):
        raise InvalidInput("TERMS_INVALID", "كل فصل درسه الطالب موجود في النظام، ويُذكر مرة واحدة.")
    studied = sorted(
        ((terms[term], semester) for term, semester in registrations),
        key=lambda pair: (pair[0].year.start_year, pair[0].half),
    )
    for term, semester in studied:
        if not term.year.studied:
            raise InvalidInput(
                "TERM_YEAR_NOT_STUDIED",
                f"العام {term.year.name} لم تُدرس فيه الكلية، فلا يُكتب فيه فصل درسه أحد.",
                term_id=term.pk,
            )
        if term.year.start_year < study_start_year.start_year:
            raise InvalidInput(
                "TERM_BEFORE_STUDY_START",
                f"الطالب بدأ دراسته في العام {study_start_year.name}، "
                f"فلا يُقيَّد في {term.year.name}.",
            )
        if not FIRST_SEMESTER <= semester <= program.last_semester_no:
            raise InvalidInput(
                "SEMESTER_OUT_OF_RANGE",
                f"فصول هذا البرنامج من {FIRST_SEMESTER} إلى {program.last_semester_no}.",
                last_semester_no=program.last_semester_no,
            )
        if (semester % 2 == 1) != (term.half == Term.Half.FIRST):
            raise InvalidInput(
                "SEMESTER_TERM_MISMATCH",
                "الفصول الفردية تُدرس في الفصل الأول من العام، والزوجية في الثاني.",
            )
    semesters = [semester for _, semester in studied]
    if semesters != sorted(semesters):
        raise InvalidInput("SEMESTERS_GO_BACK", "الفصول الدراسية لا تتراجع مع تقدم الأعوام.")

    _refuse_a_twin(identity, scope=scope)
    department = program.department
    serial = next_number("student", department.code)
    try:
        with transaction.atomic():
            student = Student.objects.create(
                system_no=f"{department.code}-{serial:05d}",
                name_search=_name_search(identity),
                prior_certificate_type=certificate,
                prior_certificate_date=prior_certificate_date,
                incomplete=incomplete,
                created_by=actor,
                **identity,
                **contact,
            )
    except IntegrityError:
        _refuse_a_twin(identity, scope=scope)
        raise
    enrollment = Enrollment.objects.create(
        student=student,
        program=program,
        admission_year=admission_year,
        study_start_year=study_start_year,
        admission_path=admission_path,
        prior_qualification=prior_qualification,
        entry_level_no=entry_level_no,
        entry_decision_reference=entry_decision_reference,
        currency_id=certificate.currency_id,
        tuition_annual_base=tuition_annual_base,
        entry_discount=entry_discount,
        tuition_annual_net=tuition_annual_base - entry_discount,
        docs_status=docs_status,
        docs_note=docs_note,
        created_by=actor,
    )
    TermRegistration.objects.bulk_create(
        TermRegistration(
            enrollment=enrollment,
            term=term,
            level_no=(semester + 1) // 2,
            semester_no=semester,
            kind=TermRegistration.Kind.HISTORICAL,
            academic_decision=TermRegistration.Academic.APPROVED,
            created_by=actor,
        )
        for term, semester in studied
    )
    record(
        actor=actor,
        action=action,
        summary=(
            f"فتح ملف الطالب {student.name_ar} ({student.system_no}) في «{program.name}» {origin}"
        ),
        target=student,
        data={
            "enrollment_id": enrollment.pk,
            "program_id": program.pk,
            "department": department.code,
            "admission_year": admission_year.name,
            "study_start_year": study_start_year.name,
            "currency": certificate.currency_id,
            "tuition_annual": str(enrollment.tuition_annual_net),
            "terms": [
                {"year": term.year.name, "half": term.half, "semester_no": semester}
                for term, semester in studied
            ],
            **({"incomplete": True} if incomplete else {}),
        },
    )
    return enrollment


OLD = "students.student.open_old"


@transaction.atomic
def open_old_file(
    *,
    actor: User,
    program_id: int,
    admission_year_id: int,
    name_ar: str,
    name_en: str,
    birth_date: date,
    nationality: str,
    id_document_kind: str,
    id_document_no: str,
    phone: str,
    guardian_name: str,
    guardian_phone: str,
    prior_certificate_type_id: int,
    prior_certificate_date: date,
    tuition_annual: Decimal,
    registrations: list[tuple[int, int]],
    study_start_year_id: int | None = None,
    university_no: str = "",
    email: str = "",
    guardian_address: str = "",
    guardian_occupation: str = "",
    admission_path: str = Enrollment.Path.REGULAR,
    prior_qualification: str = "",
    entry_level_no: int = FIRST_LEVEL,
    entry_decision_reference: str = "",
    docs_complete: bool = True,
    docs_note: str = "",
) -> Student:
    """Open the file of a student who studied at the college before the system, one at a time.

    The registrar's form beside the start-up template (2026-12-10): an old student is a
    new student with a history. Each term studied in a past year is written as a
    historical registration, which raises no charge, so the years away cost nothing; the
    next registration follows the latest of them. The terms are of closed years only: a
    term of an open year is registered from the file, with what it makes due, and what
    the student paid for it before the system is recorded there for finance to approve.
    The tuition is the one the registrar types, as at admission, and any discount stays
    a document of its own.
    """
    _check_tuition(tuition_annual)
    if not registrations:
        raise InvalidInput(
            "PAST_TERMS_REQUIRED",
            "اكتب الفصول التي درسها الطالب قبل النظام. من لم يدرس بعدُ يُقبل طالباً جديداً.",
        )
    open_years = dict(
        Term.objects.filter(
            pk__in=[term for term, _ in registrations], year__status=AcademicYear.Status.OPEN
        ).values_list("pk", "year__start_year")
    )
    if open_years:
        raise InvalidInput(
            "TERM_YEAR_OPEN",
            "الفصول السابقة من أعوام مغلقة. فصل العام المفتوح يُقيَّد من ملف الطالب برسومه.",
            term_ids=sorted(open_years),
        )
    docs_status, docs_note = _docs(complete=docs_complete, note=docs_note)
    enrollment = open_imported_file(
        actor=actor,
        program_id=program_id,
        admission_year_id=admission_year_id,
        study_start_year_id=study_start_year_id or admission_year_id,
        identity={
            "name_ar": name_ar,
            "name_en": name_en,
            "birth_date": birth_date,
            "nationality": nationality,
            "id_document_kind": id_document_kind,
            "id_document_no": id_document_no,
            "university_no": university_no,
        },
        contact={
            "phone": phone,
            "email": email,
            "guardian_name": guardian_name,
            "guardian_phone": guardian_phone,
            "guardian_address": guardian_address,
            "guardian_occupation": guardian_occupation,
        },
        prior_certificate_type_id=prior_certificate_type_id,
        prior_certificate_date=prior_certificate_date,
        tuition_annual_base=tuition_annual,
        entry_discount=Decimal("0"),
        registrations=registrations,
        admission_path=admission_path,
        prior_qualification=prior_qualification,
        entry_level_no=entry_level_no,
        entry_decision_reference=entry_decision_reference,
        docs_status=docs_status,
        docs_note=docs_note,
        action=OLD,
        origin="طالباً قديماً بفصوله السابقة",
    )
    return enrollment.student


LISTED_OLD = "students.student.open_listed_old"


def past_terms_since(study_start_year: AcademicYear) -> list[tuple[Term, int]]:
    """The terms of a student who studied without a break since a year, each with its semester.

    Every term of the closed years from the year the study began, in order: the
    first is the first semester, the next the second, and so on. A list of old
    students holds a name and a number, so this is all that says where each of
    them stands (an assumption of 2026-12-11: whoever repeated a level or froze
    a term is entered alone, by the old student's form). A year the college did
    not study in adds no term. The closed years must
    follow one another up to the year before the earliest open one: a year the
    system does not hold would leave a gap in every student's history, and the
    next registration would follow a semester the student left years ago.
    """
    years = list(
        AcademicYear.objects.filter(
            status=AcademicYear.Status.CLOSED, start_year__gte=study_start_year.start_year
        ).order_by("start_year")
    )
    if not study_start_year.studied:
        raise InvalidState(
            "STUDY_START_YEAR_NOT_STUDIED",
            f"العام {study_start_year.name} لم يُدرس، فلا يبدأ فيه أحد دراسته. "
            "سنة بدء الدراسة أول عام درس فيه الطالب.",
        )
    if not years or years[0].pk != study_start_year.pk:
        raise InvalidState(
            "STUDY_START_YEAR_NOT_CLOSED",
            f"العام {study_start_year.name} ليس مغلقاً، فلا فصول سابقة تُكتب منه. "
            "من يبدأ دراسته في عام مفتوح يُرفع في قائمة الطلاب الجدد.",
            status=study_start_year.status,
        )
    held = {year.start_year for year in years}
    # The history ends where the present begins: at the year before the earliest open one.
    earliest_open = (
        AcademicYear.objects.filter(
            status=AcademicYear.Status.OPEN, start_year__gt=study_start_year.start_year
        )
        .order_by("start_year")
        .values_list("start_year", flat=True)
        .first()
    )
    last = max(years[-1].start_year, (earliest_open or 0) - 1)
    missing = [start for start in range(years[0].start_year, last + 1) if start not in held]
    if missing:
        names = "، ".join(f"{start}-{start + 1}" for start in missing)
        raise InvalidState(
            "PAST_YEARS_MISSING",
            f"منذ {study_start_year.name} وحتى العام المفتوح عام ليس في النظام أو ليس مغلقاً: "
            f"{names}. يفتحه كبير المسجلين ثم يقفله قبل رفع القائمة.",
            start_years=missing,
        )
    # A year the college did not study in holds the history together and adds no term.
    terms = Term.objects.filter(year__in=[year for year in years if year.studied]).select_related(
        "year"
    )
    ordered = sorted(terms, key=lambda term: (term.year.start_year, term.half))
    return [(term, index + 1) for index, term in enumerate(ordered)]


@transaction.atomic
def open_listed_old_file(
    *,
    actor: User,
    program_id: int,
    admission_year_id: int,
    study_start_year_id: int,
    name_ar: str,
    university_no: str,
    prior_certificate_type_id: int,
    tuition_annual: Decimal,
    name_en: str = "",
    current_semester: int | None = None,
) -> Student:
    """Open an old student's file from a line of a list: a name and a university number.

    As a new student's listed file, it is opened incomplete, with the kind of
    certificate and the annual tuition chosen once for the list. What makes the
    student an old one is the year their study began, chosen for the list too:
    every term of the closed years since is written as a historical
    registration with nothing due, as the old student's form writes them. The
    student is not registered in the present term here (the developer's answer
    of 2026-12-11): the registrar registers them from the file, in the semester
    after the last of these.

    A line may say the semester the student studies now (2026-12-13: the college
    stopped for years, and not every student came back where the years would put
    them). Then only the terms before it are written, the first of them in the
    year the study began, and the student is registered later in that semester.
    """
    scope = policy.student_files_scope(actor, write=True)
    identity = _listed_identity(name_ar=name_ar, name_en=name_en, university_no=university_no)
    _check_tuition(tuition_annual)
    study_start_year = AcademicYear.objects.filter(pk=study_start_year_id).first()
    if study_start_year is None:
        raise InvalidState("YEAR_NOT_FOUND", "العام الدراسي غير موجود.")
    past = past_terms_since(study_start_year)
    program = _programs_within(scope).filter(pk=program_id).first()
    if current_semester is not None:
        last = program.last_semester_no if program is not None else LAST_SEMESTER
        if not FIRST_SEMESTER <= current_semester <= last:
            raise InvalidInput(
                "SEMESTER_OUT_OF_RANGE",
                f"الفصل الحالي من {FIRST_SEMESTER} إلى {last}.",
                last_semester_no=last,
            )
        if current_semester - 1 > len(past):
            raise InvalidState(
                "SEMESTER_AHEAD_OF_YEARS",
                f"منذ العام {study_start_year.name} دُرس في الكلية {len(past)} فصلاً، "
                f"والفصل الحالي {current_semester} يحتاج {current_semester - 1} قبله.",
                past_terms=len(past),
            )
        past = past[: current_semester - 1]
    elif program is not None and len(past) > program.last_semester_no:
        raise InvalidState(
            "STUDY_LONGER_THAN_PROGRAM",
            f"منذ العام {study_start_year.name} مضى {len(past)} فصلاً، وفصول «{program.name}» "
            f"{program.last_semester_no}. من تأخر عن دفعته يُدخل باستمارة الطالب القديم.",
            past_terms=len(past),
            last_semester_no=program.last_semester_no,
        )
    enrollment = _open_file_with_history(
        actor=actor,
        scope=scope,
        program_id=program_id,
        admission_year_id=admission_year_id,
        study_start_year_id=study_start_year.pk,
        identity=identity,
        contact=dict.fromkeys(CONTACT_FIELDS, ""),
        prior_certificate_type_id=prior_certificate_type_id,
        prior_certificate_date=None,
        tuition_annual_base=tuition_annual,
        entry_discount=Decimal("0"),
        registrations=[(term.pk, semester) for term, semester in past],
        admission_path=Enrollment.Path.REGULAR,
        prior_qualification="",
        entry_level_no=FIRST_LEVEL,
        entry_decision_reference="",
        docs_status=Enrollment.Docs.COMPLETE,
        docs_note="",
        action=LISTED_OLD,
        origin="طالباً قديماً من قائمة، ببيانات ناقصة",
        incomplete=True,
    )
    return enrollment.student


def _programs_within(scope: set[int] | None) -> QuerySet[Program]:
    programs = Program.objects.select_related("department")
    return programs if scope is None else programs.filter(department_id__in=scope)


@transaction.atomic
def update_contact(
    *,
    actor: User,
    student_id: int,
    phone: str,
    guardian_name: str,
    guardian_phone: str,
    email: str = "",
    guardian_address: str = "",
    guardian_occupation: str = "",
) -> Student:
    """Replace how the student and their guardian are reached."""
    student = _lock_student(actor, student_id)
    refuse_incomplete(student)
    after = _contact(
        {
            "phone": phone,
            "email": email,
            "guardian_name": guardian_name,
            "guardian_phone": guardian_phone,
            "guardian_address": guardian_address,
            "guardian_occupation": guardian_occupation,
        }
    )
    before = {name: getattr(student, name) for name in CONTACT_FIELDS}
    changed = [name for name in CONTACT_FIELDS if before[name] != after[name]]
    if changed:
        for name in changed:
            setattr(student, name, after[name])
        student.save(update_fields=changed)
        record(
            actor=actor,
            action="students.student.contact",
            summary=f"عدّل بيانات الاتصال للطالب {student.name_ar} ({student.system_no})",
            target=student,
            data={
                "before": {name: before[name] for name in changed},
                "after": {name: after[name] for name in changed},
            },
        )
    return student


@transaction.atomic
def correct_student(
    *,
    actor: User,
    student_id: int,
    reason: str,
    name_ar: str,
    name_en: str,
    birth_date: date,
    nationality: str,
    id_document_kind: str,
    id_document_no: str,
    university_no: str = "",
) -> Student:
    """Correct who the student is, with the reason kept beside the old and new values.

    The system number never changes, and neither does the kind of certificate:
    that one decides the currency, and its correction is a document of its own.
    """
    student = _lock_student(actor, student_id)
    refuse_incomplete(student)
    scope = policy.student_files_scope(actor, write=True)
    after = _identity(
        {
            "name_ar": name_ar,
            "name_en": name_en,
            "birth_date": birth_date,
            "nationality": nationality,
            "id_document_kind": id_document_kind,
            "id_document_no": id_document_no,
            "university_no": university_no,
        }
    )
    before = {name: getattr(student, name) for name in IDENTITY_FIELDS}
    changed = [name for name in IDENTITY_FIELDS if before[name] != after[name]]
    if not changed:
        return student
    reason = _required(reason, code="REASON_REQUIRED", message="اكتب سبب التصحيح.")
    if after["birth_date"] >= student.prior_certificate_date:
        raise InvalidInput(
            "BIRTH_DATE_AFTER_CERTIFICATE", "تاريخ الميلاد يسبق تاريخ الشهادة السابقة."
        )
    _refuse_a_twin(after, scope=scope, other_than=student.pk)
    for name in changed:
        setattr(student, name, after[name])
    student.name_search = _name_search(after)
    try:
        with transaction.atomic():
            student.save(update_fields=[*changed, "name_search"])
    except IntegrityError:
        _refuse_a_twin(after, scope=scope, other_than=student.pk)
        raise
    record(
        actor=actor,
        action="students.student.correct",
        summary=f"صحّح بيانات الطالب {student.name_ar} ({student.system_no})",
        target=student,
        data={
            "reason": reason,
            "before": _as_text({name: before[name] for name in changed}),
            "after": _as_text({name: after[name] for name in changed}),
        },
    )
    return student


@transaction.atomic
def set_docs_status(
    *, actor: User, enrollment_id: int, complete: bool, note: str = ""
) -> Enrollment:
    """Say whether the admission documents are complete, or which one is still awaited."""
    scope = policy.student_files_scope(actor, write=True)
    try:
        enrollment = (
            _within(scope)
            .select_for_update(of=("self",))
            .select_related("student", "program")
            .get(pk=enrollment_id)
        )
    except Enrollment.DoesNotExist:
        raise InvalidState("ENROLLMENT_NOT_FOUND", "الالتحاق غير موجود أو خارج أقسامك.") from None
    status, note = _docs(complete=complete, note=note)
    before = {"docs_status": enrollment.docs_status, "docs_note": enrollment.docs_note}
    after = {"docs_status": str(status), "docs_note": note}
    if before != after:
        enrollment.docs_status = status
        enrollment.docs_note = note
        enrollment.save(update_fields=["docs_status", "docs_note"])
        student = enrollment.student
        record(
            actor=actor,
            action="students.enrollment.docs",
            summary=(
                f"حدّث مستندات القبول للطالب {student.name_ar} ({student.system_no}): "
                f"{enrollment.get_docs_status_display()}"
            ),
            target=enrollment,
            data={"before": before, "after": after},
        )
    return enrollment


@transaction.atomic
def open_registration(
    *,
    actor: User,
    enrollment_id: int,
    term_id: int,
    semester_no: int,
    kind: str = TermRegistration.Kind.REGULAR,
    academic: str = TermRegistration.Academic.APPROVED,
) -> TermRegistration:
    """Register an enrollment to study one term, as a given semester of its program.

    This writes the registration only. The charges of the term belong to the
    fees module, whose command calls this one inside the same transaction.

    A regular registration is the semester after the latest one, unless the
    latest was frozen: then it is that semester again, studied from the start
    (the developer's decision of 2026-12-02). A repeat registration goes back
    to the first semester of the latest one's level, in a later term: the
    repeater stays at the level decided.
    """
    scope = policy.student_files_scope(actor, write=True)
    term = Term.objects.filter(pk=term_id).first()
    if term is None:
        raise InvalidState("TERM_NOT_FOUND", "الفصل غير موجود.")
    # Locks are taken in one order everywhere: the year, then the enrollment.
    year = AcademicYear.objects.select_for_update().get(pk=term.year_id)
    if not year.is_open:
        raise InvalidState(
            "YEAR_CLOSED", f"العام {year.name} مغلق ولا يقبل قيوداً جديدة.", status=year.status
        )
    try:
        enrollment = (
            _within(scope)
            .select_for_update(of=("self",))
            .select_related("student", "program", "study_start_year")
            .get(pk=enrollment_id)
        )
    except Enrollment.DoesNotExist:
        raise InvalidState("ENROLLMENT_NOT_FOUND", "الالتحاق غير موجود أو خارج أقسامك.") from None
    if enrollment.admin_status != Enrollment.Admin.ACTIVE:
        raise InvalidState(
            "ENROLLMENT_NOT_ACTIVE",
            f"حالة الطالب «{enrollment.get_admin_status_display()}» لا تسمح بقيد جديد.",
            admin_status=enrollment.admin_status,
        )
    pending = pending_decision(enrollment)
    if pending is not None:
        # The request was asked for the student's latest term. Registered in another before
        # its permit is collected, the student would be frozen or withdrawn owing the new one.
        raise Conflict(
            "DECISION_PENDING",
            f"للطالب طلب {pending.get_kind_display()} بانتظار السداد. "
            "يُحصَّل إذنه أو يُلغى الطلب قبل قيده في فصل جديد.",
            decision_id=pending.pk,
            kind=pending.kind,
        )
    if enrollment.pk in examinees_in(year.pk):
        raise InvalidState(
            "EXTERNAL_EXAMINEE",
            f"الطالب ممتحن من الخارج في العام {year.name}، فلا يُقيَّد في فصوله. "
            "إن كان سيدرس تُنهى الصفة أولاً.",
            year_id=year.pk,
        )
    if year.start_year < enrollment.study_start_year.start_year:
        raise InvalidState(
            "TERM_BEFORE_STUDY_START",
            f"الطالب بدأ دراسته في العام {enrollment.study_start_year.name}.",
        )

    last_semester = enrollment.program.last_semester_no
    if not FIRST_SEMESTER <= semester_no <= last_semester:
        raise InvalidInput(
            "SEMESTER_OUT_OF_RANGE",
            f"فصول هذا البرنامج من {FIRST_SEMESTER} إلى {last_semester}.",
            last_semester_no=last_semester,
        )
    if (semester_no % 2 == 1) != (term.half == Term.Half.FIRST):
        raise InvalidInput(
            "SEMESTER_TERM_MISMATCH",
            "الفصول الفردية تُدرس في الفصل الأول من العام، والزوجية في الثاني.",
        )

    registered = list(
        TermRegistration.objects.filter(enrollment=enrollment).select_related("term__year")
    )
    twin = next((row for row in registered if row.term_id == term.pk), None)
    if twin is not None:
        raise Conflict(
            "REGISTRATION_EXISTS",
            f"الطالب مقيَّد في هذا الفصل من قبل، في الفصل الدراسي {twin.semester_no}.",
            registration_id=twin.pk,
            semester_no=twin.semester_no,
        )
    # A cancelled registration was never studied: the student comes back to its semester.
    studied = [
        row for row in registered if row.academic_decision != TermRegistration.Academic.CANCELLED
    ]
    if studied:
        # The latest by when it was studied: a repeater studies a semester again.
        latest = max(studied, key=lambda row: (row.term.year.start_year, row.term.half))
        follows = (year.start_year, term.half) > (latest.term.year.start_year, latest.term.half)
        if kind == TermRegistration.Kind.REPEAT:
            again = latest.level_no * 2 - 1
            if semester_no != again or not follows:
                raise InvalidState(
                    "REPEAT_NOT_SAME_LEVEL",
                    f"آخر قيد للطالب في المستوى {latest.level_no}، فيعيده من الفصل الدراسي "
                    f"{again} في فصل لاحق.",
                    latest_level_no=latest.level_no,
                )
        elif (latest.enrollment_id, latest.term_id) in frozen_terms([enrollment.pk]):
            if semester_no != latest.semester_no or not follows:
                raise InvalidState(
                    "FROZEN_SEMESTER_AGAIN",
                    f"جُمِّد الطالب في الفصل الدراسي {latest.semester_no}، "
                    "فيعود إليه من أوله في فصل لاحق.",
                    latest_semester_no=latest.semester_no,
                )
        elif semester_no != latest.semester_no + 1 or not follows:
            raise InvalidState(
                "SEMESTER_NOT_NEXT",
                f"آخر قيد للطالب في الفصل الدراسي {latest.semester_no}، "
                f"فالقيد التالي للفصل {latest.semester_no + 1} في فصل لاحق. "
                "الإعادة وتصحيح القيد يأتيان بقرار موثّق.",
                latest_semester_no=latest.semester_no,
            )
    elif kind == TermRegistration.Kind.REPEAT:
        raise InvalidState("NOTHING_TO_REPEAT", "لا قيد سابق للطالب يُعاد مستواه.")
    else:
        entry = enrollment.entry_level_no
        if semester_no not in (entry * 2 - 1, entry * 2):
            raise InvalidInput(
                "SEMESTER_OUTSIDE_ENTRY_LEVEL",
                f"الطالب دخل البرنامج في المستوى {entry}، "
                f"فأول قيد له في الفصل الدراسي {entry * 2 - 1} أو {entry * 2}.",
                entry_level_no=entry,
            )

    registration = TermRegistration.objects.create(
        enrollment=enrollment,
        term=term,
        level_no=(semester_no + 1) // 2,
        semester_no=semester_no,
        kind=kind,
        academic_decision=academic,
        created_by=actor,
    )
    student = enrollment.student
    record(
        actor=actor,
        action="students.registration.open",
        summary=(
            f"قيّد الطالب {student.name_ar} ({student.system_no}) في الفصل الدراسي "
            f"{semester_no}، {term.get_half_display()} من العام {year.name}"
        ),
        target=registration,
        data={
            "enrollment_id": enrollment.pk,
            "term_id": term.pk,
            "year": year.name,
            "half": term.half,
            "level_no": registration.level_no,
            "semester_no": semester_no,
            "kind": kind,
            "academic_decision": academic,
        },
    )
    return registration


def record_promotion(
    *,
    actor: User,
    source: TermRegistration,
    target: TermRegistration,
    method: str,
    reference: str = "",
) -> PromotionDecision:
    """Write down that a registration was moved on from another, how, and on what list.

    Called inside the transaction that opened the target registration.
    """
    return PromotionDecision.objects.create(
        source=source, target=target, method=method, reference=reference, decided_by=actor
    )


def _place(row: TermRegistration) -> tuple[int, int]:
    return (row.term.year.start_year, row.term.half)


CORRECT_HISTORY = "students.registration.correct_history"


@transaction.atomic
def correct_past_terms(
    *, actor: User, enrollment_id: int, current_semester: int, reason: str, reference: str
) -> Enrollment:
    """Take back the past terms an old student did not study, so the semester the student
    studies now is the next one (2026-12-14).

    A list of old students wrote every term the college studied since their study
    began. Whoever stopped on their own is behind that, and some lists gave more terms
    than the program has, so no registration could follow. The past terms from the
    current semester on are cancelled, the latest ones: they stay on record, each with a
    correction row that says why, and count as studied no more. Nothing is removed and
    no term is added.

    A correction that took back too many is put right the same way: a later semester
    gives back the terms a correction cancelled, up to the one before it, each with
    another correction row. Only those: a term the list never wrote is not made here.

    Only an enrollment that has past terms alone: once it is registered in a term, that
    registration is corrected on its review. Past terms carry no charge, so no money
    moves. Sent twice, the second is told there is nothing to correct.
    """
    reason = " ".join(reason.split())
    reference = " ".join(reference.split())
    if not reason:
        raise InvalidInput("REASON_REQUIRED", "اكتب سبب تصحيح الفصل الحالي.")
    if len(reason) > 300:
        raise InvalidInput("REASON_TOO_LONG", "السبب 300 حرف على الأكثر.")
    if not reference:
        raise InvalidInput("REFERENCE_REQUIRED", "اكتب مرجع التصحيح.")
    if len(reference) > 200:
        raise InvalidInput("REFERENCE_TOO_LONG", "المرجع 200 حرف على الأكثر.")
    enrollment = (
        enrollments_to_write(actor)
        .select_for_update(of=("self",))
        .select_related("student", "program")
        .filter(pk=enrollment_id)
        .first()
    )
    if enrollment is None:
        raise InvalidState("ENROLLMENT_NOT_FOUND", "الالتحاق غير موجود أو خارج أقسامك.")
    if enrollment.admin_status != Enrollment.Admin.ACTIVE:
        raise InvalidState(
            "ENROLLMENT_NOT_ACTIVE",
            f"حالة الالتحاق «{enrollment.get_admin_status_display()}»، فلا يُصحَّح تاريخه.",
            admin_status=enrollment.admin_status,
        )
    last = enrollment.program.last_semester_no
    if not FIRST_SEMESTER <= current_semester <= last:
        raise InvalidInput(
            "SEMESTER_OUT_OF_RANGE",
            f"الفصل الحالي من {FIRST_SEMESTER} إلى {last}.",
            last_semester_no=last,
        )
    registered = list(
        TermRegistration.objects.filter(enrollment=enrollment).select_related("term__year")
    )
    if any(row.kind != TermRegistration.Kind.HISTORICAL for row in registered):
        raise InvalidState(
            "REGISTERED_SINCE",
            "للطالب قيد في فصل بعد فصوله السابقة، فيُصحَّح ذلك القيد على قرار المراجعة.",
        )
    studied = sorted(
        (row for row in registered if row.academic_decision != TermRegistration.Academic.CANCELLED),
        key=_place,
    )
    keep = [row for row in studied if row.semester_no < current_semester]
    cancel = [row for row in studied if row.semester_no >= current_semester]
    restore: list[tuple[TermRegistration, str]] = []
    if not cancel:
        latest = studied[-1].semester_no if studied else 0
        if latest == current_semester - 1:
            raise Conflict(
                "NOTHING_TO_CORRECT",
                f"الفصول السابقة تنتهي بالفصل {latest}، فالفصل الحالي {current_semester} من قبل.",
                current_semester=current_semester,
            )
        restore = _taken_back(registered, after=studied[-1] if studied else None)
        restore = restore[: current_semester - 1 - latest]
        if [row.semester_no for row, _ in restore] != list(range(latest + 1, current_semester)):
            raise InvalidState(
                "SEMESTER_AHEAD_OF_HISTORY",
                f"الفصول السابقة تنتهي بالفصل {latest}، ولا فصل سابق أُلغي بتصحيح يُعاد حتى "
                f"الفصل {current_semester - 1}. التصحيح لا يضيف فصلاً لم يُكتب: "
                f"الفصل {latest + 1} يُقيَّد من الملف.",
                latest_semester_no=latest,
            )
    # What is left must lead to the current semester, and what is taken back is the end.
    if (
        cancel
        and keep
        and (keep[-1].semester_no != current_semester - 1 or _place(keep[-1]) > _place(cancel[0]))
    ):
        raise InvalidState(
            "HISTORY_NOT_IN_ORDER",
            "فصول الطالب السابقة لا تتتابع حتى هذا الفصل (أعاد فصلاً أو تخطاه). يُراجَع ملفه منفرداً.",
        )
    if cancel and not keep and current_semester != FIRST_SEMESTER:
        raise InvalidState(
            "HISTORY_NOT_IN_ORDER",
            f"لا فصل سابق قبل الفصل {current_semester} يبقى للطالب. يُراجَع ملفه منفرداً.",
        )
    cancelled = TermRegistration.Academic.CANCELLED
    changes = [(row, cancelled) for row in cancel] + restore
    for row, to in changes:
        was = row.academic_decision
        row.academic_decision = to
        row.save(update_fields=["academic_decision"])
        RegistrationCorrection.objects.create(
            registration=row,
            outcome=RegistrationCorrection.Outcome.HISTORY,
            from_level_no=row.level_no,
            from_semester_no=row.semester_no,
            from_kind=row.kind,
            from_academic_decision=was,
            to_level_no=row.level_no,
            to_semester_no=row.semester_no,
            to_kind=row.kind,
            to_academic_decision=to,
            reason=reason,
            reference=reference,
            corrected_by=actor,
        )

    def listed(rows: list[TermRegistration]) -> list[dict[str, int]]:
        return [
            {"registration_id": row.pk, "term_id": row.term_id, "semester_no": row.semester_no}
            for row in rows
        ]

    did = (
        f"أُلغي {len(cancel)} من فصوله السابقة"
        if cancel
        else f"أُعيد {len(restore)} من فصوله السابقة الملغاة"
    )
    record(
        actor=actor,
        action=CORRECT_HISTORY,
        summary=(
            f"صحّح الفصل الحالي للطالب {enrollment.student.system_no} إلى الفصل "
            f"{current_semester}: {did} بالمرجع «{reference}»"
        ),
        target=enrollment,
        data={
            "current_semester": current_semester,
            "cancelled": listed(cancel),
            "restored": listed([row for row, _ in restore]),
            "kept": len(keep),
            "reason": reason,
            "reference": reference,
        },
    )
    return enrollment


def _taken_back(
    registered: list[TermRegistration], *, after: TermRegistration | None
) -> list[tuple[TermRegistration, str]]:
    """The past terms a correction of the current semester cancelled, in order from the
    one after `after`, each with the decision it had before: what a later correction
    may give back. A term cancelled any other way is not among them, and ends the run.
    """
    cancelled = sorted(
        (
            row
            for row in registered
            if row.academic_decision == TermRegistration.Academic.CANCELLED
            and (after is None or _place(row) > _place(after))
        ),
        key=_place,
    )
    last = {
        row.registration_id: row
        for row in RegistrationCorrection.objects.filter(registration__in=cancelled).order_by(
            "corrected_at", "pk"
        )
    }
    found = []
    for row in cancelled:
        correction = last.get(row.pk)
        if (
            correction is None
            or correction.outcome != RegistrationCorrection.Outcome.HISTORY
            or correction.to_academic_decision != TermRegistration.Academic.CANCELLED
        ):
            break
        found.append((row, correction.from_academic_decision))
    return found


# What a correction may decide. An academic suspension is written on the same kind of
# document, by its own command, which cancels the registration and moves what was paid.
CORRECTIONS: tuple[str, ...] = (
    RegistrationCorrection.Outcome.APPROVED,
    RegistrationCorrection.Outcome.REPEAT,
)


@transaction.atomic
def correct_registration(
    *, actor: User, registration_id: int, outcome: str, reason: str, reference: str
) -> TermRegistration:
    """Correct a student's latest registration on the academic review that came after it.

    It is measured on the registration before it. Approved: the move stands,
    to the semester after that one (or that one again if it was frozen), as a
    regular registration whose review is done. Repeat: the student repeats
    that one's level from its first semester, in the same term, which is
    therefore a first term of a year.

    A term's charges do not depend on its semester, so no money moves: what was
    raised, a permit issued for it, and a receipt that paid it all stay as they
    are. The registration keeps its one row for the term; what it was is kept
    in a correction row that is never changed or removed.
    """
    if outcome not in CORRECTIONS:
        raise InvalidInput("OUTCOME_UNKNOWN", "اختر اعتماد الترحيل أو إعادة المستوى.")
    reason = " ".join(reason.split())
    reference = " ".join(reference.split())
    if not reason:
        raise InvalidInput("REASON_REQUIRED", "اكتب سبب تصحيح القيد.")
    if not reference:
        raise InvalidInput("REFERENCE_REQUIRED", "اكتب مرجع الكشف الذي صدر به القرار.")
    writable = enrollments_to_write(actor)
    found = (
        TermRegistration.objects.filter(pk=registration_id, enrollment__in=writable)
        .values_list("term__year_id", "enrollment_id")
        .first()
    )
    if found is None:
        raise InvalidState("REGISTRATION_NOT_FOUND", "القيد غير موجود أو خارج أقسامك.")
    # Locks in the order of a registration: the year, then the enrollment.
    year = _lock_open_year(found[0])
    enrollment = (
        Enrollment.objects.select_for_update(of=("self",))
        .select_related("student", "program")
        .get(pk=found[1])
    )
    registered = list(
        TermRegistration.objects.filter(enrollment=enrollment).select_related("term__year")
    )
    registration = next(row for row in registered if row.pk == registration_id)
    if registration.academic_decision == TermRegistration.Academic.CANCELLED:
        raise InvalidState(
            "REGISTRATION_CANCELLED",
            "أُلغي هذا القيد بالتعليق الأكاديمي، فلا يُصحَّح.",
        )
    later = [row for row in registered if _place(row) > _place(registration)]
    if later:
        raise InvalidState(
            "REGISTRATION_NOT_LATEST",
            "للطالب قيد بعد هذا القيد، فيُصحَّح الأحدث وحده.",
            latest_registration_id=max(later, key=_place).pk,
        )
    earlier = [row for row in registered if _place(row) < _place(registration)]
    if not earlier:
        raise InvalidState(
            "NOTHING_BEFORE", "لا قيد للطالب قبل هذا القيد يُقاس عليه الترحيل أو الإعادة."
        )
    before = max(earlier, key=_place)
    term = registration.term
    if outcome == RegistrationCorrection.Outcome.REPEAT:
        semester_no = before.level_no * 2 - 1
        kind = TermRegistration.Kind.REPEAT
        academic = TermRegistration.Academic.REPEAT
    else:
        frozen = (enrollment.pk, before.term_id) in frozen_terms([enrollment.pk])
        semester_no = before.semester_no if frozen else before.semester_no + 1
        kind = TermRegistration.Kind.REGULAR
        academic = TermRegistration.Academic.APPROVED
        if semester_no > enrollment.program.last_semester_no:
            raise InvalidState(
                "LAST_SEMESTER",
                f"آخر فصل في البرنامج {enrollment.program.last_semester_no}.",
                last_semester_no=enrollment.program.last_semester_no,
            )
    if (semester_no % 2 == 1) != (term.half == Term.Half.FIRST):
        raise InvalidState(
            "SEMESTER_TERM_MISMATCH",
            f"التصحيح إلى الفصل الدراسي {semester_no}، وهو لا يُدرس في "
            f"{term.get_half_display()}: "
            "الفصول الفردية في الفصل الأول من العام، والزوجية في الثاني.",
            semester_no=semester_no,
        )
    was = (
        registration.level_no,
        registration.semester_no,
        registration.kind,
        registration.academic_decision,
    )
    if (registration.semester_no, registration.kind, registration.academic_decision) == (
        semester_no,
        kind,
        academic,
    ):
        raise Conflict(
            "NOTHING_TO_CORRECT",
            f"القيد في الفصل الدراسي {semester_no} "
            f"و«{registration.get_academic_decision_display()}» من قبل، فلا تصحيح.",
            semester_no=semester_no,
            academic_decision=academic,
        )
    registration.semester_no = semester_no
    registration.level_no = (semester_no + 1) // 2
    registration.kind = kind
    registration.academic_decision = academic
    registration.save(update_fields=["semester_no", "level_no", "kind", "academic_decision"])
    correction = RegistrationCorrection.objects.create(
        registration=registration,
        outcome=outcome,
        from_level_no=was[0],
        from_semester_no=was[1],
        from_kind=was[2],
        from_academic_decision=was[3],
        to_level_no=registration.level_no,
        to_semester_no=semester_no,
        to_kind=kind,
        to_academic_decision=academic,
        reason=reason,
        reference=reference,
        corrected_by=actor,
    )
    student = enrollment.student
    record(
        actor=actor,
        action="students.registration.correct",
        summary=(
            f"صحّح قيد الطالب {student.name_ar} ({student.system_no}) في "
            f"{term.get_half_display()} من العام {year.name} من الفصل الدراسي {was[1]} "
            f"إلى {semester_no} ({correction.get_outcome_display()}) "
            f"بالمرجع «{reference}»: {reason}"
        ),
        target=registration,
        data={
            "enrollment_id": enrollment.pk,
            "term_id": term.pk,
            "correction_id": correction.pk,
            "outcome": outcome,
            "from": {
                "level_no": was[0],
                "semester_no": was[1],
                "kind": was[2],
                "academic_decision": was[3],
            },
            "to": {
                "level_no": registration.level_no,
                "semester_no": semester_no,
                "kind": kind,
                "academic_decision": academic,
            },
            "reason": reason,
            "reference": reference,
        },
    )
    return registration


def suspend_academically(*, registration: TermRegistration) -> None:
    """Write that a student was suspended academically at the end of a registration.

    Called by the promotion between years, inside its transaction, which
    records who decided it and on what list. The enrollment is locked first,
    as for a registration, so no registration is opened beside the decision.
    """
    Enrollment.objects.select_for_update(of=("self",)).get(pk=registration.enrollment_id)
    TermRegistration.objects.filter(pk=registration.pk).update(
        academic_decision=TermRegistration.Academic.SUSPENDED
    )


def decide_suspension_after_move(
    *, actor: User, enrollment: Enrollment, registration_id: int, reason: str, reference: str
) -> tuple[TermRegistration, StatusDecision]:
    """Check that a registration may be taken back by an academic suspension, and decide it.

    The registration is the student's latest, and a move between years opened
    it: the review that came after it suspends the student. The decision is
    approved at once and leaves the administrative status as it is. Called by
    the suspension command, inside its transaction, with the year and the
    enrollment locked; the command then moves the money and calls
    `cancel_registration`.
    """
    registered = list(
        TermRegistration.objects.filter(enrollment=enrollment).select_related(
            "term__year", "promoted_from"
        )
    )
    registration = next(row for row in registered if row.pk == registration_id)
    if registration.academic_decision == TermRegistration.Academic.CANCELLED:
        raise Conflict("REGISTRATION_CANCELLED", "أُلغي هذا القيد بالتعليق الأكاديمي من قبل.")
    later = [row for row in registered if _place(row) > _place(registration)]
    if later:
        raise InvalidState(
            "REGISTRATION_NOT_LATEST",
            "للطالب قيد بعد هذا القيد، فلا يُلغى بالتعليق إلا الأحدث.",
            latest_registration_id=max(later, key=_place).pk,
        )
    origin = getattr(registration, "promoted_from", None)
    if origin is None or origin.method != PromotionDecision.Method.BETWEEN_YEARS:
        raise InvalidState(
            "NOT_A_MOVE_BETWEEN_YEARS",
            "لم يفتح هذا القيدَ ترحيلٌ بين عامين. "
            "التعليق بعد الترحيل يُلغي قيداً فتحه الترحيل المباشر.",
        )
    decision = decide_at_once(
        actor=actor,
        enrollment=enrollment,
        kind=StatusDecision.Kind.ACADEMIC_SUSPENSION,
        reason=reason,
        reference=reference,
        term=registration.term,
    )
    return registration, decision


def cancel_registration(
    *, actor: User, registration: TermRegistration, reason: str, reference: str
) -> RegistrationCorrection:
    """Mark a registration a suspension took back, and the one it was moved on from.

    The one before carries the suspension, as the review-first move writes it.
    The registration stays, cancelled and regular, and what it was is kept in a
    correction row. Called by the suspension command once the term is paid
    nothing, with the enrollment locked.
    """
    origin = PromotionDecision.objects.get(target=registration)
    TermRegistration.objects.filter(pk=origin.source_id).update(
        academic_decision=TermRegistration.Academic.SUSPENDED
    )
    was = (
        registration.level_no,
        registration.semester_no,
        registration.kind,
        registration.academic_decision,
    )
    registration.kind = TermRegistration.Kind.REGULAR
    registration.academic_decision = TermRegistration.Academic.CANCELLED
    registration.save(update_fields=["kind", "academic_decision"])
    return RegistrationCorrection.objects.create(
        registration=registration,
        outcome=RegistrationCorrection.Outcome.SUSPENDED,
        from_level_no=was[0],
        from_semester_no=was[1],
        from_kind=was[2],
        from_academic_decision=was[3],
        to_level_no=registration.level_no,
        to_semester_no=registration.semester_no,
        to_kind=registration.kind,
        to_academic_decision=registration.academic_decision,
        reason=reason,
        reference=reference,
        corrected_by=actor,
    )


def set_payment_status(*, enrollment_id: int, term_id: int, status: str) -> None:
    """Write what the fees module worked out a term's payments come to.

    Called inside the collecting transaction, which holds the enrollment locked.
    A term the student is not registered in has no status to write: its charges
    were raised in advance with the first term's registration.
    """
    if status not in TermRegistration.Payment.values:
        raise ValueError(f"Unknown payment status: {status}")
    TermRegistration.objects.filter(enrollment_id=enrollment_id, term_id=term_id).update(
        payment_status=status
    )


# Status decisions.

# What an approved decision makes of the enrollment.
_STATUS_AFTER = {
    StatusDecision.Kind.FREEZE: Enrollment.Admin.FROZEN,
    StatusDecision.Kind.UNFREEZE: Enrollment.Admin.ACTIVE,
    StatusDecision.Kind.WITHDRAWAL: Enrollment.Admin.WITHDRAWN,
    StatusDecision.Kind.RETURN: Enrollment.Admin.ACTIVE,
    StatusDecision.Kind.GRADUATION: Enrollment.Admin.GRADUATED,
    StatusDecision.Kind.SUSPENSION: Enrollment.Admin.FINANCIALLY_SUSPENDED,
    StatusDecision.Kind.UNSUSPEND: Enrollment.Admin.ACTIVE,
    StatusDecision.Kind.TRANSFER: Enrollment.Admin.TRANSFERRED,
}


def frozen_terms(enrollment_ids: Iterable[int]) -> set[tuple[int, int]]:
    """The (enrollment, term) pairs a student froze, by an approved freeze.

    A frozen term was not studied through: the student comes back to its
    semester, and no promotion moves them on from it.
    """
    return set(
        StatusDecision.objects.filter(
            enrollment_id__in=list(enrollment_ids),
            kind=StatusDecision.Kind.FREEZE,
            state=StatusDecision.State.APPROVED,
        ).values_list("enrollment_id", "term_id")
    )


def awaiting_payment(enrollment_ids: Iterable[int]) -> dict[int, StatusDecision]:
    """The request still waiting for payment of each enrollment that has one."""
    return {
        decision.enrollment_id: decision
        for decision in StatusDecision.objects.filter(
            enrollment_id__in=list(enrollment_ids), state=StatusDecision.State.AWAITING_PAYMENT
        )
    }


def pending_decision(enrollment: Enrollment) -> StatusDecision | None:
    """The request of an enrollment still waiting for payment, if any."""
    return StatusDecision.objects.filter(
        enrollment=enrollment, state=StatusDecision.State.AWAITING_PAYMENT
    ).first()


def request_decision(
    *,
    actor: User,
    enrollment: Enrollment,
    kind: str,
    reason: str,
    cause: str = "",
    term: Term | None = None,
    timing: str = "",
    reference: str = "",
) -> StatusDecision:
    """Write a request that waits for its permit to be collected.

    Called by the command that issues the permit, inside its transaction and
    with the enrollment locked.
    """
    return StatusDecision.objects.create(
        enrollment=enrollment,
        kind=kind,
        cause=cause,
        state=StatusDecision.State.AWAITING_PAYMENT,
        term=term,
        timing=timing,
        reason=reason,
        reference=reference,
        requested_by=actor,
    )


def decide_at_once(
    *,
    actor: User,
    enrollment: Enrollment,
    kind: str,
    reason: str,
    reference: str,
    cause: str = "",
    term: Term | None = None,
    timing: str = "",
) -> StatusDecision:
    """Write a decision that needs no payment, approved now, and apply it.

    A freeze with nothing left to pay is one: it keeps its term and timing.
    Called with the enrollment locked, inside the command's transaction.
    """
    now = timezone.now()
    decision = StatusDecision.objects.create(
        enrollment=enrollment,
        kind=kind,
        cause=cause,
        state=StatusDecision.State.APPROVED,
        term=term,
        timing=timing,
        reason=reason,
        reference=reference,
        requested_by=actor,
        requested_at=now,
        approved_at=now,
    )
    _apply(decision, enrollment)
    return decision


def approve_decision(decision_id: int) -> StatusDecision:
    """Approve a request once its permit is collected, and apply it to the enrollment.

    Called inside the collecting transaction, which holds the enrollment locked.
    """
    decision = StatusDecision.objects.select_for_update().get(pk=decision_id)
    if decision.state != StatusDecision.State.AWAITING_PAYMENT:
        raise InvalidState(
            "DECISION_NOT_PENDING",
            f"الطلب {decision.get_state_display()}، ولا يُعتمد.",
            state=decision.state,
        )
    decision.state = StatusDecision.State.APPROVED
    decision.approved_at = timezone.now()
    decision.save(update_fields=["state", "approved_at"])
    _apply(decision, Enrollment.objects.get(pk=decision.enrollment_id))
    return decision


def cancel_decision(*, actor: User, decision: StatusDecision, reason: str) -> None:
    """Cancel a request still waiting for payment. The caller holds it locked."""
    decision.state = StatusDecision.State.CANCELLED
    decision.cancelled_by = actor
    decision.cancelled_at = timezone.now()
    decision.cancel_reason = reason
    decision.save(update_fields=["state", "cancelled_by", "cancelled_at", "cancel_reason"])


def _apply(decision: StatusDecision, enrollment: Enrollment) -> None:
    after = _STATUS_AFTER.get(StatusDecision.Kind(decision.kind))
    # An academic suspension marks the registrations and leaves the status as it is.
    if after is None:
        return
    enrollment.admin_status = after
    enrollment.save(update_fields=["admin_status"])


@transaction.atomic
def return_from_withdrawal(
    *, actor: User, enrollment_id: int, reason: str, reference: str
) -> StatusDecision:
    """Bring a withdrawn student back on the same file, on a written reference.

    It writes no financial document, so it takes no attempt key: sent twice,
    the second arrival finds the student active and is refused.
    """
    return _bring_back(
        actor=actor,
        enrollment_id=enrollment_id,
        reason=reason,
        reference=reference,
        kind=StatusDecision.Kind.RETURN,
    )


@transaction.atomic
def unfreeze(*, actor: User, enrollment_id: int, reason: str, reference: str) -> StatusDecision:
    """Lift a student's freeze on a written reference, so the usual permits resume.

    The student comes back active; registering for a term is a step of its own.
    It writes no financial document, so it takes no attempt key: sent twice,
    the second arrival finds the student active and is refused.
    """
    return _bring_back(
        actor=actor,
        enrollment_id=enrollment_id,
        reason=reason,
        reference=reference,
        kind=StatusDecision.Kind.UNFREEZE,
    )


@transaction.atomic
def unsuspend(*, actor: User, enrollment_id: int, reason: str, reference: str) -> StatusDecision:
    """Lift a student's financial suspension on a written reference.

    The registrar decides what becomes of a suspended student (plan §3): this
    brings them back active, and what they owe stays owed. It writes no
    financial document, so it takes no attempt key: sent twice, the second
    arrival finds the student active and is refused.
    """
    return _bring_back(
        actor=actor,
        enrollment_id=enrollment_id,
        reason=reason,
        reference=reference,
        kind=StatusDecision.Kind.UNSUSPEND,
    )


def suspend_for_nonpayment(
    *, actor: User, enrollment_ids: Iterable[int], term: Term, reference: str
) -> list[StatusDecision]:
    """Suspend financially the students a year's close found owing it all.

    Called by the close, inside its transaction, with the year locked. Each
    enrollment is locked in turn and read again: one that stopped being active
    meanwhile, or has a request waiting, is left as it is.
    """
    year = term.year
    reason = f"استحق فصلا العام {year.name} ولم يُسدَّد من رسومه شيء حتى إقفاله."
    decisions = []
    for enrollment in (
        Enrollment.objects.select_for_update(of=("self",))
        .select_related("student")
        .filter(pk__in=list(enrollment_ids))
        .order_by("pk")
    ):
        if enrollment.admin_status != Enrollment.Admin.ACTIVE or pending_decision(enrollment):
            continue
        decision = decide_at_once(
            actor=actor,
            enrollment=enrollment,
            kind=StatusDecision.Kind.SUSPENSION,
            reason=reason,
            reference=reference,
            term=term,
        )
        student = enrollment.student
        record(
            actor=actor,
            action="students.suspend",
            summary=(
                f"أوقف الطالب {student.name_ar} ({student.system_no}) مالياً عند إقفال "
                f"العام {year.name}: {reason} (المرجع {reference})"
            ),
            target=decision,
            data={"enrollment_id": enrollment.pk, "term_id": term.pk, "reference": reference},
        )
        decisions.append(decision)
    return decisions


@transaction.atomic
def graduate(*, actor: User, enrollment_id: int, reason: str, reference: str) -> StatusDecision:
    """Document a student's graduation on an approved academic reference.

    The student is active and registered last in the last semester of the
    program. Graduation stops what comes after: no promotion, no new term and
    so no new charges, no batch permit. It lifts nothing: what the graduate
    owes stays owed, and is paid on an individual permit. It writes no
    financial document, so it takes no attempt key: sent twice, the second
    arrival finds the student graduated and is refused.
    """
    writable = enrollments_to_write(actor)
    reason = " ".join(reason.split())
    reference = " ".join(reference.split())
    if not reason:
        raise InvalidInput("REASON_REQUIRED", "اكتب سبب التخرج.")
    if not reference:
        raise InvalidInput("REFERENCE_REQUIRED", "اكتب مرجع قرار التخرج الأكاديمي المعتمد.")
    try:
        enrollment = (
            writable.select_for_update(of=("self",))
            .select_related("student", "program")
            .get(pk=enrollment_id)
        )
    except Enrollment.DoesNotExist:
        raise InvalidState("ENROLLMENT_NOT_FOUND", "الالتحاق غير موجود أو خارج أقسامك.") from None
    if enrollment.admin_status != Enrollment.Admin.ACTIVE:
        raise InvalidState(
            "ENROLLMENT_NOT_ACTIVE",
            f"حالة الطالب «{enrollment.get_admin_status_display()}»، والتخرج للطالب النشط.",
            admin_status=enrollment.admin_status,
        )
    pending = pending_decision(enrollment)
    if pending is not None:
        raise Conflict(
            "DECISION_PENDING",
            f"للطالب طلب {pending.get_kind_display()} بانتظار السداد. يُبت فيه أولاً.",
            decision_id=pending.pk,
            kind=pending.kind,
        )
    last_semester = enrollment.program.last_semester_no
    latest = (
        TermRegistration.objects.studied()
        .filter(enrollment=enrollment)
        .select_related("term__year")
        .order_by("-term__year__start_year", "-term__half")
        .first()
    )
    if latest is None or latest.semester_no != last_semester:
        where = f"في الفصل {latest.semester_no}" if latest else "لا قيد له في أي فصل"
        raise InvalidState(
            "NOT_LAST_SEMESTER",
            f"التخرج من آخر فصل في البرنامج ({last_semester})، والطالب {where}.",
            last_semester_no=last_semester,
            semester_no=latest.semester_no if latest else None,
        )
    if latest.term.half == Term.Half.FIRST:
        # The first term's registration raised the second term's shares, which a
        # graduate would never study. Lifting or keeping them waits on the
        # college's policy on program length; no program ends on an odd semester now.
        raise InvalidState(
            "FIRST_TERM_GRADUATION",
            "آخر قيد للطالب في الفصل الأول، وقد فُرضت معه رسوم الفصل الثاني. "
            "التخرج من الفصل الأول ينتظر قرار الكلية في مدة البرامج.",
            term_id=latest.term_id,
        )
    decision = decide_at_once(
        actor=actor,
        enrollment=enrollment,
        kind=StatusDecision.Kind.GRADUATION,
        reason=reason,
        reference=reference,
        term=latest.term,
    )
    student = enrollment.student
    record(
        actor=actor,
        action="students.graduate",
        summary=(
            f"وثّق تخرج الطالب {student.name_ar} ({student.system_no}) في "
            f"{latest.term.get_half_display()} من العام {latest.term.year.name}: {reason} "
            f"(المرجع {reference})"
        ),
        target=decision,
        data={
            "enrollment_id": enrollment.pk,
            "term_id": latest.term_id,
            "reason": reason,
            "reference": reference,
        },
    )
    return decision


_BACK_FROM = {
    StatusDecision.Kind.RETURN: (
        Enrollment.Admin.WITHDRAWN,
        "NOT_WITHDRAWN",
        "والعودة لمن انسحب",
        "العودة",
        "students.return",
        "بعد انسحابه",
    ),
    StatusDecision.Kind.UNFREEZE: (
        Enrollment.Admin.FROZEN,
        "NOT_FROZEN",
        "وفك التجميد لمن جُمِّد",
        "فك التجميد",
        "students.unfreeze",
        "من التجميد",
    ),
    StatusDecision.Kind.UNSUSPEND: (
        Enrollment.Admin.FINANCIALLY_SUSPENDED,
        "NOT_SUSPENDED",
        "ورفع الإيقاف المالي لمن أُوقف",
        "رفع الإيقاف المالي",
        "students.unsuspend",
        "من الإيقاف المالي",
    ),
}


def _bring_back(
    *, actor: User, enrollment_id: int, reason: str, reference: str, kind: str
) -> StatusDecision:
    """Make a withdrawn or frozen student active again, by a decision approved at once."""
    status, code, only_for, what, action, from_where = _BACK_FROM[StatusDecision.Kind(kind)]
    writable = enrollments_to_write(actor)
    reason = " ".join(reason.split())
    reference = " ".join(reference.split())
    if not reason:
        raise InvalidInput("REASON_REQUIRED", f"اكتب سبب {what}.")
    if not reference:
        raise InvalidInput("REFERENCE_REQUIRED", f"اكتب مرجع قرار {what}.")
    try:
        enrollment = (
            writable.select_for_update(of=("self",)).select_related("student").get(pk=enrollment_id)
        )
    except Enrollment.DoesNotExist:
        raise InvalidState("ENROLLMENT_NOT_FOUND", "الالتحاق غير موجود أو خارج أقسامك.") from None
    if enrollment.admin_status != status:
        raise InvalidState(
            code,
            f"حالة الطالب «{enrollment.get_admin_status_display()}»، {only_for}.",
            admin_status=enrollment.admin_status,
        )
    decision = decide_at_once(
        actor=actor, enrollment=enrollment, kind=kind, reason=reason, reference=reference
    )
    student = enrollment.student
    record(
        actor=actor,
        action=action,
        summary=(
            f"أعاد الطالب {student.name_ar} ({student.system_no}) {from_where}: {reason} "
            f"(المرجع {reference})"
        ),
        target=decision,
        data={"enrollment_id": enrollment.pk, "reason": reason, "reference": reference},
    )
    return decision


# External examinees.


def examinees_in(year_id: int) -> set[int]:
    """The enrollments whose external examinee status stands in a year."""
    return set(
        ExternalExaminee.objects.filter(year_id=year_id, ends_on__isnull=True).values_list(
            "enrollment_id", flat=True
        )
    )


def _lock_open_year(year_id: int) -> AcademicYear:
    year = AcademicYear.objects.select_for_update().filter(pk=year_id).first()
    if year is None:
        raise InvalidState("YEAR_NOT_FOUND", "العام غير موجود.")
    if not year.is_open:
        raise InvalidState(
            "YEAR_CLOSED", f"العام {year.name} مغلق ولا يقبل هذا التعديل.", status=year.status
        )
    return year


@transaction.atomic
def mark_external_examinee(
    *, actor: User, enrollment_id: int, year_id: int, reason: str, reference: str
) -> ExternalExaminee:
    """Record that an active student sits an open year's exams without studying its terms.

    The student is registered in none of the year's terms, and is not registered
    in them while the status stands: the year raises no tuition or registration
    fee for them, the batch reaches them in none of its terms, and no promotion
    moves them into it. It writes no financial document, so it takes no attempt
    key: sent twice, the second finds the year recorded and is refused.
    """
    writable = enrollments_to_write(actor)
    reason = " ".join(reason.split())
    reference = " ".join(reference.split())
    if not reason:
        raise InvalidInput("REASON_REQUIRED", "اكتب سبب صفة الممتحن من الخارج.")
    if not reference:
        raise InvalidInput("REFERENCE_REQUIRED", "اكتب مرجع صفة الممتحن من الخارج.")
    # Locks are taken in one order everywhere: the year, then the enrollment.
    year = _lock_open_year(year_id)
    try:
        enrollment = (
            writable.select_for_update(of=("self",))
            .select_related("student", "study_start_year")
            .get(pk=enrollment_id)
        )
    except Enrollment.DoesNotExist:
        raise InvalidState("ENROLLMENT_NOT_FOUND", "الالتحاق غير موجود أو خارج أقسامك.") from None
    if enrollment.admin_status != Enrollment.Admin.ACTIVE:
        raise InvalidState(
            "ENROLLMENT_NOT_ACTIVE",
            f"حالة الطالب «{enrollment.get_admin_status_display()}»، "
            "وصفة الممتحن من الخارج للطالب النشط.",
            admin_status=enrollment.admin_status,
        )
    pending = pending_decision(enrollment)
    if pending is not None:
        raise Conflict(
            "DECISION_PENDING",
            f"للطالب طلب {pending.get_kind_display()} بانتظار السداد. يُبت فيه أولاً.",
            decision_id=pending.pk,
            kind=pending.kind,
        )
    if year.start_year < enrollment.study_start_year.start_year:
        raise InvalidState(
            "YEAR_BEFORE_STUDY_START",
            f"الطالب بدأ دراسته في العام {enrollment.study_start_year.name}.",
        )
    twin = ExternalExaminee.objects.filter(enrollment=enrollment, year=year).first()
    if twin is not None:
        raise Conflict(
            "EXAMINEE_EXISTS",
            f"سُجّل الطالب ممتحناً من الخارج في العام {year.name} من قبل.",
            examinee_id=twin.pk,
        )
    if TermRegistration.objects.filter(enrollment=enrollment, term__year=year).exists():
        raise InvalidState(
            "REGISTERED_IN_YEAR",
            f"الطالب مقيَّد في فصل من العام {year.name}، والممتحن من الخارج لا يُقيَّد في فصوله.",
        )
    examinee = ExternalExaminee.objects.create(
        enrollment=enrollment, year=year, reason=reason, reference=reference, created_by=actor
    )
    student = enrollment.student
    record(
        actor=actor,
        action="students.examinee.mark",
        summary=(
            f"سجّل الطالب {student.name_ar} ({student.system_no}) ممتحناً من الخارج في العام "
            f"{year.name}: {reason} (المرجع {reference})"
        ),
        target=examinee,
        data={
            "enrollment_id": enrollment.pk,
            "year_id": year.pk,
            "reason": reason,
            "reference": reference,
        },
    )
    return examinee


@transaction.atomic
def end_external_examinee(*, actor: User, examinee_id: int, reason: str) -> ExternalExaminee:
    """End a standing external examinee status before its year closes, on a reason.

    The row stays, with when, why and by whom it ended. From then on the student
    may be registered in the year's terms again.
    """
    writable = enrollments_to_write(actor)
    reason = " ".join(reason.split())
    if not reason:
        raise InvalidInput("REASON_REQUIRED", "اكتب سبب إنهاء صفة الممتحن من الخارج.")
    found = (
        ExternalExaminee.objects.filter(pk=examinee_id, enrollment__in=writable)
        .values_list("year_id", "enrollment_id")
        .first()
    )
    if found is None:
        raise InvalidState("EXAMINEE_NOT_FOUND", "الصفة غير موجودة أو خارج أقسامك.")
    year = _lock_open_year(found[0])
    enrollment = (
        Enrollment.objects.select_for_update(of=("self",))
        .select_related("student")
        .get(pk=found[1])
    )
    examinee = ExternalExaminee.objects.select_for_update().get(pk=examinee_id)
    if examinee.ends_on is not None:
        raise Conflict(
            "EXAMINEE_ENDED",
            f"انتهت صفة الممتحن من الخارج في {examinee.ends_on.isoformat()}.",
            ends_on=examinee.ends_on.isoformat(),
        )
    examinee.ends_on = timezone.localdate()
    examinee.end_reason = reason
    examinee.ended_by = actor
    examinee.save(update_fields=["ends_on", "end_reason", "ended_by"])
    student = enrollment.student
    record(
        actor=actor,
        action="students.examinee.end",
        summary=(
            f"أنهى صفة الممتحن من الخارج للطالب {student.name_ar} ({student.system_no}) "
            f"في العام {year.name}: {reason}"
        ),
        target=examinee,
        data={"enrollment_id": enrollment.pk, "year_id": year.pk, "reason": reason},
    )
    return examinee


def end_examinees_at_close(*, actor: User, year: AcademicYear, reference: str) -> list[int]:
    """End every standing external examinee status of a year as it closes.

    Called by the year's close, inside its transaction and under its lock on
    the year, which records the close and these ends together.
    """
    standing = ExternalExaminee.objects.select_for_update().filter(year=year, ends_on__isnull=True)
    ended = sorted(standing.values_list("pk", flat=True))
    standing.update(
        ends_on=timezone.localdate(),
        end_reason=f"أُقفل العام {year.name} بالمرجع {reference}",
        ended_by=actor,
    )
    return ended


# An internal transfer: the same student moves to another program.

_REFERENCE_LENGTH = 80


def open_transfer(
    *,
    actor: User,
    enrollment: Enrollment,
    program_id: int,
    registration: TermRegistration,
    reason: str,
    reference: str,
    tuition_annual: Decimal | None = None,
) -> tuple[Enrollment, StatusDecision]:
    """End an enrollment as transferred, and enroll the student in another program.

    The new enrollment keeps the student's cohort, study start and currency,
    takes the annual tuition the registrar types for the new program (the new
    program's tariff for that cohort when none is sent, 2026-12-10), and enters
    at the level the student studies in the term. Called by the transfer command, inside its
    transaction, with the year and the old enrollment locked; the command
    registers the new enrollment in the term and moves the money.
    """
    scope = policy.student_files_scope(actor, write=True)
    if tuition_annual is not None:
        _check_tuition(tuition_annual)
    try:
        program = _programs_within(scope).select_related("department").get(pk=program_id)
    except Program.DoesNotExist:
        raise InvalidState("PROGRAM_NOT_FOUND", "البرنامج غير موجود أو خارج أقسامك.") from None
    if program.pk == enrollment.program_id:
        raise InvalidInput("SAME_PROGRAM", "الطالب في هذا البرنامج نفسه.")
    if not program.is_active or not program.department.is_active:
        raise InvalidState("PROGRAM_INACTIVE", "البرنامج أو قسمه غير نشط. اختر برنامجاً نشطاً.")
    if registration.semester_no > program.last_semester_no:
        raise InvalidState(
            "SEMESTER_OUT_OF_RANGE",
            f"الطالب في الفصل الدراسي {registration.semester_no}، "
            f"وفصول «{program.name}» حتى {program.last_semester_no}.",
            last_semester_no=program.last_semester_no,
        )
    tariff = ProgramTariff.objects.filter(
        program=program, cohort_year_id=enrollment.admission_year_id, currency=enrollment.currency
    ).first()
    if tuition_annual is None:
        if tariff is None:
            raise InvalidInput(
                "TUITION_REQUIRED",
                f"اكتب الرسوم الدراسية السنوية للطالب في «{program.name}»: لا تعرفة له "
                f"لدفعة {enrollment.admission_year.name} بعملة الطالب تُؤخذ منها.",
                program_id=program.pk,
                cohort_year_id=enrollment.admission_year_id,
            )
        tuition_annual = tariff.annual_amount
    held = Enrollment.objects.filter(
        student_id=enrollment.student_id,
        program=program,
        admission_year_id=enrollment.admission_year_id,
    ).first()
    if held is not None:
        raise Conflict(
            "ENROLLMENT_EXISTS",
            f"للطالب التحاق في «{program.name}» لدفعته من قبل.",
            enrollment_id=held.pk,
        )

    decision = decide_at_once(
        actor=actor,
        enrollment=enrollment,
        kind=StatusDecision.Kind.TRANSFER,
        reason=reason,
        reference=reference,
        term=registration.term,
    )
    old_program = enrollment.program.name
    moved = Enrollment.objects.create(
        student_id=enrollment.student_id,
        program=program,
        admission_year_id=enrollment.admission_year_id,
        study_start_year_id=enrollment.study_start_year_id,
        admission_path=Enrollment.Path.TRANSFER,
        prior_qualification=f"تحويل داخلي من «{old_program}»"[:150],
        entry_level_no=registration.level_no,
        entry_decision_reference=reference,
        currency_id=enrollment.currency_id,
        tuition_annual_base=tuition_annual,
        tuition_annual_net=tuition_annual,
        docs_status=enrollment.docs_status,
        docs_note=enrollment.docs_note,
        transferred_from=enrollment,
        created_by=actor,
    )
    return moved, decision
