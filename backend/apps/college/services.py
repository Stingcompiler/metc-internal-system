"""Commands of the chief registrar on the college directory and the fee guide.

Each command checks the role as it stands in the database now, checks state
while holding a row lock, writes the change with its audit row in one
transaction, and either completes or raises a DomainError.

None of these creates a financial document, so none takes an attempt key:
sending one twice either changes nothing or is refused as a clean conflict.
"""

import re
from collections.abc import Mapping
from datetime import date
from decimal import Decimal
from typing import Any

from django.db import IntegrityError, transaction
from django.db.models import Count, QuerySet
from django.utils import timezone

from apps.access import policy
from apps.access.models import Role
from apps.audit.services import record
from apps.college.models import (
    CHARGING_CURRENCIES,
    AcademicYear,
    CertificateKind,
    Department,
    FeeRate,
    FeeType,
    Program,
    ProgramTariff,
    Term,
)
from apps.identity.models import User
from apps.kernel.errors import Conflict, InvalidInput, InvalidState
from apps.kernel.letters import by_name

Amounts = Mapping[str, Decimal]

_CENT = Decimal("0.01")
_LARGEST = Decimal("9999999999999999.99")
_FIRST_YEAR, _LAST_YEAR = 2000, 2100


def _require_chief_registrar(actor: User) -> None:
    policy.require_role(actor, Role.CHIEF_REGISTRAR)


def _both_currencies(amounts: Amounts, *, what: str) -> dict[str, Decimal]:
    """The amount in each charging currency: both present, positive, to the cent."""
    if set(amounts) != set(CHARGING_CURRENCIES):
        raise InvalidInput(
            "BOTH_CURRENCIES_REQUIRED",
            f"أدخل {what} بقيمتين: بالجنيه (SDG) وبالدولار (USD).",
            currencies=list(CHARGING_CURRENCIES),
        )
    checked: dict[str, Decimal] = {}
    for currency in CHARGING_CURRENCIES:
        amount = amounts[currency]
        if not amount.is_finite() or amount <= 0 or amount > _LARGEST:
            raise InvalidInput(
                "AMOUNT_NOT_POSITIVE",
                f"{what} بعملة {currency} يجب أن تكون أكبر من صفر.",
                currency=currency,
            )
        if amount != amount.quantize(_CENT):
            raise InvalidInput(
                "AMOUNT_TOO_PRECISE",
                f"{what} بعملة {currency} تُكتب بخانتين عشريتين على الأكثر.",
                currency=currency,
            )
        checked[currency] = amount.quantize(_CENT)
    return checked


def _halves_evenly(amounts: dict[str, Decimal]) -> None:
    for currency, amount in amounts.items():
        half = (amount / 2).quantize(_CENT)
        if half * 2 != amount:
            raise InvalidInput(
                "REGISTRATION_FEE_NOT_EVEN",
                f"رسوم التسجيل بعملة {currency} تُقسم على فصلين بالتساوي، "
                "فاختر قيمة تقبل القسمة على 2 بلا كسر.",
                currency=currency,
            )


def _in_order(first_start: date | None, second_start: date | None) -> None:
    if first_start and second_start and second_start <= first_start:
        raise InvalidInput(
            "TERMS_OUT_OF_ORDER", "بداية الفصل الثاني يجب أن تكون بعد بداية الفصل الأول."
        )


def _lock_year(year_id: int) -> AcademicYear:
    try:
        return AcademicYear.objects.select_for_update().get(pk=year_id)
    except AcademicYear.DoesNotExist:
        raise InvalidState("YEAR_NOT_FOUND", "العام الدراسي غير موجود.") from None


def _require_open(year: AcademicYear) -> None:
    if not year.is_open:
        raise InvalidState(
            "YEAR_CLOSED", f"العام {year.name} مغلق ولا يقبل هذا التعديل.", status=year.status
        )


def _as_text(amounts: Mapping[str, Decimal]) -> dict[str, str]:
    return {currency: str(amount) for currency, amount in amounts.items()}


def _as_dates(days: Mapping[str, date | None]) -> dict[str, str | None]:
    return {name: day.isoformat() if day else None for name, day in days.items()}


# Departments (2026-12-10: until then only the demo seed made them, so production had none).

