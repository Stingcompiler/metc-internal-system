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


class ExpenseVoucher(models.Model):
    """The cash paid out of the box for one approved request: one voucher, one movement out.

    It keeps what was paid as it was paid: the version of the request, the payee, the
    amount and the approval reference it was paid against. It is never edited or removed;
    the cash it took is a movement of the day's box that points back to it.
    """

    number = models.PositiveIntegerField("رقم السند", unique=True)
    request = models.OneToOneField(
        ExpenseRequest, verbose_name="الطلب", on_delete=models.PROTECT, related_name="voucher"
    )
    version = models.PositiveIntegerField("نسخة الطلب")
    payee = models.CharField("المستفيد", max_length=160)
    currency = models.ForeignKey(
        "treasury.Currency",
        verbose_name="العملة",
        to_field="code",
        on_delete=models.PROTECT,
        related_name="+",
    )
    amount = models.DecimalField("المبلغ", max_digits=MONEY_DIGITS, decimal_places=MONEY_PLACES)
    approval_reference = models.CharField("مرجع التصديق", max_length=120)
    session = models.ForeignKey(
        "treasury.CashSession",
        verbose_name="جلسة الخزينة",
        on_delete=models.PROTECT,
        related_name="+",
    )
    business_date = models.DateField("يوم الصرف")
    note = models.CharField("ملاحظة", max_length=500, blank=True)
    paid_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, verbose_name="صرفه", on_delete=models.PROTECT, related_name="+"
    )
    paid_at = models.DateTimeField("صُرف في", auto_now_add=True)

    class Meta:
        verbose_name = "سند صرف"
        verbose_name_plural = "سندات الصرف"
        ordering: ClassVar = ["-number"]
        constraints: ClassVar = [
            models.CheckConstraint(
                condition=Q(amount__gt=0), name="expenses_voucher_amount_positive"
            ),
            models.CheckConstraint(
                condition=~Q(payee="") & Q(payee=Trim("payee")), name="expenses_voucher_payee"
            ),
            # Nothing is paid without the reference of its approval.
            models.CheckConstraint(
                condition=~Q(approval_reference="")
                & Q(approval_reference=Trim("approval_reference")),
                name="expenses_voucher_approved",
            ),
            models.CheckConstraint(
                condition=Q(note=Trim("note")), name="expenses_voucher_note_trimmed"
            ),
        ]

    def __str__(self) -> str:
        return f"سند صرف {self.number}"


class DeanDecision(models.Model):
    """The dean's decision on one version of a request, given in the system (an add-on).

    It keeps what the dean was shown: the version, the kind, payee, purpose, day,
    currency, amount and source, as they stood when the decision was given. An approval's
    number is the approval reference the request and its voucher carry. A return or a
    rejection says why. One decision a version; never edited or removed.
    """

    class Decision(models.TextChoices):
        APPROVED = "approved", "صدّق"
        RETURNED = "returned", "أعاد للتعديل"
        REJECTED = "rejected", "رفض"

    number = models.PositiveIntegerField("رقم القرار", unique=True)
    request = models.ForeignKey(
        ExpenseRequest, verbose_name="الطلب", on_delete=models.PROTECT, related_name="decisions"
    )
    version = models.PositiveIntegerField("نسخة الطلب")
    decision = models.CharField("القرار", max_length=10, choices=Decision.choices)
    reason = models.CharField("السبب", max_length=500, blank=True)
    type = models.ForeignKey(
        ExpenseType, verbose_name="نوع المصروف", on_delete=models.PROTECT, related_name="+"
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
    source = models.CharField("مصدر الدفع", max_length=10)
    decided_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, verbose_name="قرّره", on_delete=models.PROTECT, related_name="+"
    )
    decided_at = models.DateTimeField("قُرّر في", auto_now_add=True)

    class Meta:
        verbose_name = "قرار العميد"
        verbose_name_plural = "قرارات العميد"
        ordering: ClassVar = ["-number"]
        constraints: ClassVar = [
            models.UniqueConstraint(
                fields=["request", "version"], name="expenses_decision_once_per_version"
            ),
            models.CheckConstraint(
                condition=Q(decision__in=["approved", "returned", "rejected"]),
                name="expenses_decision_known",
            ),
            models.CheckConstraint(condition=Q(version__gte=1), name="expenses_decision_version"),
            models.CheckConstraint(
                condition=Q(amount__gt=0), name="expenses_decision_amount_positive"
            ),
            # A return or a rejection says why; an approval needs no reason.
            models.CheckConstraint(
                condition=(
                    Q(decision="approved") & Q(reason="")
                    | ~Q(decision="approved") & ~Q(reason="") & Q(reason=Trim("reason"))
                ),
                name="expenses_decision_reason_when_refused",
            ),
        ]

    def __str__(self) -> str:
        return f"قرار العميد {self.number}"

    @property
    def reference(self) -> str:
        """The approval reference an approval gives its request and voucher."""
        return approval_reference_of(self.number)


DEAN_REFERENCE_PREFIX = "DA-"


def approval_reference_of(number: int) -> str:
    return f"{DEAN_REFERENCE_PREFIX}{number:05d}"
