"""Receipts: what finance collected against a permit, and the charges it settled.

A receipt is posted once and never edited or removed. It is made of parts (how
the money came in) and allocations (which charges it settled). The allocations
add up to the receipt's total, which is the permit's total: a permit is
collected whole. A part in another currency is worth its equivalent in the
receipt's currency at the approved rate. What the parts are worth, less the
change handed back and what the receipt credited, is the total: cash over the
permit is handed back as change, and a bank transfer larger than the permit
leaves the rest as the student's credit.
A mistake is put right later by a document that points at the receipt.
"""

from typing import ClassVar

from django.conf import settings
from django.db import models
from django.db.models import F, Q
from django.utils import timezone

from apps.college.models import CHARGING_CURRENCIES
from apps.kernel.money import MONEY_DIGITS, MONEY_PLACES
from apps.treasury.models import RATE_DIGITS, RATE_PLACES


class Receipt(models.Model):
    class Source(models.TextChoices):
        DIRECT = "direct", "مباشر"
        EMERGENCY = "emergency", "إيصال طوارئ مرحَّل"

    number = models.PositiveBigIntegerField("رقم الإيصال", unique=True)
    permit = models.OneToOneField(
        "permits.Permit",
        verbose_name="الإذن",
        on_delete=models.PROTECT,
        related_name="receipt",
        help_text="إيصال واحد لكل إذن.",
    )
    enrollment = models.ForeignKey(
        "students.Enrollment",
        verbose_name="الالتحاق",
        on_delete=models.PROTECT,
        related_name="receipts",
    )
    currency = models.ForeignKey(
        "treasury.Currency",
        verbose_name="العملة",
        to_field="code",
        on_delete=models.PROTECT,
        related_name="+",
    )
    total = models.DecimalField("المبلغ", max_digits=MONEY_DIGITS, decimal_places=MONEY_PLACES)
    business_date = models.DateField("يوم العمل")
    session = models.ForeignKey(
        "treasury.CashSession",
        verbose_name="جلسة الخزينة",
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="+",
        help_text="جلسة اليوم التي قُبض فيها النقد.",
    )
    source = models.CharField(
        "المصدر", max_length=10, choices=Source.choices, default=Source.DIRECT
    )
    received_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        verbose_name="المحصِّل",
        on_delete=models.PROTECT,
        related_name="+",
    )
    posted_at = models.DateTimeField("وقت الترحيل", default=timezone.now)
    credited = models.DecimalField(
        "الزائد رصيداً",
        max_digits=MONEY_DIGITS,
        decimal_places=MONEY_PLACES,
        default=0,
        help_text="ما زاد به التحويل البنكي على الإذن، وصار رصيداً للطالب.",
    )
    credit = models.OneToOneField(
        "fees.CreditEntry",
        verbose_name="حركة الرصيد",
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="receipt",
    )

    class Meta:
        verbose_name = "إيصال"
        verbose_name_plural = "الإيصالات"
        ordering: ClassVar = ["-number"]
        constraints: ClassVar = [
            models.CheckConstraint(
                condition=Q(total__gt=0), name="payments_receipt_total_positive"
            ),
            models.CheckConstraint(
                condition=Q(currency__in=CHARGING_CURRENCIES),
                name="payments_receipt_charging_currency",
            ),
            # What it credited is a row of the student's credit, and nothing credited names none.
            models.CheckConstraint(
                condition=Q(credited=0, credit__isnull=True)
                | Q(credited__gt=0, credit__isnull=False),
                name="payments_receipt_credit_names_its_row",
            ),
        ]

    def __str__(self) -> str:
        return f"إيصال {self.number} · {self.total} {self.currency_id}"