DEPARTMENT_NAME_LENGTH = 120
# A letter, then letters or digits: two to eight in all. It begins every student's system
# number (IT-00001), so the database refuses another shape and a change once it is in use.
DEPARTMENT_CODE = re.compile(r"[A-Z][A-Z0-9]{1,7}")


def department_directory(actor: User) -> QuerySet[Department]:
    """Every department, those in use first, with how many programs each holds. For managing."""
    _require_chief_registrar(actor)
    return Department.objects.annotate(program_count=Count("programs")).order_by(
        "-is_active", "code"
    )


def _department_code(code: str) -> str:
    code = code.strip().upper()
    if not code:
        raise InvalidInput("CODE_REQUIRED", "اكتب رمز القسم.")
    if not DEPARTMENT_CODE.fullmatch(code):
        raise InvalidInput(
            "CODE_SHAPE",
            "رمز القسم من حرفين إلى ثمانية بالإنجليزية، يبدأ بحرف، مثل IT.",
        )
    return code


def _department_name(name: str) -> str:
    name = " ".join(name.split())
    if not name:
        raise InvalidInput("NAME_REQUIRED", "اكتب اسم القسم.")
    if len(name) > DEPARTMENT_NAME_LENGTH:
        raise InvalidInput(
            "NAME_TOO_LONG",
            f"اسم القسم {DEPARTMENT_NAME_LENGTH} حرفاً على الأكثر.",
            limit=DEPARTMENT_NAME_LENGTH,
        )
    return name


def _refuse_department_twin(
    *, code: str | None = None, name: str | None = None, other_than: int | None = None
) -> None:
    others = Department.objects.all()
    if other_than is not None:
        others = others.exclude(pk=other_than)
    if code is not None:
        twin = others.filter(code=code).first()
        if twin is not None:
            raise Conflict(
                "DEPARTMENT_CODE_EXISTS",
                f"الرمز {code} لقسم «{twin.name}» من قبل.",
                department_id=twin.pk,
            )
    if name is not None:
        twin = others.filter(name__iexact=name).first()
        if twin is not None:
            raise Conflict(
                "DEPARTMENT_EXISTS",
                f"قسم «{twin.name}» موجود من قبل.",
                department_id=twin.pk,
            )


def _save_department(department: Department) -> None:
    """Writes the row; a twin written beside it between the check and here is refused too."""
    try:
        with transaction.atomic():
            department.save()
    except IntegrityError:
        _refuse_department_twin(
            code=department.code, name=department.name, other_than=department.pk
        )
        raise


@transaction.atomic
def add_department(*, actor: User, code: str, name: str) -> Department:
    _require_chief_registrar(actor)
    code = _department_code(code)
    name = _department_name(name)
    _refuse_department_twin(code=code, name=name)
    department = Department(code=code, name=name)
    _save_department(department)
    record(
        actor=actor,
        action="college.department.add",
        summary=f"أضاف قسم «{name}» برمز {code}",
        target=department,
        data={"code": code, "name": name},
    )
    return department


@transaction.atomic
def change_department(
    *,
    actor: User,
    department_id: int,
    code: str | None = None,
    name: str | None = None,
    is_active: bool | None = None,
) -> Department:
    """Renames a department, corrects its code while no program uses it, or stops it and back.

    A stopped department takes no new programs and no new students; what it holds stays.
    """
    _require_chief_registrar(actor)
    department = Department.objects.select_for_update().filter(pk=department_id).first()
    if department is None:
        raise InvalidState("DEPARTMENT_NOT_FOUND", "القسم غير موجود.")
    if code is None and name is None and is_active is None:
        raise InvalidInput("NOTHING_TO_CHANGE", "اكتب الاسم أو الرمز الجديد أو غيّر حالة القسم.")
    before = _department_fields(department)
    if code is not None:
        code = _department_code(code)
        if code != department.code and department.programs.exists():
            raise InvalidState(
                "DEPARTMENT_CODE_IN_USE",
                f"رمز القسم {department.code} في برامجه وأرقام طلابه، "
                "فلا يتغير بعد أن أُضيف إليه برنامج.",
            )
        _refuse_department_twin(code=code, other_than=department.pk)
        department.code = code
    if name is not None:
        name = _department_name(name)
        _refuse_department_twin(name=name, other_than=department.pk)
        department.name = name
    if is_active is not None:
        department.is_active = is_active
    after = _department_fields(department)
    if after == before:
        return department
    _save_department(department)
    record(
        actor=actor,
        action="college.department.change",
        summary=f"غيّر قسم «{before['name']}»",
        target=department,
        data={"before": before, "after": after},
    )
    return department


