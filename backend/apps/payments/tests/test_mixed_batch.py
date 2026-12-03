"""Phase 4's acceptance: a mixed batch through a whole year, on the record.

The plan's criterion is that a mixed batch's statement passes the rules of
sections 2 to 4, and that the record agrees after a correction or a retry. Nine
synthetic students of one cohort, in dollars, go through the year by the
commands the offices use, each in a different situation:

| Student | What happens to them |
|---|---|
| paid | pays each term, moves on directly, pays the new year, is corrected to a repeat |
| part | pays 20 of the first term, and nothing more |
| ahead | pays both terms at once, moves on, pays the new year, is suspended academically |
| owing | pays nothing, and is suspended financially at the year's close |
| frozen | freezes the first term before its cutoff |
| gone | withdraws before the cutoff, paying the flat fee |
| moved | pays 250 of the first term, then transfers to a program of 800 a year |
| done | in a two-semester program, graduates owing the second term |
| examinee | sits the next year's exams from outside |

The term shares are the plan's example: 50 registration and 300 tuition a term,
and the next year's registration fee is 200, so 100 a term.
"""

from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import timedelta
from decimal import Decimal
from typing import Any

import pytest
from django.db.models import Sum
from django.utils import timezone

from apps.college import services as college
from apps.college.models import AcademicYear, Program, ProgramTariff, Term
from apps.fees import services as fees
from apps.fees.models import Charge, ChargeRelief, CreditEntry
from apps.identity.models import User
from apps.kernel.errors import DomainError
from apps.payments import services as payments
from apps.payments.models import Allocation, PaidMove, Receipt, ReceiptPart
from apps.payments.tests.conftest import collect
from apps.permits import services as permits
from apps.permits.models import Permit, PermitBatch, PermitLine
from apps.permits.tests.conftest import issue, next_week
from apps.students import services as students
from apps.students.models import (
    Enrollment,
    RegistrationCorrection,
    StatusDecision,
    TermRegistration,
)
from apps.students.tests.conftest import admit, certificate
from apps.treasury import services as treasury
from apps.treasury.models import CashSession

D = Decimal
ZERO = D("0.00")
NEXT_FEE = {"SDG": D("200000.00"), "USD": D("200.00")}
WITHDRAWAL_BEFORE = {"SDG": D("20000.00"), "USD": D("20.00")}
WITHDRAWAL_AFTER = {"SDG": D("80000.00"), "USD": D("80.00")}
LIST = "كشف نتائج المستوى الأول ٢٠٢٦ الاصطناعي"
Payment = TermRegistration.Payment
Academic = TermRegistration.Academic
Admin = Enrollment.Admin

pytestmark = pytest.mark.usefixtures("box")


def key(tag: str) -> str:
    return f"mixed-batch-key-{tag}"


def refusal(action: Callable[[], Any]) -> str:
    with pytest.raises(DomainError) as caught:
        action()
    return caught.value.code


@dataclass
class Batch:
    """The batch as the year left it, and every keyed command it was sent."""

    year: AcademicYear
    next_year: AcademicYear
    people: dict[str, Enrollment]
    batches: dict[int, PermitBatch]
    previews: dict[int, dict[str, tuple[str, str, Decimal | None]]] = field(default_factory=dict)
    """What the chief saw before each batch, in the shape of what it did."""
    moves: dict[str, dict[str, str]] = field(default_factory=dict)
    """Each move's outcome per student: the refusal code, or empty for who moved."""
    after_transfer: tuple[Decimal, Decimal, Decimal] = (ZERO, ZERO, ZERO)
    """The new program's first term right after the transfer: net, paid and credit."""
    sent: list[Callable[[], Any]] = field(default_factory=list)
    receipts_before_corrections: list[tuple[int, Decimal]] = field(default_factory=list)
    allocations_before_corrections: list[tuple[int, int, Decimal]] = field(default_factory=list)

    def keyed[T](self, action: Callable[[], T]) -> T:
        """Send a keyed command, and keep it to send again with the same key."""
        self.sent.append(action)
        return action()


