"""The acceptance trials of the build plan (§14), one test for each row, at the plan's numbers.

Each test names its row of the table «تجربة قبول | النتيجة التي يوقّع عليها المكتب» and
asserts the second column through the command layer, on PostgreSQL. Where the plan gives
figures they are used as written: tuition 600 and registration 100 a year (300 and 50 a
term), in dollars for the student with a non-Sudanese certificate.

Review finding F-059 asked for this sheet. Two rows are not here whole, and say so where
they stand:

- row 8, «(إضافة) تصديق سحب بالدولار», is an add-on that was not built;
- row 20's «استعادة نسخة احتياطية» is the restore drill (`make restore-drill`), not a command.

A row whose built behaviour differs from its words is kept as written and marked
`xfail(strict=True)` with what was found.
"""

# ruff: noqa: F811 - fixtures imported from other tests are named again as arguments

import threading
from collections.abc import Callable
from datetime import timedelta
from decimal import Decimal
from typing import Any

import pytest
from django.db import connection
from django.utils import timezone

from apps.access import services as access
from apps.access.models import Role
from apps.audit.models import AuditEvent
from apps.certificates import services as certificates
from apps.certificates.models import CertificateRequest, DuesReview
from apps.certificates.tests.conftest import academic, transcript  # noqa: F401 - fixtures
from apps.certificates.tests.test_academic import decide, refer
from apps.certificates.tests.test_delivery import record_print
from apps.certificates.tests.test_dues import review
from apps.certificates.tests.test_fee import ask_fee, confirm, fee_permit
from apps.certificates.tests.test_fee import priced as certificate_priced
from apps.certificates.tests.test_requests import submit
from apps.college import services as college
from apps.college.models import (
    AcademicYear,
    CertificateKind,
    Department,
    FeeType,
    Program,
    Term,
)
from apps.expenses.models import ExpenseRequest, ExpenseType, ExpenseVoucher
from apps.expenses.tests.test_expense_vouchers import (  # noqa: F401 - `kind` is a fixture
    approved,
    kind,
    submitted,
)
from apps.expenses.tests.test_expense_vouchers import pay as pay_out
from apps.fees import services as fees
from apps.fees.models import Charge, ChargeRelief, CreditEntry, Discount
from apps.fees.tests.conftest import (  # noqa: F401 - fixtures shared with the fees tests
    dollar_enrollment,
    enrollment,
    fee,
    first_term,
    second_term,
)
from apps.identity.models import User
from apps.kernel.errors import DomainError
from apps.payments import services as payments
from apps.payments.models import Allocation, EmergencyReceipt, Receipt, ReceiptChange, ReceiptPart
from apps.payments.tests.conftest import box, permit  # noqa: F401 - fixtures
from apps.payments.tests.test_collect_by_transfer import (  # noqa: F401 - fixtures
    dollars,
    pounds,
)
from apps.payments.tests.test_collect_other_currency import (  # noqa: F401 - `rate` is a fixture
    rate,
    receipt_movements,
)
from apps.payments.tests.test_emergency import post as post_paper
from apps.payments.tests.test_transfer import program_at
from apps.permits import services as permits
from apps.permits.models import Permit, PermitBatch
from apps.permits.tests.conftest import (  # noqa: F401 - fixtures shared with the permits tests
    finance_manager,
    lines,
    next_week,
    registered,
)
from apps.reports import services as reports
from apps.students import services as students
from apps.students.models import (
    Enrollment,
    RegistrationCorrection,
    StatusDecision,
    TermRegistration,
)
from apps.students.tests.conftest import (  # noqa: F401 - fixtures shared with the students tests
    accountant,
    admit,
    certificate,
    chief,
    program,
    registrar,
    year,
)
from apps.students.tests.conftest import priced as program_priced
from apps.treasury import services as treasury
from apps.treasury.models import BankAccount, CashSession, ExchangeRate, MoneyMovement
from apps.treasury.tests.conftest import keeper, open_today  # noqa: F401 - `keeper` is a fixture
from apps.treasury.tests.test_sessions import close, figures
from conftest import Assign, MakeUser

D = Decimal
ZERO = D("0.00")
NEXT_FEE = {"SDG": D("200000.00"), "USD": D("200.00")}
WITHDRAWAL_BEFORE = {"SDG": D("20000.00"), "USD": D("20.00")}
WITHDRAWAL_AFTER = {"SDG": D("80000.00"), "USD": D("80.00")}
Status = CertificateRequest.Status

_keys = {"n": 0}


def key() -> str:
    """A new attempt key: each command of a test is its own attempt unless it says otherwise."""
    _keys["n"] += 1
    return f"plan-acceptance-key-{_keys['n']:05d}"


def checked() -> None:
    """Run the checks the database keeps for the end of the transaction, now."""
    with connection.cursor() as cursor:
        cursor.execute("SET CONSTRAINTS ALL IMMEDIATE")
        cursor.execute("SET CONSTRAINTS ALL DEFERRED")


def refusal(action: Callable[[], Any]) -> DomainError:
    with pytest.raises(DomainError) as caught:
        action()
    return caught.value


def dollar_student(
    registrar: User, program: Program, year: AcademicYear, n: int, **changes: Any
) -> Enrollment:
    """Another synthetic student with a non-Sudanese certificate: 600 and 100 a year, in dollars."""
    student = admit(
        registrar,
        program,
        year,
        id_document_no=f"P88000{n:02d}",
        name_ar=f"طالب تجربة القبول {n}",
        name_en=f"Acceptance Trial Student {n}",
        prior_certificate_type_id=certificate("foreign").pk,
        **changes,
    )
    found: Enrollment = student.enrollments.get()
    assert found.currency_id == "USD"
    return found


def register(registrar: User, enrollment: Enrollment, term: Term, semester_no: int = 1) -> None:
    fees.register_for_term(
        actor=registrar, enrollment_id=enrollment.pk, term_id=term.pk, semester_no=semester_no
    )


def issue(actor: User, enrollment: Enrollment, term: Term, **asked: Any) -> Permit:
    return permits.issue_permit(
        actor=actor,
        enrollment_id=enrollment.pk,
        term_id=term.pk,
        expires_on=next_week(),
        attempt_key=key(),
        **asked,
    )


def cash(amount: str, currency: str) -> payments.Part:
    return payments.Part("cash", currency, D(amount))


def collect(actor: User, permit: Permit, **changes: Any) -> Receipt:
    """Collect the whole permit in cash in its own currency, unless told otherwise."""
    values: dict[str, Any] = {
        "permit_id": permit.pk,
        "parts": [cash(str(permit.total), permit.currency_id)],
        "attempt_key": key(),
    }
    return payments.collect(actor=actor, **{**values, **changes})


def shares(enrollment: Enrollment) -> list[tuple[int, str, Decimal, Decimal, Decimal]]:
    """Each share as (half, fee type, net, paid, remaining): registration first in each term."""
    found = Charge.objects.filter(enrollment=enrollment).select_related("term")
    return [
        (c.term.half, c.fee_type, c.net, c.paid, c.remaining)
        for c in sorted(
            found, key=lambda c: (c.term.half, 0 if c.fee_type == FeeType.REGISTRATION else 1)
        )
    ]