def _department_fields(department: Department) -> dict[str, Any]:
    return {"code": department.code, "name": department.name, "is_active": department.is_active}


# Programs.


@transaction.atomic
def create_program(
    *, actor: User, department_id: int, name: str, degree_level: str, last_semester_no: int
) -> Program:
    _require_chief_registrar(actor)
    name = " ".join(name.split())
    if not name:
        raise InvalidInput("NAME_REQUIRED", "اكتب اسم البرنامج.")
    if degree_level not in Program.Degree.values:
        raise InvalidInput(
            "UNKNOWN_DEGREE", "الدرجة العلمية غير معروفة.", degree_level=degree_level
        )
    if not 1 <= last_semester_no <= 10:
        raise InvalidInput("LAST_SEMESTER_OUT_OF_RANGE", "آخر فصل معتمد يكون من 1 إلى 10.")
    try:
        department = Department.objects.select_for_update().get(pk=department_id)
    except Department.DoesNotExist:
        raise InvalidState("DEPARTMENT_NOT_FOUND", "القسم غير موجود.") from None
    if not department.is_active:
        raise InvalidState("DEPARTMENT_INACTIVE", "القسم غير نشط. اختر قسماً نشطاً.")

    # The lock on the department makes this check and the insert one step.
    twin = Program.objects.filter(
        department=department, name=name, degree_level=degree_level
    ).first()
    if twin is not None:
        raise Conflict(
            "PROGRAM_EXISTS",
            "في هذا القسم برنامج بالاسم والدرجة نفسيهما.",
            program_id=twin.pk,
        )
    program = Program.objects.create(
        department=department,
        name=name,
        degree_level=degree_level,
        last_semester_no=last_semester_no,
    )
    record(
        actor=actor,
        action="college.program.create",
        summary=f"أضاف البرنامج «{program.name}» إلى قسم {department.name}",
        target=program,
        data={
            "department": department.code,
            "degree_level": degree_level,
            "last_semester_no": last_semester_no,
        },
    )
    return program


@transaction.atomic
def set_tariff(
    *, actor: User, program_id: int, cohort_year_id: int, amounts: Amounts
) -> list[ProgramTariff]:
    """The annual tuition of a program for students admitted in one year, in both currencies.

    Setting it again replaces the values for students admitted from now on.
    Students already enrolled keep the amount copied into their enrollment.
    """
    _require_chief_registrar(actor)
    values = _both_currencies(amounts, what="رسوم الدراسة السنوية")
    try:
        program = Program.objects.select_for_update().get(pk=program_id)
    except Program.DoesNotExist:
        raise InvalidState("PROGRAM_NOT_FOUND", "البرنامج غير موجود.") from None
    if not program.is_active:
        raise InvalidState("PROGRAM_INACTIVE", "البرنامج غير نشط. فعِّله من «البرامج وتعرفتها» أولاً.")
    try:
        cohort = AcademicYear.objects.get(pk=cohort_year_id)
    except AcademicYear.DoesNotExist:
        raise InvalidState("YEAR_NOT_FOUND", "العام الدراسي غير موجود.") from None

    existing = {
        tariff.currency_id: tariff
        for tariff in ProgramTariff.objects.select_for_update().filter(
            program=program, cohort_year=cohort
        )
    }
    before = {currency: tariff.annual_amount for currency, tariff in existing.items()}
    now = timezone.now()
    for currency, amount in values.items():
        tariff = existing.get(currency)
        if tariff is None:
            existing[currency] = ProgramTariff.objects.create(
                program=program,
                cohort_year=cohort,
                currency_id=currency,
                annual_amount=amount,
                set_by=actor,
                set_at=now,
            )
        elif tariff.annual_amount != amount:
            tariff.annual_amount = amount
            tariff.set_by = actor
            tariff.set_at = now
            tariff.save(update_fields=["annual_amount", "set_by", "set_at"])

    if before != values:
        record(
            actor=actor,
            action="college.tariff.set",
            summary=f"حدّد تعرفة «{program.name}» لدفعة {cohort.name}",
            target=program,
            data={
                "cohort_year": cohort.name,
                "before": _as_text(before),
                "after": _as_text(values),
            },
        )
    return [existing[currency] for currency in CHARGING_CURRENCIES]


