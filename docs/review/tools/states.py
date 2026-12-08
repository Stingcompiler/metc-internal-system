"""Try every command on a record in every state, and print what each state answered.

Phase 5 of the review ("states and the academic path"). The plan asks for a table of every
state by every command, so that a cell nothing guards shows. This fills the table by doing it:
for each state machine it takes records standing in each state, calls each command that acts
on such a record, and writes down what came back: the state it moved to, the code it was
refused with, or the exception it broke with.

    createdb -T metc_review_states_load metc_review_states
    cd backend && DJANGO_DEBUG=1 DATABASE_URL=postgres:///metc_review_states \
        uv run python ../docs/review/tools/states.py

It runs on a copy of a database the load tool filled, since that has records in most states.
A state the load left empty is reached here by the commands themselves, never by writing a
row. Every trial runs inside a savepoint that is rolled back, and the whole run inside a
transaction that is rolled back, so the database is left as it was found. It still refuses a
database whose name does not end in `_states`.

Every command is called as the role that may call it (the chief registrar, the finance
manager, academic affairs), so a refusal here is the state's and not the role's. A refusal
is a `DomainError` with its code. Anything else a command raises is printed with `!!` and
makes the exit code 1: a state no command should break on.

A cell lists every answer the sampled records gave, with how many gave it. `→ x` is a move to
state x, `✓` a command that went through and left the state as it was, `✗ CODE` a refusal,
and `—` a record the command has nothing to be asked about (no term left to register in).
"""

import itertools
import os
import sys
import uuid
from collections import Counter
from collections.abc import Callable
from datetime import timedelta
from decimal import Decimal
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / "backend"))

if not os.environ.get("DATABASE_URL"):
    sys.stderr.write("DATABASE_URL is required: name the scratch copy to try.\n")
    raise SystemExit(2)

os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings")
os.environ.setdefault("DJANGO_DEBUG", "1")

import django  # noqa: E402

django.setup()

from django.db import connection, transaction  # noqa: E402
from django.utils import timezone  # noqa: E402

from apps.certificates import services as certificates  # noqa: E402
from apps.certificates.models import CertificateRequest  # noqa: E402
from apps.college import services as college  # noqa: E402
from apps.college.models import AcademicYear, CertificateKind, Program, Term  # noqa: E402
from apps.expenses import services as expenses  # noqa: E402
from apps.expenses.models import ExpenseRequest, ExpenseType  # noqa: E402
from apps.fees import services as fees  # noqa: E402
from apps.identity.models import User  # noqa: E402
from apps.kernel.errors import DomainError  # noqa: E402
from apps.payments import services as payments  # noqa: E402
from apps.permits import services as permits  # noqa: E402
from apps.permits.models import Permit  # noqa: E402
from apps.students import services as students  # noqa: E402
from apps.students.models import Enrollment, StatusDecision, TermRegistration  # noqa: E402
from apps.treasury import services as treasury  # noqa: E402
from apps.treasury.models import CashSession  # noqa: E402

D = Decimal
ZERO = D("0.00")
SAMPLE = 6
WHY = "تجربة المراجعة: كل حالة مع كل أمر"
REF = "مراجعة-5"

_serial = itertools.count(1)
broken: list[str] = []


class NothingToAsk(Exception):
    """The record gives the command nothing to be asked about."""


def key() -> str:
    return str(uuid.UUID(int=next(_serial)))


def who(name: str) -> User:
    return User.objects.get(email=f"{name}@demo.metc")


def later() -> Any:
    return timezone.localdate() + timedelta(days=7)


def trial(act: Callable[[], Any], read: Callable[[], str]) -> str:
    """One command on one record, undone whatever it did."""
    point = transaction.savepoint()
    try:
        before = read()
        try:
            act()
        except NothingToAsk:
            return "—"
        except DomainError as refusal:
            return f"✗ {refusal.code}"
        except Exception as error:
            text = f"!! {type(error).__name__}: {str(error).splitlines()[0][:90]}"
            broken.append(text)
            return text
        after = read()
        return "✓" if after == before else f"→ {after}"
    finally:
        transaction.savepoint_rollback(point)


def table(
    title: str,
    rows: list[tuple[str, list[Any]]],
    commands: list[tuple[str, Callable[[Any], Any]]],
    read: Callable[[Any], str],
) -> None:
    print(f"\n## {title}\n")
    print("| الحالة | العيّنة | " + " | ".join(f"`{name}`" for name, _ in commands) + " |")
    print("|---|---|" + "---|" * len(commands))
    for label, records in rows:
        cells = []
        for _, command in commands:
            answers: Counter[str] = Counter()
            for record in records:
                answers[
                    trial(
                        lambda record=record, command=command: command(record),
                        lambda record=record: read(record),
                    )
                ] += 1
            if not records:
                cells.append("لا عيّنة")
                continue
            cells.append(
                "<br>".join(
                    answer if len(answers) == 1 else f"{answer} ×{count}"
                    for answer, count in sorted(answers.items(), key=lambda item: -item[1])
                )
            )
        print(f"| `{label}` | {len(records)} | " + " | ".join(cells) + " |")