def two_semesters(year: AcademicYear, chief: User, department_id: int) -> Program:
    program = Program.objects.create(
        department_id=department_id,
        name="دبلوم اصطناعي قصير",
        degree_level=Program.Degree.DIPLOMA,
        last_semester_no=2,
    )
    for currency, amount in {"SDG": D("600000.00"), "USD": D("600.00")}.items():
        ProgramTariff.objects.create(
            program=program,
            cohort_year=year,
            currency_id=currency,
            annual_amount=amount,
            set_by=chief,
        )
    return program


def eight_hundred(year: AcademicYear, chief: User, department_id: int) -> Program:
    program = Program.objects.create(
        department_id=department_id,
        name="برنامج اصطناعي بثمانمئة",
        degree_level=Program.Degree.BACHELOR,
        last_semester_no=8,
    )
    ProgramTariff.objects.create(
        program=program,
        cohort_year=year,
        currency_id="USD",
        annual_amount=D("800.00"),
        set_by=chief,
    )
    return program


def run_the_year(
    *,
    chief: User,
    registrar: User,
    accountant: User,
    program: Program,
    year: AcademicYear,
    first: Term,
    second: Term,
) -> Batch:
    """The first year of the batch, its close, and the next year's review after payment."""
    today = timezone.localdate()
    # The first term starts in ten days: a freeze or withdrawal asked today is before its cutoff.
    Term.objects.filter(pk=first.pk).update(actual_start=today + timedelta(days=10))
    college.set_withdrawal_fee(
        actor=chief,
        year_id=year.pk,
        before=WITHDRAWAL_BEFORE,
        after=WITHDRAWAL_AFTER,
        effective_from=today - timedelta(days=30),
    )
    short = two_semesters(year, chief, program.department_id)
    dearer = eight_hundred(year, chief, program.department_id)

    # Section 2: admitted in dollars and registered in the first term.
    people: dict[str, Enrollment] = {}
    names = ("paid", "part", "ahead", "owing", "frozen", "gone", "moved", "done", "examinee")
    for n, name in enumerate(names, start=1):
        student = admit(
            registrar,
            short if name == "done" else program,
            year,
            id_document_no=f"P66000{n:02d}",
            name_ar=f"طالب الدفعة المختلطة {n}",
            name_en=f"Mixed Batch Student {n}",
            prior_certificate_type_id=certificate("foreign").pk,
        )
        enrollment = student.enrollments.get()
        assert enrollment.currency_id == "USD"
        fees.register_for_term(
            actor=registrar, enrollment_id=enrollment.pk, term_id=first.pk, semester_no=1
        )
        people[name] = enrollment
    batch = Batch(year=year, next_year=year, people=people, batches={})

    def issue_and_collect(name: str, term: Term, tag: str, **asked: Any) -> Receipt:
        permit = batch.keyed(
            lambda: issue(registrar, people[name], term, attempt_key=key(f"permit-{tag}"), **asked)
        )
        return batch.keyed(lambda: collect(accountant, permit, attempt_key=key(f"receipt-{tag}")))

    # Section 4: individual permits, in full, in part, and for both terms at once.
    issue_and_collect("paid", first, "paid-1")
    issue_and_collect("part", first, "part-1", amount=D("20.00"))
    issue_and_collect("ahead", first, "ahead-both", advance=True)
    issue_and_collect("moved", first, "moved-1", amount=D("250.00"))
    issue_and_collect("done", first, "done-1")
    issue_and_collect("examinee", first, "examinee-1")

    # Section 3: a freeze and a withdrawal before the cutoff, each paid to take effect.
    freeze = batch.keyed(
        lambda: permits.request_freeze(
            actor=registrar,
            enrollment_id=people["frozen"].pk,
            term_id=first.pk,
            expires_on=next_week(),
            reason="ظروف صحية",
            attempt_key=key("freeze"),
        )
    )
    held = Permit.objects.get(decision=freeze, status=Permit.Status.ISSUED)
    batch.keyed(lambda: collect(accountant, held, attempt_key=key("receipt-freeze")))
    withdrawal = batch.keyed(
        lambda: permits.request_withdrawal(
            actor=registrar,
            enrollment_id=people["gone"].pk,
            cause="voluntary",
            reason="ظروف عائلية",
            term_id=first.pk,
            expires_on=next_week(),
            attempt_key=key("withdrawal"),
        )
    )
    fee = Permit.objects.get(decision=withdrawal, status=Permit.Status.ISSUED)
    batch.keyed(lambda: collect(accountant, fee, attempt_key=key("receipt-withdrawal")))

    # Section 3: a transfer to a dearer program, what was paid counted once.
    people["moved-new"] = batch.keyed(
        lambda: payments.transfer_program(
            actor=registrar,
            enrollment_id=people["moved"].pk,
            program_id=dearer.pk,
            term_id=first.pk,
            reason="رغبة الطالب بعد موافقة القسمين",
            reference="قرار تحويل اصطناعي ٩",
            attempt_key=key("transfer"),
        )
    )

    transferred = Charge.objects.filter(enrollment=people["moved-new"], term=first)
    batch.after_transfer = (
        sum((c.net for c in transferred), ZERO),
        sum((c.paid for c in transferred), ZERO),
        fees.credit_balance(people["moved-new"]),
    )

    # Section 4: the first semester's batch, then the rest of the new program's term paid.
    batch.batches[1] = run_batch(batch, chief, year, 1)
    owed = Permit.objects.get(enrollment=people["moved-new"], status=Permit.Status.ISSUED)
    batch.keyed(lambda: collect(accountant, owed, attempt_key=key("receipt-moved-new-1")))

    # Section 3: moved on within the year; the short program's student graduates owing.
    seen = fees.promotion_preview(chief, year.pk)
    batch.moves["within-preview"] = outcomes(people, [*seen.moving, *seen.excluded])
    within = fees.promote_within_year(actor=chief, year_id=year.pk)
    batch.moves["within"] = outcomes(people, [*within.moving, *within.excluded])
    students.graduate(
        actor=registrar,
        enrollment_id=people["done"].pk,
        reason="أتم فصلي البرنامج",
        reference="قرار التخرج الاصطناعي ٤",
    )
    batch.batches[2] = run_batch(batch, chief, year, 2)
    paid_second = Permit.objects.get(enrollment=people["paid"], status=Permit.Status.ISSUED)
    batch.keyed(lambda: collect(accountant, paid_second, attempt_key=key("receipt-paid-2")))

    # Section 3: the next year opens; one student sits its exams from outside, the rest
    # registered in the second term move on directly, awaiting the review.
    next_year = college.open_year(
        actor=chief, start_year=year.start_year + 1, registration_fee=NEXT_FEE
    )
    batch.next_year = next_year
    students.mark_external_examinee(
        actor=registrar,
        enrollment_id=people["examinee"].pk,
        year_id=next_year.pk,
        reason="يجلس لامتحانات العام من الخارج",
        reference="طلب اصطناعي ١١",
    )
    ahead = fees.between_years_preview(chief, next_year.pk)
    batch.moves["between-preview"] = outcomes(people, [*ahead.moving, *ahead.excluded])
    between = fees.promote_between_years(actor=chief, year_id=next_year.pk, mode="direct")
    batch.moves["between"] = outcomes(people, [*between.moving, *between.excluded])

    # Section 3: the year closes once its open permits are cancelled; who owed both terms
    # and paid nothing is suspended financially.
    for open_permit in Permit.objects.filter(year=year, status=Permit.Status.ISSUED):
        permits.cancel_permit(
            actor=registrar, permit_id=open_permit.pk, reason="يُلغى قبل إقفال العام"
        )
    permits.close_year(actor=chief, year_id=year.pk, reference="محضر إقفال اصطناعي ٢٠٢٦")

    # The new year's first term is paid, then the review comes.
    new_first = next_year.terms.get(half=Term.Half.FIRST)
    issue_and_collect("paid", new_first, "paid-3")
    issue_and_collect("ahead", new_first, "ahead-3")
    batch.receipts_before_corrections = list(
        Receipt.objects.order_by("pk").values_list("pk", "total")
    )
    batch.allocations_before_corrections = list(
        Allocation.objects.order_by("pk").values_list("pk", "charge_id", "amount")
    )

    # Section 3: after payment, one is corrected to a repeat and one suspended academically.
    students.correct_registration(
        actor=registrar,
        registration_id=registration(people["paid"], new_first).pk,
        outcome="repeat",
        reason="قرار لجنة النتائج: إعادة المستوى",
        reference=LIST,
    )
    batch.keyed(
        lambda: payments.suspend_after_promotion(
            actor=registrar,
            registration_id=registration(people["ahead"], new_first).pk,
            reason="قرار لجنة النتائج: تعليق أكاديمي",
            reference=LIST,
            attempt_key=key("suspension"),
        )
    )
    return batch