def allocated(receipt: Receipt) -> list[tuple[int, str, Decimal]]:
    """Each allocation as (term half, fee type, amount), in the order collected."""
    return [
        (row.charge.term.half, row.charge.fee_type, row.amount)
        for row in Allocation.objects.filter(receipt=receipt)
        .select_related("charge__term")
        .order_by("id")
    ]


def money() -> dict[str, Any]:
    """What a refused command must leave alone: every charge, and the documents counted."""
    return {
        "charges": list(Charge.objects.order_by("pk").values_list("pk", "net", "paid")),
        "permits": list(Permit.objects.order_by("pk").values_list("pk", "status", "total")),
        "batches": PermitBatch.objects.count(),
        "receipts": Receipt.objects.count(),
        "movements": MoneyMovement.objects.count(),
        "credit": CreditEntry.objects.count(),
    }


def starts(term: Term, days_from_today: int) -> None:
    """The term starts so many days from today: before it a request is before the cutoff."""
    Term.objects.filter(pk=term.pk).update(
        actual_start=timezone.localdate() + timedelta(days=days_from_today)
    )


def registration(enrollment: Enrollment, term: Term) -> TermRegistration:
    return TermRegistration.objects.get(enrollment=enrollment, term=term)


@pytest.fixture
def in_pounds(registrar: User, enrollment: Enrollment, first_term: Term) -> Enrollment:
    """A student who pays in pounds, in the first term: 50,000 registration, 300,000 tuition."""
    register(registrar, enrollment, first_term)
    return enrollment


@pytest.fixture
def admin(make_user: MakeUser, assign: Assign) -> User:
    user = make_user("مدير النظام")
    assign(user, Role.SYSTEM_ADMIN)
    return user


# 1


@pytest.mark.django_db
def test_01_tuition_600_registration_100_pays_20_for_the_term(
    registrar: User, accountant: User, registered: Enrollment, first_term: Term, box: CashSession
) -> None:
    """«طالب رسوم دراسته ٦٠٠ ورسم تسجيله السنوي ١٠٠، يدفع ٢٠ للفصل»

    يبقى ٣٠ من تسجيل الفصل و٣٠٠ للدراسة، وتظهر حالة «مسجل».

    «تُرفض محاولة تخصيص العشرين للدراسة» has no refusal to try: no command takes a choice
    of share. `issue_permit` and `collect` take an amount and the order is the system's, so
    what is held here is that the twenty cannot land on tuition.
    """
    assert shares(registered)[:2] == [
        (1, "registration", D("50.00"), ZERO, D("50.00")),
        (1, "tuition", D("300.00"), ZERO, D("300.00")),
    ]

    permit = issue(registrar, registered, first_term, amount=D("20.00"))
    receipt = collect(accountant, permit)
    checked()

    assert lines(permit) == [("registration", D("20.00"))]
    assert allocated(receipt) == [(1, "registration", D("20.00"))]
    assert shares(registered)[:2] == [
        (1, "registration", D("50.00"), D("20.00"), D("30.00")),
        (1, "tuition", D("300.00"), ZERO, D("300.00")),
    ]
    found = registration(registered, first_term)
    assert found.payment_status == TermRegistration.Payment.REGISTERED
    assert found.get_payment_status_display() == "مسجل"


# 2


@pytest.mark.django_db
def test_02_both_terms_paid_in_advance_then_the_promotion(
    registrar: User,
    accountant: User,
    chief: User,
    registered: Enrollment,
    first_term: Term,
    second_term: Term,
    box: CashSession,
) -> None:
    """«دفع الفصلين مقدماً ثم الترحيل»

    إيصال واحد بتوزيع منفصل، ولا يصدر مبلغ مكرر للفصل المغطى. لا ينتقل الطالب أكاديمياً
    بمجرد الدفع.
    """
    permit = issue(registrar, registered, first_term, advance=True)
    receipt = collect(accountant, permit)
    checked()

    assert Receipt.objects.count() == 1
    assert receipt.total == D("700.00")
    assert allocated(receipt) == [
        (1, "registration", D("50.00")),
        (1, "tuition", D("300.00")),
        (2, "registration", D("50.00")),
        (2, "tuition", D("300.00")),
    ]
    # Paying does not move the student on.
    assert not TermRegistration.objects.filter(enrollment=registered, term=second_term).exists()
    assert refusal(lambda: issue(registrar, registered, first_term)).code == "NOTHING_DUE"
    assert (
        refusal(lambda: issue(registrar, registered, second_term)).code == "NOT_REGISTERED_IN_TERM"
    )
    assert not TermRegistration.objects.filter(enrollment=registered, term=second_term).exists()

    moved = fees.promote_within_year(actor=chief, year_id=first_term.year_id)

    assert [row.source.enrollment_id for row in moved.moving] == [registered.pk]
    assert registration(registered, second_term).payment_status == "fully_registered"
    # Nothing is issued twice for the covered term: not alone, and not by the batch.
    assert refusal(lambda: issue(registrar, registered, second_term)).code == "NOTHING_DUE"
    preview = permits.batch_preview(chief, first_term.year_id, 2)
    assert preview.to_issue == []
    assert [row.registration.enrollment_id for row in preview.excluded] == [registered.pk]
    assert Permit.objects.filter(enrollment=registered).count() == 1
    assert fees.owed(registered) == 0


# 3