def spread(queryset: Any, count: int = SAMPLE) -> list[Any]:
    """A few rows across a queryset, from its start to its end, so not all are alike."""
    ids = list(queryset.order_by("pk").values_list("pk", flat=True).distinct())
    if len(ids) > count:
        step = len(ids) / count
        ids = [ids[int(index * step)] for index in range(count)]
    return list(queryset.model.objects.filter(pk__in=ids).order_by("pk"))


# The cash box. Collecting needs one open today.


def expected_in(session: CashSession) -> dict[str, Decimal]:
    treasury.attach_figures([session])
    return {row.currency: row.expected for row in session.figures}  # type: ignore[attr-defined]


def last_closing() -> dict[str, Decimal]:
    last = CashSession.objects.filter(status="closed").order_by("-business_date").first()
    if last is None:
        return {}
    return {count.currency_id: count.counted for count in last.counts.filter(kind="closing")}


def counted(amounts: dict[str, Decimal]) -> list[treasury.Count]:
    return [treasury.Count(c, amounts.get(c, ZERO), "") for c in ("SDG", "USD")]


def close_box(session: CashSession) -> None:
    treasury.close_session(
        actor=who("finance"), session_id=session.pk, counts=counted(expected_in(session))
    )


def open_box() -> CashSession:
    return treasury.open_session(actor=who("finance"), counts=counted(last_closing()))


def a_permit_to_collect() -> Permit | None:
    """An issued permit that a full cash payment collects, found by trying while a box is open."""
    for permit in Permit.objects.filter(
        status="issued", expires_on__gte=timezone.localdate()
    ).order_by("pk"):
        point = transaction.savepoint()
        try:
            if not CashSession.objects.filter(
                business_date=timezone.localdate(), status="open"
            ).exists():
                open_box()
            collect(permit)
        except DomainError:
            continue
        else:
            return permit
        finally:
            transaction.savepoint_rollback(point)
    return None


def collect(permit: Permit) -> Any:
    return payments.collect(
        actor=who("finance"),
        permit_id=permit.pk,
        parts=[payments.Part("cash", permit.currency_id, permit.total)],
        attempt_key=key(),
    )


def an_expense(status: str) -> ExpenseRequest | None:
    return ExpenseRequest.objects.filter(status=status).order_by("pk").first()


def pay_expense(request: ExpenseRequest) -> Any:
    return expenses.pay_expense_request(
        actor=who("finance"), request_id=request.pk, version=request.version, attempt_key=key()
    )


def cash_sessions() -> None:
    today = timezone.localdate()
    stale = CashSession.objects.filter(status="open", business_date__lt=today).first()
    if stale is not None:
        close_box(stale)

    def state(_: Any) -> str:
        session = CashSession.objects.filter(business_date=today).first()
        return "لا جلسة اليوم" if session is None else session.status

    def close_today(_: Any) -> Any:
        session = CashSession.objects.filter(business_date=today).first()
        if session is None:
            raise NothingToAsk
        return close_box(session)

    payable = a_permit_to_collect()

    def collect_one(_: Any) -> Any:
        permit = payable
        if permit is None:
            raise NothingToAsk
        return collect(permit)

    def pay_one(_: Any) -> Any:
        request = an_expense("approved")
        if request is None:
            raise NothingToAsk
        return pay_expense(request)

    commands = [
        ("open_session", lambda _: open_box()),
        ("close_session", close_today),
        ("collect (نقداً)", collect_one),
        ("pay_expense_request", pay_one),
    ]
    fill_expenses()
    print("\n## جلسة الخزينة: `treasury.CashSession.status`\n")
    print("| حال اليوم | " + " | ".join(f"`{name}`" for name, _ in commands) + " |")
    print("|---|" + "---|" * len(commands))

    def line(label: str) -> None:
        cells = [
            trial(lambda command=command: command(None), lambda: state(None))
            for _, command in commands
        ]
        print(f"| {label} | " + " | ".join(cells) + " |")

    if CashSession.objects.filter(business_date=today).exists():
        print("| لا جلسة اليوم | في القاعدة جلسة لهذا اليوم، فلم يُجرَّب | | | |")
    else:
        line("لا جلسة اليوم")
        open_box()
    line("`open`")
    point = transaction.savepoint()
    close_today(None)
    line("`closed` (أُقفلت اليوم)")
    transaction.savepoint_rollback(point)


# Expense requests.