def run_batch(batch: Batch, chief: User, year: AcademicYear, semester_no: int) -> PermitBatch:
    seen = permits.batch_preview(chief, year.pk, semester_no)
    names = {enrollment.pk: name for name, enrollment in batch.people.items()}
    batch.previews[semester_no] = {
        names[row.registration.enrollment_id]: (
            "excluded" if row.reason else "issued",
            row.reason,
            None if row.reason else row.due,
        )
        for row in [*seen.to_issue, *seen.excluded]
    }
    started = batch.keyed(
        lambda: permits.start_batch(
            actor=chief,
            year_id=year.pk,
            semester_no=semester_no,
            expires_on=next_week(),
            attempt_key=key(f"batch-{semester_no}"),
        )
    )
    return permits.run_batch(actor=chief, batch_id=started.pk)


def outcomes(people: dict[str, Enrollment], rows: list[Any]) -> dict[str, str]:
    names = {enrollment.pk: name for name, enrollment in people.items()}
    return {names[row.source.enrollment_id]: row.excluded for row in rows}


def registration(enrollment: Enrollment, term: Term) -> TermRegistration:
    return TermRegistration.objects.get(enrollment=enrollment, term=term)


@pytest.fixture
def batch(
    chief: User,
    registrar: User,
    accountant: User,
    program: Program,
    year: AcademicYear,
    first_term: Term,
    second_term: Term,
) -> Batch:
    return run_the_year(
        chief=chief,
        registrar=registrar,
        accountant=accountant,
        program=program,
        year=year,
        first=first_term,
        second=second_term,
    )


