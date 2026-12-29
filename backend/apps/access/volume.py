"""A college's worth of synthetic students on top of the demo seed, to measure the system at size.

Every student is made through the offices' own commands, as a registrar and an accountant
would: admitted, registered for the first term, given a permit by the semester's batch, and
about half of them collected in cash. Nothing here is real: the names are drawn from a short
list of common names and the numbers are made up. Refuses to run outside debug mode.
"""

import time
import uuid
from dataclasses import dataclass
from datetime import date, timedelta
from decimal import Decimal

from django.conf import settings
from django.utils import timezone

from apps.access import seed
from apps.college.models import AcademicYear, Program, Term
from apps.fees import services as fees
from apps.identity.models import User
from apps.payments import services as payments
from apps.permits import services as permits
from apps.permits.models import Permit
from apps.students import services as students
from apps.students.models import Enrollment, PriorCertificateType
from apps.treasury import services as treasury
from apps.treasury.models import CashSession

FIRST = (
    "محمد", "أحمد", "عمر", "علي", "حسن", "خالد", "يوسف", "إبراهيم", "عثمان", "مصطفى",
    "فاطمة", "آمنة", "مريم", "زينب", "سارة", "هبة", "إسراء", "رحاب", "سلمى", "نهى",
)  # fmt: skip
FATHER = (
    "عبد الله", "الطيب", "صالح", "آدم", "إدريس", "الأمين", "بابكر", "حامد", "جعفر", "موسى",
    "عوض", "النور", "يعقوب", "سليمان", "الصادق", "عبد الرحمن",
)  # fmt: skip
GRANDFATHER = ("أحمد", "محمد", "الحسن", "إسماعيل", "عيسى", "طه", "يحيى", "مكي", "بشير", "ضيف الله")


@dataclass(frozen=True)
class Filled:
    students: int
    registered: int
    permits: int
    receipts: int
    batch_seconds: float
    frozen: int = 0
    withdrawn: int = 0
    transferred: int = 0