# Years and terms.


@transaction.atomic
def open_year(
    *,
    actor: User,
    start_year: int,
    registration_fee: Amounts,
    first_term_start: date | None = None,
    second_term_start: date | None = None,
) -> AcademicYear:
    """Open a year for every department, with its two terms and its registration fee."""
    _require_chief_registrar(actor)
    if not _FIRST_YEAR <= start_year <= _LAST_YEAR:
        raise InvalidInput(
            "YEAR_OUT_OF_RANGE", f"سنة البداية تكون بين {_FIRST_YEAR} و{_LAST_YEAR}."
        )
    fee = _both_currencies(registration_fee, what="رسوم التسجيل السنوية")
    _halves_evenly(fee)
    _in_order(first_term_start, second_term_start)

    try:
        # A savepoint: when the year already exists the refusal must leave the
        # transaction usable.
        with transaction.atomic():
            year = AcademicYear.objects.create(start_year=start_year, opened_by=actor)
    except IntegrityError:
        existing = AcademicYear.objects.get(start_year=start_year)
        raise Conflict(
            "YEAR_EXISTS",
            f"العام {existing.name} موجود من قبل.",
            year_id=existing.pk,
            status=existing.status,
        ) from None

    Term.objects.create(year=year, half=Term.Half.FIRST, actual_start=first_term_start)
    Term.objects.create(year=year, half=Term.Half.SECOND, actual_start=second_term_start)
    today = timezone.localdate()
    for currency, amount in fee.items():
        FeeRate.objects.create(
            fee_type=FeeType.REGISTRATION,
            year=year,
            currency_id=currency,
            amount=amount,
            effective_from=today,
            set_by=actor,
        )
    record(
        actor=actor,
        action="college.year.open",
        summary=f"فتح العام الدراسي {year.name}",
        target=year,
        data={
            "registration_fee": _as_text(fee),
            "first_term_start": first_term_start.isoformat() if first_term_start else None,
            "second_term_start": second_term_start.isoformat() if second_term_start else None,
        },
    )
    return year


CLOSE_REFERENCE_LENGTH = 120
NOT_STUDIED_REASON_LENGTH = 300


@transaction.atomic
def record_year_not_studied(
    *, actor: User, start_year: int, reason: str, reference: str
) -> AcademicYear:
    """Record a year in which the college did not study: closed from the start, with its two
    terms, and why. No student is registered in it and none counts its terms.

    It stands for a stop of the whole college, such as the years the war closed it, so
    that the years before and after follow one another with nothing missing between them.
    It comes before the open years: a year still ahead is opened when it comes. Sent twice,
    the second is told the year exists.
    """
    _require_chief_registrar(actor)
    if not _FIRST_YEAR <= start_year <= _LAST_YEAR:
        raise InvalidInput(
            "YEAR_OUT_OF_RANGE", f"سنة البداية تكون بين {_FIRST_YEAR} و{_LAST_YEAR}."
        )
    reason = " ".join(reason.split())
    reference = " ".join(reference.split())
    if not reason:
        raise InvalidInput("REASON_REQUIRED", "اكتب سبب توقف الدراسة في هذا العام.")
    if len(reason) > NOT_STUDIED_REASON_LENGTH:
        raise InvalidInput("REASON_TOO_LONG", f"السبب {NOT_STUDIED_REASON_LENGTH} حرفاً على الأكثر.")
    if not reference:
        raise InvalidInput("REFERENCE_REQUIRED", "اكتب مرجع القرار الذي سجّل توقف الدراسة.")
    if len(reference) > CLOSE_REFERENCE_LENGTH:
        raise InvalidInput(
            "REFERENCE_TOO_LONG", f"المرجع {CLOSE_REFERENCE_LENGTH} حرفاً على الأكثر."
        )
    # Locked, so no year is opened before this one while it is written.
    opened = (
        AcademicYear.objects.select_for_update()
        .filter(status=AcademicYear.Status.OPEN, start_year__lt=start_year)
        .order_by("start_year")
        .first()
    )
    if opened is not None:
        raise InvalidState(
            "OPEN_YEAR_BEFORE",
            f"العام {opened.name} مفتوح قبله. العام الذي لم يُدرس يسبق الأعوام المفتوحة.",
            open_year_id=opened.pk,
        )
    now = timezone.now()
    try:
        with transaction.atomic():
            year = AcademicYear.objects.create(
                start_year=start_year,
                status=AcademicYear.Status.CLOSED,
                opened_by=actor,
                opened_at=now,
                close_reference=reference,
                closed_by=actor,
                closed_at=now,
                studied=False,
                not_studied_reason=reason,
            )
    except IntegrityError:
        existing = AcademicYear.objects.get(start_year=start_year)
        raise Conflict(
            "YEAR_EXISTS",
            f"العام {existing.name} موجود من قبل.",
            year_id=existing.pk,
            status=existing.status,
            studied=existing.studied,
        ) from None
    Term.objects.create(year=year, half=Term.Half.FIRST)
    Term.objects.create(year=year, half=Term.Half.SECOND)
    record(
        actor=actor,
        action="college.year.not_studied",
        summary=f"سجّل العام {year.name} عاماً لم يُدرس: {reason}",
        target=year,
        data={"reason": reason, "reference": reference},
    )
    return year