# What each student's statement says.


@dataclass(frozen=True)
class Standing:
    net: Decimal
    paid: Decimal
    credit: Decimal
    admin: str
    terms: list[tuple[int, int, int, str, str, str]]
    """Each registration as (start year, half, semester, kind, academic, payment)."""


def standing(enrollment: Enrollment) -> Standing:
    enrollment.refresh_from_db()
    charges = Charge.objects.filter(enrollment=enrollment).aggregate(
        net=Sum("net"), paid=Sum("paid")
    )
    return Standing(
        net=charges["net"] or ZERO,
        paid=charges["paid"] or ZERO,
        credit=fees.credit_balance(enrollment),
        admin=enrollment.admin_status,
        terms=[
            (
                row.term.year.start_year,
                row.term.half,
                row.semester_no,
                row.kind,
                row.academic_decision,
                row.payment_status,
            )
            for row in TermRegistration.objects.filter(enrollment=enrollment)
            .select_related("term__year")
            .order_by("term__year__start_year", "term__half")
        ],
    )


REGULAR = TermRegistration.Kind.REGULAR
APPROVED = Academic.APPROVED

EXPECTED: dict[str, Standing] = {
    # 2026: 700 paid in two receipts. 2027: the first term's 400 paid, then corrected to
    # a repeat of the first level; the receipt stays and nothing moves.
    "paid": Standing(
        net=D("1500.00"),
        paid=D("1100.00"),
        credit=ZERO,
        admin=Admin.ACTIVE,
        terms=[
            (2026, 1, 1, REGULAR, APPROVED, Payment.FULLY_REGISTERED),
            (2026, 2, 2, REGULAR, APPROVED, Payment.FULLY_REGISTERED),
            (2027, 1, 1, TermRegistration.Kind.REPEAT, Academic.REPEAT, Payment.FULLY_REGISTERED),
        ],
    ),
    # The plan's first case: 20 paid of the first term goes to its registration share,
    # 30 of it and 300 of tuition left, and the term is "registered".
    "part": Standing(
        net=D("1500.00"),
        paid=D("20.00"),
        credit=ZERO,
        admin=Admin.ACTIVE,
        terms=[
            (2026, 1, 1, REGULAR, APPROVED, Payment.REGISTERED),
            (2026, 2, 2, REGULAR, APPROVED, Payment.UNREGISTERED),
            (2027, 1, 3, REGULAR, Academic.PENDING_REVIEW, Payment.UNREGISTERED),
        ],
    ),
    # Both terms paid at once: the second term is paid as it opens. Then the new year's
    # first term is paid, the review suspends the student, and the 400 is credit.
    "ahead": Standing(
        net=D("700.00"),
        paid=D("700.00"),
        credit=D("400.00"),
        admin=Admin.ACTIVE,
        terms=[
            (2026, 1, 1, REGULAR, APPROVED, Payment.FULLY_REGISTERED),
            (2026, 2, 2, REGULAR, Academic.SUSPENDED, Payment.FULLY_REGISTERED),
            (2027, 1, 3, REGULAR, Academic.CANCELLED, Payment.UNREGISTERED),
        ],
    ),
    # Owed both terms and paid nothing: suspended financially at the close, the debt kept.
    "owing": Standing(
        net=D("1500.00"),
        paid=ZERO,
        credit=ZERO,
        admin=Admin.FINANCIALLY_SUSPENDED,
        terms=[
            (2026, 1, 1, REGULAR, APPROVED, Payment.UNREGISTERED),
            (2026, 2, 2, REGULAR, APPROVED, Payment.UNREGISTERED),
            (2027, 1, 3, REGULAR, Academic.PENDING_REVIEW, Payment.UNREGISTERED),
        ],
    ),
    # Frozen before the cutoff: the year's registration fee paid, its tuition lifted, so
    # nothing is left on the term and it reads "fully registered".
    "frozen": Standing(
        net=D("100.00"),
        paid=D("100.00"),
        credit=ZERO,
        admin=Admin.FROZEN,
        terms=[(2026, 1, 1, REGULAR, APPROVED, Payment.FULLY_REGISTERED)],
    ),
    # Withdrawn before the cutoff: the flat fee of 20 paid, the year's shares still owed.
    "gone": Standing(
        net=D("720.00"),
        paid=D("20.00"),
        credit=ZERO,
        admin=Admin.WITHDRAWN,
        terms=[(2026, 1, 1, REGULAR, APPROVED, Payment.UNREGISTERED)],
    ),
    # The old program: what was paid left as credit for the new one, the rest lifted.
    "moved": Standing(
        net=ZERO,
        paid=ZERO,
        credit=ZERO,
        admin=Admin.TRANSFERRED,
        terms=[(2026, 1, 1, REGULAR, APPROVED, Payment.UNREGISTERED)],
    ),
    # The plan's transfer case: 250 paid, 400 tuition a term in the new program, so 200
    # owed on the term, paid in the batch. The second term's 450 and 2027 are still owed.
    "moved-new": Standing(
        net=D("1900.00"),
        paid=D("450.00"),
        credit=ZERO,
        admin=Admin.ACTIVE,
        terms=[
            (2026, 1, 1, REGULAR, APPROVED, Payment.FULLY_REGISTERED),
            (2026, 2, 2, REGULAR, APPROVED, Payment.UNREGISTERED),
            (2027, 1, 3, REGULAR, Academic.PENDING_REVIEW, Payment.UNREGISTERED),
        ],
    ),
    # Graduated in the last semester, owing it: the debt stays on the statement.
    "done": Standing(
        net=D("700.00"),
        paid=D("350.00"),
        credit=ZERO,
        admin=Admin.GRADUATED,
        terms=[
            (2026, 1, 1, REGULAR, APPROVED, Payment.FULLY_REGISTERED),
            (2026, 2, 2, REGULAR, APPROVED, Payment.UNREGISTERED),
        ],
    ),
    # Sits 2027's exams from outside, so is not moved into its terms.
    "examinee": Standing(
        net=D("700.00"),
        paid=D("350.00"),
        credit=ZERO,
        admin=Admin.ACTIVE,
        terms=[
            (2026, 1, 1, REGULAR, APPROVED, Payment.FULLY_REGISTERED),
            (2026, 2, 2, REGULAR, APPROVED, Payment.UNREGISTERED),
        ],
    ),
}