@pytest.mark.django_db
def test_03_moved_on_after_semester_4_then_a_repeat_decision_after_payment(
    registrar: User,
    accountant: User,
    chief: User,
    program: Program,
    year: AcademicYear,
    first_term: Term,
    box: CashSession,
) -> None:
    """«الترحيل بعد فصل ٤ ثم ظهور قرار إعادة بعد السداد»

    تقترح الوجهة فصل ٥؛ عند التصحيح يُحفظ أصل القيد والإيصال ويظهر أثر التسوية مرة واحدة.
    """
    student = dollar_student(
        registrar,
        program,
        year,
        3,
        admission_path="transfer",
        entry_level_no=2,
        prior_qualification="المستوى الأول من كلية أخرى",
        entry_decision_reference="قرار معادلة اصطناعي ٣",
    )
    register(registrar, student, first_term, semester_no=3)
    fees.promote_within_year(actor=chief, year_id=year.pk)
    assert registration(student, year.terms.get(half=2)).semester_no == 4
    next_year = college.open_year(
        actor=chief, start_year=year.start_year + 1, registration_fee=NEXT_FEE
    )

    preview = fees.between_years_preview(chief, next_year.pk)

    assert [
        (row.source.enrollment_id, row.source.semester_no, row.to_semester)
        for row in preview.moving
    ] == [(student.pk, 4, 5)]
    assert not TermRegistration.objects.filter(term__year=next_year).exists()

    fees.promote_between_years(actor=chief, year_id=next_year.pk, mode="direct")
    new_first = next_year.terms.get(half=1)
    moved = registration(student, new_first)
    assert (moved.semester_no, moved.level_no) == (5, 3)
    receipt = collect(accountant, issue(registrar, student, new_first))
    checked()
    origin = moved.promoted_from
    assert origin is not None
    before = money()
    allocations = list(Allocation.objects.order_by("pk").values_list("pk", "charge_id", "amount"))

    def correct() -> Any:
        return students.correct_registration(
            actor=registrar,
            registration_id=moved.pk,
            outcome="repeat",
            reason="قرار لجنة النتائج: إعادة المستوى",
            reference="كشف نتائج اصطناعي للمستوى الثاني",
        )

    correct()
    checked()

    corrected = registration(student, new_first)
    assert corrected.pk == moved.pk
    assert (corrected.semester_no, corrected.level_no) == (3, 2)
    assert corrected.kind == TermRegistration.Kind.REPEAT
    # The origin of the registration and the receipt are kept, and no money moved.
    assert corrected.promoted_from == origin
    assert list(Receipt.objects.filter(enrollment=student).values_list("pk", "total")) == [
        (receipt.pk, receipt.total)
    ]
    assert (
        list(Allocation.objects.order_by("pk").values_list("pk", "charge_id", "amount"))
        == allocations
    )
    assert money() == before
    row = RegistrationCorrection.objects.get()
    assert (row.from_semester_no, row.to_semester_no) == (5, 3)
    # The settlement shows once.
    assert refusal(correct).code == "NOTHING_TO_CORRECT"
    assert RegistrationCorrection.objects.count() == 1
    assert AuditEvent.objects.filter(action="students.registration.correct").count() == 1


# 4


@pytest.mark.django_db
def test_04_issuing_on_a_closed_year_or_the_batch_a_second_time(
    registrar: User,
    chief: User,
    program: Program,
    year: AcademicYear,
    registered: Enrollment,
    first_term: Term,
) -> None:
    """«طلب إصدار على عام مغلق أو تكرار الإصدار الجماعي»

    يوقف الخادم الطلب، وتبقى أرصدة الطلاب وعدد الأذونات سليمة.
    """
    other = dollar_student(registrar, program, year, 4)
    register(registrar, other, first_term)

    def start() -> PermitBatch:
        return permits.start_batch(
            actor=chief,
            year_id=year.pk,
            semester_no=1,
            expires_on=next_week(),
            attempt_key=key(),
        )

    batch = permits.run_batch(actor=chief, batch_id=start().pk)
    assert Permit.objects.count() == 2
    before = money()

    again = refusal(start)

    assert again.code == "BATCH_EXISTS"
    assert again.state["batch_id"] == batch.pk
    assert money() == before

    for held in Permit.objects.filter(status=Permit.Status.ISSUED):
        permits.cancel_permit(actor=registrar, permit_id=held.pk, reason="يُلغى قبل إقفال العام")
    permits.close_year(actor=chief, year_id=year.pk, reference="محضر إقفال اصطناعي ٢٠٢٦")
    closed = money()

    assert refusal(lambda: issue(registrar, registered, first_term)).code == "YEAR_CLOSED"
    assert refusal(start).code == "YEAR_CLOSED"
    assert (
        refusal(
            lambda: permits.start_batch(
                actor=chief,
                year_id=year.pk,
                semester_no=2,
                expires_on=next_week(),
                attempt_key=key(),
            )
        ).code
        == "YEAR_CLOSED"
    )
    assert money() == closed
    assert Permit.objects.count() == 2


# 5


def _at_once(*attempts: Callable[[], Receipt]) -> list[Any]:
    """Run the attempts from threads released together: each receipt's pk, or the refusal."""
    start = threading.Barrier(len(attempts))
    outcomes: list[Any] = []

    def run(attempt: Callable[[], Receipt]) -> None:
        try:
            start.wait(timeout=10)
            outcomes.append(attempt().pk)
        except DomainError as error:
            outcomes.append(error.code)
        finally:
            connection.close()

    threads = [threading.Thread(target=run, args=(attempt,)) for attempt in attempts]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=30)
    return outcomes


@pytest.mark.django_db(transaction=True)
def test_05_two_employees_collect_one_permit_or_the_answer_is_lost_after_confirming(
    accountant: User,
    finance_manager: User,
    permit: Permit,
    dollars: BankAccount,
    box: CashSession,
) -> None:
    """«موظفان يحصّلان الإذن نفسه أو اتصال ينقطع بعد التأكيد»

    إيصال واحد وحركة واحدة لكل جزء، وإظهار نتيجة المحاولة الأصلية.
    """
    assert permit.total == D("350.00")
    parts = [
        cash("150.00", "USD"),
        payments.Part("bank", "USD", D("200.00"), dollars.pk, "FT-2612-0005"),
    ]
    keys = {accountant.pk: key(), finance_manager.pk: key()}

    def by(actor: User) -> Callable[[], Receipt]:
        return lambda: payments.collect(
            actor=actor, permit_id=permit.pk, parts=parts, attempt_key=keys[actor.pk]
        )

    outcomes = _at_once(by(accountant), by(finance_manager))

    receipt = Receipt.objects.get()
    assert sorted(outcomes, key=str) == sorted([receipt.pk, "PERMIT_COLLECTED"], key=str)
    assert sorted(receipt_movements(receipt)) == [
        ("bank", "in", "USD", D("200.00")),
        ("cash", "in", "USD", D("150.00")),
    ]
    assert MoneyMovement.objects.filter(document_type="payments.receipt").count() == 2
    assert ReceiptPart.objects.count() == 2
    assert Allocation.objects.count() == 2

    # The answer never arrived, so the one who was served confirms again with the same key:
    # the original attempt's receipt is shown, and nothing more is taken.
    served = receipt.received_by
    again = by(served)()

    assert again.pk == receipt.pk
    assert Receipt.objects.count() == 1
    assert MoneyMovement.objects.filter(document_type="payments.receipt").count() == 2
    assert AuditEvent.objects.filter(action="payments.collect").count() == 1
    assert treasury.cash_on_hand(CashSession.objects.get(pk=box.pk), "USD") == D("150.00")
    assert treasury.bank_balance(dollars) == D("1200.00")  # it held 1,000 before
    assert sum(row[3] for row in shares(permit.enrollment)) == D("350.00")


# 6