class ReceiptPart(models.Model):
    """How part of a receipt came in: cash into the box, or a transfer into a bank account.

    A transfer names the account it came into and the bank's reference for it,
    and one reference is taken once in an account, so a transfer is never
    counted twice.
    """

    class Method(models.TextChoices):
        CASH = "cash", "نقد"
        BANK = "bank", "تحويل بنكي"

    receipt = models.ForeignKey(
        Receipt, verbose_name="الإيصال", on_delete=models.PROTECT, related_name="parts"
    )
    method = models.CharField("الطريقة", max_length=8, choices=Method.choices)
    currency = models.ForeignKey(
        "treasury.Currency",
        verbose_name="العملة",
        to_field="code",
        on_delete=models.PROTECT,
        related_name="+",
    )
    amount = models.DecimalField("المبلغ", max_digits=MONEY_DIGITS, decimal_places=MONEY_PLACES)
    bank_account = models.ForeignKey(
        "treasury.BankAccount",
        verbose_name="الحساب البنكي",
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="+",
    )
    bank_reference = models.CharField(
        "مرجع التحويل", max_length=80, blank=True, default="", help_text="كما في إشعار البنك."
    )
    rate = models.ForeignKey(
        "treasury.ExchangeRate",
        verbose_name="السعر المعتمد",
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="+",
        help_text="لجزء بغير عملة الإيصال: السعر النافذ وقت التحصيل.",
    )
    rate_value = models.DecimalField(
        "قيمة السعر", max_digits=RATE_DIGITS, decimal_places=RATE_PLACES, null=True, blank=True
    )
    equivalent = models.DecimalField(
        "المقابل",
        max_digits=MONEY_DIGITS,
        decimal_places=MONEY_PLACES,
        null=True,
        blank=True,
        help_text="ما يساويه الجزء بعملة الإيصال، لجزء بغيرها.",
    )

    class Meta:
        verbose_name = "جزء إيصال"
        verbose_name_plural = "أجزاء الإيصالات"
        ordering: ClassVar = ["id"]
        constraints: ClassVar = [
            models.CheckConstraint(condition=Q(amount__gt=0), name="payments_part_amount_positive"),
            # Cash names no account; a transfer names its account and its reference.
            models.CheckConstraint(
                condition=Q(method="cash", bank_account__isnull=True, bank_reference="")
                | (Q(method="bank", bank_account__isnull=False) & ~Q(bank_reference="")),
                name="payments_part_cash_or_named_transfer",
            ),
            models.UniqueConstraint(
                fields=["receipt", "method", "currency"], name="payments_part_once_per_method"
            ),
            models.UniqueConstraint(
                fields=["bank_account", "bank_reference"],
                condition=Q(method="bank"),
                name="payments_transfer_taken_once",
            ),
            # A part in another currency carries its rate and what it is worth; one in the
            # receipt's currency carries neither (the database checks which, migration 0009).
            models.CheckConstraint(
                condition=Q(rate__isnull=True, rate_value__isnull=True, equivalent__isnull=True)
                | Q(rate__isnull=False, rate_value__gt=0, equivalent__gt=0),
                name="payments_part_converted_at_a_rate",
            ),
        ]

    def __str__(self) -> str:
        return f"{self.receipt_id} · {self.method} · {self.amount} {self.currency_id}"


class ReceiptChange(models.Model):
    """Cash handed back to the student from today's box, on the receipt that took too much.

    It is in the receipt's currency, or in another at the approved rate, and is
    worth its equivalent in the receipt's currency.
    """

    receipt = models.OneToOneField(
        Receipt, verbose_name="الإيصال", on_delete=models.PROTECT, related_name="change"
    )
    currency = models.ForeignKey(
        "treasury.Currency",
        verbose_name="العملة",
        to_field="code",
        on_delete=models.PROTECT,
        related_name="+",
    )
    amount = models.DecimalField("المبلغ", max_digits=MONEY_DIGITS, decimal_places=MONEY_PLACES)
    rate = models.ForeignKey(
        "treasury.ExchangeRate",
        verbose_name="السعر المعتمد",
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="+",
    )
    rate_value = models.DecimalField(
        "قيمة السعر", max_digits=RATE_DIGITS, decimal_places=RATE_PLACES, null=True, blank=True
    )
    equivalent = models.DecimalField(
        "المقابل", max_digits=MONEY_DIGITS, decimal_places=MONEY_PLACES
    )

    class Meta:
        verbose_name = "باقي التحصيل"
        verbose_name_plural = "باقي التحصيل"
        ordering: ClassVar = ["id"]
        constraints: ClassVar = [
            models.CheckConstraint(
                condition=Q(amount__gt=0, equivalent__gt=0), name="payments_change_positive"
            ),
            models.CheckConstraint(
                condition=Q(rate__isnull=True, rate_value__isnull=True)
                | Q(rate__isnull=False, rate_value__gt=0),
                name="payments_change_rate_with_its_value",
            ),
        ]

    def __str__(self) -> str:
        return f"باقي {self.receipt_id} · {self.amount} {self.currency_id}"