@pytest.mark.django_db
def test_each_statement_of_the_batch_stands_as_the_plan_says(batch: Batch) -> None:
    found = {name: standing(enrollment) for name, enrollment in batch.people.items()}

    assert found == EXPECTED


@pytest.mark.django_db
def test_paid_in_part_goes_to_the_registration_share_first(batch: Batch) -> None:
    first = batch.year.terms.get(half=Term.Half.FIRST)
    shares = {
        charge.fee_type: (charge.paid, charge.remaining)
        for charge in Charge.objects.filter(enrollment=batch.people["part"], term=first)
    }

    assert shares == {"registration": (D("20.00"), D("30.00")), "tuition": (ZERO, D("300.00"))}


@pytest.mark.django_db
def test_both_terms_paid_at_once_is_one_receipt_and_no_second_permit(batch: Batch) -> None:
    ahead = batch.people["ahead"]
    receipts = Receipt.objects.filter(enrollment=ahead, permit__year=batch.year)

    assert receipts.count() == 1
    halves = sorted(
        (a.charge.term.half, a.charge.fee_type, a.amount)
        for a in Allocation.objects.filter(receipt=receipts.get()).select_related("charge__term")
    )
    assert halves == [
        (1, "registration", D("50.00")),
        (1, "tuition", D("300.00")),
        (2, "registration", D("50.00")),
        (2, "tuition", D("300.00")),
    ]
    assert Permit.objects.filter(enrollment=ahead, year=batch.year).count() == 1