def mark_closed(*, actor: User, year: AcademicYear, reference: str) -> None:
    """Write that a year is closed, by whom, when, and on what reference.

    The year closes from the permits module, which checks first that nothing
    keeps it open and holds the year locked while it does (permits.close_year).
    Once closed, the year does not change again (migration 0004).
    """
    year.status = AcademicYear.Status.CLOSED
    year.close_reference = reference
    year.closed_by = actor
    year.closed_at = timezone.now()
    year.save(update_fields=["status", "close_reference", "closed_by", "closed_at"])


def _flat_fee(
    fee_type: str, year: AcademicYear, on: date | None, certificate_kind: int | None = None
) -> dict[str, Decimal]:
    day = on or timezone.localdate()
    rates = FeeRate.objects.filter(
        fee_type=fee_type,
        certificate_kind=certificate_kind,
        year=year,
        effective_from__lte=day,
    ).order_by("effective_from", "id")
    return {rate.currency_id: rate.amount for rate in rates}


def _set_flat_fee(
    *,
    actor: User,
    year: AcademicYear,
    fee_type: str,
    fee: dict[str, Decimal],
    day: date,
    action: str,
    summary: str,
    certificate_kind: CertificateKind | None = None,
) -> None:
    """Write a one-amount fee of a locked, open year from a day onward, in each currency.

    The new date may not be earlier than the latest one, so the history reads in
    order; on the same date the value is corrected in place and the audit keeps
    the old one. Sending the value already in force writes nothing.
    """
    kind = certificate_kind.pk if certificate_kind else None
    rates = FeeRate.objects.select_for_update().filter(
        fee_type=fee_type, certificate_kind=kind, year=year
    )
    latest = max((rate.effective_from for rate in rates), default=None)
    if latest is not None and day < latest:
        raise InvalidInput(
            "FEE_DATE_BEFORE_LATEST",
            f"تاريخ النفاذ لا يسبق آخر تاريخ مسجل ({latest.isoformat()}).",
            latest=latest.isoformat(),
        )
    before = _flat_fee(fee_type, year, on=day, certificate_kind=kind)
    same_day = {rate.currency_id: rate for rate in rates if rate.effective_from == day}
    for currency, amount in fee.items():
        rate = same_day.get(currency)
        if rate is None:
            FeeRate.objects.create(
                fee_type=fee_type,
                certificate_kind=certificate_kind,
                year=year,
                currency_id=currency,
                amount=amount,
                effective_from=day,
                set_by=actor,
            )
        elif rate.amount != amount:
            rate.amount = amount
            rate.set_by = actor
            rate.save(update_fields=["amount", "set_by"])

    if before != fee:
        data: dict[str, Any] = {} if kind is None else {"certificate_kind": kind}
        record(
            actor=actor,
            action=action,
            summary=f"{summary} للعام {year.name} اعتباراً من {day.isoformat()}",
            target=year,
            data={
                **data,
                "effective_from": day.isoformat(),
                "before": _as_text(before),
                "after": _as_text(fee),
            },
        )