@pytest.mark.django_db
def test_06_a_permit_of_100_thousand_40_in_cash_and_60_through_the_bank(
    registrar: User,
    accountant: User,
    in_pounds: Enrollment,
    first_term: Term,
    pounds: BankAccount,
    box: CashSession,
) -> None:
    """«إذن ١٠٠ ألف، منه ٤٠ ألف نقداً و٦٠ ألف عبر البنك»

    تطابق المجاميع وتُردّ عملية ناقصة التوزيع دون قيد جزئي.
    """
    permit = issue(registrar, in_pounds, first_term, amount=D("100000.00"))
    before = money()

    def through_the_bank(amount: str) -> payments.Part:
        return payments.Part("bank", "SDG", D(amount), pounds.pk, "FT-2612-0040")

    short = refusal(
        lambda: collect(
            accountant, permit, parts=[cash("40000.00", "SDG"), through_the_bank("59999.99")]
        )
    )

    assert short.code == "TOTAL_MISMATCH"
    assert short.state == {"expected": "100000.00", "given": "99999.99"}
    assert money() == before
    assert not ReceiptPart.objects.exists()
    assert not Allocation.objects.exists()

    receipt = collect(
        accountant, permit, parts=[cash("40000.00", "SDG"), through_the_bank("60000.00")]
    )
    checked()

    assert (receipt.currency_id, receipt.total, receipt.credited) == ("SDG", D("100000.00"), ZERO)
    assert sorted((part.method, part.amount) for part in receipt.parts.all()) == [
        ("bank", D("60000.00")),
        ("cash", D("40000.00")),
    ]
    assert sorted(receipt_movements(receipt)) == [
        ("bank", "in", "SDG", D("60000.00")),
        ("cash", "in", "SDG", D("40000.00")),
    ]
    assert sum(amount for *_, amount in allocated(receipt)) == D("100000.00")
    assert treasury.cash_on_hand(box, "SDG") == D("40000.00")
    assert treasury.bank_balance(pounds) == D("61000.00")  # it held 1,000 before


# 7


@pytest.mark.django_db
def test_07_closing_the_box_or_paying_out_in_a_currency_that_is_short(
    finance_manager: User, keeper: User, kind: ExpenseType
) -> None:
    """«إقفال خزينة أو محاولة صرف بعملة لا تكفي»

    يظهر المتاح لكل عملة والفرق عن المتوقع، وتتوقف العملية غير المغطاة بتلك العملة.
    """
    session = open_today(keeper, sdg="200000.00", why_sdg="رصيد افتتاحي للتجربة")
    in_dollars = approved(finance_manager, submitted(keeper, kind, amount="10.00", currency="USD"))
    in_pounds = approved(finance_manager, submitted(keeper, kind, amount="150000.00"))

    # The box holds pounds enough for both, and no dollars: the dollar request stops.
    short = refusal(lambda: pay_out(keeper, in_dollars))

    assert short.code == "CASH_SHORT"
    assert short.state == {"currency": "USD", "available": "0.00"}
    assert not ExpenseVoucher.objects.exists()
    assert ExpenseRequest.objects.get(pk=in_dollars.pk).status == ExpenseRequest.Status.APPROVED
    assert treasury.cash_on_hand(session, "SDG") == D("200000.00")

    voucher = pay_out(keeper, in_pounds)

    assert (voucher.currency_id, voucher.amount) == ("SDG", D("150000.00"))
    assert treasury.cash_on_hand(session, "SDG") == D("50000.00")
    assert treasury.cash_on_hand(session, "USD") == ZERO

    # Closing: what each currency should hold is shown, and a count that differs is explained.
    unexplained = refusal(lambda: close(keeper, session, "49000.00", "0.00"))

    assert unexplained.code == "DIFFERENCE_UNEXPLAINED"
    assert unexplained.state == {"currency": "SDG", "expected": "50000.00", "counted": "49000.00"}
    assert CashSession.objects.get(pk=session.pk).status == "open"

    closed = close(keeper, session, "49000.00", "0.00", why_sdg="نقص ألف عند العد")

    assert closed.status == "closed"
    sdg, usd = figures(closed)["SDG"], figures(closed)["USD"]
    assert (sdg.cash_out, sdg.expected, sdg.closing_counted, sdg.closing_difference) == (
        D("150000.00"),
        D("50000.00"),
        D("49000.00"),
        D("-1000.00"),
    )
    assert (usd.expected, usd.closing_counted, usd.closing_difference) == (ZERO, ZERO, ZERO)


# 8: «(إضافة) تصديق سحب بالدولار ثم تنفيذه في تاريخ لاحق» is not here. The add-on (the dean's
# approval and the withdrawal letter) was not built: there is no request to approve and no
# later execution. What exists is `treasury.BankWithdrawal`, cash that reached the box.


# 9


@pytest.mark.django_db
def test_09_a_certificate_asked_for_by_a_student_in_arrears(
    registrar: User,
    accountant: User,
    chief: User,
    academic: User,
    in_pounds: Enrollment,
    year: AcademicYear,
    second_term: Term,
    transcript: CertificateKind,
    box: CashSession,
) -> None:
    """«طلب شهادة عليه متأخرات»

    يعود كشف الطالب للمسجل ولا يتاح إعفاء. بعد السداد يؤكد خلو الطرف، والاعتماد العلمي،
    وسداد رسم الشهادة قبل إتاحة توثيق الطباعة.
    """
    certificate_priced(chief, year, transcript)
    owing = fees.owed(in_pounds)
    assert owing == D("700000.00")
    request = submit(registrar, in_pounds, transcript)
    certificates.refer_to_finance(
        actor=registrar, request_id=request.pk, version=1, attempt_key=key()
    )

    def state() -> str:
        return CertificateRequest.objects.get(pk=request.pk).status

    def not_yet(action: Callable[[], Any]) -> None:
        """The step is refused for where the request stands, and the request stays there."""
        stood = state()
        found = refusal(action)
        assert (found.code, found.state) == ("CERTIFICATE_REQUEST_STATE", {"status": stood})
        assert state() == stood

    sent_back = review(accountant, request)

    # Back to the registrar with what is owed, and nothing clears it but paying.
    assert sent_back.status == Status.SETTLEMENT
    assert certificates.WAITS_ON[sent_back.status] == "registry"
    first = DuesReview.objects.get(request=request)
    assert (first.outcome, first.owed, first.currency_id) == ("settlement", owing, "SDG")
    not_yet(lambda: review(accountant, request))
    not_yet(lambda: refer(registrar, request))
    not_yet(lambda: record_print(registrar, request))
    assert not ChargeRelief.objects.exists()
    assert fees.owed(in_pounds) == owing

    settlement = permits.issue_settlement_permit(
        actor=registrar, enrollment_id=in_pounds.pk, expires_on=next_week(), attempt_key=key()
    )
    assert settlement.total == owing
    collect(accountant, settlement)
    certificates.refer_to_finance(
        actor=registrar, request_id=request.pk, version=1, attempt_key=key()
    )

    # Clearance, then the academic approval, then the certificate's fee: each before printing.
    assert review(accountant, request).status == Status.CLEARED
    assert DuesReview.objects.filter(request=request).latest("id").outcome == "cleared"
    not_yet(lambda: record_print(registrar, request))
    refer(registrar, request)
    not_yet(lambda: record_print(registrar, request))
    not_yet(lambda: ask_fee(registrar, request, term_id=second_term.pk))
    assert decide(academic, request).status == Status.ELIGIBLE
    not_yet(lambda: record_print(registrar, request))
    assert ask_fee(registrar, request, term_id=second_term.pk).status == Status.FEE_DUE
    not_yet(lambda: record_print(registrar, request))
    unpaid = refusal(lambda: confirm(accountant, request))
    assert unpaid.code == "FEE_NOT_PAID"
    not_yet(lambda: record_print(registrar, request))
    collect(accountant, fee_permit(request))
    not_yet(lambda: record_print(registrar, request))
    assert confirm(accountant, request).status == Status.READY_TO_PRINT

    assert record_print(registrar, request).status == Status.PRINTED


