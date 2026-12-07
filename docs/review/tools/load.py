"""Drives the system's commands in a random, reproducible order, and says what they left behind.

Phase 2 of the review compares every money figure with its documents (recompute.py) "after a
random load of commands". This is the load: the public functions of `apps/*/services.py`,
called as the offices call them, each with a seeded account as its actor and a fresh attempt
key where the command takes one. It never writes to a model and never runs SQL that writes:
whatever the database holds afterwards, the commands left there.

    cd backend && DJANGO_DEBUG=1 DATABASE_URL=postgres:///metc_review_load \
        uv run python ../docs/review/tools/load.py --seed 1 --steps 2000

The database is emptied first and seeded again with the project's own `seed_demo --reset`, so
one command line gives one result. For that reason it refuses any database whose name does not
end in `_load`.

Time. The run covers `--days` business days ending on `--last-day` (yesterday by default), so
what it leaves is a college's history up to today, which is what recompute.py and the reports
read. The tests move the day by patching `django.utils.timezone.localdate` and `now`; the same
is done here once for the whole run, at the one place both read the clock (the `datetime` name
inside `django.utils.timezone`), so that the fields declared `default=timezone.now` follow it
too and a document's timestamp falls on its business day. No money logic is touched.

A refusal by the command layer (`DomainError`) is counted by command and code. Anything else
that escapes a command is a candidate finding: the command, its arguments and the whole message
are kept and printed, and the run goes on.
"""

# ruff: noqa: T201, S311

import argparse
import math
import os
import random
import sys
import traceback
import uuid
from collections import Counter
from dataclasses import dataclass, is_dataclass
from datetime import UTC, date, datetime, time, timedelta
from decimal import Decimal
from io import BytesIO
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

BACKEND = Path(__file__).resolve().parents[3] / "backend"
sys.path.insert(0, str(BACKEND))

if not os.environ.get("DATABASE_URL"):
    sys.stderr.write("DATABASE_URL is required: name the throwaway database to load.\n")
    raise SystemExit(2)

os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings")
os.environ.setdefault("DJANGO_DEBUG", "1")

import django  # noqa: E402

django.setup()

from django.core.management import call_command  # noqa: E402
from django.db import connection  # noqa: E402
from django.db.models import Count, F, Sum  # noqa: E402
from django.utils import timezone  # noqa: E402
from openpyxl import Workbook  # noqa: E402

from apps.access import services as access  # noqa: E402
from apps.access.models import DiscountDelegation  # noqa: E402
from apps.certificates import services as certificates  # noqa: E402
from apps.certificates.models import CertificateRequest  # noqa: E402
from apps.college import services as college  # noqa: E402
from apps.college.models import AcademicYear, CertificateKind, Department, Program, Term  # noqa: E402
from apps.expenses import services as expenses  # noqa: E402
from apps.expenses.models import ExpenseRequest, ExpenseType  # noqa: E402
from apps.fees import services as fees  # noqa: E402
from apps.fees.models import Charge, CreditEntry  # noqa: E402
from apps.identity.models import User  # noqa: E402
from apps.imports import services as imports  # noqa: E402
from apps.imports.template import SHEETS  # noqa: E402
from apps.kernel.errors import DomainError  # noqa: E402
from apps.payments import services as payments  # noqa: E402
from apps.payments.models import EmergencyReceipt, Receipt  # noqa: E402
from apps.permits import services as permits  # noqa: E402
from apps.permits.models import Permit, PermitBatch  # noqa: E402
from apps.students import services as students  # noqa: E402
from apps.students.models import (  # noqa: E402
    Enrollment,
    ExternalExaminee,
    PriorCertificateType,
    StatusDecision,
    TermRegistration,
)
from apps.treasury import services as treasury  # noqa: E402
from apps.treasury.models import BankAccount, BankReconciliation, CashSession  # noqa: E402

KHARTOUM = ZoneInfo("Africa/Khartoum")
CENT = Decimal("0.01")
ZERO = Decimal("0.00")
D = Decimal
SHARES = ("registration", "tuition")
FINANCIAL = ("fees", "payments", "permits", "treasury", "expenses")


# The clock.


# How far a certificate request has gone, for choosing the one nearest its end.
STAGES = {
    "finance_review": 1,
    "settlement": 2,
    "cleared": 3,
    "returned_to_registrar": 3,
    "academic_review": 4,
    "eligible": 5,
    "fee_due": 6,
    "ready_to_print": 7,
    "printed": 8,
}


class Clock:
    """The moment the system believes it is. Every reading moves it on a millisecond."""

    def __init__(self) -> None:
        self.moment = datetime.now(tz=UTC)

    def read(self) -> datetime:
        self.moment += timedelta(milliseconds=1)
        return self.moment

    def at_least(self, moment: datetime) -> None:
        if moment > self.moment:
            self.moment = moment

    def pass_seconds(self, seconds: int) -> None:
        self.moment += timedelta(seconds=seconds)


CLOCK = Clock()


class _Now(datetime):
    """`datetime` as `django.utils.timezone` sees it: `now` answers from the run's clock."""

    @classmethod
    def now(cls, tz: Any = None) -> datetime:  # type: ignore[override]
        moment = CLOCK.read()
        return moment.astimezone(tz) if tz is not None else moment.replace(tzinfo=None)


def install_clock(start: datetime) -> None:
    CLOCK.moment = start
    timezone.datetime = _Now  # type: ignore[attr-defined]
    seen = timezone.now()
    if (
        abs((seen - start).total_seconds()) > 1
        or timezone.localdate() != start.astimezone(KHARTOUM).date()
    ):
        raise SystemExit("The clock did not take: django.utils.timezone.now() ignores it.")


# What is kept of the run.


@dataclass
class Finding:
    step: int
    day: date
    command: str
    arguments: str
    kind: str
    message: str
    where: str


def shown(value: Any) -> str:
    """An argument as the report prints it: an account by its address, money as written."""
    if isinstance(value, User):
        return value.email
    if isinstance(value, Decimal):
        return str(value)
    if isinstance(value, date | datetime):
        return value.isoformat()
    if isinstance(value, bytes):
        return f"<{len(value)} bytes>"
    if is_dataclass(value) and not isinstance(value, type):
        inner = ", ".join(f"{k}={shown(v)}" for k, v in vars(value).items())
        return f"{type(value).__name__}({inner})"
    if isinstance(value, list | tuple):
        return "[" + ", ".join(shown(item) for item in value) + "]"
    if isinstance(value, dict):
        return "{" + ", ".join(f"{k}: {shown(v)}" for k, v in value.items()) + "}"
    if hasattr(value, "_meta") and hasattr(value, "pk"):
        return f"{value._meta.label_lower}#{value.pk}"
    return repr(value)


