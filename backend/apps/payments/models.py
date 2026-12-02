"""Receipts: what finance collected against a permit, and the charges it settled.

A receipt is posted once and never edited or removed. It is made of parts (how
the money came in) and allocations (which charges it settled). Both add up to
the receipt's total, which is the permit's total: a permit is collected whole.
A mistake is put right later by a document that points at the receipt.
"""

from typing import ClassVar

from django.conf import settings
from django.db import models
from django.db.models import Q
from django.utils import timezone

from apps.college.models import CHARGING_CURRENCIES
from apps.kernel.money import MONEY_DIGITS, MONEY_PLACES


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
        ]

    def __str__(self) -> str:
        return f"إيصال {self.number} · {self.total} {self.currency_id}"


class ReceiptPart(models.Model):
    """How part of a receipt came in. Cash only for now; bank transfers come with banks."""

    class Method(models.TextChoices):
        CASH = "cash", "نقد"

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

    class Meta:
        verbose_name = "جزء إيصال"
        verbose_name_plural = "أجزاء الإيصالات"
        ordering: ClassVar = ["id"]
        constraints: ClassVar = [
            models.CheckConstraint(condition=Q(amount__gt=0), name="payments_part_amount_positive"),
            models.CheckConstraint(condition=Q(method__in=["cash"]), name="payments_part_method"),
            models.UniqueConstraint(
                fields=["receipt", "method", "currency"], name="payments_part_once_per_method"
            ),
        ]

    def __str__(self) -> str:
        return f"{self.receipt_id} · {self.method} · {self.amount} {self.currency_id}"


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
