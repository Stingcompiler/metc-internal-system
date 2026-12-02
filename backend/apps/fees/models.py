"""What a student owes: one charge per fee, per term, in the student's currency.

A charge keeps the amount it was raised with. Later changes to the fee guide
or to a tariff never reach it.
"""

from decimal import Decimal
from typing import ClassVar

from django.conf import settings
from django.db import models
from django.db.models import F, Q
from django.utils import timezone

from apps.college.models import CHARGING_CURRENCIES, FeeType
from apps.kernel.money import MONEY_DIGITS, MONEY_PLACES


class Charge(models.Model):
    class Origin(models.TextChoices):
        REGULAR = "regular", "عادي"
        OPENING = "opening", "رصيد افتتاحي"
        TRANSFER = "transfer", "تحويل"

    enrollment = models.ForeignKey(
        "students.Enrollment",
        verbose_name="الالتحاق",
        on_delete=models.PROTECT,
        related_name="charges",
    )
    term = models.ForeignKey(
        "college.Term", verbose_name="الفصل", on_delete=models.PROTECT, related_name="+"
    )
    fee_type = models.CharField("نوع الرسم", max_length=16, choices=FeeType.choices)
    currency = models.ForeignKey(
        "treasury.Currency",
        verbose_name="العملة",
        to_field="code",
        on_delete=models.PROTECT,
        related_name="+",
    )
    original = models.DecimalField("الأصل", max_digits=MONEY_DIGITS, decimal_places=MONEY_PLACES)
    discount = models.DecimalField(
        "التخفيض", max_digits=MONEY_DIGITS, decimal_places=MONEY_PLACES, default=0
    )
    net = models.DecimalField("المستحق", max_digits=MONEY_DIGITS, decimal_places=MONEY_PLACES)
    paid = models.DecimalField(
        "المسدَّد",
        max_digits=MONEY_DIGITS,
        decimal_places=MONEY_PLACES,
        default=0,
        help_text="مجموع ما خُصِّص لهذا البند. يُحدَّث داخل معاملة التحصيل.",
    )
    origin = models.CharField(
        "المصدر", max_length=10, choices=Origin.choices, default=Origin.REGULAR
    )
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        verbose_name="أنشأه",
        on_delete=models.PROTECT,
        related_name="+",
    )
    created_at = models.DateTimeField("وقت الإنشاء", default=timezone.now)

    class Meta:
        verbose_name = "بند مستحق"
        verbose_name_plural = "البنود المستحقة"
        ordering: ClassVar = ["term__year__start_year", "term__half", "id"]
        constraints: ClassVar = [
            # One registration share and one tuition share per term, however often it is asked.
            models.UniqueConstraint(
                fields=["enrollment", "term", "fee_type"],
                condition=Q(fee_type__in=["registration", "tuition"]),
                name="fees_charge_one_share_per_term",
            ),
            models.CheckConstraint(
                condition=Q(original__gt=0)
                & Q(discount__gte=0)
                & Q(net__gte=0)
                & Q(net=F("original") - F("discount")),
                name="fees_charge_net_is_original_less_discount",
            ),
            models.CheckConstraint(
                condition=Q(paid__gte=0) & Q(paid__lte=F("net")),
                name="fees_charge_paid_within_net",
            ),
            # The registration fee is due in full: never reduced, never waived.
            models.CheckConstraint(
                condition=~Q(fee_type="registration") | Q(discount=0),
                name="fees_charge_registration_never_discounted",
            ),
            models.CheckConstraint(
                condition=Q(currency__in=CHARGING_CURRENCIES),
                name="fees_charge_charging_currency",
            ),
        ]

    def __str__(self) -> str:
        return f"{self.get_fee_type_display()} · {self.term} · {self.net} {self.currency_id}"

    @property
    def remaining(self) -> Decimal:
        return self.net - self.paid

    @property
    def discount_given(self) -> "Discount | None":
        """The discount that reduced this charge, if any."""
        try:
            return self.discount_record
        except Discount.DoesNotExist:
            return None


class Discount(models.Model):
    """A registrar's reduction of one term's tuition, under a delegation from academic affairs.

    The charge carries the amount in `discount`, and the database keeps the two
    equal (migration 0002). A discount is never changed or removed.
    """

    charge = models.OneToOneField(
        Charge,
        verbose_name="البند",
        on_delete=models.PROTECT,
        related_name="discount_record",
    )
    percent = models.DecimalField("النسبة (٪)", max_digits=5, decimal_places=2)
    amount = models.DecimalField("المبلغ", max_digits=MONEY_DIGITS, decimal_places=MONEY_PLACES)
    delegation = models.ForeignKey(
        "access.DiscountDelegation",
        verbose_name="التفويض",
        on_delete=models.PROTECT,
        related_name="discounts",
    )
    reason = models.CharField("السبب", max_length=300)
    decided_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        verbose_name="قرّره",
        on_delete=models.PROTECT,
        related_name="+",
    )
    decided_at = models.DateTimeField("وقت القرار", default=timezone.now)

    class Meta:
        verbose_name = "تخفيض"
        verbose_name_plural = "التخفيضات"
        constraints: ClassVar = [
            models.CheckConstraint(
                condition=Q(percent__gt=0) & Q(percent__lte=100),
                name="fees_discount_is_a_percent",
            ),
            models.CheckConstraint(condition=Q(amount__gt=0), name="fees_discount_amount_positive"),
            models.CheckConstraint(condition=~Q(reason=""), name="fees_discount_has_reason"),
        ]

    def __str__(self) -> str:
        return f"تخفيض {self.percent}٪ · {self.charge}"