# 10


@pytest.mark.django_db
def test_10_a_permit_of_550_dollars_paid_300_dollars_and_the_rest_in_pounds_at_2500(
    registrar: User,
    accountant: User,
    registered: Enrollment,
    first_term: Term,
    rate: ExchangeRate,
    box: CashSession,
) -> None:
    """«طالب بشهادة غير سودانية إذنه ٥٥٠ دولاراً، يدفع ٣٠٠ دولار نقداً والباقي بالجنيه بسعر
    معتمد ٢٬٥٠٠»

    إيصال واحد بجزأين، ٣٠٠ دولار و٦٢٥٬٠٠٠ جنيه، يُخصَّص منه للإذن ٥٥٠ دولاراً، ويبقى كشفه
    ومتأخراته بالدولار.
    """
    assert rate.rate == D("2500")
    permit = issue(registrar, registered, first_term, advance=True, amount=D("550.00"))
    assert (permit.currency_id, permit.total) == ("USD", D("550.00"))

    receipt = collect(
        accountant,
        permit,
        parts=[cash("300.00", "USD"), cash("625000.00", "SDG")],
        rate_id=rate.pk,
    )
    checked()

    assert Receipt.objects.count() == 1
    assert (receipt.currency_id, receipt.total, receipt.credited) == ("USD", D("550.00"), ZERO)
    assert {
        part.currency_id: (part.amount, part.rate_value, part.equivalent)
        for part in ReceiptPart.objects.filter(receipt=receipt)
    } == {
        "USD": (D("300.00"), None, None),
        "SDG": (D("625000.00"), D("2500"), D("250.00")),
    }
    assert not ReceiptChange.objects.exists()
    assert sum(amount for *_, amount in allocated(receipt)) == D("550.00")
    assert Permit.objects.get(pk=permit.pk).status == Permit.Status.COLLECTED
    # The statement and what is still owed stay in dollars.
    assert {charge.currency_id for charge in Charge.objects.filter(enrollment=registered)} == {
        "USD"
    }
    assert fees.owed(registered) == D("150.00")
    assert receipt_movements(receipt) == [
        ("cash", "in", "USD", D("300.00")),
        ("cash", "in", "SDG", D("625000.00")),
    ]


# 11


@pytest.mark.django_db
def test_11_a_permit_of_98_000_pounds_paid_with_40_dollars_at_2500(
    registrar: User,
    accountant: User,
    keeper: User,
    in_pounds: Enrollment,
    first_term: Term,
    rate: ExchangeRate,
    dollars: BankAccount,
) -> None:
    """«إذن ٩٨٬٠٠٠ جنيه يُسدد بـ٤٠ دولاراً نقداً بسعر ٢٬٥٠٠»

    دخول ٤٠ دولاراً وخروج ٢٬٠٠٠ جنيه «باقي التحصيل» على الإيصال نفسه، ومصروف الكلية صفر.
    إذا كان الزائد تحويلاً بنكياً صار رصيداً للطالب وخُصم من إذنه التالي مرة واحدة.
    """
    session = open_today(keeper, sdg="200000.00", why_sdg="عهدة الباقي")
    permit = issue(registrar, in_pounds, first_term, amount=D("98000.00"))
    assert (permit.currency_id, permit.total) == ("SDG", D("98000.00"))

    receipt = collect(accountant, permit, parts=[cash("40.00", "USD")], rate_id=rate.pk)
    checked()

    assert (receipt.currency_id, receipt.total, receipt.credited) == ("SDG", D("98000.00"), ZERO)
    part = ReceiptPart.objects.get(receipt=receipt)
    assert (part.currency_id, part.amount, part.rate_value, part.equivalent) == (
        "USD",
        D("40.00"),
        D("2500"),
        D("100000.00"),
    )
    change = ReceiptChange.objects.get(receipt=receipt)
    assert (change.currency_id, change.amount) == ("SDG", D("2000.00"))
    # 40 dollars in and 2,000 pounds out, on the same receipt.
    assert receipt_movements(receipt) == [
        ("cash", "in", "USD", D("40.00")),
        ("cash", "out", "SDG", D("2000.00")),
    ]
    assert treasury.cash_on_hand(session, "USD") == D("40.00")
    assert treasury.cash_on_hand(session, "SDG") == D("198000.00")
    # The college's expense is zero, and nothing is kept for the student.
    assert not ExpenseRequest.objects.exists()
    assert not ExpenseVoucher.objects.exists()
    assert fees.credit_balance(in_pounds) == 0

    # The same again by a transfer: what is over cannot be handed back, so it is credit.
    second = issue(registrar, in_pounds, first_term, amount=D("98000.00"))
    by_transfer = collect(
        accountant,
        second,
        parts=[payments.Part("bank", "USD", D("40.00"), dollars.pk, "FT-2612-0011")],
        rate_id=rate.pk,
    )
    checked()

    assert (by_transfer.total, by_transfer.credited) == (D("98000.00"), D("2000.00"))
    assert ReceiptChange.objects.count() == 1
    assert receipt_movements(by_transfer) == [("bank", "in", "USD", D("40.00"))]
    assert fees.credit_balance(in_pounds) == D("2000.00")

    # 154,000 of the term's tuition is left: the next permit asks for it less the 2,000, once.
    owed_before = fees.owed(in_pounds)
    following = issue(registrar, in_pounds, first_term)

    assert following.total == D("152000.00")
    assert fees.credit_balance(in_pounds) == 0
    assert fees.owed(in_pounds) == owed_before - D("2000.00")
    assert CreditEntry.objects.filter(enrollment=in_pounds, amount__lt=0).count() == 1
    collect(accountant, following)
    assert fees.credit_balance(in_pounds) == 0
    assert shares(in_pounds)[:2] == [
        (1, "registration", D("50000.00"), D("50000.00"), ZERO),
        (1, "tuition", D("300000.00"), D("300000.00"), ZERO),
    ]


# 12