def registration_fee(year: AcademicYear, on: date | None = None) -> dict[str, Decimal]:
    """The annual registration fee of a year in each currency, as in force on a day."""
    return _flat_fee(FeeType.REGISTRATION, year, on)


@transaction.atomic
def set_registration_fee(
    *, actor: User, year_id: int, amounts: Amounts, effective_from: date | None = None
) -> AcademicYear:
    """Change the registration fee of an open year from a day onward.

    Charges already raised keep the amount they were raised with.
    """
    _require_chief_registrar(actor)
    fee = _both_currencies(amounts, what="رسوم التسجيل السنوية")
    _halves_evenly(fee)
    year = _lock_year(year_id)
    _require_open(year)
    _set_flat_fee(
        actor=actor,
        year=year,
        fee_type=FeeType.REGISTRATION,
        fee=fee,
        day=effective_from or timezone.localdate(),
        action="college.registration_fee.set",
        summary="حدّد رسوم التسجيل",
    )
    return year


def exam_fee(year: AcademicYear, on: date | None = None) -> dict[str, Decimal]:
    """The exam fee of a year in each currency, as in force on a day. Empty: none set.

    It is what an external examinee pays to sit a term's exams.
    """
    return _flat_fee(FeeType.EXAM, year, on)


@transaction.atomic
def set_exam_fee(
    *, actor: User, year_id: int, amounts: Amounts, effective_from: date | None = None
) -> AcademicYear:
    """Set the exam fee of an open year from a day onward, in both currencies.

    Permits already issued keep the amount they were issued with.
    """
    _require_chief_registrar(actor)
    fee = _both_currencies(amounts, what="رسوم الامتحانات")
    year = _lock_year(year_id)
    _require_open(year)
    _set_flat_fee(
        actor=actor,
        year=year,
        fee_type=FeeType.EXAM,
        fee=fee,
        day=effective_from or timezone.localdate(),
        action="college.exam_fee.set",
        summary="حدّد رسوم الامتحانات",
    )
    return year


WITHDRAWAL_TIMINGS = (FeeRate.Timing.BEFORE, FeeRate.Timing.AFTER)


def withdrawal_fee(year: AcademicYear, on: date | None = None) -> dict[str, dict[str, Decimal]]:
    """The flat withdrawal fee of a year as in force on a day: before and after the cutoff.

    A timing with no amount in force is left out, so an empty result means none is set.
    """
    day = on or timezone.localdate()
    rates = FeeRate.objects.filter(
        fee_type=FeeType.WITHDRAWAL, year=year, effective_from__lte=day
    ).order_by("effective_from", "id")
    fee: dict[str, dict[str, Decimal]] = {}
    for rate in rates:
        fee.setdefault(rate.timing, {})[rate.currency_id] = rate.amount
    return {timing: fee[timing] for timing in WITHDRAWAL_TIMINGS if timing in fee}


@transaction.atomic
def set_withdrawal_fee(
    *,
    actor: User,
    year_id: int,
    before: Amounts,
    after: Amounts,
    effective_from: date | None = None,
) -> AcademicYear:
    """Set the flat withdrawal fee of an open year from a day onward, both timings at once.

    Each timing is in both currencies. As with the registration fee, the new date
    may not be earlier than the latest one, and on the same date the values are
    corrected in place while the audit keeps the old ones.
    """
    _require_chief_registrar(actor)
    values = {
        FeeRate.Timing.BEFORE: _both_currencies(before, what="رسوم الانسحاب قبل الحد الفاصل"),
        FeeRate.Timing.AFTER: _both_currencies(after, what="رسوم الانسحاب بعد الحد الفاصل"),
    }
    year = _lock_year(year_id)
    _require_open(year)
    day = effective_from or timezone.localdate()

    rates = FeeRate.objects.select_for_update().filter(fee_type=FeeType.WITHDRAWAL, year=year)
    latest = max((rate.effective_from for rate in rates), default=None)
    if latest is not None and day < latest:
        raise InvalidInput(
            "FEE_DATE_BEFORE_LATEST",
            f"تاريخ النفاذ لا يسبق آخر تاريخ مسجل ({latest.isoformat()}).",
            latest=latest.isoformat(),
        )
    previous = withdrawal_fee(year, on=day)
    same_day = {
        (rate.timing, rate.currency_id): rate for rate in rates if rate.effective_from == day
    }
    for timing, amounts in values.items():
        for currency, amount in amounts.items():
            rate = same_day.get((timing, currency))
            if rate is None:
                FeeRate.objects.create(
                    fee_type=FeeType.WITHDRAWAL,
                    timing=timing,
                    year=year,
                    currency_id=currency,
                    amount=amount,
                    effective_from=day,
                    set_by=actor,
                )
            elif rate.amount != amount:
                rate.amount = amount
                rate.set_by = actor
                rate.save(update_fields=["amount", "set_by"])

    if previous != values:
        record(
            actor=actor,
            action="college.withdrawal_fee.set",
            summary=f"حدّد رسوم الانسحاب للعام {year.name} اعتباراً من {day.isoformat()}",
            target=year,
            data={
                "effective_from": day.isoformat(),
                "before": {timing: _as_text(amounts) for timing, amounts in previous.items()},
                "after": {timing: _as_text(amounts) for timing, amounts in values.items()},
            },
        )
    return year