class Allocation(models.Model):
    """The part of a receipt that settled one charge."""

    receipt = models.ForeignKey(
        Receipt, verbose_name="الإيصال", on_delete=models.PROTECT, related_name="allocations"
    )
    charge = models.ForeignKey(
        "fees.Charge", verbose_name="البند المستحق", on_delete=models.PROTECT, related_name="+"
    )
    amount = models.DecimalField("المبلغ", max_digits=MONEY_DIGITS, decimal_places=MONEY_PLACES)

    class Meta:
        verbose_name = "تخصيص"
        verbose_name_plural = "التخصيصات"
        ordering: ClassVar = ["id"]
        constraints: ClassVar = [
            models.CheckConstraint(
                condition=Q(amount__gt=0), name="payments_allocation_amount_positive"
            ),
            models.UniqueConstraint(
                fields=["receipt", "charge"], name="payments_allocation_one_per_charge"
            ),
        ]

    def __str__(self) -> str:
        return f"{self.receipt_id} · {self.charge_id} · {self.amount}"


class PaidMove(models.Model):
    """A counter document that takes paid money off a charge and makes it student credit.

    It never edits what it moves: its lines point at the allocations, and at
    the credit spent on the charge, that paid the charge, and say how much of
    each leaves it. The charge's paid goes down by the amount, and the credit it
    brought names this document. The database keeps the lines, the charge and
    the credit in step (migration 0003). A move is never changed or removed.
    """

    class Reason(models.TextChoices):
        TRANSFER = "transfer", "تحويل داخلي"
        ACADEMIC_SUSPENSION = "academic_suspension", "تعليق أكاديمي"

    charge = models.ForeignKey(
        "fees.Charge", verbose_name="البند", on_delete=models.PROTECT, related_name="+"
    )
    amount = models.DecimalField("المبلغ", max_digits=MONEY_DIGITS, decimal_places=MONEY_PLACES)
    reason = models.CharField("السبب", max_length=20, choices=Reason.choices)
    decision = models.ForeignKey(
        "students.StatusDecision",
        verbose_name="القرار",
        on_delete=models.PROTECT,
        related_name="+",
    )
    credit = models.OneToOneField(
        "fees.CreditEntry",
        verbose_name="الرصيد الناتج",
        on_delete=models.PROTECT,
        related_name="paid_move",
    )
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        verbose_name="أنشأه",
        on_delete=models.PROTECT,
        related_name="+",
    )
    created_at = models.DateTimeField("وقت الإنشاء", default=timezone.now)

    class Meta:
        verbose_name = "نقل مدفوع"
        verbose_name_plural = "نقل المدفوع"
        ordering: ClassVar = ["id"]
        constraints: ClassVar = [
            models.CheckConstraint(condition=Q(amount__gt=0), name="payments_move_amount_positive"),
        ]

    def __str__(self) -> str:
        return f"نقل {self.amount} · {self.charge_id}"


class PaidMoveLine(models.Model):
    """How much of one allocation, or of one credit spent on the charge, a move takes off."""

    move = models.ForeignKey(
        PaidMove, verbose_name="النقل", on_delete=models.PROTECT, related_name="lines"
    )
    allocation = models.ForeignKey(
        Allocation,
        verbose_name="التخصيص",
        on_delete=models.PROTECT,
        related_name="moved",
        null=True,
        blank=True,
    )
    applied = models.ForeignKey(
        "fees.CreditEntry",
        verbose_name="الرصيد المخصوم",
        on_delete=models.PROTECT,
        related_name="moved",
        null=True,
        blank=True,
    )
    amount = models.DecimalField("المبلغ", max_digits=MONEY_DIGITS, decimal_places=MONEY_PLACES)

    class Meta:
        verbose_name = "سطر نقل"
        verbose_name_plural = "أسطر النقل"
        ordering: ClassVar = ["id"]
        constraints: ClassVar = [
            models.CheckConstraint(
                condition=Q(amount__gt=0), name="payments_move_line_amount_positive"
            ),
            # A line takes off one allocation, or one credit spent on the charge.
            models.CheckConstraint(
                condition=Q(allocation__isnull=False, applied__isnull=True)
                | Q(allocation__isnull=True, applied__isnull=False),
                name="payments_move_line_one_source",
            ),
            models.UniqueConstraint(
                fields=["move", "allocation"], name="payments_move_line_one_per_allocation"
            ),
            models.UniqueConstraint(
                fields=["move", "applied"], name="payments_move_line_one_per_credit"
            ),
        ]

    def __str__(self) -> str:
        return f"{self.move_id} · {self.amount}"