@pytest.mark.django_db
def test_the_batches_issue_to_who_owes_and_say_why_the_rest_are_left_out(batch: Batch) -> None:
    def outcomes(semester_no: int) -> dict[str, tuple[str, str, Decimal | None]]:
        names = {enrollment.pk: name for name, enrollment in batch.people.items()}
        return {
            names[row.registration.enrollment_id]: (
                row.outcome,
                row.reason,
                row.permit.total if row.permit else None,
            )
            for row in batch.batches[semester_no].rows.select_related("registration", "permit")
        }

    assert outcomes(1) == {
        "paid": ("excluded", "NOTHING_DUE", None),
        "part": ("issued", "", D("330.00")),
        "ahead": ("excluded", "NOTHING_DUE", None),
        "owing": ("issued", "", D("350.00")),
        "frozen": ("excluded", "ENROLLMENT_NOT_ACTIVE", None),
        "gone": ("excluded", "ENROLLMENT_NOT_ACTIVE", None),
        "moved": ("excluded", "ENROLLMENT_NOT_ACTIVE", None),
        "moved-new": ("issued", "", D("200.00")),
        "done": ("excluded", "NOTHING_DUE", None),
        "examinee": ("excluded", "NOTHING_DUE", None),
    }
    # What the chief saw before each batch is what it did.
    assert batch.previews[1] == outcomes(1)
    assert batch.previews[2] == outcomes(2)
    assert outcomes(2) == {
        "paid": ("issued", "", D("350.00")),
        "part": ("excluded", "PERMIT_OPEN", None),
        "ahead": ("excluded", "NOTHING_DUE", None),
        "owing": ("excluded", "PERMIT_OPEN", None),
        "moved-new": ("issued", "", D("450.00")),
        "done": ("excluded", "GRADUATED", None),
        "examinee": ("issued", "", D("350.00")),
    }


