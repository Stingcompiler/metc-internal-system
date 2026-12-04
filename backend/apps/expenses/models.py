"""Spending: the kinds of expense finance pays, the requests and their vouchers.

A kind is a row, not code: finance adds one when the college starts paying for
something new, and stops one it no longer uses. A kind is never deleted, so what
was paid under it keeps its name.
"""

from typing import ClassVar

from django.conf import settings
from django.db import models
from django.db.models import Q
from django.db.models.functions import Lower, Trim

from apps.kernel.money import MONEY_DIGITS, MONEY_PLACES


class ExpenseType(models.Model):
    name = models.CharField("الاسم", max_length=120)
    is_active = models.BooleanField("قيد الاستعمال", default=True)
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, verbose_name="أضافه", on_delete=models.PROTECT, related_name="+"
    )
    created_at = models.DateTimeField("أُضيف في", auto_now_add=True)

    class Meta:
        verbose_name = "نوع مصروف"
        verbose_name_plural = "أنواع المصروفات"
        ordering: ClassVar = ["name", "id"]
        constraints: ClassVar = [
            models.UniqueConstraint(Lower("name"), name="expenses_type_name_once"),
            models.CheckConstraint(
                condition=~Q(name="") & Q(name=Trim("name")), name="expenses_type_named"
            ),
        ]

    def __str__(self) -> str:
        return self.name


class ExpenseRequest(models.Model):
    """What finance asks to pay, to whom and for what, and the dean's approval on paper.

    In the base release the dean approves on paper outside the system; finance writes
    the approval's reference and date here, and nothing is paid without them. Any
    change to a request voids its approval and counts a new version, so an approval
    always names the version it was given to. `returned` and `rejected` wait for the
    dean's own account, an add-on priced apart: the states exist now so that screen
    is built over this same table.
    """

    class Status(models.TextChoices):
        AWAITING_APPROVAL = "awaiting_approval", "بانتظار التصديق"
        APPROVED = "approved", "مصدّق وبانتظار الصرف"
        PAID = "paid", "مدفوع"
        CANCELLED = "cancelled", "ملغى"
        RETURNED = "returned", "مُعاد"
        REJECTED = "rejected", "مرفوض"

    class Source(models.TextChoices):
        CASH = "cash", "الخزينة"

    number = models.PositiveIntegerField("رقم الطلب", unique=True)
    type = models.ForeignKey(
        ExpenseType, verbose_name="نوع المصروف", on_delete=models.PROTECT, related_name="requests"
    )
    payee = models.CharField("المستفيد", max_length=160)
    purpose = models.CharField("البيان", max_length=500)
    expense_date = models.DateField("تاريخ المصروف")
    currency = models.ForeignKey(
        "treasury.Currency",
        verbose_name="العملة",
        to_field="code",
        on_delete=models.PROTECT,
        related_name="+",
    )
    amount = models.DecimalField("المبلغ", max_digits=MONEY_DIGITS, decimal_places=MONEY_PLACES)
    source = models.CharField("مصدر الدفع", max_length=10, choices=Source.choices)
    status = models.CharField("الحالة", max_length=20, choices=Status.choices)
    version = models.PositiveIntegerField("النسخة", default=1)
    approval_reference = models.CharField("مرجع التصديق الورقي", max_length=120, blank=True)
    approval_date = models.DateField("تاريخ التصديق", null=True, blank=True)
    approval_recorded_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        verbose_name="سجّل التصديق",
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="+",
    )
    approval_recorded_at = models.DateTimeField("سُجّل التصديق في", null=True, blank=True)
    cancel_reason = models.CharField("سبب الإلغاء", max_length=500, blank=True)
    cancelled_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        verbose_name="ألغاه",
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="+",
    )
    cancelled_at = models.DateTimeField("أُلغي في", null=True, blank=True)
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, verbose_name="أعدّه", on_delete=models.PROTECT, related_name="+"
    )
    created_at = models.DateTimeField("أُعدّ في", auto_now_add=True)

    class Meta:
        verbose_name = "طلب صرف"
        verbose_name_plural = "طلبات الصرف"
        ordering: ClassVar = ["-number"]
        constraints: ClassVar = [
            models.CheckConstraint(
                condition=Q(amount__gt=0), name="expenses_request_amount_positive"
            ),
            models.CheckConstraint(
                condition=~Q(payee="")
                & Q(payee=Trim("payee"))
                & ~Q(purpose="")
                & Q(purpose=Trim("purpose")),
                name="expenses_request_named",
            ),
            models.CheckConstraint(
                condition=Q(
                    status__in=[
                        "awaiting_approval",
                        "approved",
                        "paid",
                        "cancelled",
                        "returned",
                        "rejected",
                    ]
                ),
                name="expenses_request_status_known",
            ),
            models.CheckConstraint(
                condition=Q(source__in=["cash"]),
                name="expenses_request_source_known",
            ),
            models.CheckConstraint(condition=Q(version__gte=1), name="expenses_request_version"),
            # Approved and paid name their approval, and a cancelled request keeps the
            # one it had. A request waiting for approval carries none.
            models.CheckConstraint(
                condition=(
                    Q(status__in=["approved", "paid", "cancelled"])
                    & ~Q(approval_reference="")
                    & Q(approval_reference=Trim("approval_reference"))
                    & Q(approval_date__isnull=False)
                    & Q(approval_recorded_by__isnull=False)
                    & Q(approval_recorded_at__isnull=False)
                )
                | (
                    ~Q(status__in=["approved", "paid"])
                    & Q(approval_reference="")
                    & Q(approval_date__isnull=True)
                    & Q(approval_recorded_by__isnull=True)
                    & Q(approval_recorded_at__isnull=True)
                ),
                name="expenses_request_approval_when_approved",
            ),
            models.CheckConstraint(
                condition=(
                    Q(status="cancelled")
                    & ~Q(cancel_reason="")
                    & Q(cancelled_by__isnull=False)
                    & Q(cancelled_at__isnull=False)
                )
                | (
                    ~Q(status="cancelled")
                    & Q(cancel_reason="")
                    & Q(cancelled_by__isnull=True)
                    & Q(cancelled_at__isnull=True)
                ),
                name="expenses_request_cancel_when_cancelled",
            ),
        ]

    def __str__(self) -> str:
        return f"طلب صرف {self.number}"