class EmergencyReceipt(models.Model):
    """Cash taken on a numbered paper receipt while the system was out of reach, posted later.

    The money was received, so it is always taken into the box of the day it was
    received, once. A paper posted after that box was counted brings no cash in again:
    it is set against what that count found over, and is never more than credit held for
    review. What it then settles depends on what is found when it is posted:
    the permit it names, collected by a receipt of its own; the student's credit,
    held for review, when that permit can no longer be collected; or nothing yet,
    held until the student is known. A paper number is posted once.
    """

    class Outcome(models.TextChoices):
        ALLOCATED = "allocated", "خُصص للإذن"
        CREDITED = "credited", "رصيد للطالب قيد المراجعة"
        HELD = "held", "قيد التعريف"

    paper_number = models.CharField("رقم الإيصال الورقي", max_length=30, unique=True)
    business_date = models.DateField("يوم القبض")
    session = models.ForeignKey(
        "treasury.CashSession",
        verbose_name="جلسة الخزينة",
        on_delete=models.PROTECT,
        related_name="+",
        help_text="جلسة اليوم الذي قُبض فيه النقد.",
    )
    currency = models.ForeignKey(
        "treasury.Currency",
        verbose_name="العملة",
        to_field="code",
        on_delete=models.PROTECT,
        related_name="+",
    )
    amount = models.DecimalField("المبلغ", max_digits=MONEY_DIGITS, decimal_places=MONEY_PLACES)
    written_permit = models.PositiveBigIntegerField("رقم الإذن في الورقة", null=True, blank=True)
    written_student_no = models.CharField("رقم الطالب في الورقة", max_length=20, blank=True)
    written_name = models.CharField("اسم الطالب في الورقة", max_length=160, blank=True)
    permit = models.ForeignKey(
        "permits.Permit",
        verbose_name="الإذن",
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="+",
    )
    enrollment = models.ForeignKey(
        "students.Enrollment",
        verbose_name="الالتحاق",
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="+",
    )
    outcome = models.CharField("النتيجة", max_length=10, choices=Outcome.choices)
    reason = models.CharField(
        "سبب عدم التخصيص", max_length=30, blank=True, help_text="رمز، مثل PERMIT_COLLECTED."
    )
    receipt = models.OneToOneField(
        Receipt,
        verbose_name="الإيصال",
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="emergency",
    )
    credit = models.OneToOneField(
        "fees.CreditEntry",
        verbose_name="الرصيد",
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="+",
    )
    counted_in = models.ForeignKey(
        "treasury.CashCount",
        verbose_name="الجرد الذي عُدّ نقده فيه",
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="+",
        help_text=(
            "لورقة رُحّلت بعد أن جُرد صندوق يومها: نقدها في زيادة هذا الجرد، فلا تدخل به "
            "الخزينة حركة نقد ثانية."
        ),
    )
    note = models.TextField("ملاحظة", blank=True)
    posted_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        verbose_name="رحّله",
        on_delete=models.PROTECT,
        related_name="+",
    )
    posted_at = models.DateTimeField("وقت الترحيل", default=timezone.now)

    class Meta:
        verbose_name = "إيصال طوارئ"
        verbose_name_plural = "إيصالات الطوارئ"
        ordering: ClassVar = ["-posted_at", "-id"]
        constraints: ClassVar = [
            models.CheckConstraint(
                condition=Q(amount__gt=0), name="payments_emergency_amount_positive"
            ),
            models.CheckConstraint(
                condition=~Q(paper_number=""), name="payments_emergency_names_its_paper"
            ),
            # Counted before it was posted: no receipt is written into a box already counted.
            models.CheckConstraint(
                condition=Q(counted_in__isnull=True) | ~Q(outcome="allocated"),
                name="payments_emergency_counted_is_not_allocated",
            ),
            # Allocated: a receipt of its own and nothing held. Credited: the student's
            # credit, for a reason. Held: neither, for a reason.
            models.CheckConstraint(
                condition=Q(
                    outcome="allocated",
                    receipt__isnull=False,
                    credit__isnull=True,
                    permit__isnull=False,
                    enrollment__isnull=False,
                    reason="",
                )
                | Q(
                    outcome="credited",
                    receipt__isnull=True,
                    credit__isnull=False,
                    enrollment__isnull=False,
                )
                & ~Q(reason="")
                | Q(outcome="held", receipt__isnull=True, credit__isnull=True) & ~Q(reason=""),
                name="payments_emergency_outcome_holds",
            ),
            # Who paid is written on the paper, by permit, number or name.
            models.CheckConstraint(
                condition=Q(written_permit__isnull=False)
                | ~Q(written_student_no="")
                | ~Q(written_name=""),
                name="payments_emergency_names_who_paid",
            ),
        ]

    def __str__(self) -> str:
        return f"{self.paper_number} · {self.amount} {self.currency_id}"

    class Review(models.TextChoices):
        """Where the credit a paper brought stands with finance. Only a credited paper has one."""

        PENDING = "pending", "قيد المراجعة"
        REJECTED = "rejected", "مرفوض، محتجز"
        RELEASED = "released", "مُجاز"

    @property
    def review(self) -> str:
        """The paper's standing by its decisions, the one place that reads it; "" if none applies.

        Pending until decided. A rejection keeps the credit held and may be followed by a
        release; a release is the end.
        """
        if self.outcome != self.Outcome.CREDITED:
            return ""
        outcomes = [decision.outcome for decision in self.decisions.all()]
        if EmergencyDecision.Outcome.RELEASED in outcomes:
            return self.Review.RELEASED
        return self.Review.REJECTED if outcomes else self.Review.PENDING