def fill_expenses() -> None:
    """One request waiting for approval and one approved, if the load left none."""
    kind = ExpenseType.objects.filter(is_active=True).order_by("pk").first()
    if kind is None:
        return
    for wanted in ("awaiting_approval", "approved"):
        if an_expense(wanted) is not None:
            continue
        request = expenses.submit_expense_request(
            actor=who("finance"),
            new=expenses.NewRequest(
                type_id=kind.pk,
                payee="مورّد المراجعة",
                purpose=WHY,
                expense_date=timezone.localdate(),
                currency="SDG",
                amount=D("1.00"),
            ),
            attempt_key=key(),
        )
        if wanted == "approved":
            expenses.record_paper_approval(
                actor=who("finance"),
                request_id=request.pk,
                version=request.version,
                reference=REF,
                approved_on=timezone.localdate(),
                attempt_key=key(),
            )


def expense_requests() -> None:
    finance = who("finance")

    def change(request: ExpenseRequest) -> Any:
        return expenses.change_expense_request(
            actor=finance,
            request_id=request.pk,
            version=request.version,
            new=expenses.NewRequest(
                type_id=request.type_id,
                payee=request.payee,
                purpose=request.purpose + " (معدَّل)",
                expense_date=request.expense_date,
                currency=request.currency_id,
                amount=request.amount,
            ),
            attempt_key=key(),
        )

    def approve(request: ExpenseRequest) -> Any:
        return expenses.record_paper_approval(
            actor=finance,
            request_id=request.pk,
            version=request.version,
            reference=REF,
            approved_on=timezone.localdate(),
            attempt_key=key(),
        )

    def cancel(request: ExpenseRequest) -> Any:
        return expenses.cancel_expense_request(
            actor=finance, request_id=request.pk, reason=WHY, attempt_key=key()
        )

    rows = [
        (status, spread(ExpenseRequest.objects.filter(status=status)))
        for status in ExpenseRequest.Status.values
    ]
    table(
        "طلب الصرف: `expenses.ExpenseRequest.status`",
        rows,
        [
            ("change_expense_request", change),
            ("record_paper_approval", approve),
            ("pay_expense_request", pay_expense),
            ("cancel_expense_request", cancel),
        ],
        lambda request: ExpenseRequest.objects.get(pk=request.pk).status,
    )


# Enrollments.


def latest(enrollment: Enrollment) -> TermRegistration | None:
    return (
        TermRegistration.objects.studied()
        .filter(enrollment=enrollment)
        .select_related("term__year")
        .order_by("-term__year__start_year", "-term__half")
        .first()
    )


def latest_or_none(enrollment: Enrollment) -> TermRegistration:
    registration = latest(enrollment)
    if registration is None:
        raise NothingToAsk
    return registration


def standing(enrollment_id: int) -> str:
    enrollment = Enrollment.objects.get(pk=enrollment_id)
    text = enrollment.admin_status
    pending = students.pending_decision(enrollment)
    if pending is not None:
        text += f" + طلب {pending.kind}"
    open_years = AcademicYear.objects.filter(status="open").values_list("pk", flat=True)
    if any(enrollment_id in students.examinees_in(year_id) for year_id in open_years):
        text += " + ممتحن من الخارج"
    return text


def next_term(enrollment: Enrollment) -> tuple[Term, int]:
    """The first term of an open year the student is not registered in, and its semester."""
    registration = latest(enrollment)
    taken = set(
        TermRegistration.objects.filter(enrollment=enrollment).values_list("term_id", flat=True)
    )
    terms = Term.objects.filter(year__status="open").order_by("year__start_year", "half")
    for term in terms:
        if term.pk in taken:
            continue
        if registration is not None and (term.year.start_year, term.half) < (
            registration.term.year.start_year,
            registration.term.half,
        ):
            continue
        return term, (registration.semester_no + 1 if registration else 1)
    raise NothingToAsk