@pytest.mark.django_db
def test_12_a_collector_tries_to_change_the_approved_rate(
    accountant: User,
    finance_manager: User,
    permit: Permit,
    rate: ExchangeRate,
    box: CashSession,
) -> None:
    """«محصّل يحاول تعديل السعر المعتمد»

    يُرفض، ويُحفظ على الإيصال السعر النافذ وقت الحركة.
    """
    refused = refusal(lambda: treasury.set_rate(actor=accountant, currency="USD", rate=D("2400")))

    assert refused.code == "ROLE_REQUIRED"
    assert list(ExchangeRate.objects.values_list("pk", "rate")) == [(rate.pk, D("2500"))]
    assert not AuditEvent.objects.filter(action="treasury.rate.set", actor=accountant).exists()

    # The permit of 350 dollars, paid in pounds at the rate in force: 875,000.
    receipt = collect(accountant, permit, parts=[cash("875000.00", "SDG")], rate_id=rate.pk)
    checked()
    newer = treasury.set_rate(actor=finance_manager, currency="USD", rate=D("2600"))

    part = ReceiptPart.objects.get(receipt=receipt)
    assert newer.pk != rate.pk
    assert (part.rate_id, part.rate_value, part.equivalent) == (rate.pk, D("2500"), D("350.00"))
    assert ExchangeRate.objects.get(pk=rate.pk).rate == D("2500")


# 13


def _paid_200_of_tuition(
    registrar: User, accountant: User, enrollment: Enrollment, term: Term
) -> Enrollment:
    """The term's registration of 50 and 200 of its 300 tuition, paid."""
    receipt = collect(accountant, issue(registrar, enrollment, term, amount=D("250.00")))
    assert allocated(receipt) == [(1, "registration", D("50.00")), (1, "tuition", D("200.00"))]
    return enrollment


def _move(registrar: User, enrollment: Enrollment, program: Program, term: Term) -> Enrollment:
    return payments.transfer_program(
        actor=registrar,
        enrollment_id=enrollment.pk,
        program_id=program.pk,
        term_id=term.pk,
        reason="رغبة الطالب بعد موافقة القسمين",
        reference="قرار تحويل اصطناعي ١٣",
        attempt_key=key(),
    )


@pytest.mark.django_db
def test_13_an_internal_transfer_after_200_paid_of_a_terms_tuition_of_300(
    registrar: User,
    accountant: User,
    chief: User,
    program: Program,
    year: AcademicYear,
    registered: Enrollment,
    first_term: Term,
    box: CashSession,
) -> None:
    """«تحويل داخلي لطالب دفع ٢٠٠ من دراسة فصل قيمتها ٣٠٠»

    إن كان رسم القسم الجديد ٤٠٠ فعليه ٢٠٠ ... وتُحتسب الدفعة مرة واحدة.

    The row's «وإن كان ١٥٠ فله ٥٠ رصيداً» is the next test.
    """
    _paid_200_of_tuition(registrar, accountant, registered, first_term)
    dearer = program_at(program.department, registered, chief, "800.00")  # 400 a term

    moved = _move(registrar, registered, dearer, first_term)
    checked()

    assert shares(moved)[:2] == [
        (1, "registration", D("50.00"), D("50.00"), ZERO),
        (1, "tuition", D("400.00"), D("200.00"), D("200.00")),
    ]
    assert issue(registrar, moved, first_term).total == D("200.00")
    # Counted once: 250 came in, and 250 is what the two files hold between them.
    assert Receipt.objects.count() == 1
    assert sum(row[3] for row in shares(registered)) == ZERO
    assert sum(row[3] for row in shares(moved)) + fees.credit_balance(moved) == D("250.00")
    assert fees.credit_balance(registered) == 0

    # And to a term of 150: the payment is still counted once.
    other = _paid_200_of_tuition(
        registrar, accountant, _registered(registrar, program, year, first_term, 13), first_term
    )
    cheaper = program_at(program.department, other, chief, "300.00")  # 150 a term

    moved_down = _move(registrar, other, cheaper, first_term)
    checked()

    assert shares(moved_down)[:2] == [
        (1, "registration", D("50.00"), D("50.00"), ZERO),
        (1, "tuition", D("150.00"), D("150.00"), ZERO),
    ]
    assert sum(row[3] for row in shares(other)) == ZERO
    assert sum(row[3] for row in shares(moved_down)) + fees.credit_balance(moved_down) == D(
        "250.00"
    )


def _registered(
    registrar: User, program: Program, year: AcademicYear, term: Term, n: int
) -> Enrollment:
    found = dollar_student(registrar, program, year, n)
    register(registrar, found, term)
    return found


@pytest.mark.django_db
def test_13b_moved_to_a_term_of_150_the_student_is_50_ahead(
    registrar: User,
    accountant: User,
    chief: User,
    program: Program,
    registered: Enrollment,
    first_term: Term,
    box: CashSession,
) -> None:
    """«تحويل داخلي لطالب دفع ٢٠٠ من دراسة فصل قيمتها ٣٠٠»

    وإن كان ١٥٠ فله ٥٠ رصيداً. الخمسون له، لكنها لا تبقى رصيداً معلّقاً: قرار التحويل الداخلي
    (2026-12-03، F-020) ينقل المدفوع رصيداً ويخصمه من مستحق البرنامج الجديد، والفصل الثاني
    يُرفع مع الأول، فتقع الخمسون على تسجيله في الحال.
    """
    _paid_200_of_tuition(registrar, accountant, registered, first_term)
    cheaper = program_at(program.department, registered, chief, "300.00")  # 150 a term

    moved = _move(registrar, registered, cheaper, first_term)

    owed = {
        (charge.term.half, charge.fee_type): (charge.paid, charge.remaining)
        for charge in Charge.objects.filter(enrollment=moved).select_related("term")
    }
    # 250 paid on the old file: the first term of the new one in full (50 + 150)...
    assert owed[(1, "registration")] == (D("50.00"), D("0.00"))
    assert owed[(1, "tuition")] == (D("150.00"), D("0.00"))
    # ...and the 50 beyond it on the second term's registration, nothing left waiting.
    assert owed[(2, "registration")] == (D("50.00"), D("0.00"))
    assert owed[(2, "tuition")] == (D("0.00"), D("150.00"))
    assert fees.credit_balance(moved) == D("0.00")


# 14


@pytest.mark.django_db
def test_14_a_freeze_before_the_cutoff_then_after_it(
    registrar: User,
    accountant: User,
    program: Program,
    year: AcademicYear,
    registered: Enrollment,
    first_term: Term,
    box: CashSession,
) -> None:
    """«تجميد طالب دراسته ٦٠٠ وتسجيله ١٠٠ قبل الحد الفاصل ثم بعده»

    قبل الحد يدفع ١٠٠ وبعده في الفصل الأول ٤٠٠، ولا يُفعَّل التجميد قبل السداد. الدراسة
    المدفوعة لا تعود رصيداً.
    """
    late = _registered(registrar, program, year, first_term, 14)

    def freeze(enrollment: Enrollment) -> StatusDecision:
        return permits.request_freeze(
            actor=registrar,
            enrollment_id=enrollment.pk,
            term_id=first_term.pk,
            expires_on=next_week(),
            reason="ظروف صحية",
            attempt_key=key(),
        )

    def standing(enrollment: Enrollment) -> str:
        return Enrollment.objects.get(pk=enrollment.pk).admin_status

    # Before the cutoff: the term starts in ten days.
    starts(first_term, 10)
    before = freeze(registered)
    asked = Permit.objects.get(decision=before)

    assert (before.timing, before.state) == ("before", "awaiting_payment")
    assert (asked.currency_id, asked.total) == ("USD", D("100.00"))
    assert standing(registered) == "active"
    collect(accountant, asked)
    before.refresh_from_db()
    assert (before.state, standing(registered)) == ("approved", "frozen")

    # After it, in the first term: the term began five days ago.
    starts(first_term, -5)
    after = freeze(late)
    asked = Permit.objects.get(decision=after)

    assert (after.timing, after.state) == ("after", "awaiting_payment")
    assert asked.total == D("400.00")
    assert standing(late) == "active"
    collect(accountant, asked)
    checked()
    after.refresh_from_db()
    assert (after.state, standing(late)) == ("approved", "frozen")

    # The tuition paid stays paid, and comes back to neither as credit.
    assert shares(late)[1] == (1, "tuition", D("300.00"), D("300.00"), ZERO)
    assert fees.credit_balance(late) == 0
    assert fees.credit_balance(registered) == 0
    assert not CreditEntry.objects.exists()