@pytest.mark.django_db
def test_the_transfer_counts_what_was_paid_once(batch: Batch) -> None:
    # The plan's case: 250 paid, 200 of it on tuition of 300. The new program's term is
    # 50 and 400, so 200 is owed on it, and no credit is left over.
    assert batch.after_transfer == (D("450.00"), D("250.00"), ZERO)


@pytest.mark.django_db
def test_the_moves_take_who_may_move_and_say_why_the_rest_stay(batch: Batch) -> None:
    assert batch.moves["within"] == {
        "paid": "",
        "part": "",
        "ahead": "",
        "owing": "",
        "frozen": "FROZEN_TERM",
        "gone": "ENROLLMENT_NOT_ACTIVE",
        "moved": "ENROLLMENT_NOT_ACTIVE",
        "moved-new": "",
        "done": "",
        "examinee": "",
    }
    assert batch.moves["between"] == {
        "paid": "",
        "part": "",
        "ahead": "",
        "owing": "",
        "frozen": "FROZEN_TERM",
        "gone": "NO_SECOND_TERM",
        "moved": "NO_SECOND_TERM",
        "moved-new": "",
        "done": "ENROLLMENT_NOT_ACTIVE",
        "examinee": "EXTERNAL_EXAMINEE",
    }
    # What the chief saw before each move is what it did.
    assert batch.moves["within-preview"] == batch.moves["within"]
    assert batch.moves["between-preview"] == batch.moves["between"]
    # Payment moved no one: who moved is who studied the second term, in the next year.
    moved_in = TermRegistration.objects.filter(term__year=batch.next_year)
    names = {enrollment.pk: name for name, enrollment in batch.people.items()}
    assert {names[row.enrollment_id] for row in moved_in} == {
        "paid",
        "part",
        "ahead",
        "owing",
        "moved-new",
    }


# The record agrees with itself.


def record() -> dict[str, Any]:
    """Every financial document, counted and summed, and every charge as it stands."""

    def total(model: Any, column: str = "amount") -> Decimal:
        return model.objects.aggregate(total=Sum(column))["total"] or ZERO

    return {
        "receipts": (Receipt.objects.count(), total(Receipt, "total")),
        "parts": (ReceiptPart.objects.count(), total(ReceiptPart)),
        "allocations": (Allocation.objects.count(), total(Allocation)),
        "permits": list(Permit.objects.order_by("pk").values_list("pk", "status", "total")),
        "permit_lines": PermitLine.objects.count(),
        "moves": (PaidMove.objects.count(), total(PaidMove)),
        "credit": (CreditEntry.objects.count(), total(CreditEntry)),
        "reliefs": (ChargeRelief.objects.count(), total(ChargeRelief)),
        "decisions": list(StatusDecision.objects.order_by("pk").values_list("pk", "state")),
        "charges": list(
            Charge.objects.order_by("pk").values_list("pk", "original", "relief", "net", "paid")
        ),
        "registrations": list(
            TermRegistration.objects.order_by("pk").values_list(
                "pk", "semester_no", "kind", "academic_decision", "payment_status"
            )
        ),
        "corrections": RegistrationCorrection.objects.count(),
        "batches": list(PermitBatch.objects.order_by("pk").values_list("pk", "status")),
    }


@pytest.mark.django_db
def test_every_charge_holds_what_its_documents_say(batch: Batch) -> None:
    for charge in Charge.objects.all():
        allocated = Allocation.objects.filter(charge=charge).aggregate(t=Sum("amount"))["t"]
        moved = PaidMove.objects.filter(charge=charge).aggregate(t=Sum("amount"))["t"]
        spent = CreditEntry.objects.filter(charge=charge).aggregate(t=Sum("amount"))["t"]
        paid = (allocated or ZERO) - (moved or ZERO) - (spent or ZERO)
        assert charge.paid == paid, charge
        assert charge.net == charge.original - charge.discount - charge.relief, charge