def enrollment_commands() -> list[tuple[str, Callable[[Enrollment], Any]]]:
    chief = who("chief")

    def freeze(enrollment: Enrollment) -> Any:
        return permits.request_freeze(
            actor=chief,
            enrollment_id=enrollment.pk,
            term_id=latest_or_none(enrollment).term_id,
            expires_on=later(),
            reason=WHY,
            attempt_key=key(),
        )

    def withdraw(enrollment: Enrollment) -> Any:
        return permits.request_withdrawal(
            actor=chief,
            enrollment_id=enrollment.pk,
            cause="voluntary",
            reason=WHY,
            attempt_key=key(),
            term_id=latest_or_none(enrollment).term_id,
            expires_on=later(),
        )

    def death(enrollment: Enrollment) -> Any:
        return permits.request_withdrawal(
            actor=chief,
            enrollment_id=enrollment.pk,
            cause="death",
            reason=WHY,
            attempt_key=key(),
            reference=REF,
        )

    def back(command: Any) -> Callable[[Enrollment], Any]:
        return lambda enrollment: command(
            actor=chief, enrollment_id=enrollment.pk, reason=WHY, reference=REF
        )

    def examinee(enrollment: Enrollment) -> Any:
        year = AcademicYear.objects.filter(status="open").order_by("start_year").first()
        if year is None:
            raise NothingToAsk
        return students.mark_external_examinee(
            actor=chief, enrollment_id=enrollment.pk, year_id=year.pk, reason=WHY, reference=REF
        )

    def register(enrollment: Enrollment) -> Any:
        term, semester = next_term(enrollment)
        return fees.register_for_term(
            actor=chief, enrollment_id=enrollment.pk, term_id=term.pk, semester_no=semester
        )

    def transfer(enrollment: Enrollment) -> Any:
        program = (
            Program.objects.filter(
                tariffs__cohort_year_id=enrollment.admission_year_id,
                tariffs__currency_id=enrollment.currency_id,
            )
            .exclude(pk=enrollment.program_id)
            .order_by("pk")
            .first()
        )
        if program is None:
            raise NothingToAsk
        return payments.transfer_program(
            actor=chief,
            enrollment_id=enrollment.pk,
            program_id=program.pk,
            term_id=latest_or_none(enrollment).term_id,
            reason=WHY,
            reference=REF,
            attempt_key=key(),
        )

    def permit(enrollment: Enrollment) -> Any:
        return permits.issue_permit(
            actor=chief,
            enrollment_id=enrollment.pk,
            term_id=latest_or_none(enrollment).term_id,
            expires_on=later(),
            attempt_key=key(),
        )

    def settlement(enrollment: Enrollment) -> Any:
        return permits.issue_settlement_permit(
            actor=chief, enrollment_id=enrollment.pk, expires_on=later(), attempt_key=key()
        )

    def credit(enrollment: Enrollment) -> Any:
        return permits.spend_credit(
            actor=chief,
            enrollment_id=enrollment.pk,
            term_id=latest_or_none(enrollment).term_id,
            attempt_key=key(),
        )

    def certificate(enrollment: Enrollment) -> Any:
        kind = CertificateKind.objects.filter(is_active=True, needs_passport=False).first()
        if kind is None:
            raise NothingToAsk
        return certificates.submit_request(
            actor=chief,
            enrollment_id=enrollment.pk,
            kind_id=kind.pk,
            wording=certificates.Wording(
                name_ar=enrollment.student.name_ar,
                name_en=enrollment.student.name_en,
                specialisation=enrollment.program.name,
            ),
            attempt_key=key(),
        )

    def docs(enrollment: Enrollment) -> Any:
        return students.set_docs_status(
            actor=chief, enrollment_id=enrollment.pk, complete=False, note=WHY
        )

    return [
        ("request_freeze", freeze),
        ("request_withdrawal (اختياري)", withdraw),
        ("request_withdrawal (وفاة)", death),
        ("unfreeze", back(students.unfreeze)),
        ("return_from_withdrawal", back(students.return_from_withdrawal)),
        ("unsuspend", back(students.unsuspend)),
        ("graduate", back(students.graduate)),
        ("mark_external_examinee", examinee),
        ("register_for_term", register),
        ("transfer_program", transfer),
        ("issue_permit", permit),
        ("issue_settlement_permit", settlement),
        ("spend_credit", credit),
        ("submit_request (شهادة)", certificate),
        ("set_docs_status", docs),
    ]


def fill_suspended() -> None:
    """A few students suspended for not paying, if the load suspended none."""
    if Enrollment.objects.filter(admin_status="financially_suspended").exists():
        return
    made = 0
    for enrollment in spread(
        Enrollment.objects.filter(admin_status="active", charges__paid=0), SAMPLE * 3
    ):
        registration = latest(enrollment)
        if registration is None or students.pending_decision(enrollment) is not None:
            continue
        point = transaction.savepoint()
        try:
            students.suspend_for_nonpayment(
                actor=who("chief"),
                enrollment_ids=[enrollment.pk],
                term=registration.term,
                reference=REF,
            )
        except DomainError:
            transaction.savepoint_rollback(point)
            continue
        transaction.savepoint_commit(point)
        made += 1
        if made >= SAMPLE:
            break


def enrollments() -> None:
    fill_suspended()
    waiting = StatusDecision.objects.filter(state="awaiting_payment").values("enrollment_id")
    open_years = list(AcademicYear.objects.filter(status="open").values_list("pk", flat=True))
    examinees: set[int] = set()
    for year_id in open_years:
        examinees |= students.examinees_in(year_id)
    studying = Enrollment.objects.filter(registrations__term__year__status="open")
    plain = studying.filter(admin_status="active").exclude(pk__in=waiting).exclude(pk__in=examinees)
    rows = [
        ("active", spread(plain)),
        (
            "active + طلب بانتظار السداد",
            spread(Enrollment.objects.filter(pk__in=waiting, admin_status="active")),
        ),
        (
            "active + ممتحن من الخارج",
            spread(Enrollment.objects.filter(pk__in=examinees, admin_status="active")),
        ),
    ]
    for status in Enrollment.Admin.values:
        if status != "active":
            rows.append((status, spread(Enrollment.objects.filter(admin_status=status))))
    commands = enrollment_commands()
    read = lambda enrollment: standing(enrollment.pk)  # noqa: E731
    half = len(commands) // 2
    table(
        "الحالة الإدارية للالتحاق: `students.Enrollment.admin_status` (1 من 2)",
        rows,
        commands[:half],
        read,
    )
    table("الحالة الإدارية للالتحاق (2 من 2)", rows, commands[half:], read)