class EmergencyDecision(models.Model):
    """What finance decided on the credit a paper receipt brought.

    The plan, section 3, has credit under review spent once it is decided. A release
    makes that credit the student's to spend, through the row in fees it names. A
    rejection keeps it held, with its reason, and may be followed by a release. Written
    once and never changed or removed (migration 0018).
    """

    class Outcome(models.TextChoices):
        RELEASED = "released", "إجازة"
        REJECTED = "rejected", "رفض"

    paper = models.ForeignKey(
        EmergencyReceipt,
        verbose_name="الإيصال الورقي",
        on_delete=models.PROTECT,
        related_name="decisions",
    )
    outcome = models.CharField("القرار", max_length=10, choices=Outcome.choices)
    note = models.TextField("سبب القرار ومرجعه")
    release = models.OneToOneField(
        "fees.CreditRelease",
        verbose_name="إجازة الرصيد",
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="+",
    )
    decided_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        verbose_name="قرّره",
        on_delete=models.PROTECT,
        related_name="+",
    )
    decided_at = models.DateTimeField("وقت القرار", default=timezone.now)

    class Meta:
        verbose_name = "قرار في إيصال طوارئ"
        verbose_name_plural = "قرارات إيصالات الطوارئ"
        ordering: ClassVar = ["id"]
        constraints: ClassVar = [
            # A release names what it released, and a rejection released nothing.
            models.CheckConstraint(
                condition=Q(outcome="released", release__isnull=False)
                | Q(outcome="rejected", release__isnull=True),
                name="payments_emergency_decision_release_holds",
            ),
            models.CheckConstraint(
                condition=~Q(note=""), name="payments_emergency_decision_says_why"
            ),
            # A paper's credit is released once.
            models.UniqueConstraint(
                fields=["paper"],
                condition=Q(outcome="released"),
                name="payments_emergency_released_once",
            ),
        ]

    def __str__(self) -> str:
        return f"{self.get_outcome_display()} · {self.paper.paper_number}"


