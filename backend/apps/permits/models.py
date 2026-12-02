"""Payment permits: what the registry tells finance to collect from a student.

A permit names an enrollment, an amount in the enrollment's currency, and the
charges that amount is meant for. Finance collects it whole or not at all. An
issued permit is never edited: a wrong one is cancelled with a reason, and a
new one is issued, or it is replaced by one that points back to it.
"""

from datetime import date
from typing import ClassVar

from django.conf import settings
from django.db import models
from django.db.models import Q
from django.utils import timezone

from apps.college.models import CHARGING_CURRENCIES
from apps.kernel.money import MONEY_DIGITS, MONEY_PLACES


class Permit(models.Model):
    class Kind(models.TextChoices):
        INDIVIDUAL = "individual", "فردي"
        ADVANCE = "advance", "فصلان مقدماً"

    class Status(models.TextChoices):
        ISSUED = "issued", "صادر"
        COLLECTED = "collected", "محصَّل"
        CANCELLED = "cancelled", "ملغى"
        REPLACED = "replaced", "مستبدل"

    EXPIRED = "expired"
    """Not stored: an issued permit past its last day. See `state_on`."""

    STATE_LABELS: ClassVar[dict[str, str]] = {**dict(Status.choices), EXPIRED: "منتهي الصلاحية"}

    number = models.PositiveBigIntegerField("رقم الإذن", unique=True)
    enrollment = models.ForeignKey(
        "students.Enrollment",
        verbose_name="الالتحاق",
        on_delete=models.PROTECT,
        related_name="permits",
    )
    year = models.ForeignKey(
        "college.AcademicYear",
        verbose_name="العام",
        on_delete=models.PROTECT,
        related_name="+",
        help_text="العام الذي صدر فيه الإذن. العام المغلق لا يصدر فيه إذن ولا يُحصَّل.",
    )
    currency = models.ForeignKey(
        "treasury.Currency",
        verbose_name="العملة",
        to_field="code",
        on_delete=models.PROTECT,
        related_name="+",
    )
    total = models.DecimalField("المبلغ", max_digits=MONEY_DIGITS, decimal_places=MONEY_PLACES)
    kind = models.CharField("النوع", max_length=12, choices=Kind.choices)
    expires_on = models.DateField("آخر يوم للتحصيل")
    status = models.CharField(
        "الحالة", max_length=10, choices=Status.choices, default=Status.ISSUED
    )
    replaces = models.OneToOneField(
        "self",
        verbose_name="يستبدل الإذن",
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="replaced_by",
        help_text="الإذن الذي صدر هذا بديلاً عنه. الأصل يبقى «مستبدلاً» بسببه.",
    )
    cancel_reason = models.TextField(
        "سبب الإلغاء", blank=True, help_text="سبب الإلغاء أو الاستبدال."
    )
    cancelled_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        verbose_name="ألغاه",
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="+",
    )
    cancelled_at = models.DateTimeField("وقت الإلغاء", null=True, blank=True)
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        verbose_name="أصدره",
        on_delete=models.PROTECT,
        related_name="+",
    )
    created_at = models.DateTimeField("وقت الإصدار", default=timezone.now)

    class Meta:
        verbose_name = "إذن توريد"
        verbose_name_plural = "أذونات التوريد"
        ordering: ClassVar = ["-number"]
        constraints: ClassVar = [
            models.CheckConstraint(condition=Q(total__gt=0), name="permits_permit_total_positive"),
            models.CheckConstraint(
                condition=Q(currency__in=CHARGING_CURRENCIES),
                name="permits_permit_charging_currency",
            ),
            # A student holds one live permit at a time. An expired one stays in the
            # way until it is cancelled, so nothing is collected against two papers.
            models.UniqueConstraint(
                fields=["enrollment"],
                condition=Q(status="issued"),
                name="permits_permit_one_open_per_enrollment",
            ),
            # A permit that left "issued" without being collected says why, who and when.
            models.CheckConstraint(
                condition=(
                    Q(status__in=("cancelled", "replaced"))
                    & ~Q(cancel_reason="")
                    & Q(cancelled_by__isnull=False)
                    & Q(cancelled_at__isnull=False)
                )
                | (
                    ~Q(status__in=("cancelled", "replaced"))
                    & Q(cancel_reason="")
                    & Q(cancelled_by__isnull=True)
                    & Q(cancelled_at__isnull=True)
                ),
                name="permits_permit_ended_with_reason",
            ),
        ]

    def __str__(self) -> str:
        return f"إذن {self.number} · {self.total} {self.currency_id}"

    def state_on(self, day: date) -> str:
        """The state finance acts on: an issued permit past its last day is expired."""
        if self.status == self.Status.ISSUED and self.expires_on < day:
            return self.EXPIRED
        return self.status


class PermitLine(models.Model):
    """The part of a permit meant for one charge. The lines of a permit add up to its total."""

    permit = models.ForeignKey(
        Permit, verbose_name="الإذن", on_delete=models.PROTECT, related_name="lines"
    )
    charge = models.ForeignKey(
        "fees.Charge", verbose_name="البند المستحق", on_delete=models.PROTECT, related_name="+"
    )
    amount = models.DecimalField("المبلغ", max_digits=MONEY_DIGITS, decimal_places=MONEY_PLACES)

    class Meta:
        verbose_name = "بند إذن"
        verbose_name_plural = "بنود الأذونات"
        ordering: ClassVar = ["id"]
        constraints: ClassVar = [
            models.CheckConstraint(condition=Q(amount__gt=0), name="permits_line_amount_positive"),
            models.UniqueConstraint(
                fields=["permit", "charge"], name="permits_line_one_per_charge"
            ),
        ]

    def __str__(self) -> str:
        return f"{self.permit_id} · {self.charge_id} · {self.amount}"