# Registrations: the academic decision.


def registrations() -> None:
    chief = who("chief")

    def correct(outcome: str) -> Callable[[TermRegistration], Any]:
        return lambda registration: students.correct_registration(
            actor=chief,
            registration_id=registration.pk,
            outcome=outcome,
            reason=WHY,
            reference=REF,
        )

    def suspend(registration: TermRegistration) -> Any:
        return payments.suspend_after_promotion(
            actor=chief,
            registration_id=registration.pk,
            reason=WHY,
            reference=REF,
            attempt_key=key(),
        )

    def permit(registration: TermRegistration) -> Any:
        return permits.issue_permit(
            actor=chief,
            enrollment_id=registration.enrollment_id,
            term_id=registration.term_id,
            expires_on=later(),
            attempt_key=key(),
        )

    def freeze(registration: TermRegistration) -> Any:
        return permits.request_freeze(
            actor=chief,
            enrollment_id=registration.enrollment_id,
            term_id=registration.term_id,
            expires_on=later(),
            reason=WHY,
            attempt_key=key(),
        )

    def again(registration: TermRegistration) -> Any:
        return fees.register_for_term(
            actor=chief,
            enrollment_id=registration.enrollment_id,
            term_id=registration.term_id,
            semester_no=registration.semester_no,
        )

    def read(registration: TermRegistration) -> str:
        row = TermRegistration.objects.get(pk=registration.pk)
        return f"{row.kind}/{row.academic_decision}/فصل {row.semester_no}"

    newest = TermRegistration.objects.filter(
        term__year__status="open", enrollment__admin_status="active"
    )
    rows = [
        (decision, spread(newest.filter(academic_decision=decision)))
        for decision in TermRegistration.Academic.values
    ]
    rows.append(
        (
            "approved في عام مغلق",
            spread(
                TermRegistration.objects.filter(
                    term__year__status="closed", academic_decision="approved"
                )
            ),
        )
    )
    table(
        "القرار الأكاديمي للقيد: `students.TermRegistration.academic_decision` "
        "(قيود طلاب نشطين في عام مفتوح)",
        rows,
        [
            ("correct_registration (اعتماد)", correct("approved")),
            ("correct_registration (إعادة)", correct("repeat")),
            ("correct_registration (تعليق)", correct("suspended")),
            ("suspend_after_promotion", suspend),
            ("issue_permit", permit),
            ("request_freeze", freeze),
            ("register_for_term (ثانية)", again),
        ],
        read,
    )


# Permits and the requests they carry.


def permit_rows() -> list[tuple[str, list[Any]]]:
    today = timezone.localdate()
    issued = Permit.objects.filter(status="issued")
    live = issued.filter(expires_on__gte=today)
    rows = [
        (
            "issued (دراسة أو تسوية)",
            spread(live.filter(decision__isnull=True).exclude(kind="certificate")),
        ),
        ("issued (يحمل طلب تجميد أو انسحاب)", spread(live.filter(decision__isnull=False))),
        ("issued (رسم شهادة)", spread(live.filter(kind="certificate"))),
        ("issued وانتهى يومه", spread(issued.filter(expires_on__lt=today))),
    ]
    for status in ("collected", "cancelled", "replaced"):
        rows.append((status, spread(Permit.objects.filter(status=status))))
    return rows


def permits_table() -> None:
    chief = who("chief")

    def cancel(permit: Permit) -> Any:
        return permits.cancel_permit(actor=chief, permit_id=permit.pk, reason=WHY)

    def replace(permit: Permit) -> Any:
        return permits.replace_permit(
            actor=chief, permit_id=permit.pk, reason=WHY, expires_on=later(), attempt_key=key()
        )

    def cancel_request(permit: Permit) -> Any:
        if permit.decision_id is None:
            raise NothingToAsk
        return permits.cancel_request(actor=chief, decision_id=permit.decision_id, reason=WHY)

    def read(permit: Permit) -> str:
        row = Permit.objects.select_related("decision").get(pk=permit.pk)
        text = row.status
        if row.decision is not None:
            text += f" + الطلب {row.decision.state}"
        return text

    table(
        "الإذن: `permits.Permit.status`، ومعه قرار الحالة `students.StatusDecision.state`",
        permit_rows(),
        [
            ("cancel_permit", cancel),
            ("replace_permit", replace),
            ("collect (نقداً كاملاً)", collect),
            ("cancel_request", cancel_request),
        ],
        read,
    )

    def cancel_decision(decision: StatusDecision) -> Any:
        return permits.cancel_request(actor=chief, decision_id=decision.pk, reason=WHY)

    def collect_decision(decision: StatusDecision) -> Any:
        permit = Permit.objects.filter(decision=decision, status="issued").first()
        if permit is None:
            raise NothingToAsk
        return collect(permit)

    def read_decision(decision: StatusDecision) -> str:
        row = StatusDecision.objects.select_related("enrollment").get(pk=decision.pk)
        return f"{row.state} (الطالب {row.enrollment.admin_status})"

    table(
        "قرار الحالة: `students.StatusDecision.state`",
        [
            (state, spread(StatusDecision.objects.filter(state=state)))
            for state in StatusDecision.State.values
        ],
        [("cancel_request", cancel_decision), ("collect (إذنه)", collect_decision)],
        read_decision,
    )