class Load:
    def __init__(self, seed: int, steps: int, days: int, last_day: date) -> None:
        self.seed = seed
        self.steps = steps
        self.days = days
        self.first_day = last_day - timedelta(days=days - 1)
        self.rng = random.Random(seed)
        self.step = 0
        self.pace = 20
        self.serial = 0
        self.attempted: Counter[str] = Counter()
        self.done: Counter[str] = Counter()
        self.refused: Counter[tuple[str, str]] = Counter()
        self.replayed: Counter[str] = Counter()
        self.findings: list[Finding] = []
        self.script_errors: list[str] = []
        self.idle = 0
        self.last_refusal = ""
        self.people: dict[str, User] = {}
        self.empty_before_close = False

    # Calling a command.

    def call(self, name: str, command: Any, /, **arguments: Any) -> Any:
        """Run one command. Its result, or None when it was refused or broke."""
        CLOCK.pass_seconds(self.rng.randint(1, self.pace))
        self.attempted[name] += 1
        self.last_refusal = ""
        try:
            result = command(**arguments)
        except DomainError as refusal:
            self.refused[name, refusal.code] += 1
            self.last_refusal = refusal.code
            return None
        except Exception as error:
            self.last_refusal = "!"
            frames = traceback.extract_tb(error.__traceback__)
            inside = [f for f in frames if "/apps/" in f.filename] or frames
            self.findings.append(
                Finding(
                    step=self.step,
                    day=timezone.localdate(),
                    command=name,
                    arguments=", ".join(f"{k}={shown(v)}" for k, v in arguments.items()),
                    kind=f"{type(error).__module__}.{type(error).__name__}",
                    message=str(error),
                    where=" > ".join(
                        f"{Path(f.filename).parent.name}/{Path(f.filename).name}"
                        f":{f.lineno} {f.name}"
                        for f in inside[-3:]
                    ),
                )
            )
            return None
        self.done[name] += 1
        return True if result is None else result

    def again(self, name: str, command: Any, first: Any, /, **arguments: Any) -> None:
        """The same request with the same key: it must answer with the same document."""
        second = self.call(name, command, **arguments)
        if second is None:
            return
        self.done[name] -= 1
        self.attempted[name] -= 1
        self.replayed[name] += 1
        if getattr(second, "pk", None) != getattr(first, "pk", None):
            self.findings.append(
                Finding(
                    step=self.step,
                    day=timezone.localdate(),
                    command=name,
                    arguments=", ".join(f"{k}={shown(v)}" for k, v in arguments.items()),
                    kind="load.ReplayDiffers",
                    message=f"the same key answered {shown(second)} after {shown(first)}",
                    where="",
                )
            )

    # Small helpers.

    def key(self) -> str:
        return str(uuid.UUID(int=self.rng.getrandbits(128)))

    def number(self, prefix: str) -> str:
        self.serial += 1
        return f"{prefix}{self.seed}{self.serial:06d}"

    def chance(self, share: float) -> bool:
        return self.rng.random() < share

    def one_of(self, options: list[tuple[float, Any]]) -> Any:
        total = sum(weight for weight, _ in options)
        mark = self.rng.random() * total
        for weight, value in options:
            mark -= weight
            if mark < 0:
                return value
        return options[-1][1]

    def pick(self, queryset: Any) -> Any:
        """One row of a queryset, by the run's own dice. None if it is empty."""
        ids = list(queryset.order_by("pk").values_list("pk", flat=True).distinct())
        if not ids:
            return None
        return queryset.model.objects.get(pk=self.rng.choice(sorted(set(ids))))

    def who(self, name: str) -> User:
        return self.people[name]

    def today(self) -> date:
        return timezone.localdate()

    def day(self, index: int) -> date:
        return self.first_day + timedelta(days=index)

    def expiry(self) -> date:
        roll = self.rng.random()
        if roll < 0.08:
            return self.today()
        if roll < 0.16:
            return self.today() + timedelta(days=1)
        return self.today() + timedelta(days=self.rng.randint(3, 12))

    def registrar(self, department: str, *, stranger: float = 0.04) -> User:
        """Who writes a department's files: its registrar or the chief; now and then neither."""
        own = {"IT": "registrar.it", "BA": "registrar.ba"}.get(department)
        if self.chance(stranger):
            return self.who("registrar.ba" if department == "IT" else "registrar.it")
        if own is None or self.chance(0.3):
            return self.who("chief")
        return self.who(own)

    def collector(self, department: str, *, stranger: float = 0.04) -> User:
        """Who collects for a department: finance, or the accountant of business administration."""
        if department == "BA":
            return self.who("accountant" if self.chance(0.5) else "finance")
        return self.who("accountant" if self.chance(stranger) else "finance")

    def department(self, enrollment: Enrollment) -> str:
        program = Program.objects.select_related("department").get(pk=enrollment.program_id)
        return str(program.department.code)

    def open_years(self) -> list[AcademicYear]:
        return list(AcademicYear.objects.filter(status="open").order_by("start_year"))

    def box(self) -> CashSession | None:
        return CashSession.objects.filter(status="open", business_date=self.today()).first()

    def on_hand(self, currency: str) -> Decimal:
        session = self.box()
        return ZERO if session is None else treasury.cash_on_hand(session, currency)

    def account(self, currency: str) -> BankAccount | None:
        found = list(
            BankAccount.objects.filter(currency_id=currency, is_active=True).order_by("pk")
        )
        return self.rng.choice(found) if found else None

    def money(self, low: int, high: int, *, cents: float = 0.3) -> Decimal:
        whole = D(self.rng.randint(low, high))
        return whole + (D(self.rng.randint(1, 99)) / 100 if self.chance(cents) else ZERO)

    def open_permit(self, enrollment_id: int) -> Permit | None:
        return Permit.objects.filter(enrollment_id=enrollment_id, status="issued").first()

    def latest_registration(self, enrollment_id: int) -> TermRegistration | None:
        return (
            TermRegistration.objects.studied()
            .filter(enrollment_id=enrollment_id)
            .select_related("term__year")
            .order_by("-term__year__start_year", "-term__half")
            .first()
        )

    # Day 0: what the offices set before the first student.

    def set_up(self) -> None:
        chief, finance, academic = self.who("chief"), self.who("finance"), self.who("academic")
        year = AcademicYear.objects.get(start_year=2026)
        first, second = Term.objects.filter(year=year).order_by("half")
        # The first term's cutoff falls in the middle of the run: requests before and after it.
        self.call(
            "college.set_term_dates",
            college.set_term_dates,
            actor=chief,
            term_id=first.pk,
            actual_start=first.actual_start,
            cutoff_date=self.day(self.days // 2),
        )
        self.call(
            "college.set_term_dates",
            college.set_term_dates,
            actor=chief,
            term_id=second.pk,
            actual_start=second.actual_start,
            cutoff_date=date(2027, 3, 1),
        )
        self.year_fees(year, D("1"))
        for name, passport in (("كشف درجات", False), ("شهادة تخرج", True)):
            self.call(
                "college.add_certificate_kind",
                college.add_certificate_kind,
                actor=chief,
                name=name,
                needs_passport=passport,
            )
        self.certificate_fees(year)
        departments = {d.code: d for d in Department.objects.all()}
        for code, name, degree, last, tuition in (
            ("BA", "نظم المعلومات الإدارية", "bachelor", 8, {"SDG": "450000.25", "USD": "455.55"}),
            ("IT", "دبلوم الشبكات القصير", "diploma", 2, {"SDG": "300000.00", "USD": "300.00"}),
        ):
            program = self.call(
                "college.create_program",
                college.create_program,
                actor=chief,
                department_id=departments[code].pk,
                name=name,
                degree_level=degree,
                last_semester_no=last,
            )
            if program is None:
                continue
            amounts = {currency: D(amount) for currency, amount in tuition.items()}
            priced = self.call(
                "college.set_tariff",
                college.set_tariff,
                actor=chief,
                program_id=program.pk,
                cohort_year_id=year.pk,
                amounts=amounts,
            )
            if priced is None:
                self.call(
                    "college.set_tariff",
                    college.set_tariff,
                    actor=chief,
                    program_id=program.pk,
                    cohort_year_id=year.pk,
                    amounts={c: a.quantize(D("1")) for c, a in amounts.items()},
                )
        for name in ("قرطاسية ومطبوعات", "صيانة", "وقود ومواصلات"):
            self.call(
                "expenses.add_expense_type", expenses.add_expense_type, actor=finance, name=name
            )
        for bank, label, currency, balance in (
            ("بنك الخرطوم", "الحساب الجاري", "SDG", "5000000.00"),
            ("بنك فيصل", "حساب التحصيل", "SDG", "0.00"),
            ("بنك الخرطوم", "حساب الدولار", "USD", "10000.00"),
            ("بنك فيصل", "حساب الدولار الثاني", "USD", "0.00"),
        ):
            self.open_account(bank, label, currency, D(balance))
        self.call(
            "treasury.set_rate", treasury.set_rate, actor=finance, currency="USD", rate=D("2500")
        )
        for name, ceiling in (("registrar.it", "20"), ("registrar.ba", "30")):
            self.call(
                "access.grant_discount_delegation",
                access.grant_discount_delegation,
                actor=academic,
                registrar_id=self.who(name).pk,
                max_percent=D(ceiling),
                valid_from=self.today(),
                valid_to=self.day(self.days - 1) + timedelta(days=30),
                reference=self.number("تفويض-"),
            )

    def year_fees(self, year: AcademicYear, scale: Decimal) -> None:
        chief = self.who("chief")
        self.call(
            "college.set_withdrawal_fee",
            college.set_withdrawal_fee,
            actor=chief,
            year_id=year.pk,
            before={"SDG": D("25000.00") * scale, "USD": D("25.00") * scale},
            after={"SDG": D("50000.00") * scale, "USD": D("50.00") * scale},
        )
        self.call(
            "college.set_exam_fee",
            college.set_exam_fee,
            actor=chief,
            year_id=year.pk,
            amounts={"SDG": D("30000.00") * scale, "USD": D("30.00") * scale},
        )

    def certificate_fees(self, year: AcademicYear) -> None:
        for index, kind in enumerate(CertificateKind.objects.order_by("pk")):
            self.call(
                "college.set_certificate_fee",
                college.set_certificate_fee,
                actor=self.who("chief"),
                year_id=year.pk,
                certificate_kind_id=kind.pk,
                amounts={"SDG": D(15000 + 5000 * index), "USD": D(15 + 5 * index)},
            )

    def open_account(self, bank: str, label: str, currency: str, balance: Decimal) -> Any:
        new = treasury.NewBankAccount(
            bank_name=bank,
            account_name=label,
            account_no=self.number("AC"),
            currency=currency,
            opening_balance=balance,
            opening_date=self.today() - timedelta(days=self.rng.randint(0, 3)),
            opening_reference="كشف البنك عند بدء التشغيل" if balance > 0 else "",
        )
        return self.call(
            "treasury.open_bank_account",
            treasury.open_bank_account,
            actor=self.who("finance"),
            new=new,
            attempt_key=self.key(),
        )

    # Day 1: the start-up import, the only way an opening balance is written.

    def import_opening(self, students_wanted: int = 8, *, post: bool = True) -> int | None:
        """Upload, try, approve and post one file of opening balances. The batch, or None.

        `post=False` stops at the two approvals: the race tool posts it itself.
        """
        chief, finance = self.who("chief"), self.who("finance")
        year = AcademicYear.objects.get(start_year=2026)
        programs = list(
            Program.objects.filter(tariffs__cohort_year=year, last_semester_no__gte=6)
            .select_related("department")
            .distinct()
            .order_by("pk")
        )
        kinds = {kind.code: kind for kind in PriorCertificateType.objects.all()}
        prefix = self.number("OLD")
        people: list[dict[str, Any]] = []
        charges: list[dict[str, Any]] = []
        for n in range(1, students_wanted + 1):
            program = programs[n % len(programs)]
            dollars = n % 4 == 0
            unit = D("1") if dollars else D("1000")
            key = f"{prefix}-{n:03d}"
            people.append(
                {
                    "key": key,
                    "department": program.department.code,
                    "program": program.name,
                    "name_ar": f"طالب مستورد {self.seed} {n}",
                    "name_en": f"Imported Student {self.seed} {n}",
                    "birth_date": f"{10 + n % 18:02d}/03/2005",
                    "nationality": "سودانية",
                    "id_document_kind": "الرقم الوطني",
                    "id_document_no": f"{prefix}{n:06d}",
                    "phone": f"0912{n:06d}",
                    "guardian_name": "ولي أمر اصطناعي",
                    "guardian_phone": f"0123{n:06d}",
                    "prior_certificate": kinds["foreign" if dollars else "sudanese"].name,
                    "prior_certificate_date": "30/06/2024",
                    "admission_year": 2026,
                    "tuition_annual_base": str(600 * unit),
                    "last_year": 2026,
                    "last_half": 1,
                    "last_semester_no": 1,
                    "credit": str(25 * unit) if n % 3 == 0 else "",
                }
            )
            paid = [D("0"), D("100"), D("300"), D("150.5")][n % 4] * unit
            charges += [
                {
                    "key": key,
                    "year": 2026,
                    "half": 1,
                    "semester_no": 1,
                    "fee_type": "رسوم التسجيل",
                    "owed": str(50 * unit),
                    "paid": str(50 * unit if n % 5 else 0),
                },
                {
                    "key": key,
                    "year": 2026,
                    "half": 1,
                    "semester_no": 1,
                    "fee_type": "رسوم الدراسة",
                    "owed": str(300 * unit),
                    "paid": str(paid),
                },
            ]
        lines = {"students": people, "charges": charges, "banks": [], "cash": []}
        book = Workbook()
        for sheet, (title, columns) in SHEETS.items():
            out = book.create_sheet(title)
            out.append([column.header for column in columns])
            for line in lines[sheet]:
                out.append([line.get(column.field) for column in columns])
        book.remove(book.worksheets[0])
        buffer = BytesIO()
        book.save(buffer)
        batch = self.call(
            "imports.upload",
            imports.upload,
            actor=chief,
            file_name=f"{prefix}.xlsx",
            content=buffer.getvalue(),
            reference=f"سجلات اصطناعية {prefix}",
        )
        if batch is None:
            return None
        tried = self.call("imports.try_batch", imports.try_batch, actor=chief, batch_id=batch.pk)
        if tried is None:
            return None
        # The same person may not approve both parts.
        self.call(
            "imports.approve",
            imports.approve,
            actor=chief,
            batch_id=batch.pk,
            part=imports.REGISTRY,
            attempt_key=self.key(),
        )
        self.call(
            "imports.approve",
            imports.approve,
            actor=finance,
            batch_id=batch.pk,
            part=imports.FINANCE,
            attempt_key=self.key(),
        )
        if not post:
            return int(batch.pk)
        self.call("imports.post_batch", imports.post_batch, actor=chief, batch_id=batch.pk)
        # Posted twice: refused, and nothing is written again.
        self.call("imports.post_batch", imports.post_batch, actor=chief, batch_id=batch.pk)
        return int(batch.pk)

    # The cash box, morning and evening.

    def counts(self, expected: dict[str, Decimal], *, honest: bool = True) -> list[treasury.Count]:
        """What the clerk counts: what is expected, or a little off, explained or not."""
        counted = []
        for currency in ("SDG", "USD"):
            amount = expected.get(currency, ZERO)
            off = ZERO
            if self.chance(0.12):
                off = D(self.rng.choice(["-5.00", "10.00", "-0.50", "100.00"]))
                if amount + off < 0:
                    off = -off
            why = "فرق عدّ اصطناعي وُثّق بمحضر" if off and honest else ""
            counted.append(treasury.Count(currency, amount + off, why))
        return counted

    def begin_day(self, index: int) -> None:
        finance, keeper = self.who("finance"), self.who("accountant")
        today = self.today()
        held = CashSession.objects.filter(status="open").first()
        if held is not None and held.business_date < today:
            # The box was left open overnight: its paper receipts are posted, then it is closed.
            if self.chance(0.5):
                self.call(
                    "treasury.open_session",
                    treasury.open_session,
                    actor=keeper,
                    counts=self.counts({}),
                )
            for _ in range(self.rng.randint(2, 5)):
                self.paper(held.business_date)
            self.close(held)
        expected = self.last_closing()
        if self.chance(0.3):
            self.shut_box()
        if self.chance(0.1):
            self.call(
                "treasury.open_session",
                treasury.open_session,
                actor=self.who("chief"),
                counts=self.counts(expected),
            )
        if self.chance(0.15):
            # A difference with no explanation is refused, and the box stays shut.
            off = [
                treasury.Count(c.currency, c.counted + D("7.00"), "") for c in self.counts(expected)
            ]
            self.call("treasury.open_session", treasury.open_session, actor=keeper, counts=off)
        opened = self.call(
            "treasury.open_session",
            treasury.open_session,
            actor=finance if self.chance(0.5) else keeper,
            counts=self.counts(expected),
        )
        if opened is None:
            plain = [treasury.Count(c, expected.get(c, ZERO), "") for c in ("SDG", "USD")]
            self.call("treasury.open_session", treasury.open_session, actor=finance, counts=plain)
        if self.chance(0.3):
            self.call(
                "treasury.open_session",
                treasury.open_session,
                actor=finance,
                counts=self.counts(expected),
            )

    def shut_box(self) -> None:
        """The counter while no box is open today: cash is refused, a transfer is not."""
        for _ in range(self.rng.randint(1, 3)):
            self.op_collect()
        request = self.pick(ExpenseRequest.objects.filter(status="approved"))
        if request is not None:
            self.call(
                "expenses.pay_expense_request",
                expenses.pay_expense_request,
                actor=self.who("finance"),
                request_id=request.pk,
                version=request.version,
                note="قبل فتح الخزينة",
                attempt_key=self.key(),
            )
        account = self.account("SDG")
        if account is not None:
            self.call(
                "treasury.deposit",
                treasury.deposit,
                actor=self.who("finance"),
                new=treasury.NewDeposit(
                    bank_account_id=account.pk,
                    currency="SDG",
                    amount=D("1000.00"),
                    reference=self.number("DEP"),
                ),
                attempt_key=self.key(),
            )

    def last_closing(self) -> dict[str, Decimal]:
        last = CashSession.objects.filter(status="closed").order_by("-business_date").first()
        if last is None:
            return {}
        return {c.currency_id: c.counted for c in last.counts.filter(kind="closing")}

    def close(self, session: CashSession) -> None:
        keeper = self.who("accountant" if self.chance(0.5) else "finance")
        treasury.attach_figures([session])
        expected = {row.currency: row.expected for row in session.figures}  # type: ignore[attr-defined]
        if self.chance(0.12):
            off = [treasury.Count(c, expected.get(c, ZERO) + D("3.00"), "") for c in ("SDG", "USD")]
            self.call(
                "treasury.close_session",
                treasury.close_session,
                actor=keeper,
                session_id=session.pk,
                counts=off,
            )
        closed = self.call(
            "treasury.close_session",
            treasury.close_session,
            actor=keeper,
            session_id=session.pk,
            counts=self.counts(expected),
        )
        if closed is None:
            return
        if self.chance(0.15):
            self.call(
                "treasury.close_session",
                treasury.close_session,
                actor=keeper,
                session_id=session.pk,
                counts=self.counts(expected),
            )

    def end_day(self, index: int) -> None:
        session = self.box()
        if session is None:
            return
        last = index == self.days - 1
        if last or self.chance(0.25):
            # Left open: tomorrow its paper receipts are posted before it is counted.
            return
        self.close(session)
        if self.chance(0.4):
            self.shut_box()

    # Students and their terms.

    def op_admit(self) -> bool:
        years = self.open_years()
        if not years:
            return False
        year = years[-1] if self.chance(0.75) else self.rng.choice(years)
        programs = list(
            Program.objects.filter(tariffs__cohort_year=year, is_active=True)
            .select_related("department")
            .distinct()
            .order_by("pk")
        )
        if not programs:
            return False
        program = self.rng.choice(programs)
        actor = self.registrar(program.department.code)
        if self.chance(0.02):
            actor = self.who("finance")
        self.serial += 1
        n = self.serial
        complete = not self.chance(0.1)
        kind = PriorCertificateType.objects.get(code="foreign" if self.chance(0.3) else "sudanese")
        student = self.call(
            "students.admit_student",
            students.admit_student,
            actor=actor,
            program_id=program.pk,
            admission_year_id=year.pk,
            name_ar=f"طالب اصطناعي {self.seed} {n}",
            name_en=f"Load Student {self.seed} {n}",
            birth_date=date(2004, 1, 1) + timedelta(days=self.rng.randrange(900)),
            nationality="سوداني",
            id_document_kind="national_id",
            id_document_no=f"LOAD{self.seed}-{n:06d}",
            phone=f"09{n:08d}",
            guardian_name=f"ولي أمر اصطناعي {n}",
            guardian_phone=f"01{n:08d}",
            prior_certificate_type_id=kind.pk,
            prior_certificate_date=date(2025, 6, 30),
            docs_complete=complete,
            docs_note="" if complete else "أصل الشهادة السابقة",
        )
        if student is None:
            return True
        enrollment = student.enrollments.get()
        if self.chance(0.88):
            self.register(enrollment, actor)
        return True

    def register(self, enrollment: Enrollment, actor: User) -> Any:
        """Register in the term the student would study next, as far as this run can tell."""
        latest = (
            TermRegistration.objects.filter(enrollment=enrollment)
            .select_related("term__year")
            .order_by("-term__year__start_year", "-term__half")
            .first()
        )
        if latest is None:
            term = Term.objects.get(year_id=enrollment.study_start_year_id, half=1)
            semester = 1
        else:
            frozen = StatusDecision.objects.filter(
                enrollment=enrollment, kind="freeze", state="approved", term=latest.term
            ).exists()
            semester = latest.semester_no if frozen else latest.semester_no + 1
            half = 1 if semester % 2 else 2
            following = (
                Term.objects.filter(half=half, year__status="open")
                .exclude(year__start_year__lt=latest.term.year.start_year)
                .exclude(pk=latest.term_id)
                .order_by("year__start_year")
            )
            later = [
                t
                for t in following
                if (t.year.start_year, t.half) > (latest.term.year.start_year, latest.term.half)
            ]
            if not later:
                return None
            term = later[0]
        return self.call(
            "fees.register_for_term",
            fees.register_for_term,
            actor=actor,
            enrollment_id=enrollment.pk,
            term_id=term.pk,
            semester_no=semester,
        )

    def op_register(self) -> bool:
        """A student admitted and not registered yet, or back from a freeze."""
        waiting = Enrollment.objects.filter(admin_status="active", registrations__isnull=True)
        back = Enrollment.objects.filter(
            admin_status="active",
            status_decisions__kind="unfreeze",
            status_decisions__state="approved",
        )
        enrollment = self.pick(waiting if self.chance(0.6) else back) or self.pick(waiting)
        if enrollment is None:
            return False
        if ExternalExaminee.objects.filter(enrollment=enrollment, ends_on__isnull=True).exists():
            return False
        actor = self.registrar(self.department(enrollment))
        if enrollment.docs_status == "pending" and self.chance(0.6):
            self.call(
                "students.set_docs_status",
                students.set_docs_status,
                actor=actor,
                enrollment_id=enrollment.pk,
                complete=True,
            )
        before = self.attempted["fees.register_for_term"]
        self.register(enrollment, actor)
        return self.attempted["fees.register_for_term"] > before

    def op_docs(self) -> bool:
        enrollment = self.pick(Enrollment.objects.filter(docs_status="pending"))
        if enrollment is None:
            return False
        self.call(
            "students.set_docs_status",
            students.set_docs_status,
            actor=self.registrar(self.department(enrollment)),
            enrollment_id=enrollment.pk,
            complete=True,
        )
        return True

    # Permits.

    def owing(self) -> Any:
        """Term shares with something left, of students a permit may be issued to."""
        return Charge.objects.filter(
            fee_type__in=SHARES,
            net__gt=F("paid"),
            term__year__status="open",
            enrollment__admin_status__in=["active", "graduated"],
        )

    def op_issue(self) -> bool:
        charges = self.owing()
        if not self.chance(0.08):
            charges = charges.exclude(enrollment__permits__status="issued")
        if not self.chance(0.12):
            # The second term's shares are raised with the first: mostly a term studied.
            charges = charges.filter(enrollment__registrations__term=F("term")).exclude(
                enrollment__registrations__academic_decision="cancelled"
            )
        charge = self.pick(charges)
        if charge is None:
            return False
        enrollment = charge.enrollment
        actor = self.registrar(self.department(enrollment))
        term = charge.term
        due = sum(
            (
                c.remaining
                for c in Charge.objects.filter(
                    enrollment=enrollment, term=term, fee_type__in=SHARES
                )
            ),
            ZERO,
        )
        mode = self.one_of(
            [(50, "full"), (22, "part"), (16, "advance"), (4, "over"), (3, "cents"), (3, "past")]
        )
        arguments: dict[str, Any] = {
            "actor": actor,
            "enrollment_id": enrollment.pk,
            "term_id": term.pk,
            "expires_on": self.expiry(),
            "attempt_key": self.key(),
        }
        if mode == "part" and due > 2:
            arguments["amount"] = (due * D(self.rng.randint(10, 90)) / 100).quantize(CENT)
        elif mode == "advance":
            arguments["advance"] = True
            arguments["term_id"] = Term.objects.get(year_id=term.year_id, half=1).pk
        elif mode == "over":
            arguments["amount"] = due + D("1.00")
        elif mode == "cents":
            arguments["amount"] = D("10.005")
        elif mode == "past":
            arguments["expires_on"] = self.today() - timedelta(days=1)
        permit = self.call("permits.issue_permit", permits.issue_permit, **arguments)
        if permit is None:
            if self.last_refusal == "CREDIT_COVERS_DUE":
                self.call(
                    "permits.spend_credit",
                    permits.spend_credit,
                    actor=actor,
                    enrollment_id=enrollment.pk,
                    term_id=arguments["term_id"],
                    attempt_key=self.key(),
                )
            return True
        if self.chance(0.06):
            self.again("permits.issue_permit", permits.issue_permit, permit, **arguments)
        if self.chance(0.04):
            # The key of one request, sent with another.
            self.call(
                "permits.issue_permit",
                permits.issue_permit,
                **{**arguments, "expires_on": arguments["expires_on"] + timedelta(days=1)},
            )
        return True

    def op_batch(self) -> bool:
        """The one batch of a year and semester, for a semester that has none yet, or again."""
        pairs = sorted(
            set(
                TermRegistration.objects.studied()
                .filter(term__year__status="open")
                .values_list("term__year_id", "semester_no")
            )
        )
        if not pairs:
            return False
        started = set(PermitBatch.objects.values_list("year_id", "semester_no"))
        fresh = [pair for pair in pairs if pair not in started]
        year_id, semester = self.rng.choice(fresh if fresh and self.chance(0.8) else pairs)
        self.batch(year_id, semester)
        return True

    def batch(self, year_id: int, semester: int) -> None:
        chief = self.who("chief")
        arguments = {
            "actor": chief,
            "year_id": year_id,
            "semester_no": semester,
            "expires_on": self.today() + timedelta(days=self.rng.randint(5, 14)),
            "attempt_key": self.key(),
        }
        batch = self.call("permits.start_batch", permits.start_batch, **arguments)
        if batch is None:
            return
        if self.chance(0.3):
            self.again("permits.start_batch", permits.start_batch, batch, **arguments)
        self.call("permits.run_batch", permits.run_batch, actor=chief, batch_id=batch.pk)
        if self.chance(0.3):
            self.call("permits.run_batch", permits.run_batch, actor=chief, batch_id=batch.pk)

    def op_cancel_permit(self) -> bool:
        issued = Permit.objects.filter(status="issued")
        permit = self.pick(issued.filter(expires_on__lt=self.today())) if self.chance(0.4) else None
        permit = permit or self.pick(issued if self.chance(0.9) else Permit.objects.all())
        if permit is None:
            return False
        self.call(
            "permits.cancel_permit",
            permits.cancel_permit,
            actor=self.registrar(self.department(permit.enrollment)),
            permit_id=permit.pk,
            reason="" if self.chance(0.05) else "أُلغي بطلب الطالب في الحِمل الاصطناعي",
        )
        return True

    def op_replace_permit(self) -> bool:
        issued = Permit.objects.filter(status="issued")
        permit = self.pick(issued.filter(expires_on__lt=self.today())) if self.chance(0.5) else None
        permit = permit or self.pick(issued if self.chance(0.92) else Permit.objects.all())
        if permit is None:
            return False
        arguments: dict[str, Any] = {
            "actor": self.registrar(self.department(permit.enrollment)),
            "permit_id": permit.pk,
            "reason": "انتهت صلاحيته أو تغيّر المبلغ",
            "expires_on": self.today() + timedelta(days=self.rng.randint(2, 10)),
            "attempt_key": self.key(),
        }
        if self.chance(0.3) and permit.total > 2:
            share = D(self.rng.randint(30, 95)) / 100
            arguments["amount"] = (permit.total * share).quantize(CENT)
        replacement = self.call("permits.replace_permit", permits.replace_permit, **arguments)
        if replacement is not None and self.chance(0.1):
            self.again("permits.replace_permit", permits.replace_permit, replacement, **arguments)
        return True

    # Collecting.

    def op_collect(self) -> bool:
        issued = Permit.objects.filter(status="issued")
        if not self.chance(0.1):
            issued = issued.filter(expires_on__gte=self.today())
        certificate = issued.filter(kind="certificate")
        permit = self.pick(certificate if self.chance(0.1) and certificate.exists() else issued)
        if permit is None:
            return False
        department = self.department(permit.enrollment)
        actor = self.collector(department)
        own = permit.currency_id
        other = "USD" if own == "SDG" else "SDG"
        total = permit.total
        rate = treasury.current_rate("USD")
        mode = self.one_of(
            [
                (26, "cash"),
                (10, "change"),
                (12, "bank"),
                (8, "bank_over"),
                (10, "other_cash"),
                (4, "other_change"),
                (4, "other_bank"),
                (8, "mixed_cash"),
                (5, "cash_and_bank"),
                (4, "under"),
                (2, "no_rate"),
                (2, "old_rate"),
                (2, "cash_over_bank"),
                (2, "same_reference"),
                (1, "nothing"),
            ]
        )
        if rate is None and mode in (
            "other_cash",
            "other_change",
            "other_bank",
            "mixed_cash",
            "no_rate",
            "old_rate",
        ):
            mode = "cash"
        cash, bank = "cash", "bank"
        part = payments.Part
        over = D(self.rng.choice(["0.01", "10.00", "37.50", "100.00", "250.25", "1000.00"]))
        parts: list[payments.Part] = []
        extra: dict[str, Any] = {}
        if mode == "cash":
            parts = [part(cash, own, total)]
        elif mode == "change":
            parts = [part(cash, own, total + over)]
            back = self.one_of([(5, None), (3, own), (2, other)])
            if back is not None:
                extra["change_currency"] = back
            if (back or "SDG") != own and rate is not None:
                extra["rate_id"] = rate.pk
        elif mode in ("bank", "bank_over", "same_reference"):
            account = self.account(own)
            if account is None:
                return False
            reference = self.number("TRF")
            if mode == "same_reference":
                taken = (
                    Receipt.objects.filter(parts__bank_account=account)
                    .values_list("parts__bank_reference", flat=True)
                    .order_by("pk")
                    .first()
                )
                reference = taken or reference
            amount = total + (over if mode == "bank_over" else ZERO)
            parts = [part(bank, own, amount, account.pk, reference)]
        elif mode in ("other_cash", "other_change", "other_bank", "no_rate", "old_rate"):
            quote = self.call(
                "payments.quote", payments.quote, actor=actor, permit_id=permit.pk, currency=other
            )
            if quote is None:
                return True
            amount = quote.amount
            if mode == "other_change":
                amount += over if other == "USD" else over * 100
                back = self.one_of([(4, None), (3, own), (3, other)])
                if back is not None:
                    extra["change_currency"] = back
            if mode == "other_bank":
                account = self.account(other)
                if account is None:
                    return False
                parts = [part(bank, other, amount, account.pk, self.number("TRF"))]
            else:
                parts = [part(cash, other, amount)]
            if mode == "old_rate":
                old = treasury.ExchangeRate.objects.exclude(pk=quote.rate.pk).order_by("pk").first()
                extra["rate_id"] = old.pk if old else quote.rate.pk + 1000
            elif mode != "no_rate":
                extra["rate_id"] = quote.rate.pk
        elif mode == "mixed_cash":
            first = (total * D(self.rng.randint(15, 85)) / 100).quantize(CENT)
            rest = total - first
            if rest <= 0 or rate is None:
                return False
            parts = [
                part(cash, own, first),
                part(cash, other, treasury.paying(rest, own, other, rate)),
            ]
            extra["rate_id"] = rate.pk
        elif mode == "cash_and_bank":
            account = self.account(own)
            first = (total * D(self.rng.randint(15, 85)) / 100).quantize(CENT)
            if account is None or total - first <= 0:
                return False
            more = over if self.chance(0.4) else ZERO
            parts = [
                part(cash, own, first),
                part(bank, own, total - first + more, account.pk, self.number("TRF")),
            ]
        elif mode == "under":
            parts = [part(cash, own, max(total - D("1.00"), CENT))]
        elif mode == "cash_over_bank":
            account = self.account(own)
            if account is None:
                return False
            parts = [
                part(cash, own, total + D("10.00")),
                part(bank, own, D("5.00"), account.pk, self.number("TRF")),
            ]
        arguments = {
            "actor": actor,
            "permit_id": permit.pk,
            "parts": parts,
            "attempt_key": self.key(),
            **extra,
        }
        receipt = self.call("payments.collect", payments.collect, **arguments)
        if receipt is None:
            return True
        if self.chance(0.08):
            self.again("payments.collect", payments.collect, receipt, **arguments)
        if self.chance(0.06):
            # A collected permit, asked for again as a new request.
            self.call(
                "payments.collect", payments.collect, **{**arguments, "attempt_key": self.key()}
            )
        if self.chance(0.03):
            self.call(
                "payments.collect",
                payments.collect,
                **{**arguments, "parts": [part(cash, own, total + D("1.00"))]},
            )
        return True

    def op_collect_shut(self) -> bool:
        """A stranger at the counter: an account with no part in collecting."""
        permit = self.pick(Permit.objects.filter(status="issued"))
        if permit is None:
            return False
        self.call(
            "payments.collect",
            payments.collect,
            actor=self.who(self.rng.choice(["chief", "registrar.it", "academic", "newcomer"])),
            permit_id=permit.pk,
            parts=[payments.Part("cash", permit.currency_id, permit.total)],
            attempt_key=self.key(),
        )
        return True

    def paper(self, day: date) -> None:
        """One paper receipt of a day whose box is still open."""
        actor = self.who("finance" if self.chance(0.7) else "accountant")
        mode = self.one_of(
            [(35, "permit"), (25, "student"), (10, "unknown"), (10, "currency"), (10, "amount")]
        )
        values: dict[str, Any] = {
            "paper_number": self.number("ورقي-"),
            "business_date": day,
            "currency": "SDG",
            "amount": self.money(1000, 90000),
        }
        permit = self.pick(
            Permit.objects.filter(status="issued", expires_on__gte=day, created_at__date__lte=day)
        )
        enrollment = self.pick(Enrollment.objects.filter(admin_status="active"))
        if mode in ("permit", "amount") and permit is not None:
            values.update(
                written_permit=permit.number, currency=permit.currency_id, amount=permit.total
            )
            if mode == "amount":
                values["amount"] = permit.total + D("5.00")
        elif mode in ("student", "currency") and enrollment is not None:
            own = enrollment.currency_id
            values.update(written_student_no=enrollment.student.system_no, currency=own)
            if own == "USD":
                values["amount"] = self.money(10, 300)
            if self.chance(0.35):
                # A whole term on paper: credit that covers what the term owes.
                values["amount"] = D("700.00") if own == "USD" else D("700000.00")
            if mode == "currency":
                values["currency"] = "USD" if own == "SDG" else "SDG"
        else:
            values.update(written_name="دافع لم يُعرف اسمه في السجل")
        arguments = {
            "actor": actor,
            "paper": payments.Paper(**values),
            "attempt_key": self.key(),
        }
        posted = self.call(
            "payments.post_emergency_receipt", payments.post_emergency_receipt, **arguments
        )
        if posted is None:
            return
        if self.chance(0.15):
            self.again(
                "payments.post_emergency_receipt",
                payments.post_emergency_receipt,
                posted,
                **arguments,
            )
        if self.chance(0.2):
            # The same paper number, typed again as a new request.
            self.call(
                "payments.post_emergency_receipt",
                payments.post_emergency_receipt,
                **{**arguments, "attempt_key": self.key()},
            )

    def op_paper(self) -> bool:
        if self.box() is None:
            return False
        day = self.today()
        if self.chance(0.1):
            day = day + timedelta(days=1) if self.chance(0.5) else day - timedelta(days=1)
        self.paper(day)
        return True

    # Credit, discounts and decisions.

    def covered(self, holders: list[int]) -> list[tuple[int, int]]:
        """The (enrollment, term) pairs whose shares the student's credit pays in full."""
        balances = dict(
            CreditEntry.objects.filter(enrollment_id__in=holders)
            .values("enrollment_id")
            .annotate(balance=Sum("amount"))
            .values_list("enrollment_id", "balance")
        )
        dues = (
            Charge.objects.filter(
                enrollment_id__in=holders, fee_type__in=SHARES, term__year__status="open"
            )
            .values("enrollment_id", "term_id")
            .annotate(due=Sum(F("net") - F("paid")))
            .filter(due__gt=0)
            .order_by("enrollment_id", "term_id")
        )
        return [
            (row["enrollment_id"], row["term_id"])
            for row in dues
            if balances.get(row["enrollment_id"], D("0")) >= row["due"]
        ]

    def op_spend_credit(self) -> bool:
        holders = [
            row["enrollment_id"]
            for row in CreditEntry.objects.filter(
                enrollment__admin_status__in=["active", "graduated"]
            )
            .values("enrollment_id")
            .annotate(balance=Sum("amount"))
            .filter(balance__gt=0)
            .order_by("enrollment_id")
        ]
        if not holders:
            return False
        owing = sorted(
            set(
                Charge.objects.filter(
                    enrollment_id__in=holders, fee_type__in=SHARES, net__gt=F("paid")
                ).values_list("enrollment_id", flat=True)
            )
        )
        if owing and not self.chance(0.08):
            holders = owing
        covered = self.covered(holders)
        if covered and self.chance(0.6):
            # The case the command is for: the credit pays all the term still owes.
            chosen, term_of = self.rng.choice(covered)
            enrollment = Enrollment.objects.get(pk=chosen)
            charge = Charge.objects.filter(
                enrollment=enrollment, term_id=term_of, fee_type__in=SHARES, net__gt=F("paid")
            ).first()
        else:
            enrollment = Enrollment.objects.get(pk=self.rng.choice(holders))
            charge = (
                Charge.objects.filter(enrollment=enrollment, fee_type__in=SHARES, net__gt=F("paid"))
                .order_by("term__year__start_year", "term__half")
                .first()
            )
        if charge is None:
            registration = self.latest_registration(enrollment.pk)
            if registration is None:
                return False
            term_id = registration.term_id
        else:
            term_id = charge.term_id
        actor = self.registrar(self.department(enrollment))
        arguments = {
            "actor": actor,
            "enrollment_id": enrollment.pk,
            "term_id": term_id,
            "attempt_key": self.key(),
        }
        spent = self.call("permits.spend_credit", permits.spend_credit, **arguments)
        if spent is not None and self.chance(0.2):
            self.again("permits.spend_credit", permits.spend_credit, spent, **arguments)
        if spent is None and self.last_refusal == "CREDIT_SHORT":
            # Short of the term: the next permit takes it first.
            self.call(
                "permits.issue_permit",
                permits.issue_permit,
                actor=actor,
                enrollment_id=enrollment.pk,
                term_id=term_id,
                expires_on=self.expiry(),
                attempt_key=self.key(),
            )
        return True

    def op_discount(self) -> bool:
        mode = self.one_of([(70, "within"), (12, "above"), (8, "nobody"), (5, "fee"), (5, "twice")])
        charges = Charge.objects.filter(
            fee_type="tuition", term__year__status="open", enrollment__admin_status="active"
        )
        if mode == "twice":
            charges = charges.filter(discount__gt=0)
        elif mode == "fee":
            charges = Charge.objects.filter(fee_type="registration", term__year__status="open")
        else:
            charges = charges.filter(discount=0, net__gt=F("paid"))
        charge = self.pick(charges)
        if charge is None:
            return False
        department = self.department(charge.enrollment)
        own = {"IT": "registrar.it", "BA": "registrar.ba"}.get(department, "chief")
        in_force = DiscountDelegation.objects.in_force()
        actor = self.who(own)
        if not in_force.filter(registrar=actor).exists():
            # The chief registrar writes every department's files, and may hold one too.
            actor = self.who("chief")
        held = in_force.filter(registrar=actor).order_by("-pk").first()
        ceiling = held.max_percent if held else D("10")
        percent = D(self.rng.choice(["5", "7.5", "10", "12.5", "15", "20", "25", "30"]))
        percent = min(percent, ceiling)
        if mode == "above":
            percent = ceiling + D("5")
        if mode == "nobody":
            actor = self.who(self.rng.choice(["finance", "academic", "chief"]))
        arguments = {
            "actor": actor,
            "charge_id": charge.pk,
            "percent": percent,
            "reason": "تخفيض اصطناعي بقرار لجنة المنح",
            "attempt_key": self.key(),
        }
        discount = self.call("fees.discount_tuition", fees.discount_tuition, **arguments)
        if discount is not None and self.chance(0.15):
            self.again("fees.discount_tuition", fees.discount_tuition, discount, **arguments)
        return True

    def op_delegation(self) -> bool:
        academic = self.who("academic")
        if self.chance(0.2):
            held = self.pick(DiscountDelegation.objects.in_force())
            if held is not None:
                self.call(
                    "access.revoke_discount_delegation",
                    access.revoke_discount_delegation,
                    actor=academic,
                    delegation_id=held.pk,
                    reason="انتهى التكليف في الحِمل الاصطناعي",
                )
                return True
        names = ["registrar.it", "registrar.ba", "chief"]
        covered = set(
            DiscountDelegation.objects.in_force().values_list("registrar__email", flat=True)
        )
        without = [name for name in names if f"{name}@demo.metc" not in covered]
        name = self.rng.choice(without if without and self.chance(0.85) else names)
        self.call(
            "access.grant_discount_delegation",
            access.grant_discount_delegation,
            actor=academic if self.chance(0.9) else self.who("finance"),
            registrar_id=self.who(name).pk,
            max_percent=D(self.rng.choice(["10", "15", "25", "40"])),
            valid_from=self.today(),
            valid_to=self.today() + timedelta(days=self.rng.randint(3, 40)),
            reference=self.number("تفويض-"),
        )
        return True

    def studying(self) -> Any:
        return Enrollment.objects.filter(
            admin_status="active", registrations__term__year__status="open"
        )

    def op_freeze(self) -> bool:
        candidates = self.studying()
        if not self.chance(0.1):
            candidates = candidates.exclude(permits__status="issued")
        enrollment = self.pick(candidates)
        if enrollment is None:
            return False
        registration = self.latest_registration(enrollment.pk)
        if registration is None:
            return False
        arguments = {
            "actor": self.registrar(self.department(enrollment)),
            "enrollment_id": enrollment.pk,
            "term_id": registration.term_id,
            "expires_on": self.expiry(),
            "reason": "ظرف صحي موثق (اصطناعي)",
            "attempt_key": self.key(),
            "reference": self.number("تجميد-"),
        }
        decision = self.call("permits.request_freeze", permits.request_freeze, **arguments)
        if decision is not None and self.chance(0.15):
            self.again("permits.request_freeze", permits.request_freeze, decision, **arguments)
        return True

    def op_unfreeze(self) -> bool:
        enrollment = self.pick(Enrollment.objects.filter(admin_status="frozen"))
        if enrollment is None:
            return False
        actor = self.registrar(self.department(enrollment))
        lifted = self.call(
            "students.unfreeze",
            students.unfreeze,
            actor=actor,
            enrollment_id=enrollment.pk,
            reason="انتهى الظرف (اصطناعي)",
            reference=self.number("فك-"),
        )
        if lifted is not None and self.chance(0.7):
            self.register(enrollment, actor)
        return True

    def op_withdraw(self) -> bool:
        candidates = self.studying()
        if not self.chance(0.1):
            candidates = candidates.exclude(permits__status="issued")
        enrollment = self.pick(candidates)
        if enrollment is None:
            return False
        registration = self.latest_registration(enrollment.pk)
        if registration is None:
            return False
        cause = self.one_of([(70, "voluntary"), (12, "dropout"), (8, "death"), (5, "other")])
        arguments: dict[str, Any] = {
            "actor": self.registrar(self.department(enrollment)),
            "enrollment_id": enrollment.pk,
            "cause": cause,
            "reason": "طلب انسحاب اصطناعي",
            "attempt_key": self.key(),
        }
        if cause == "voluntary":
            arguments.update(term_id=registration.term_id, expires_on=self.expiry())
        elif not self.chance(0.1):
            arguments.update(reference=self.number("قرار-"))
        decision = self.call("permits.request_withdrawal", permits.request_withdrawal, **arguments)
        if decision is not None and self.chance(0.15):
            self.again(
                "permits.request_withdrawal", permits.request_withdrawal, decision, **arguments
            )
        return True

    def op_return(self) -> bool:
        enrollment = self.pick(Enrollment.objects.filter(admin_status="withdrawn"))
        if enrollment is None:
            return False
        self.call(
            "students.return_from_withdrawal",
            students.return_from_withdrawal,
            actor=self.registrar(self.department(enrollment)),
            enrollment_id=enrollment.pk,
            reason="عاد بعد الانسحاب (اصطناعي)",
            reference=self.number("عودة-"),
        )
        return True

    def op_cancel_request(self) -> bool:
        waiting = StatusDecision.objects.filter(state="awaiting_payment")
        decision = self.pick(waiting if self.chance(0.9) else StatusDecision.objects.all())
        if decision is None:
            return False
        self.call(
            "permits.cancel_request",
            permits.cancel_request,
            actor=self.registrar(self.department(decision.enrollment)),
            decision_id=decision.pk,
            reason="عدل الطالب عن طلبه (اصطناعي)",
        )
        return True

    def op_unsuspend(self) -> bool:
        enrollment = self.pick(Enrollment.objects.filter(admin_status="financially_suspended"))
        if enrollment is None:
            return False
        self.call(
            "students.unsuspend",
            students.unsuspend,
            actor=self.registrar(self.department(enrollment)),
            enrollment_id=enrollment.pk,
            reason="سُوّي وضعه (اصطناعي)",
            reference=self.number("رفع-"),
        )
        return True

    def op_transfer(self) -> bool:
        """An internal transfer, more often of a student who has paid something of the term."""
        candidates = self.studying().exclude(permits__status="issued")
        if self.chance(0.7):
            candidates = candidates.filter(charges__paid__gt=0)
        enrollment = self.pick(candidates)
        if enrollment is None:
            return False
        registration = self.latest_registration(enrollment.pk)
        if registration is None:
            return False
        own = self.department(enrollment)
        targets = Program.objects.filter(
            tariffs__cohort_year_id=enrollment.admission_year_id,
            tariffs__currency_id=enrollment.currency_id,
        ).exclude(pk=enrollment.program_id)
        actor = self.who("chief")
        if self.chance(0.6):
            actor = self.registrar(own)
            if self.chance(0.85):
                targets = targets.filter(department__code=own)
        program = self.pick(targets if self.chance(0.95) else Program.objects.all())
        if program is None:
            return False
        arguments = {
            "actor": actor,
            "enrollment_id": enrollment.pk,
            "program_id": program.pk,
            "term_id": registration.term_id,
            "reason": "رغبة الطالب بعد موافقة القسمين (اصطناعي)",
            "reference": self.number("تحويل-"),
            "attempt_key": self.key(),
        }
        moved = self.call("payments.transfer_program", payments.transfer_program, **arguments)
        if moved is not None and self.chance(0.2):
            self.again("payments.transfer_program", payments.transfer_program, moved, **arguments)
        return True

    def op_examinee(self) -> bool:
        """A student who sits a year's exams without studying it, and the permit for the fee."""
        years = self.open_years()
        if not years:
            return False
        year = self.rng.choice(years)
        standing = ExternalExaminee.objects.filter(ends_on__isnull=True, year=year)
        examinee = self.pick(standing) if self.chance(0.6) else None
        if examinee is None:
            enrollment = self.pick(
                Enrollment.objects.filter(
                    admin_status="active", study_start_year__start_year__lte=year.start_year
                ).exclude(registrations__term__year=year)
            )
            if enrollment is None:
                return False
            self.call(
                "students.mark_external_examinee",
                students.mark_external_examinee,
                actor=self.registrar(self.department(enrollment)),
                enrollment_id=enrollment.pk,
                year_id=year.pk,
                reason="يمتحن من الخارج (اصطناعي)",
                reference=self.number("ممتحن-"),
            )
            return True
        enrollment = examinee.enrollment
        actor = self.registrar(self.department(enrollment))
        if self.chance(0.1):
            self.call(
                "students.end_external_examinee",
                students.end_external_examinee,
                actor=actor,
                examinee_id=examinee.pk,
                reason="عاد إلى الدراسة (اصطناعي)",
            )
            return True
        term = Term.objects.get(year=year, half=self.rng.choice([1, 2]))
        arguments = {
            "actor": actor,
            "enrollment_id": enrollment.pk,
            "term_id": term.pk,
            "expires_on": self.expiry(),
            "attempt_key": self.key(),
        }
        permit = self.call("permits.issue_exam_permit", permits.issue_exam_permit, **arguments)
        if permit is None and self.last_refusal == "CREDIT_COVERS_DUE":
            self.call(
                "permits.spend_credit",
                permits.spend_credit,
                actor=actor,
                enrollment_id=enrollment.pk,
                term_id=term.pk,
                attempt_key=self.key(),
            )
        return True

    def op_graduate(self) -> bool:
        ready = [
            registration.enrollment_id
            for registration in TermRegistration.objects.studied()
            .filter(
                enrollment__admin_status="active",
                semester_no=F("enrollment__program__last_semester_no"),
            )
            .order_by("pk")
        ]
        if ready and self.chance(0.9):
            enrollment = Enrollment.objects.get(pk=self.rng.choice(ready))
        else:
            enrollment = self.pick(self.studying())
        if enrollment is None:
            return False
        self.call(
            "students.graduate",
            students.graduate,
            actor=self.registrar(self.department(enrollment)),
            enrollment_id=enrollment.pk,
            reason="أكمل متطلبات التخرج (اصطناعي)",
            reference=self.number("تخرج-"),
        )
        return True

    def op_review(self) -> bool:
        """The academic review that follows a direct move between years."""
        pending = TermRegistration.objects.filter(academic_decision="pending_review")
        paid = [
            row.pk
            for row in pending.order_by("pk")
            if Charge.objects.filter(
                enrollment_id=row.enrollment_id, term_id=row.term_id, paid__gt=0
            ).exists()
        ]
        if paid and self.chance(0.5):
            # A suspension with money to move: what was paid becomes credit.
            registration = TermRegistration.objects.get(pk=self.rng.choice(paid))
            weights = [(75, "suspend"), (15, "approved"), (10, "repeat")]
        else:
            registration = self.pick(
                pending if self.chance(0.92) else TermRegistration.objects.studied()
            )
            weights = [(45, "suspend"), (35, "approved"), (20, "repeat")]
        if registration is None:
            return False
        actor = self.registrar(self.department(registration.enrollment))
        outcome = self.one_of(weights)
        if outcome == "suspend":
            arguments = {
                "actor": actor,
                "registration_id": registration.pk,
                "reason": "قرار لجنة النتائج: تعليق أكاديمي (اصطناعي)",
                "reference": self.number("نتائج-"),
                "attempt_key": self.key(),
            }
            done = self.call(
                "payments.suspend_after_promotion", payments.suspend_after_promotion, **arguments
            )
            if done is not None and self.chance(0.2):
                self.again(
                    "payments.suspend_after_promotion",
                    payments.suspend_after_promotion,
                    done,
                    **arguments,
                )
            return True
        self.call(
            "students.correct_registration",
            students.correct_registration,
            actor=actor,
            registration_id=registration.pk,
            outcome=outcome,
            reason="مراجعة أكاديمية بعد الترحيل (اصطناعي)",
            reference=self.number("نتائج-"),
        )
        return True

    # Certificates, one step of one request at a time.

    def op_certificate(self) -> bool:
        if self.chance(0.3) or not CertificateRequest.objects.exists():
            kinds = list(CertificateKind.objects.filter(is_active=True).order_by("pk"))
            pool = Enrollment.objects.filter(registrations__isnull=False)
            if self.chance(0.4):
                pool = pool.filter(admin_status__in=["graduated", "withdrawn", "transferred"])
            enrollment = self.pick(pool) or self.pick(Enrollment.objects.all())
            if enrollment is None or not kinds:
                return False
            kind = self.rng.choice(kinds)
            student = enrollment.student
            self.call(
                "certificates.submit_request",
                certificates.submit_request,
                actor=self.registrar(self.department(enrollment)),
                enrollment_id=enrollment.pk,
                kind_id=kind.pk,
                wording=certificates.Wording(
                    name_ar=student.name_ar,
                    name_en=student.name_en,
                    specialisation=enrollment.program.name,
                    passport_no=f"P{enrollment.pk:07d}" if kind.needs_passport else "",
                ),
                attempt_key=self.key(),
            )
            return True
        final = ["delivered", "closed_ineligible", "cancelled"]
        running = CertificateRequest.objects.exclude(status__in=final)
        request = self.pick(running)
        if request is None:
            return False
        if self.chance(0.5):
            request = max(running.order_by("pk"), key=lambda one: STAGES.get(one.status, 0))
        enrollment = request.enrollment
        department = self.department(enrollment)
        registrar, finance = self.registrar(department), self.collector(department)
        c, key, status = certificates, self.key(), request.status
        common = {"request_id": request.pk, "attempt_key": key}
        if self.chance(0.04):
            self.call(
                "certificates.cancel_request",
                c.cancel_request,
                actor=registrar,
                reason="عدل الطالب عن الطلب (اصطناعي)",
                **common,
            )
        elif status == "submitted" or (status == "settlement" and fees.owed(enrollment) <= 0):
            self.call(
                "certificates.refer_to_finance",
                c.refer_to_finance,
                actor=registrar,
                version=request.version,
                **common,
            )
        elif status == "finance_review":
            self.call("certificates.review_dues", c.review_dues, actor=finance, **common)
        elif status == "settlement":
            if self.open_permit(enrollment.pk) is None or self.chance(0.1):
                self.settlement(enrollment, registrar)
            else:
                self.call(
                    "certificates.refer_to_finance",
                    c.refer_to_finance,
                    actor=registrar,
                    version=request.version,
                    **common,
                )
        elif status in ("cleared", "returned_to_registrar"):
            self.call(
                "certificates.refer_to_academic",
                c.refer_to_academic,
                actor=registrar,
                version=request.version if self.chance(0.95) else request.version + 1,
                **common,
            )
        elif status == "academic_review":
            outcome = self.one_of([(75, "eligible"), (15, "incomplete"), (10, "ineligible")])
            self.call(
                "certificates.decide_eligibility",
                c.decide_eligibility,
                actor=self.who("academic" if self.chance(0.95) else "chief"),
                outcome=outcome,
                reason="" if outcome == "eligible" else "ينقصه مقرر (اصطناعي)",
                **common,
            )
        elif status in ("eligible", "fee_due"):
            if status == "fee_due" and self.chance(0.6):
                self.call("certificates.confirm_fee", c.confirm_fee, actor=finance, **common)
                return True
            years = self.open_years()
            term = Term.objects.filter(year=self.rng.choice(years)).order_by("half").first()
            self.call(
                "certificates.issue_fee_permit",
                c.issue_fee_permit,
                actor=registrar,
                expires_on=self.expiry(),
                term_id=term.pk if term and (status == "eligible" or self.chance(0.5)) else None,
                **common,
            )
        elif status == "ready_to_print":
            self.call(
                "certificates.record_print",
                c.record_print,
                actor=registrar,
                printed_on=self.today(),
                note="مطبعة خارجية (اصطناعي)",
                **common,
            )
        elif status == "printed":
            self.call(
                "certificates.record_delivery",
                c.record_delivery,
                actor=registrar,
                delivered_on=self.today(),
                received_by="الطالب نفسه",
                **common,
            )
        return True

    def settlement(self, enrollment: Enrollment, actor: User) -> Any:
        arguments = {
            "actor": actor,
            "enrollment_id": enrollment.pk,
            "expires_on": self.expiry(),
            "attempt_key": self.key(),
        }
        permit = self.call(
            "permits.issue_settlement_permit", permits.issue_settlement_permit, **arguments
        )
        if permit is not None and self.chance(0.2):
            self.again(
                "permits.issue_settlement_permit",
                permits.issue_settlement_permit,
                permit,
                **arguments,
            )
        return permit

    def op_settlement(self) -> bool:
        """Everything a student still owes, on one permit: a graduate, one who left, or anyone."""
        owing = Enrollment.objects.filter(charges__net__gt=F("charges__paid"))
        if self.chance(0.6):
            owing = owing.exclude(admin_status="active")
        enrollment = self.pick(owing.exclude(permits__status="issued")) or self.pick(owing)
        if enrollment is None:
            return False
        self.settlement(enrollment, self.registrar(self.department(enrollment)))
        return True

    # The treasury and the banks.

    def op_rate(self) -> bool:
        current = treasury.current_rate("USD")
        base = current.rate if current else D("2500")
        move = D(self.rng.randint(-40, 60)) / 1000
        rate = (base * (1 + move)).quantize(D(self.rng.choice(["1", "0.01", "0.000001"])))
        mode = self.one_of([(85, "new"), (6, "same"), (4, "base"), (3, "zero"), (2, "stranger")])
        self.call(
            "treasury.set_rate",
            treasury.set_rate,
            actor=self.who("accountant" if mode == "stranger" else "finance"),
            currency="SDG" if mode == "base" else "USD",
            rate=base if mode == "same" else ZERO if mode == "zero" else rate,
            note="سعر اصطناعي",
        )
        return True

    def op_deposit(self) -> bool:
        if self.box() is None:
            return False
        currency = "SDG" if self.chance(0.65) else "USD"
        account = self.account(currency)
        held = self.on_hand(currency)
        if account is None:
            return False
        mode = self.one_of([(80, "some"), (8, "more"), (6, "currency"), (6, "date")])
        if held <= 0 and mode == "some":
            return False
        amount = (held * D(self.rng.randint(10, 90)) / 100).quantize(CENT)
        if mode == "more":
            amount = held + D("1.00")
        if mode == "currency":
            currency = "USD" if currency == "SDG" else "SDG"
        new = treasury.NewDeposit(
            bank_account_id=account.pk,
            currency=currency,
            amount=max(amount, CENT),
            reference=self.number("DEP"),
            bank_date=self.today()
            + timedelta(days=30 if mode == "date" else self.rng.choice([0, 0, 0, 1, 2, 3])),
            note="إيداع اصطناعي",
        )
        actor = self.who("accountant" if self.chance(0.5) else "finance")
        arguments = {"actor": actor, "new": new, "attempt_key": self.key()}
        made = self.call("treasury.deposit", treasury.deposit, **arguments)
        if made is None:
            return True
        if self.chance(0.15):
            self.again("treasury.deposit", treasury.deposit, made, **arguments)
        if self.chance(0.1):
            # The bank's slip, entered a second time as a new request.
            self.call(
                "treasury.deposit", treasury.deposit, **{**arguments, "attempt_key": self.key()}
            )
        return True

    def op_withdraw_bank(self) -> bool:
        if self.box() is None:
            return False
        account = self.pick(BankAccount.objects.all())
        if account is None:
            return False
        available = treasury.bank_balance(account, on=self.today())
        mode = self.one_of([(78, "some"), (10, "more"), (6, "paperless"), (6, "stranger")])
        if available <= 0 and mode == "some":
            return False
        amount = (available * D(self.rng.randint(2, 25)) / 100).quantize(CENT)
        if mode == "more":
            amount = available + D("1.00")
        new = treasury.NewWithdrawal(
            bank_account_id=account.pk,
            amount=max(amount, CENT),
            reference=self.number("CHQ"),
            approval_reference="" if mode == "paperless" else self.number("تصديق-"),
            note="سحب اصطناعي للخزينة",
        )
        actor = self.who("chief" if mode == "stranger" else "finance")
        arguments = {"actor": actor, "new": new, "attempt_key": self.key()}
        made = self.call("treasury.withdraw", treasury.withdraw, **arguments)
        if made is None:
            return True
        if self.chance(0.15):
            self.again("treasury.withdraw", treasury.withdraw, made, **arguments)
        if self.chance(0.1):
            self.call(
                "treasury.withdraw", treasury.withdraw, **{**arguments, "attempt_key": self.key()}
            )
        return True

    def op_between(self) -> bool:
        accounts = list(BankAccount.objects.filter(is_active=True).order_by("pk"))
        if len(accounts) < 2:
            return False
        sending = self.rng.choice(accounts)
        cross = self.chance(0.45)
        others = [
            a
            for a in accounts
            if a.pk != sending.pk and (a.currency_id != sending.currency_id) == cross
        ]
        if not others:
            return False
        receiving = self.rng.choice(others)
        available = treasury.bank_balance(sending, on=self.today())
        mode = self.one_of([(78, "some"), (8, "more"), (5, "same"), (5, "unequal"), (4, "bare")])
        if available <= 0 and mode == "some":
            return False
        amount = max((available * D(self.rng.randint(2, 30)) / 100).quantize(CENT), CENT)
        if mode == "more":
            amount = available + D("1.00")
        received: Decimal | None = None
        if cross and mode != "bare":
            rate = treasury.current_rate("USD")
            if rate is None:
                return False
            worth = treasury.worth(amount, sending.currency_id, receiving.currency_id, rate)
            # The bank's own rate is a little off the approved one.
            received = max((worth * D(self.rng.randint(970, 1010)) / 1000).quantize(CENT), CENT)
        elif not cross and mode == "unequal":
            received = amount - D("1.00") if amount > 1 else amount + D("1.00")
        fee: Decimal | None = None
        side = ""
        if self.chance(0.55):
            side = self.rng.choice(["from", "to"])
            unit = (
                D("1")
                if (sending if side == "from" else receiving).currency_id == "USD"
                else D("500")
            )
            fee = (unit * D(self.rng.randint(1, 30))).quantize(CENT) + (
                D("0.25") if self.chance(0.3) else ZERO
            )
        new = treasury.NewAccountTransfer(
            from_account_id=sending.pk,
            to_account_id=sending.pk if mode == "same" else receiving.pk,
            amount=amount,
            reference=self.number("BTW"),
            received_amount=received,
            bank_date=self.today() + timedelta(days=self.rng.choice([0, 0, 1, 2])),
            fee_amount=fee,
            fee_side=side,
            note="تحويل اصطناعي بين الحسابين",
        )
        actor = self.who("accountant" if self.chance(0.4) else "finance")
        arguments = {"actor": actor, "new": new, "attempt_key": self.key()}
        made = self.call(
            "treasury.move_between_accounts", treasury.move_between_accounts, **arguments
        )
        if made is None:
            return True
        if self.chance(0.15):
            self.again(
                "treasury.move_between_accounts", treasury.move_between_accounts, made, **arguments
            )
        if self.chance(0.1):
            self.call(
                "treasury.move_between_accounts",
                treasury.move_between_accounts,
                **{**arguments, "attempt_key": self.key()},
            )
        return True

    def op_reconcile(self) -> bool:
        account = self.pick(BankAccount.objects.all())
        if account is None:
            return False
        latest = (
            BankReconciliation.objects.filter(bank_account=account)
            .order_by("-statement_date")
            .values_list("statement_date", flat=True)
            .first()
        )
        earliest = (latest + timedelta(days=1)) if latest else account.opening_date
        yesterday = self.today() - timedelta(days=1)
        mode = self.one_of(
            [(62, "match"), (18, "explained"), (8, "bare"), (6, "again"), (4, "today"), (2, "who")]
        )
        if earliest > yesterday and mode in ("match", "explained", "bare"):
            mode = "again" if latest else "today"
        day = yesterday
        if earliest < yesterday and self.chance(0.4):
            day = earliest + timedelta(days=self.rng.randrange((yesterday - earliest).days + 1))
        if mode == "again" and latest:
            day = latest
        if mode == "today":
            day = self.today()
        ledger = treasury.bank_balance(account, on=day)
        off = ZERO
        if mode in ("explained", "bare"):
            off = D(self.rng.choice(["-250.00", "12.50", "1000.00", "-0.75"]))
            if ledger + off < 0:
                off = -off
        new = treasury.NewReconciliation(
            bank_account_id=account.pk,
            statement_date=day,
            bank_balance=ledger + off,
            reference=self.number("كشف-"),
            explanation="عمولة لم تُقيَّد بعد في الدفتر (اصطناعي)" if mode == "explained" else "",
        )
        actor = self.who("accountant" if mode == "who" else "finance")
        arguments = {"actor": actor, "new": new, "attempt_key": self.key()}
        made = self.call("treasury.reconcile", treasury.reconcile, **arguments)
        if made is not None and self.chance(0.2):
            self.again("treasury.reconcile", treasury.reconcile, made, **arguments)
        return True

    def op_new_account(self) -> bool:
        held = self.pick(BankAccount.objects.all())
        if held is not None and self.chance(0.5):
            # An account the college already has.
            new = treasury.NewBankAccount(
                bank_name=held.bank_name,
                account_name="حساب مكرر",
                account_no=held.account_no,
                currency=held.currency_id,
                opening_balance=ZERO,
                opening_date=self.today(),
            )
            self.call(
                "treasury.open_bank_account",
                treasury.open_bank_account,
                actor=self.who("finance"),
                new=new,
                attempt_key=self.key(),
            )
            return True
        currency = self.rng.choice(["SDG", "USD"])
        balance = self.money(0, 2000) * (1 if currency == "USD" else 1000)
        self.open_account("بنك أم درمان", "حساب إضافي", currency, balance)
        return True

    # Spending.

    def op_expense(self) -> bool:
        finance, keeper = self.who("finance"), self.who("accountant")
        kinds = list(ExpenseType.objects.filter(is_active=True).order_by("pk"))
        open_requests = ExpenseRequest.objects.filter(status__in=["awaiting_approval", "approved"])
        if kinds and (self.chance(0.3) or not open_requests.exists()):
            currency = "SDG" if self.chance(0.8) else "USD"
            held = self.on_hand(currency)
            amount = self.money(5, 400) * (1 if currency == "USD" else 100)
            if held > 0 and self.chance(0.6):
                amount = max((held * D(self.rng.randint(1, 20)) / 100).quantize(CENT), CENT)
            if self.chance(0.07):
                amount = held + self.money(1000, 5000)
            new = expenses.NewRequest(
                type_id=self.rng.choice(kinds).pk,
                payee=f"مورّد اصطناعي {self.rng.randint(1, 40)}",
                purpose="مشتريات اصطناعية للحِمل",
                expense_date=self.today(),
                currency=currency,
                amount=amount,
            )
            arguments = {
                "actor": keeper if self.chance(0.5) else finance,
                "new": new,
                "attempt_key": self.key(),
            }
            made = self.call(
                "expenses.submit_expense_request", expenses.submit_expense_request, **arguments
            )
            if made is not None and self.chance(0.15):
                self.again(
                    "expenses.submit_expense_request",
                    expenses.submit_expense_request,
                    made,
                    **arguments,
                )
            return True
        request = self.pick(open_requests)
        if request is None:
            return False
        version = request.version if self.chance(0.93) else request.version + 1
        waiting = request.status == "awaiting_approval"
        step = self.one_of(
            [(55, "approve"), (15, "pay"), (15, "change"), (15, "cancel")]
            if waiting
            else [(75, "pay"), (10, "change"), (8, "cancel"), (7, "approve")]
        )
        if step == "approve":
            self.call(
                "expenses.record_paper_approval",
                expenses.record_paper_approval,
                actor=finance if self.chance(0.93) else keeper,
                request_id=request.pk,
                version=version,
                reference=self.number("تصديق-"),
                approved_on=self.today() - timedelta(days=self.rng.choice([0, 0, 0, 0, 0, 1, -1])),
                attempt_key=self.key(),
            )
        elif step == "pay":
            arguments = {
                "actor": keeper if self.chance(0.6) else finance,
                "request_id": request.pk,
                "version": version,
                "note": "صُرف نقداً (اصطناعي)",
                "attempt_key": self.key(),
            }
            voucher = self.call(
                "expenses.pay_expense_request", expenses.pay_expense_request, **arguments
            )
            if voucher is None:
                return True
            if self.chance(0.2):
                self.again(
                    "expenses.pay_expense_request",
                    expenses.pay_expense_request,
                    voucher,
                    **arguments,
                )
            if self.chance(0.15):
                self.call(
                    "expenses.pay_expense_request",
                    expenses.pay_expense_request,
                    **{**arguments, "attempt_key": self.key()},
                )
        elif step == "change":
            new = expenses.NewRequest(
                type_id=request.type_id,
                payee=request.payee,
                purpose=request.purpose + " (معدَّل)",
                expense_date=self.today(),
                currency=request.currency_id,
                amount=(request.amount * D(self.rng.randint(50, 150)) / 100).quantize(CENT),
            )
            self.call(
                "expenses.change_expense_request",
                expenses.change_expense_request,
                actor=keeper if self.chance(0.5) else finance,
                request_id=request.pk,
                version=version,
                new=new,
                attempt_key=self.key(),
            )
        else:
            self.call(
                "expenses.cancel_expense_request",
                expenses.cancel_expense_request,
                actor=finance,
                request_id=request.pk,
                reason="لم تعد الحاجة قائمة (اصطناعي)",
                attempt_key=self.key(),
            )
        return True

    # The year's own steps, on fixed days of the run.

    def promote_within(self) -> None:
        chief = self.who("chief")
        for year in self.open_years():
            if not TermRegistration.objects.filter(term__year=year, term__half=1).exists():
                continue
            self.call(
                "fees.promote_within_year", fees.promote_within_year, actor=chief, year_id=year.pk
            )

    def open_next_year(self) -> AcademicYear | None:
        chief = self.who("chief")
        latest = AcademicYear.objects.order_by("-start_year").first()
        if latest is None:
            return None
        start = latest.start_year + 1
        year = self.call(
            "college.open_year",
            college.open_year,
            actor=chief,
            start_year=start,
            registration_fee={"SDG": D("120000.00"), "USD": D("120.00")},
            first_term_start=date(start, 9, 1),
            second_term_start=date(start + 1, 2, 1),
        )
        if year is None:
            return None
        for program in (
            Program.objects.filter(tariffs__cohort_year=latest).distinct().order_by("pk")
        ):
            amounts = {
                tariff.currency_id: (tariff.annual_amount * D("1.1")).quantize(D("1"))
                for tariff in program.tariffs.filter(cohort_year=latest)
            }
            self.call(
                "college.set_tariff",
                college.set_tariff,
                actor=chief,
                program_id=program.pk,
                cohort_year_id=year.pk,
                amounts=amounts,
            )
        self.year_fees(year, D("1.2"))
        self.certificate_fees(year)
        return year

    def promote_between(self, *, review_first: bool) -> None:
        chief = self.who("chief")
        years = self.open_years()
        if len(years) < 2:
            return
        year = years[-1]
        arguments: dict[str, Any] = {"actor": chief, "year_id": year.pk, "mode": "direct"}
        if review_first:
            preview = fees.between_years_preview(chief, year.pk)
            moving = [row.source.enrollment_id for row in preview.moving]
            self.rng.shuffle(moving)
            third = max(1, len(moving) // 4) if moving else 0
            arguments.update(
                mode="review_first",
                repeat=sorted(moving[:third]),
                suspended=sorted(moving[third : 2 * third]),
                reference=self.number("كشف-نتائج-"),
            )
        self.call("fees.promote_between_years", fees.promote_between_years, **arguments)

    def close_first_year(self) -> None:
        year = AcademicYear.objects.order_by("start_year").first()
        if year is None:
            return
        if self.empty_before_close:
            # As the registry would before a close: no permit of the year is left open.
            for permit in Permit.objects.filter(year=year, status="issued").order_by("pk"):
                actor = self.who("chief")
                if permit.decision_id is not None and permit.decision.state == "awaiting_payment":
                    self.call(
                        "permits.cancel_request",
                        permits.cancel_request,
                        actor=actor,
                        decision_id=permit.decision_id,
                        reason="أُلغي قبل إغلاق العام (اصطناعي)",
                    )
                else:
                    self.call(
                        "permits.cancel_permit",
                        permits.cancel_permit,
                        actor=actor,
                        permit_id=permit.pk,
                        reason="أُلغي قبل إغلاق العام (اصطناعي)",
                    )
        self.call(
            "permits.close_year",
            permits.close_year,
            actor=self.who("chief"),
            year_id=year.pk,
            reference=self.number("إغلاق-"),
        )

    # The run.

    def operations(self) -> list[tuple[float, Any]]:
        return [
            (10, self.op_admit),
            (3, self.op_register),
            (1, self.op_docs),
            (11, self.op_issue),
            (1.2, self.op_batch),
            (2.5, self.op_cancel_permit),
            (3.5, self.op_replace_permit),
            (24, self.op_collect),
            (0.6, self.op_collect_shut),
            (2.5, self.op_paper),
            (2.5, self.op_spend_credit),
            (4, self.op_discount),
            (0.6, self.op_delegation),
            (2.2, self.op_freeze),
            (1.2, self.op_unfreeze),
            (2.2, self.op_withdraw),
            (0.8, self.op_return),
            (0.8, self.op_cancel_request),
            (0.3, self.op_unsuspend),
            (3, self.op_transfer),
            (2.2, self.op_examinee),
            (1, self.op_graduate),
            (2.5, self.op_review),
            (7, self.op_certificate),
            (1.5, self.op_settlement),
            (1.5, self.op_rate),
            (2.5, self.op_deposit),
            (1.5, self.op_withdraw_bank),
            (2.5, self.op_between),
            (1.8, self.op_reconcile),
            (0.2, self.op_new_account),
            (4, self.op_expense),
        ]

    def one_step(self) -> None:
        for _ in range(8):
            operation = self.one_of(self.operations())
            try:
                if operation():
                    return
            except Exception:
                self.script_errors.append(
                    f"step {self.step} {operation.__name__}: {traceback.format_exc()}"
                )
                return
        self.idle += 1

    def scheduled(self, index: int) -> None:
        """What the registry does once, on its day: the import, the batch, the moves."""
        marks = {
            "import": 1,
            "batch": 2,
            "within": max(3, round(self.days * 0.35)),
            "next_year": max(4, round(self.days * 0.55)),
            "again": max(5, round(self.days * 0.8)),
            "close": self.days - 1,
        }
        if index == 0:
            self.set_up()
        if index == marks["import"]:
            self.import_opening()
        if index == marks["batch"]:
            self.batch(AcademicYear.objects.get(start_year=2026).pk, 1)
        if index == marks["within"]:
            self.promote_within()
            self.batch(AcademicYear.objects.get(start_year=2026).pk, 2)
        if index == marks["next_year"]:
            self.promote_within()
            if self.open_next_year() is not None:
                self.promote_between(review_first=False)
        if index == marks["again"]:
            self.promote_within()
            self.promote_between(review_first=True)
        if index == marks["close"] and not self.empty_before_close:
            self.close_first_year()

    def run(self) -> None:
        for name in (
            "chief",
            "finance",
            "registrar.it",
            "registrar.ba",
            "accountant",
            "academic",
            "newcomer",
        ):
            self.people[name] = User.objects.get(email=f"{name}@demo.metc")
        per_day = max(1, math.ceil(self.steps / self.days))
        gap = timedelta(hours=8) / (per_day + 2)
        self.pace = max(1, min(20, int(gap.total_seconds() // 6)))
        for index in range(self.days):
            day = self.day(index)
            opening = datetime.combine(day, time(8, 0), tzinfo=KHARTOUM)
            CLOCK.at_least(opening)
            if self.today() != day:
                raise SystemExit(f"The clock overran: it is {self.today()} and day {day} began.")
            try:
                self.begin_day(index)
                self.scheduled(index)
            except Exception:
                self.script_errors.append(f"day {day} opening: {traceback.format_exc()}")
            for turn in range(per_day):
                if self.step >= self.steps:
                    break
                CLOCK.at_least(opening + gap * (turn + 1))
                self.step += 1
                self.one_step()
            try:
                if index == self.days - 1 and self.empty_before_close:
                    self.close_first_year()
                self.end_day(index)
            except Exception:
                self.script_errors.append(f"day {day} closing: {traceback.format_exc()}")
            if self.today() != day:
                raise SystemExit(f"The clock overran day {day}: fewer steps a day, or more days.")


# What the run left.


def counted(sql: str) -> list[tuple[Any, ...]]:
    with connection.cursor() as cursor:
        cursor.execute(sql)
        return list(cursor.fetchall())


KINDS: tuple[tuple[str, str], ...] = (
    (
        "paid moves (internal transfer)",
        "SELECT count(*) FROM payments_paidmove WHERE reason = 'transfer'",
    ),
    (
        "paid moves (academic suspension)",
        "SELECT count(*) FROM payments_paidmove WHERE reason = 'academic_suspension'",
    ),
    ("paid move lines", "SELECT count(*) FROM payments_paidmoveline"),
    ("bank reconciliations", "SELECT count(*) FROM treasury_bankreconciliation"),
    (
        "bank reconciliations with a difference",
        "SELECT count(*) FROM treasury_bankreconciliation WHERE difference <> 0",
    ),
    ("bank fees", "SELECT count(*) FROM treasury_bankfee"),
    (
        "transfers between two accounts, one currency",
        "SELECT count(*) FROM treasury_transfer t JOIN treasury_bankaccount a ON a.id ="
        " t.from_account_id JOIN treasury_bankaccount b ON b.id = t.to_account_id"
        " WHERE t.kind = 'between' AND a.currency_id = b.currency_id",
    ),
    (
        "transfers between two accounts, two currencies",
        "SELECT count(*) FROM treasury_transfer t JOIN treasury_bankaccount a ON a.id ="
        " t.from_account_id JOIN treasury_bankaccount b ON b.id = t.to_account_id"
        " WHERE t.kind = 'between' AND a.currency_id <> b.currency_id",
    ),
    ("deposits", "SELECT count(*) FROM treasury_transfer WHERE kind = 'deposit'"),
    ("bank withdrawals", "SELECT count(*) FROM treasury_bankwithdrawal"),
    (
        "emergency receipts: allocated",
        "SELECT count(*) FROM payments_emergencyreceipt WHERE outcome = 'allocated'",
    ),
    (
        "emergency receipts: became credit",
        "SELECT count(*) FROM payments_emergencyreceipt WHERE outcome = 'credited'",
    ),
    (
        "emergency receipts: held",
        "SELECT count(*) FROM payments_emergencyreceipt WHERE outcome = 'held'",
    ),
    (
        "emergency receipts of an earlier day than their posting",
        "SELECT count(*) FROM payments_emergencyreceipt"
        " WHERE business_date < (posted_at AT TIME ZONE 'Africa/Khartoum')::date",
    ),
    ("settlement permits", "SELECT count(*) FROM permits_permit WHERE kind = 'settlement'"),
    (
        "settlement permits collected",
        "SELECT count(*) FROM permits_permit WHERE kind = 'settlement' AND status = 'collected'",
    ),
    ("receipts with change", "SELECT count(*) FROM payments_receiptchange"),
    (
        "change in a currency other than the permit's",
        "SELECT count(*) FROM payments_receiptchange c JOIN payments_receipt r ON r.id ="
        " c.receipt_id WHERE c.currency_id <> r.currency_id",
    ),
    (
        "dollar receipts with a part in pounds",
        "SELECT count(DISTINCT r.id) FROM payments_receipt r JOIN payments_receiptpart p ON"
        " p.receipt_id = r.id WHERE r.currency_id = 'USD' AND p.currency_id = 'SDG'",
    ),
    (
        "dollar receipts with a part in pounds and a part in dollars",
        "SELECT count(*) FROM payments_receipt r WHERE r.currency_id = 'USD' AND EXISTS (SELECT 1"
        " FROM payments_receiptpart p WHERE p.receipt_id = r.id AND p.currency_id = 'SDG') AND"
        " EXISTS (SELECT 1 FROM payments_receiptpart p WHERE p.receipt_id = r.id AND"
        " p.currency_id = 'USD')",
    ),
    (
        "pound receipts with a part in dollars",
        "SELECT count(DISTINCT r.id) FROM payments_receipt r JOIN payments_receiptpart p ON"
        " p.receipt_id = r.id WHERE r.currency_id = 'SDG' AND p.currency_id = 'USD'",
    ),
    (
        "receipts with a bank transfer",
        "SELECT count(DISTINCT receipt_id) FROM payments_receiptpart WHERE method = 'bank'",
    ),
    (
        "receipts with credit over the permit",
        "SELECT count(*) FROM payments_receipt WHERE credited > 0",
    ),
    ("exchange rates approved", "SELECT count(*) FROM treasury_exchangerate"),
    ("discounts", "SELECT count(*) FROM fees_discount"),
    ("opening balances", "SELECT count(*) FROM fees_openingbalance"),
    ("expense vouchers", "SELECT count(*) FROM expenses_expensevoucher"),
    ("cash sessions closed", "SELECT count(*) FROM treasury_cashsession WHERE status = 'closed'"),
    (
        "cash counts with a difference",
        "SELECT count(*) FROM treasury_cashcount WHERE difference <> 0",
    ),
)

GROUPS: tuple[tuple[str, str, str], ...] = (
    ("permits by kind and status", "kind || ' / ' || status", "permits_permit"),
    ("receipts by source", "source", "payments_receipt"),
    ("charges by fee and origin", "fee_type || ' / ' || origin", "fees_charge"),
    ("reliefs by reason", "reason", "fees_chargerelief"),
    ("credit entries by source", "source", "fees_creditentry"),
    ("decisions by kind and state", "kind || ' / ' || state", "students_statusdecision"),
    ("enrollments by state", "admin_status", "students_enrollment"),
    ("certificate requests by state", "status", "certificates_certificaterequest"),
    ("expense requests by state", "status", "expenses_expenserequest"),
    (
        "ledger rows by document",
        "document_type || ' / ' || account_kind || ' / ' || direction",
        "treasury_moneymovement",
    ),
)


def report(load: Load, database: str, elapsed: float) -> None:
    print(f"# Load of commands: database {database}")
    print()
    print(
        f"seed {load.seed}, steps asked {load.steps}, steps taken {load.step}, "
        f"days {load.days} ({load.first_day} to {load.day(load.days - 1)}), "
        f"{elapsed:.0f} s. Steps that found nothing to do: {load.idle}."
    )
    print(
        f"to repeat it exactly: --seed {load.seed} --steps {load.steps} --days {load.days} "
        f"--last-day {load.day(load.days - 1)}"
        + (" --close-year" if load.empty_before_close else "")
    )
    calls = sum(load.attempted.values())
    print(
        f"commands called {calls}: succeeded {sum(load.done.values())}, refused "
        f"{sum(load.refused.values())}, broke {len(load.findings)}; replays with the same key "
        f"{sum(load.replayed.values())} (not counted as calls)."
    )
    print()
    print("## Commands")
    print()
    print("| command | called | succeeded | replayed | refused (code × times) |")
    print("|---|---|---|---|---|")
    for name in sorted(load.attempted):
        codes = sorted(
            ((code, times) for (command, code), times in load.refused.items() if command == name),
            key=lambda pair: (-pair[1], pair[0]),
        )
        refusals = ", ".join(f"{code} × {times}" for code, times in codes)
        print(
            f"| `{name}` | {load.attempted[name]} | {load.done[name]} | "
            f"{load.replayed[name] or ''} | {refusals} |"
        )
    print()
    print("## Financial tables")
    print()
    tables = [
        name
        for (name,) in counted(
            "SELECT tablename FROM pg_tables WHERE schemaname = 'public' ORDER BY tablename"
        )
        if name.split("_")[0] in FINANCIAL
    ]
    for table in tables:
        print(f"- `{table}`: {counted(f'SELECT count(*) FROM "{table}"')[0][0]}")  # noqa: S608
    print()
    print("## Kinds of document")
    print()
    for label, sql in KINDS:
        print(f"- {label}: {counted(sql)[0][0]}")
    for label, what, table in GROUPS:
        sql = f"SELECT {what}, count(*) FROM {table} GROUP BY 1 ORDER BY 1"  # noqa: S608
        print(f"- {label}: " + ", ".join(f"{name} {times}" for name, times in counted(sql)))
    print(
        "- emergency receipts by outcome and reason: "
        + ", ".join(
            f"{outcome}/{reason or '-'} {times}"
            for outcome, reason, times in EmergencyReceipt.objects.values_list("outcome", "reason")
            .annotate(times=Count("pk"))
            .order_by("outcome", "reason")
        )
    )
    print()
    print(f"## Candidate findings: {len(load.findings)}")
    print()
    for number, finding in enumerate(load.findings, 1):
        print(f"### {number}. `{finding.command}` — {finding.kind}")
        print()
        print(f"- step {finding.step}, business day {finding.day}")
        print(f"- arguments: {finding.arguments}")
        print(f"- where: {finding.where}")
        print("- message:")
        print()
        print("```")
        print(finding.message)
        print("```")
        print()
    if load.script_errors:
        print(f"## Faults of the load itself: {len(load.script_errors)}")
        print()
        for fault in load.script_errors:
            print("```")
            print(fault)
            print("```")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--seed", type=int, default=1)
    parser.add_argument("--steps", type=int, default=2000)
    parser.add_argument("--days", type=int, default=20, help="Business days the run covers.")
    parser.add_argument(
        "--last-day",
        type=date.fromisoformat,
        default=datetime.now(tz=KHARTOUM).date() - timedelta(days=1),
        help="The last business day (yesterday by default). Name it to repeat a run exactly.",
    )
    parser.add_argument(
        "--close-year",
        action="store_true",
        help="At the end, cancel the first year's open permits and close it. Without this the "
        "close is asked for once and refused while a permit is open.",
    )
    options = parser.parse_args()
    database = str(connection.settings_dict["NAME"])
    if not database.endswith("_load"):
        sys.stderr.write(
            f"Refused: this empties its database, and «{database}» is not named *_load.\n"
        )
        raise SystemExit(2)
    if options.days < 6 or options.steps < 1:
        sys.stderr.write("At least six days and one step.\n")
        raise SystemExit(2)
    if options.last_day >= datetime.now(tz=KHARTOUM).date():
        sys.stderr.write("The last day is before today: the run leaves a history, not a future.\n")
        raise SystemExit(2)

    load = Load(options.seed, options.steps, options.days, options.last_day)
    load.empty_before_close = options.close_year
    install_clock(datetime.combine(load.first_day, time(7, 0), tzinfo=KHARTOUM).astimezone(UTC))
    started = datetime.now(tz=UTC)
    call_command("seed_demo", reset=True, verbosity=0)
    load.run()
    report(load, database, (datetime.now(tz=UTC) - started).total_seconds())
    if load.script_errors:
        raise SystemExit(3)


if __name__ == "__main__":
    main()