# 15


@pytest.mark.django_db
def test_15_a_voluntary_withdrawal_then_a_withdrawal_on_death(
    registrar: User,
    accountant: User,
    chief: User,
    finance_manager: User,
    program: Program,
    year: AcademicYear,
    registered: Enrollment,
    first_term: Term,
    box: CashSession,
) -> None:
    """«انسحاب اختياري، ثم انسحاب بسبب الوفاة»

    الأول لا يُعتمد قبل سداد الرسم المقطوع الموافق للتوقيت. الثاني يوثَّق دون سداد ويبقى
    الدين ظاهراً.

    The plan names no figure for the flat fee: 20 before the cutoff and 80 after it here.
    """
    college.set_withdrawal_fee(
        actor=chief,
        year_id=year.pk,
        before=WITHDRAWAL_BEFORE,
        after=WITHDRAWAL_AFTER,
        effective_from=timezone.localdate() - timedelta(days=30),
    )
    late = _registered(registrar, program, year, first_term, 15)
    deceased = _registered(registrar, program, year, first_term, 16)

    def withdraw(enrollment: Enrollment) -> StatusDecision:
        return permits.request_withdrawal(
            actor=registrar,
            enrollment_id=enrollment.pk,
            cause="voluntary",
            reason="ظروف عائلية",
            term_id=first_term.pk,
            expires_on=next_week(),
            attempt_key=key(),
        )

    def standing(enrollment: Enrollment) -> str:
        return Enrollment.objects.get(pk=enrollment.pk).admin_status

    for who, start_in, timing, flat in (
        (registered, 10, "before", D("20.00")),
        (late, -5, "after", D("80.00")),
    ):
        starts(first_term, start_in)
        decision = withdraw(who)
        asked = Permit.objects.get(decision=decision)

        assert (decision.timing, decision.state) == (timing, "awaiting_payment")
        assert (asked.kind, asked.total) == ("withdrawal", flat)
        assert standing(who) == "active"
        collect(accountant, asked)
        decision.refresh_from_db()
        assert (decision.state, standing(who)) == ("approved", "withdrawn")

    # On death: recorded at once, nothing asked, and what was owed is still owed and seen.
    owed = fees.owed(deceased)
    permits_before = Permit.objects.count()
    recorded = permits.request_withdrawal(
        actor=registrar,
        enrollment_id=deceased.pk,
        cause="death",
        reason="توفي الطالب",
        reference="خطاب اصطناعي ١٥",
        attempt_key=key(),
    )
    checked()

    assert (recorded.cause, recorded.state) == ("death", "approved")
    assert standing(deceased) == "withdrawn"
    assert Permit.objects.count() == permits_before
    assert owed == D("700.00")
    assert fees.owed(deceased) == owed
    assert not ChargeRelief.objects.filter(charge__enrollment=deceased).exists()
    assert deceased.pk in {
        row.pk for row in reports.arrears_behind(finance_manager, status="withdrawn")
    }


# 16


@pytest.mark.django_db
def test_16_a_discount_on_registration_or_above_the_ceiling_or_in_a_closed_year(
    registrar: User,
    chief: User,
    academic: User,
    registered: Enrollment,
    first_term: Term,
) -> None:
    """«تخفيض على رسم التسجيل، أو فوق سقف التفويض، أو على فصل من عام مغلق»

    يرفضه الخادم في الحالات الثلاث.

    The plan names no ceiling: the delegation here is up to 25%.
    """
    today = timezone.localdate()
    access.grant_discount_delegation(
        actor=academic,
        registrar_id=registrar.pk,
        max_percent=D("25"),
        valid_from=today,
        valid_to=today + timedelta(days=30),
        reference="قرار تفويض اصطناعي ١٦",
    )
    tuition = Charge.objects.get(enrollment=registered, term=first_term, fee_type="tuition")
    registration_share = Charge.objects.get(
        enrollment=registered, term=first_term, fee_type="registration"
    )
    before = money()

    def discount(charge: Charge, percent: str) -> Discount:
        return fees.discount_tuition(
            actor=registrar,
            charge_id=charge.pk,
            percent=D(percent),
            reason="تفوّق أكاديمي",
            attempt_key=key(),
        )

    assert refusal(lambda: discount(registration_share, "10")).code == "NOT_TUITION"
    assert refusal(lambda: discount(tuition, "25.01")).code == "ABOVE_DELEGATION"

    permits.close_year(actor=chief, year_id=first_term.year_id, reference="محضر إقفال اصطناعي ٢٠٢٦")

    # Within the ceiling and on tuition, refused for the closed year alone.
    assert refusal(lambda: discount(tuition, "25")).code == "YEAR_CLOSED"
    assert not Discount.objects.exists()
    assert money() == before
    assert {c.discount for c in Charge.objects.filter(enrollment=registered)} == {ZERO}


# 17