# Certificate requests.


def certificate_commands() -> list[tuple[str, Callable[[CertificateRequest], Any]]]:
    chief, finance, academic = who("chief"), who("finance"), who("academic")
    c = certificates

    def fresh(request: CertificateRequest) -> CertificateRequest:
        return CertificateRequest.objects.get(pk=request.pk)

    def change(request: CertificateRequest) -> Any:
        now = fresh(request)
        return c.change_request(
            actor=chief,
            request_id=now.pk,
            version=now.version,
            wording=c.Wording(
                name_ar=now.name_ar,
                name_en=now.name_en,
                specialisation=now.specialisation + " (معدَّل)",
                passport_no=now.passport_no,
            ),
            attempt_key=key(),
        )

    def versioned(command: Any, actor: User) -> Callable[[CertificateRequest], Any]:
        return lambda request: command(
            actor=actor, request_id=request.pk, version=fresh(request).version, attempt_key=key()
        )

    def decide(outcome: str) -> Callable[[CertificateRequest], Any]:
        return lambda request: c.decide_eligibility(
            actor=academic, request_id=request.pk, outcome=outcome, reason=WHY, attempt_key=key()
        )

    def fee_permit(request: CertificateRequest) -> Any:
        term = Term.objects.filter(year__status="open").order_by("year__start_year", "half").first()
        return c.issue_fee_permit(
            actor=chief,
            request_id=request.pk,
            expires_on=later(),
            attempt_key=key(),
            term_id=term.pk if term is not None else None,
        )

    return [
        ("change_request", change),
        ("refer_to_finance", versioned(c.refer_to_finance, chief)),
        (
            "review_dues",
            lambda request: c.review_dues(actor=finance, request_id=request.pk, attempt_key=key()),
        ),
        ("refer_to_academic", versioned(c.refer_to_academic, chief)),
        ("decide (مؤهل)", decide("eligible")),
        ("decide (استكمال)", decide("incomplete")),
        ("decide (غير مؤهل)", decide("ineligible")),
        ("issue_fee_permit", fee_permit),
        (
            "confirm_fee",
            lambda request: c.confirm_fee(actor=finance, request_id=request.pk, attempt_key=key()),
        ),
        (
            "record_print",
            lambda request: c.record_print(
                actor=chief,
                request_id=request.pk,
                printed_on=timezone.localdate(),
                note=WHY,
                attempt_key=key(),
            ),
        ),
        (
            "record_delivery",
            lambda request: c.record_delivery(
                actor=chief,
                request_id=request.pk,
                delivered_on=timezone.localdate(),
                received_by="الطالب نفسه",
                attempt_key=key(),
            ),
        ),
        (
            "cancel_request",
            lambda request: c.cancel_request(
                actor=chief, request_id=request.pk, reason=WHY, attempt_key=key()
            ),
        ),
    ]


# The path a request walks to each state, as names of the commands above.
PATHS: dict[str, list[str]] = {
    "submitted": [],
    "finance_review": ["refer_to_finance"],
    "cleared": ["refer_to_finance", "review_dues"],
    "academic_review": ["refer_to_finance", "review_dues", "refer_to_academic"],
    "returned_to_registrar": [
        "refer_to_finance",
        "review_dues",
        "refer_to_academic",
        "decide (استكمال)",
    ],
    "closed_ineligible": [
        "refer_to_finance",
        "review_dues",
        "refer_to_academic",
        "decide (غير مؤهل)",
    ],
    "eligible": ["refer_to_finance", "review_dues", "refer_to_academic", "decide (مؤهل)"],
    "fee_due": [
        "refer_to_finance",
        "review_dues",
        "refer_to_academic",
        "decide (مؤهل)",
        "issue_fee_permit",
    ],
    "ready_to_print": [
        "refer_to_finance",
        "review_dues",
        "refer_to_academic",
        "decide (مؤهل)",
        "issue_fee_permit",
        "collect",
        "confirm_fee",
    ],
    "printed": [
        "refer_to_finance",
        "review_dues",
        "refer_to_academic",
        "decide (مؤهل)",
        "issue_fee_permit",
        "collect",
        "confirm_fee",
        "record_print",
    ],
    "delivered": [
        "refer_to_finance",
        "review_dues",
        "refer_to_academic",
        "decide (مؤهل)",
        "issue_fee_permit",
        "collect",
        "confirm_fee",
        "record_print",
        "record_delivery",
    ],
    "cancelled": ["cancel_request"],
}