@pytest.mark.django_db
def test_every_receipt_is_allocated_whole_and_every_credit_is_a_move_less_what_was_spent(
    batch: Batch,
) -> None:
    for receipt in Receipt.objects.all():
        allocated = Allocation.objects.filter(receipt=receipt).aggregate(t=Sum("amount"))["t"]
        assert allocated == receipt.total, receipt
    for enrollment in batch.people.values():
        moved_in = PaidMove.objects.filter(credit__enrollment=enrollment).aggregate(
            t=Sum("amount")
        )["t"]
        spent = CreditEntry.objects.filter(
            enrollment=enrollment, source=CreditEntry.Source.APPLIED
        ).aggregate(t=Sum("amount"))["t"]
        assert fees.credit_balance(enrollment) == (moved_in or ZERO) + (spent or ZERO)
    # Every receipt was cash in dollars, and the day's box took in each of them once.
    cash = ReceiptPart.objects.filter(method="cash", currency_id="USD").aggregate(t=Sum("amount"))[
        "t"
    ]
    assert cash == sum((r.total for r in Receipt.objects.all()), ZERO)
    box = CashSession.objects.get()
    treasury.attach_figures([box])
    dollars = next(row for row in box.figures if row.currency == "USD")  # type: ignore[attr-defined]
    assert (dollars.cash_in, dollars.cash_out) == (cash, ZERO)


@pytest.mark.django_db
def test_each_term_says_what_its_shares_were_paid(batch: Batch) -> None:
    for row in TermRegistration.objects.studied().select_related("term"):
        shares = Charge.objects.filter(
            enrollment_id=row.enrollment_id,
            term=row.term,
            fee_type__in=["registration", "tuition"],
        )
        paid = sum((c.paid for c in shares), ZERO)
        remaining = sum((c.remaining for c in shares), ZERO)
        assert row.payment_status == fees.payment_status(paid, remaining), row


@pytest.mark.django_db
def test_sent_again_with_their_keys_the_commands_change_nothing(batch: Batch) -> None:
    before = record()

    for action in batch.sent:
        action()

    assert record() == before


@pytest.mark.django_db
def test_the_corrections_after_payment_keep_every_receipt_as_it_was(batch: Batch) -> None:
    assert (
        list(Receipt.objects.order_by("pk").values_list("pk", "total"))
        == batch.receipts_before_corrections
    )
    assert (
        list(Allocation.objects.order_by("pk").values_list("pk", "charge_id", "amount"))
        == batch.allocations_before_corrections
    )
    # The repeat moved no money; the suspension moved the paid term to credit by
    # documents that point at the receipt's allocations.
    moves = PaidMove.objects.filter(charge__enrollment=batch.people["ahead"])
    assert sum((m.amount for m in moves), ZERO) == D("400.00")
    assert all(
        line.allocation_id in {pk for pk, _, _ in batch.allocations_before_corrections}
        for move in moves
        for line in move.lines.all()
    )
    rows = RegistrationCorrection.objects.order_by("pk")
    assert [row.outcome for row in rows] == ["repeat", "suspended"]


@pytest.mark.django_db
def test_a_closed_year_takes_no_permit_nor_another_batch_and_changes_nothing(
    batch: Batch, chief: User, registrar: User
) -> None:
    before = record()
    first = batch.year.terms.get(half=Term.Half.FIRST)

    assert (
        refusal(lambda: issue(registrar, batch.people["part"], first, attempt_key=key("late")))
        == "YEAR_CLOSED"
    )
    assert (
        refusal(
            lambda: permits.start_batch(
                actor=chief,
                year_id=batch.year.pk,
                semester_no=1,
                expires_on=next_week(),
                attempt_key=key("batch-again"),
            )
        )
        == "YEAR_CLOSED"
    )
    assert record() == before