class PaperBook(models.Model):
    """A numbered book of emergency receipts, handed to a known collector.

    The plan, section 4: cash taken while the system is out of reach is written in a
    numbered paper book handed to a known collector, each day is counted on paper by the
    range of numbers used and voided, and the day's box is not closed until its papers are
    posted and matched. A book is its leaves: the numbers from first to last, each printed
    as the prefix and the number at a fixed width. It is written once (migration 0019).
    """

    prefix = models.CharField("ما يسبق الرقم", max_length=20, blank=True)
    digits = models.PositiveSmallIntegerField("خانات الرقم")
    first_number = models.PositiveIntegerField("أول رقم")
    last_number = models.PositiveIntegerField("آخر رقم")
    holder = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        verbose_name="المحصّل المستلم",
        on_delete=models.PROTECT,
        related_name="+",
    )
    first_day = models.DateField(
        "أول يوم عمل",
        help_text="من هذا اليوم لا يُرحَّل إيصال ورقي إلا من دفتر مسلَّم.",
    )
    handed_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        verbose_name="سلّمه",
        on_delete=models.PROTECT,
        related_name="+",
    )
    handed_at = models.DateTimeField("وقت التسليم", default=timezone.now)

    class Meta:
        verbose_name = "دفتر إيصالات طوارئ"
        verbose_name_plural = "دفاتر إيصالات الطوارئ"
        ordering: ClassVar = ["-id"]
        constraints: ClassVar = [
            models.CheckConstraint(
                condition=Q(first_number__lte=F("last_number")),
                name="payments_paper_book_range_holds",
            ),
            models.CheckConstraint(
                condition=Q(digits__gte=1, digits__lte=9),
                name="payments_paper_book_digits_hold",
            ),
            # A book is counted leaf by leaf: it is a book, not a register of thousands.
            models.CheckConstraint(
                condition=Q(last_number__lt=F("first_number") + 1000),
                name="payments_paper_book_is_a_book",
            ),
            # The prefix ends where the number starts, so one printed number is one leaf.
            models.CheckConstraint(
                condition=~Q(prefix__regex=r"[0-9]$"),
                name="payments_paper_book_prefix_ends_before_the_number",
            ),
        ]

    def __str__(self) -> str:
        return f"{self.paper(self.first_number)} – {self.paper(self.last_number)}"

    def paper(self, number: int) -> str:
        """A leaf's number as it is printed, which is how its paper receipt is posted."""
        return f"{self.prefix}{number:0{self.digits}d}"

    def leaf(self, paper_number: str) -> int | None:
        """The leaf a printed number names in this book, or None when it is not one of its."""
        rest = paper_number[len(self.prefix) :]
        ours = paper_number.startswith(self.prefix) and len(rest) == self.digits
        if not ours or not (rest.isascii() and rest.isdigit()):
            return None
        number = int(rest)
        return number if self.first_number <= number <= self.last_number else None


class PaperVoid(models.Model):
    """A leaf of a book spoiled and never used: accounted for, with why.

    A void leaf is not posted, and a posted leaf is not voided (migration 0019).
    """

    book = models.ForeignKey(
        PaperBook, verbose_name="الدفتر", on_delete=models.PROTECT, related_name="voids"
    )
    number = models.PositiveIntegerField("رقم الورقة")
    reason = models.TextField("سبب الإلغاء")
    recorded_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        verbose_name="سجّله",
        on_delete=models.PROTECT,
        related_name="+",
    )
    recorded_at = models.DateTimeField("وقت التسجيل", default=timezone.now)

    class Meta:
        verbose_name = "ورقة ملغاة"
        verbose_name_plural = "أوراق ملغاة من دفاتر الطوارئ"
        ordering: ClassVar = ["id"]
        constraints: ClassVar = [
            models.UniqueConstraint(fields=["book", "number"], name="payments_paper_void_once"),
            models.CheckConstraint(condition=~Q(reason=""), name="payments_paper_void_says_why"),
        ]

    def __str__(self) -> str:
        return f"ملغاة {self.book.paper(self.number)}"


class PaperCount(models.Model):
    """A book matched for a day's box: the last leaf used so far, and none before it missing.

    Written while that box is open. Every leaf up to `last_used` was posted or voided when
    it was written; no leaf used means none of the book has been. A later match of the same
    book in the same box stands in place of this one. Never changed or removed.
    """

    session = models.ForeignKey(
        "treasury.CashSession",
        verbose_name="جلسة الخزينة",
        on_delete=models.PROTECT,
        related_name="+",
    )
    book = models.ForeignKey(
        PaperBook, verbose_name="الدفتر", on_delete=models.PROTECT, related_name="counts"
    )
    last_used = models.PositiveIntegerField("آخر رقم استُعمل", null=True, blank=True)
    counted_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        verbose_name="طابقه",
        on_delete=models.PROTECT,
        related_name="+",
    )
    counted_at = models.DateTimeField("وقت المطابقة", default=timezone.now)

    class Meta:
        verbose_name = "مطابقة دفتر طوارئ"
        verbose_name_plural = "مطابقات دفاتر الطوارئ"
        ordering: ClassVar = ["id"]

    def __str__(self) -> str:
        return f"مطابقة {self.book} · جلسة {self.session_id}"