def fill_certificates(wanted: int = 3) -> None:
    """Walk new requests to every state the load left short, by the commands themselves."""
    commands = dict(certificate_commands())
    kind = CertificateKind.objects.filter(is_active=True, needs_passport=False).first()
    if kind is None:
        return
    busy = CertificateRequest.objects.exclude(
        status__in=["delivered", "closed_ineligible", "cancelled"]
    ).values("enrollment_id")
    clear = [
        enrollment
        for enrollment in Enrollment.objects.exclude(pk__in=busy)
        .filter(registrations__isnull=False)
        .select_related("student", "program")
        .distinct()
        .order_by("-admin_status", "pk")
        if fees.owed(enrollment) <= 0
    ]
    for status, path in PATHS.items():
        while CertificateRequest.objects.filter(status=status).count() < wanted and clear:
            enrollment = clear.pop(0)
            point = transaction.savepoint()
            try:
                request = certificates.submit_request(
                    actor=who("chief"),
                    enrollment_id=enrollment.pk,
                    kind_id=kind.pk,
                    wording=certificates.Wording(
                        name_ar=enrollment.student.name_ar,
                        name_en=enrollment.student.name_en,
                        specialisation=enrollment.program.name,
                    ),
                    attempt_key=key(),
                )
                for step in path:
                    if step == "collect":
                        permit = certificates.fee_permit(
                            CertificateRequest.objects.get(pk=request.pk)
                        )
                        if permit is not None and permit.status == "issued":
                            collect(permit)
                        continue
                    commands[step](request)
            except DomainError as refusal:
                transaction.savepoint_rollback(point)
                sys.stderr.write(
                    f"  لم يبلغ طلب شهادة الحالة {status}: {refusal.code} "
                    f"(التحاق {enrollment.pk})\n"
                )
                continue
            transaction.savepoint_commit(point)


def certificate_requests() -> None:
    fill_certificates()
    commands = certificate_commands()
    rows = [
        (status, spread(CertificateRequest.objects.filter(status=status), 4))
        for status in CertificateRequest.Status.values
    ]
    read = lambda request: CertificateRequest.objects.get(pk=request.pk).status  # noqa: E731
    table(
        "طلب الشهادة: `certificates.CertificateRequest.status` (1 من 2)",
        rows,
        commands[:6],
        read,
    )
    table("طلب الشهادة (2 من 2)", rows, commands[6:], read)


# Years.