@pytest.mark.django_db
def test_17_a_graduate_who_owes_then_asks_for_a_certificate(
    registrar: User,
    accountant: User,
    chief: User,
    finance_manager: User,
    it_department: Department,
    year: AcademicYear,
    first_term: Term,
    second_term: Term,
    transcript: CertificateKind,
    box: CashSession,
) -> None:
    """«توثيق تخرج طالب عليه دين ثم طلبه شهادة»

    يتوقف ترحيله وإصدار رسومه، ويبقى في كشف المديونيات، ولا يُمنح خلو طرف قبل السداد.
    """
    short = program_priced(
        it_department,
        year,
        chief,
        name="دبلوم اصطناعي بفصلين",
        last_semester_no=2,
    )
    graduate = dollar_student(registrar, short, year, 17)
    register(registrar, graduate, first_term)
    fees.promote_within_year(actor=chief, year_id=year.pk)
    assert registration(graduate, second_term).semester_no == 2
    assert fees.owed(graduate) == D("700.00")

    students.graduate(
        actor=registrar,
        enrollment_id=graduate.pk,
        reason="أكمل متطلبات البرنامج",
        reference="قرار تخرج اصطناعي ١٧",
    )
    charges = list(Charge.objects.order_by("pk").values_list("pk", "net", "paid"))

    # Promotion and new charges stop.
    assert Enrollment.objects.get(pk=graduate.pk).admin_status == "graduated"
    assert (
        refusal(lambda: register(registrar, graduate, second_term, semester_no=2)).code
        == "ENROLLMENT_NOT_ACTIVE"
    )
    batch = permits.batch_preview(chief, year.pk, 2)
    assert batch.to_issue == []
    assert [(row.registration.enrollment_id, row.reason) for row in batch.excluded] == [
        (graduate.pk, "GRADUATED")
    ]
    next_year = college.open_year(
        actor=chief, start_year=year.start_year + 1, registration_fee=NEXT_FEE
    )
    ahead = fees.between_years_preview(chief, next_year.pk)
    assert ahead.moving == []
    moved = fees.promote_between_years(actor=chief, year_id=next_year.pk, mode="direct")
    assert moved.moving == []
    assert not TermRegistration.objects.filter(term__year=next_year).exists()
    assert list(Charge.objects.order_by("pk").values_list("pk", "net", "paid")) == charges

    # Still on the list of debts, as a graduate.
    assert [
        (row.currency, row.students, row.amount)
        for row in reports.arrears(finance_manager, status="graduated").totals
    ] == [("USD", 1, D("700.00"))]
    assert [row.pk for row in reports.arrears_behind(finance_manager, status="graduated")] == [
        graduate.pk
    ]

    # No clearance before payment.
    request = submit(registrar, graduate, transcript)
    certificates.refer_to_finance(
        actor=registrar, request_id=request.pk, version=1, attempt_key=key()
    )
    sent_back = review(accountant, request)

    assert sent_back.status == Status.SETTLEMENT
    found = DuesReview.objects.get(request=request)
    assert (found.outcome, found.owed) == ("settlement", D("700.00"))
    stopped = refusal(lambda: refer(registrar, request))
    assert (stopped.code, stopped.state) == (
        "CERTIFICATE_REQUEST_STATE",
        {"status": Status.SETTLEMENT},
    )

    settlement = permits.issue_settlement_permit(
        actor=registrar, enrollment_id=graduate.pk, expires_on=next_week(), attempt_key=key()
    )
    assert settlement.total == D("700.00")
    collect(accountant, settlement)
    certificates.refer_to_finance(
        actor=registrar, request_id=request.pk, version=1, attempt_key=key()
    )
    assert review(accountant, request).status == Status.CLEARED
    assert Enrollment.objects.get(pk=graduate.pk).admin_status == "graduated"


# 18


@pytest.mark.django_db
def test_18_a_paper_receipt_for_a_cancelled_permit_then_the_same_paper_twice(
    registrar: User, accountant: User, permit: Permit, registered: Enrollment, box: CashSession
) -> None:
    """«إيصال طوارئ لإذن أُلغي قبل الانقطاع، ثم إدخال الإيصال نفسه مرتين»

    يثبت القبض مرة واحدة رصيداً للطالب قيد المراجعة، وتفتح المحاولة الثانية القيد الموجود
    دون زيادة النقد.
    """
    permits.cancel_permit(actor=registrar, permit_id=permit.pk, reason="مبلغ خاطئ")

    first = post_paper(accountant, key(), written_permit=permit.number)
    second = refusal(lambda: post_paper(accountant, key(), written_permit=permit.number))

    assert (first.outcome, first.reason) == ("credited", "PERMIT_CANCELLED")
    assert first.get_outcome_display() == "رصيد للطالب قيد المراجعة"
    assert (first.currency_id, first.amount) == ("USD", D("350.00"))
    # The second entry is shown the first, and nothing is taken again.
    assert (second.code, second.state["emergency_id"]) == ("PAPER_RECEIPT_POSTED", first.pk)
    assert EmergencyReceipt.objects.count() == 1
    assert fees.credit_balance(registered) == D("350.00")
    assert [
        (row.document_type, row.direction, row.currency_id, row.amount)
        for row in MoneyMovement.objects.filter(session=box)
    ] == [("payments.emergencyreceipt", "in", "USD", D("350.00"))]
    assert treasury.cash_on_hand(box, "USD") == D("350.00")
    assert Permit.objects.get(pk=permit.pk).status == Permit.Status.CANCELLED
    assert not Receipt.objects.exists()
    assert sum(row[3] for row in shares(registered)) == ZERO


# 19


@pytest.mark.django_db
def test_19_a_user_approves_a_role_granted_to_themselves(
    admin: User, make_user: MakeUser, assign: Assign
) -> None:
    """«مستخدم يعتمد منح دور لنفسه»

    يرفضه الخادم ويسجّل المحاولة.
    """
    approver = make_user("معتمِد الأدوار")
    assign(approver, Role.ROLE_APPROVER)
    request = access.request_grant(
        actor=admin, target_user=approver, role=Role.REVIEWER, reason="مراجعة"
    )

    refused = refusal(lambda: access.approve_grant(actor=approver, request_id=request.pk))

    assert refused.code == "SELF_APPROVAL"
    request.refresh_from_db()
    assert request.status == "pending"
    assert not approver.role_assignments.filter(role=Role.REVIEWER).exists()
    attempt = AuditEvent.objects.get(action="access.grant_self_approval_refused")
    assert (attempt.actor, attempt.object_id) == (approver, str(request.pk))
    assert not AuditEvent.objects.filter(action="access.grant_approved").exists()


# 20


@pytest.mark.django_db
def test_20_a_departments_assignment_is_withdrawn(
    admin: User,
    registrar: User,
    accountant: User,
    program: Program,
    year: AcademicYear,
    registered: Enrollment,
    first_term: Term,
    box: CashSession,
) -> None:
    """«سحب تكليف قسم واستعادة نسخة احتياطية»

    يرفض طلب الموظف اللاحق.

    «ويطابق الفريق في بيئة الاستعادة عينة حسابات ومستندات وآخر نقطة زمنية» is not a command:
    it is the restore drill (`make restore-drill`, `ops/README.md`), which a person runs and
    reads. `payments/tests/test_backup_manifest.py` holds the manifest it compares by.
    """
    other = _registered(registrar, program, year, first_term, 20)
    first = issue(registrar, registered, first_term)
    second = issue(registrar, other, first_term)
    # While assigned, the accountant collects in the department.
    collect(accountant, first)
    held = accountant.role_assignments.active().get(role=Role.ACCOUNTANT)
    before = money()

    access.revoke_assignment(actor=admin, assignment_id=held.pk, reason="نُقل لقسم آخر")

    # The very next request, from the same person, is refused and writes nothing.
    refused = refusal(lambda: collect(accountant, second))
    assert refused.code == "ROLE_REQUIRED"
    assert money() == before
    assert Permit.objects.get(pk=second.pk).status == Permit.Status.ISSUED
    assert refusal(lambda: permits.permits_for(accountant)).code == "ROLE_REQUIRED"
    assert AuditEvent.objects.filter(action="access.assignment_revoked").count() == 1