class PriorPayment(models.Model):
    """What a student paid on paper before the system, for charges the system raised.

    The registrar records the amount with the paper's reference, and the finance
    manager decides it. Approved, it comes in as the credit of an opening balance
    that carries the reference, and goes out at once onto the registration and
    tuition charges the student owes, in the order they are collected. It is no
    receipt: nothing enters a box or a bank account, and it is not revenue of a
    day in the system. One stands per enrollment; a rejected one leaves room for
    another. Never removed, and never changed once decided (migration 0015).
    """

    class Status(models.TextChoices):
        AWAITING = "awaiting", "بانتظار اعتماد المدير المالي"
        APPROVED = "approved", "معتمد"
        REJECTED = "rejected", "مرفوض"

    enrollment = models.ForeignKey(
        "students.Enrollment",
        verbose_name="الالتحاق",
        on_delete=models.PROTECT,
        related_name="prior_payments",
    )
    currency = models.ForeignKey(
        "treasury.Currency",
        verbose_name="العملة",
        to_field="code",
        on_delete=models.PROTECT,
        related_name="+",
    )
    amount = models.DecimalField("المبلغ", max_digits=MONEY_DIGITS, decimal_places=MONEY_PLACES)
    reference = models.CharField(
        "مرجع السداد", max_length=120, help_text="رقم الإيصال الورقي أو السجل الذي يثبت السداد."
    )
    status = models.CharField(
        "الحالة", max_length=10, choices=Status.choices, default=Status.AWAITING
    )
    recorded_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        verbose_name="سجّله",
        on_delete=models.PROTECT,
        related_name="+",
    )
    recorded_at = models.DateTimeField("وقت التسجيل", default=timezone.now)
    decided_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        verbose_name="قرّره",
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="+",
    )
    decided_at = models.DateTimeField("وقت القرار", null=True, blank=True)
    decision_note = models.CharField("سبب الرفض", max_length=300, blank=True)
    opening = models.OneToOneField(
        "fees.OpeningBalance",
        verbose_name="الرصيد الافتتاحي",
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="prior_payment",
        help_text="المستند الذي أدخل المبلغ رصيداً عند الاعتماد.",
    )

    class Meta:
        verbose_name = "سداد قبل النظام"
        verbose_name_plural = "سدادات قبل النظام"
        ordering: ClassVar = ["-recorded_at", "-id"]
        constraints: ClassVar = [
            models.CheckConstraint(
                condition=Q(amount__gt=0), name="payments_prior_amount_positive"
            ),
            models.CheckConstraint(
                condition=~Q(reference=""), name="payments_prior_names_its_paper"
            ),
            # Awaiting: nothing decided. Approved: by someone, with the document that
            # brought the money in. Rejected: by someone, for a reason, and no document.
            models.CheckConstraint(
                condition=Q(
                    status="awaiting",
                    decided_by__isnull=True,
                    decided_at__isnull=True,
                    opening__isnull=True,
                    decision_note="",
                )
                | Q(
                    status="approved",
                    decided_by__isnull=False,
                    decided_at__isnull=False,
                    opening__isnull=False,
                    decision_note="",
                )
                | Q(
                    status="rejected",
                    decided_by__isnull=False,
                    decided_at__isnull=False,
                    opening__isnull=True,
                )
                & ~Q(decision_note=""),
                name="payments_prior_status_holds",
            ),
            # Whoever recorded it does not decide it.
            models.CheckConstraint(
                condition=~Q(decided_by=F("recorded_by")),
                name="payments_prior_decided_by_another",
            ),
            models.UniqueConstraint(
                fields=["enrollment"],
                condition=Q(status__in=["awaiting", "approved"]),
                name="payments_prior_one_standing",
            ),
        ]

    def __str__(self) -> str:
        return f"{self.reference} · {self.amount} {self.currency_id}"