def years() -> None:
    chief = who("chief")
    sdg_usd = {"SDG": D("1000.00"), "USD": D("1.00")}

    def with_student(year: AcademicYear) -> TermRegistration:
        registration = (
            TermRegistration.objects.studied()
            .filter(term__year=year, enrollment__admin_status="active")
            .order_by("-term__half", "pk")
            .first()
        )
        if registration is None:
            raise NothingToAsk
        return registration

    def register(year: AcademicYear) -> Any:
        """A student of the year before, or a new one, into the year's first free term."""
        for enrollment in Enrollment.objects.filter(admin_status="active").order_by("pk")[:200]:
            taken = set(
                TermRegistration.objects.filter(enrollment=enrollment, term__year=year).values_list(
                    "term__half", flat=True
                )
            )
            if 2 in taken:
                continue
            half = 2 if 1 in taken else 1
            term = Term.objects.get(year=year, half=half)
            registration = latest(enrollment)
            if registration is not None and registration.term.year.start_year > year.start_year:
                continue
            return fees.register_for_term(
                actor=chief,
                enrollment_id=enrollment.pk,
                term_id=term.pk,
                semester_no=registration.semester_no + 1 if registration else 1,
            )
        raise NothingToAsk

    def permit(year: AcademicYear) -> Any:
        registration = with_student(year)
        return permits.issue_permit(
            actor=chief,
            enrollment_id=registration.enrollment_id,
            term_id=registration.term_id,
            expires_on=later(),
            attempt_key=key(),
        )

    def freeze(year: AcademicYear) -> Any:
        registration = with_student(year)
        return permits.request_freeze(
            actor=chief,
            enrollment_id=registration.enrollment_id,
            term_id=registration.term_id,
            expires_on=later(),
            reason=WHY,
            attempt_key=key(),
        )

    def examinee(year: AcademicYear) -> Any:
        enrollment = (
            Enrollment.objects.filter(admin_status="active", registrations__isnull=False)
            .order_by("pk")
            .first()
        )
        if enrollment is None:
            raise NothingToAsk
        return students.mark_external_examinee(
            actor=chief, enrollment_id=enrollment.pk, year_id=year.pk, reason=WHY, reference=REF
        )

    def correct(year: AcademicYear) -> Any:
        return students.correct_registration(
            actor=chief,
            registration_id=with_student(year).pk,
            outcome="approved",
            reason=WHY,
            reference=REF,
        )

    def tariff(year: AcademicYear) -> Any:
        program = Program.objects.order_by("pk").first()
        if program is None:
            raise NothingToAsk
        return college.set_tariff(
            actor=chief,
            program_id=program.pk,
            cohort_year_id=year.pk,
            amounts={"SDG": D("500000"), "USD": D("500")},
        )

    def certificate_fee(year: AcademicYear) -> Any:
        kind = CertificateKind.objects.order_by("pk").first()
        if kind is None:
            raise NothingToAsk
        return college.set_certificate_fee(
            actor=chief, year_id=year.pk, certificate_kind_id=kind.pk, amounts=sdg_usd
        )

    def dates(year: AcademicYear) -> Any:
        term = Term.objects.get(year=year, half=1)
        return college.set_term_dates(
            actor=chief,
            term_id=term.pk,
            actual_start=term.actual_start,
            cutoff_date=term.cutoff_date,
        )

    commands: list[tuple[str, Callable[[AcademicYear], Any]]] = [
        (
            "close_year",
            lambda year: permits.close_year(actor=chief, year_id=year.pk, reference=REF),
        ),
        (
            "set_registration_fee",
            lambda year: college.set_registration_fee(
                actor=chief, year_id=year.pk, amounts=sdg_usd
            ),
        ),
        (
            "set_exam_fee",
            lambda year: college.set_exam_fee(actor=chief, year_id=year.pk, amounts=sdg_usd),
        ),
        (
            "set_withdrawal_fee",
            lambda year: college.set_withdrawal_fee(
                actor=chief, year_id=year.pk, before=sdg_usd, after=sdg_usd
            ),
        ),
        ("set_certificate_fee", certificate_fee),
        ("set_tariff", tariff),
        ("set_term_dates", dates),
        ("register_for_term", register),
        (
            "promote_within_year",
            lambda year: fees.promote_within_year(actor=chief, year_id=year.pk),
        ),
        (
            "promote_between_years",
            lambda year: fees.promote_between_years(actor=chief, year_id=year.pk, mode="direct"),
        ),
        ("issue_permit", permit),
        (
            "start_batch",
            lambda year: permits.start_batch(
                actor=chief, year_id=year.pk, semester_no=1, expires_on=later(), attempt_key=key()
            ),
        ),
        ("request_freeze", freeze),
        ("mark_external_examinee", examinee),
        ("correct_registration", correct),
    ]
    rows = []
    for year in AcademicYear.objects.order_by("start_year"):
        rows.append((f"{year.status} ({year.start_year})", [year]))
    read = lambda year: AcademicYear.objects.get(pk=year.pk).status  # noqa: E731
    table("العام: `college.AcademicYear.status` (1 من 2)", rows, commands[:8], read)
    table("العام (2 من 2)", rows, commands[8:], read)


def counts() -> None:
    print("\n## ما في القاعدة عند البدء\n")
    print("| الحقل | الحالات وأعدادها |")
    print("|---|---|")
    with connection.cursor() as cursor:
        for label, sql in (
            ("الالتحاق", "select admin_status, count(*) from students_enrollment group by 1"),
            (
                "قرار القيد",
                "select academic_decision, count(*) from students_termregistration group by 1",
            ),
            ("قرار الحالة", "select state, count(*) from students_statusdecision group by 1"),
            ("الإذن", "select status, count(*) from permits_permit group by 1"),
            (
                "طلب الشهادة",
                "select status, count(*) from certificates_certificaterequest group by 1",
            ),
            ("طلب الصرف", "select status, count(*) from expenses_expenserequest group by 1"),
            ("جلسة الخزينة", "select status, count(*) from treasury_cashsession group by 1"),
            ("العام", "select status, count(*) from college_academicyear group by 1"),
        ):
            cursor.execute(sql + " order by 1")
            found = "، ".join(f"`{state}` {count}" for state, count in cursor.fetchall())
            print(f"| {label} | {found} |")


def main() -> None:
    database = str(connection.settings_dict["NAME"])
    if not database.endswith("_states"):
        sys.stderr.write(f"Refused: «{database}» is not named *_states.\n")
        raise SystemExit(2)
    print(f"# كل حالة × كل أمر على `{database}`")
    with transaction.atomic():
        counts()
        cash_sessions()
        expense_requests()
        enrollments()
        registrations()
        permits_table()
        certificate_requests()
        years()
        transaction.set_rollback(True)
    print(f"\nأوامر انكسرت بغير رفض: {len(broken)}")
    for text in broken:
        print(f"- {text}")
    if broken:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