def _name(number: int) -> str:
    first = FIRST[number % len(FIRST)]
    father = FATHER[(number // len(FIRST)) % len(FATHER)]
    grandfather = GRANDFATHER[(number // (len(FIRST) * len(FATHER))) % len(GRANDFATHER)]
    return f"{first} {father} {grandfather}"


def _by_email(email: str) -> User:
    return User.objects.get(email=email)


def fill(
    students_wanted: int,
    *,
    collected_share: Decimal = Decimal("0.5"),
    special_every: int = 10,
) -> Filled:
    """Add this many students to the open year of the demo seed, and their first semester."""
    if not settings.DEBUG:
        raise RuntimeError("The volume seed runs only in debug mode.")
    chief = _by_email("chief@demo.metc")
    finance = _by_email("finance@demo.metc")
    year = AcademicYear.objects.get(start_year=seed.OPEN_YEAR)
    first_term = Term.objects.get(year=year, half=1)
    programs = list(Program.objects.filter(tariffs__cohort_year=year).distinct().order_by("id"))
    sudanese = PriorCertificateType.objects.get(code="sudanese")
    foreign = PriorCertificateType.objects.get(code="foreign")
    if Enrollment.objects.filter(admission_year=year).exists():
        # The semester's batch is issued once a year: the volume goes on a fresh demo seed.
        raise RuntimeError("The volume seed runs on a fresh demo seed only.")

    for index in range(students_wanted):
        # One in five holds a foreign certificate, and so pays in dollars.
        kind = foreign if index % 5 == 4 else sudanese
        student = students.admit_student(
            actor=chief,
            program_id=programs[index % len(programs)].pk,
            admission_year_id=year.pk,
            name_ar=_name(index),
            name_en=f"Synthetic Student {index:05}",
            birth_date=date(2005, 1, 1) + timedelta(days=index % 900),
            nationality="سوداني",
            id_document_kind="national_id",
            id_document_no=f"VOL-{index:06}",
            # Four in five have their university number already; the rest wait for it.
            university_no="" if index % 5 == 0 else f"26{index:05}",
            phone=f"09{index:08}",
            guardian_name=f"ولي أمر {_name(index + 7)}",
            guardian_phone=f"01{index:08}",
            prior_certificate_type_id=kind.pk,
            prior_certificate_date=date(2025, 6, 30),
        )
        fees.register_for_term(
            actor=chief,
            enrollment_id=student.enrollments.get().pk,
            term_id=first_term.pk,
            semester_no=1,
        )

    started = time.monotonic()
    batch = permits.start_batch(
        actor=chief,
        year_id=year.pk,
        semester_no=1,
        expires_on=timezone.localdate() + timedelta(days=14),
        attempt_key=str(uuid.uuid4()),
    )
    permits.run_batch(actor=chief, batch_id=batch.pk)
    batch_seconds = time.monotonic() - started

    # The box as it stands: one left open past its hours is closed first, then one is opened.
    treasury.close_run_out()
    if not CashSession.objects.filter(status=CashSession.Status.OPEN).exists():
        treasury.open_session(
            actor=finance,
            counts=[
                treasury.Count("SDG", Decimal("0.00"), ""),
                treasury.Count("USD", Decimal("0.00"), ""),
            ],
        )
    issued = list(Permit.objects.filter(batch_row__batch=batch).order_by("id"))
    to_collect = issued[: int(len(issued) * collected_share)]
    for permit in to_collect:
        payments.collect(
            actor=finance,
            permit_id=permit.pk,
            parts=[payments.Part("cash", permit.currency_id, permit.total)],
            attempt_key=str(uuid.uuid4()),
        )
    frozen, withdrawn, transferred = _special_cases(chief, to_collect, first_term, special_every)
    return Filled(
        students=students_wanted,
        registered=students_wanted,
        permits=len(issued),
        receipts=len(to_collect),
        batch_seconds=batch_seconds,
        frozen=frozen,
        withdrawn=withdrawn,
        transferred=transferred,
    )


def _special_cases(
    chief: User, collected: list[Permit], term: Term, every: int
) -> tuple[int, int, int]:
    """One in `every` collected students asks to freeze, drops out, or moves program, in turn.

    The special-cases page and its reports are then measured with something in them (F-054).
    Each goes through the office's command: a freeze waits for its fee, a dropout is decided
    at once.
    """
    counts = [0, 0, 0]
    expires_on = timezone.localdate() + timedelta(days=14)
    for turn, permit in enumerate(collected[every - 1 :: every]):
        enrollment = Enrollment.objects.get(pk=permit.enrollment_id)
        case = turn % 3
        if case == 0:
            permits.request_freeze(
                actor=chief,
                enrollment_id=enrollment.pk,
                term_id=term.pk,
                expires_on=expires_on,
                reason="طلب تجميد اصطناعي",
                attempt_key=str(uuid.uuid4()),
            )
        elif case == 1:
            permits.request_withdrawal(
                actor=chief,
                enrollment_id=enrollment.pk,
                cause="dropout",
                reason="انقطاع اصطناعي",
                attempt_key=str(uuid.uuid4()),
                reference=f"قرار-{enrollment.pk}",
            )
        else:
            target = (
                Program.objects.filter(
                    tariffs__cohort_year_id=enrollment.admission_year_id,
                    tariffs__currency_id=enrollment.currency_id,
                )
                .exclude(pk=enrollment.program_id)
                .first()
            )
            if target is None:
                continue
            payments.transfer_program(
                actor=chief,
                enrollment_id=enrollment.pk,
                program_id=target.pk,
                term_id=term.pk,
                reason="تحويل اصطناعي بعد موافقة القسمين",
                reference=f"تحويل-{enrollment.pk}",
                attempt_key=str(uuid.uuid4()),
            )
        counts[case] += 1
    return counts[0], counts[1], counts[2]
