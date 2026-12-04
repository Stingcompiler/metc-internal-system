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
from django.db.models import Q
from django.utils import timezone

from apps.college.models import CHARGING_CURRENCIES
from apps.kernel.money import MONEY_DIGITS, MONEY_PLACES
from apps.treasury.models import RATE_DIGITS, RATE_PLACES


class Receipt(models.Model):
    class Source(models.TextChoices):
        DIRECT = "direct", "مباشر"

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