@transaction.atomic
def set_term_dates(
    *, actor: User, term_id: int, actual_start: date | None, cutoff_date: date | None
) -> Term:
    """Record when a term really starts, and the cutoff for freeze and withdrawal fees."""
    _require_chief_registrar(actor)
    found = Term.objects.filter(pk=term_id).values_list("year_id", flat=True).first()
    if found is None:
        raise InvalidState("TERM_NOT_FOUND", "الفصل غير موجود.")
    # The year is locked first so the two terms of a year are never changed side by side.
    year = _lock_year(found)
    _require_open(year)
    terms = {term.half: term for term in Term.objects.select_for_update().filter(year=year)}
    term = next(candidate for candidate in terms.values() if candidate.pk == term_id)
    other = terms.get(Term.Half.SECOND if term.half == Term.Half.FIRST else Term.Half.FIRST)
    other_start = other.actual_start if other is not None else None
    if term.half == Term.Half.FIRST:
        _in_order(actual_start, other_start)
    else:
        _in_order(other_start, actual_start)

    before = {"actual_start": term.actual_start, "cutoff_date": term.cutoff_date}
    after = {"actual_start": actual_start, "cutoff_date": cutoff_date}
    if before != after:
        term.actual_start = actual_start
        term.cutoff_date = cutoff_date
        term.save(update_fields=["actual_start", "cutoff_date"])
        record(
            actor=actor,
            action="college.term.dates",
            summary=f"حدّد مواعيد {term.get_half_display()} من العام {year.name}",
            target=term,
            data={"before": _as_dates(before), "after": _as_dates(after)},
        )
    return term


# Certificate types and their fee.

CERTIFICATE_KIND_NAME_LENGTH = 120


def certificate_kinds() -> QuerySet[CertificateKind]:
    """Every kind of certificate, those in use first. Shared by the whole college."""
    return CertificateKind.objects.order_by("-is_active", *by_name("name"), "id")


def _certificate_kind_name(name: str) -> str:
    name = " ".join(name.split())
    if not name:
        raise InvalidInput("NAME_REQUIRED", "اكتب اسم نوع الشهادة.")
    if len(name) > CERTIFICATE_KIND_NAME_LENGTH:
        raise InvalidInput(
            "NAME_TOO_LONG",
            f"اسم نوع الشهادة {CERTIFICATE_KIND_NAME_LENGTH} حرفاً على الأكثر.",
            limit=CERTIFICATE_KIND_NAME_LENGTH,
        )
    return name


def _refuse_certificate_twin(name: str, *, other_than: int | None = None) -> None:
    twins = CertificateKind.objects.filter(name__iexact=name)
    if other_than is not None:
        twins = twins.exclude(pk=other_than)
    twin = twins.first()
    if twin is not None:
        raise Conflict(
            "CERTIFICATE_KIND_EXISTS",
            f"نوع الشهادة «{twin.name}» موجود من قبل.",
            certificate_kind_id=twin.pk,
        )


def _save_certificate_kind(kind: CertificateKind) -> None:
    """Writes the row; a twin written beside it between the check and here is refused too."""
    try:
        with transaction.atomic():
            kind.save()
    except IntegrityError:
        _refuse_certificate_twin(kind.name, other_than=kind.pk)
        raise


@transaction.atomic
def add_certificate_kind(
    *, actor: User, name: str, needs_passport: bool = False
) -> CertificateKind:
    _require_chief_registrar(actor)
    name = _certificate_kind_name(name)
    _refuse_certificate_twin(name)
    kind = CertificateKind(name=name, needs_passport=needs_passport, created_by=actor)
    _save_certificate_kind(kind)
    record(
        actor=actor,
        action="college.certificate_kind.add",
        summary=f"أضاف نوع الشهادة «{name}»",
        target=kind,
        data={"name": name, "needs_passport": needs_passport},
    )
    return kind


@transaction.atomic
def change_certificate_kind(
    *,
    actor: User,
    kind_id: int,
    name: str | None = None,
    needs_passport: bool | None = None,
    is_active: bool | None = None,
) -> CertificateKind:
    """Renames a kind, says whether it needs the passport, or puts it out of use, or back."""
    _require_chief_registrar(actor)
    kind = CertificateKind.objects.select_for_update().filter(pk=kind_id).first()
    if kind is None:
        raise InvalidState("CERTIFICATE_KIND_NOT_FOUND", "نوع الشهادة غير موجود.")
    if name is None and needs_passport is None and is_active is None:
        raise InvalidInput(
            "NOTHING_TO_CHANGE", "اكتب الاسم الجديد أو غيّر ما يحتاجه النوع أو حالته."
        )
    before = _certificate_kind_fields(kind)
    if name is not None:
        name = _certificate_kind_name(name)
        _refuse_certificate_twin(name, other_than=kind.pk)
        kind.name = name
    if needs_passport is not None:
        kind.needs_passport = needs_passport
    if is_active is not None:
        kind.is_active = is_active
    after = _certificate_kind_fields(kind)
    if after == before:
        return kind
    _save_certificate_kind(kind)
    record(
        actor=actor,
        action="college.certificate_kind.change",
        summary=f"غيّر نوع الشهادة «{before['name']}»",
        target=kind,
        data={"before": before, "after": after},
    )
    return kind


def _certificate_kind_fields(kind: CertificateKind) -> dict[str, Any]:
    return {"name": kind.name, "needs_passport": kind.needs_passport, "is_active": kind.is_active}


def certificate_fee(
    year: AcademicYear, certificate_kind: CertificateKind, on: date | None = None
) -> dict[str, Decimal]:
    """The fee of a kind of certificate in a year, in each currency, as in force on a day.

    Empty: none set for that kind in that year.
    """
    return _flat_fee(FeeType.CERTIFICATE, year, on, certificate_kind=certificate_kind.pk)


def certificate_fees(
    year: AcademicYear, on: date | None = None
) -> list[tuple[CertificateKind, dict[str, Decimal]]]:
    """Every kind with a fee in force in a year on a day, by name."""
    day = on or timezone.localdate()
    kinds = (
        CertificateKind.objects.filter(fee_rates__year=year, fee_rates__effective_from__lte=day)
        .distinct()
        .order_by(*by_name("name"), "id")
    )
    return [(kind, certificate_fee(year, kind, on=day)) for kind in kinds]


@transaction.atomic
def set_certificate_fee(
    *,
    actor: User,
    year_id: int,
    certificate_kind_id: int,
    amounts: Amounts,
    effective_from: date | None = None,
) -> AcademicYear:
    """Set the fee of a kind of certificate for an open year from a day onward, in both currencies.

    A kind out of use may still be given a fee; requests are what it refuses.
    """
    _require_chief_registrar(actor)
    kind = CertificateKind.objects.filter(pk=certificate_kind_id).first()
    if kind is None:
        raise InvalidState("CERTIFICATE_KIND_NOT_FOUND", "نوع الشهادة غير موجود.")
    fee = _both_currencies(amounts, what=f"رسوم «{kind.name}»")
    year = _lock_year(year_id)
    _require_open(year)
    _set_flat_fee(
        actor=actor,
        year=year,
        fee_type=FeeType.CERTIFICATE,
        fee=fee,
        day=effective_from or timezone.localdate(),
        action="college.certificate_fee.set",
        summary=f"حدّد رسوم «{kind.name}»",
        certificate_kind=kind,
    )
    return year
