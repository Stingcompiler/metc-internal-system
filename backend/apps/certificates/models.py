"""A certificate asked for, from the registrar's desk to its delivery, and every step it took."""

from typing import ClassVar

from django.conf import settings
from django.db import models
from django.db.models import Q
from django.db.models.functions import Trim
from django.utils import timezone

from apps.kernel.money import MONEY_DIGITS, MONEY_PLACES


class Office(models.TextChoices):
    """The office that takes a step, or that the next step waits on."""

    REGISTRY = "registry", "التسجيل"
    FINANCE = "finance", "المالية"
    ACADEMIC = "academic", "الشؤون العلمية"


class CertificateRequest(models.Model):
    """One request number from the desk to delivery.

    The registrar writes the names and the specialisation as they will be printed,
    and the passport number when the kind needs it. Every move between states goes
    through one command, which writes a transition beside it, so the tracking always
    ends at the status the request is in (migration 0002).
    """

    class Status(models.TextChoices):
        SUBMITTED = "submitted", "قيد إعداد المسجل"
        FINANCE_REVIEW = "finance_review", "بانتظار خلو الطرف"
        SETTLEMENT = "settlement", "عليه مستحقات"
        CLEARED = "cleared", "خالي الطرف"
        ACADEMIC_REVIEW = "academic_review", "بانتظار الاعتماد العلمي"
        RETURNED_TO_REGISTRAR = "returned_to_registrar", "أُعيد للاستكمال"
        ELIGIBLE = "eligible", "مؤهل"
        FEE_DUE = "fee_due", "بانتظار سداد الرسوم"
        READY_TO_PRINT = "ready_to_print", "جاهز للطباعة"
        PRINTED = "printed", "طُبعت"
        DELIVERED = "delivered", "سُلِّمت"
        CLOSED_INELIGIBLE = "closed_ineligible", "غير مؤهل"
        CANCELLED = "cancelled", "ملغى"

    number = models.PositiveIntegerField("الرقم", unique=True)
    enrollment = models.ForeignKey(
        "students.Enrollment",
        verbose_name="الالتحاق",
        on_delete=models.PROTECT,
        related_name="certificate_requests",
    )
    kind = models.ForeignKey(
        "college.CertificateKind",
        verbose_name="نوع الشهادة",
        on_delete=models.PROTECT,
        related_name="requests",
    )
    name_ar = models.CharField("الاسم بالعربية", max_length=150)
    name_en = models.CharField("الاسم بالإنجليزية", max_length=150)
    specialisation = models.CharField("التخصص", max_length=200)
    passport_no = models.CharField("رقم الجواز", max_length=40, blank=True, default="")
    status = models.CharField(
        "الحالة", max_length=24, choices=Status.choices, default=Status.SUBMITTED
    )
    version = models.PositiveIntegerField("النسخة", default=1)
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, verbose_name="أعدّه", on_delete=models.PROTECT, related_name="+"
    )
    created_at = models.DateTimeField("وقت الإعداد", default=timezone.now)
    cancel_reason = models.CharField("سبب الإلغاء", max_length=500, blank=True, default="")
    fee_charge = models.OneToOneField(
        "fees.Charge",
        verbose_name="بند رسم الشهادة",
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="certificate_request",
        help_text="يُرفع مع أول إذن لرسم الشهادة، ولا يتغير بعده (الهجرة 0006).",
    )
    printed_on = models.DateField("تاريخ الطباعة", null=True, blank=True)
    print_note = models.CharField(
        "ملاحظة الطباعة",
        max_length=200,
        blank=True,
        default="",
        help_text="أين طُبعت أو مرجعها، إن لزم.",
    )
    delivered_on = models.DateField("تاريخ التسليم", null=True, blank=True)
    received_by = models.CharField("اسم المستلم", max_length=150, blank=True, default="")

    # A request is still running until it is delivered, closed or cancelled.
    FINISHED: ClassVar[tuple[str, ...]] = (
        Status.DELIVERED,
        Status.CLOSED_INELIGIBLE,
        Status.CANCELLED,
    )

    class Meta:
        verbose_name = "طلب شهادة"
        verbose_name_plural = "طلبات الشهادات"
        ordering: ClassVar = ["-number"]
        constraints: ClassVar = [
            # One running request for each enrollment and kind.
            models.UniqueConstraint(
                fields=["enrollment", "kind"],
                condition=~Q(status__in=["delivered", "closed_ineligible", "cancelled"]),
                name="certificates_request_one_running",
            ),
            models.CheckConstraint(
                condition=Q(
                    status__in=[
                        "submitted",
                        "finance_review",
                        "settlement",
                        "cleared",
                        "academic_review",
                        "returned_to_registrar",
                        "eligible",
                        "fee_due",
                        "ready_to_print",
                        "printed",
                        "delivered",
                        "closed_ineligible",
                        "cancelled",
                    ]
                ),
                name="certificates_request_status_known",
            ),
            models.CheckConstraint(
                condition=~Q(name_ar="")
                & Q(name_ar=Trim("name_ar"))
                & ~Q(name_en="")
                & Q(name_en=Trim("name_en"))
                & ~Q(specialisation="")
                & Q(specialisation=Trim("specialisation"))
                & Q(passport_no=Trim("passport_no")),
                name="certificates_request_written",
            ),
            # A cancelled request says why, and no other request carries a reason.
            models.CheckConstraint(
                condition=(Q(status="cancelled") & ~Q(cancel_reason=""))
                | (~Q(status="cancelled") & Q(cancel_reason="")),
                name="certificates_request_cancel_reason",
            ),
            models.CheckConstraint(
                condition=Q(version__gte=1), name="certificates_request_version"
            ),
            # The fee is raised when its permit is issued, and from then on the request holds it.
            models.CheckConstraint(
                condition=Q(
                    fee_charge__isnull=False,
                    status__in=["fee_due", "ready_to_print", "printed", "delivered"],
                )
                | Q(
                    fee_charge__isnull=True,
                    status__in=[
                        "submitted",
                        "finance_review",
                        "settlement",
                        "cleared",
                        "academic_review",
                        "returned_to_registrar",
                        "eligible",
                        "closed_ineligible",
                        "cancelled",
                    ],
                ),
                name="certificates_request_fee_once_due",
            ),
            # Printing is recorded when the request is printed, and stays with it after.
            models.CheckConstraint(
                condition=(
                    Q(status__in=["printed", "delivered"], printed_on__isnull=False)
                    | (
                        ~Q(status__in=["printed", "delivered"])
                        & Q(printed_on__isnull=True, print_note="")
                    )
                )
                & Q(print_note=Trim("print_note")),
                name="certificates_request_printed_once_printed",
            ),
            # A delivered request names who received it and when, not before it was printed.
            models.CheckConstraint(
                condition=(
                    Q(
                        status="delivered",
                        delivered_on__isnull=False,
                        delivered_on__gte=models.F("printed_on"),
                    )
                    & ~Q(received_by="")
                    & Q(received_by=Trim("received_by"))
                )
                | (~Q(status="delivered") & Q(delivered_on__isnull=True, received_by="")),
                name="certificates_request_delivered_to_someone",
            ),
        ]

    def __str__(self) -> str:
        return f"طلب الشهادة {self.number}"


class CertificateTransition(models.Model):
    """One step a request took: from which status to which, by whom, from which office, why."""

    request = models.ForeignKey(
        CertificateRequest,
        verbose_name="الطلب",
        on_delete=models.PROTECT,
        related_name="transitions",
    )
    from_status = models.CharField(
        "من حالة",
        max_length=24,
        choices=CertificateRequest.Status.choices,
        blank=True,
        default="",
        help_text="فارغ في أول خطوة: إعداد الطلب.",
    )
    to_status = models.CharField(
        "إلى حالة", max_length=24, choices=CertificateRequest.Status.choices
    )
    office = models.CharField("المكتب", max_length=16, choices=Office.choices)
    actor = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        verbose_name="من قام بها",
        on_delete=models.PROTECT,
        related_name="+",
    )
    reason = models.CharField("السبب", max_length=500, blank=True, default="")
    at = models.DateTimeField("الوقت", default=timezone.now)

    class Meta:
        verbose_name = "خطوة طلب شهادة"
        verbose_name_plural = "سجل تتبع الشهادات"
        ordering: ClassVar = ["request", "id"]
        constraints: ClassVar = [
            models.CheckConstraint(
                condition=~Q(from_status=models.F("to_status")),
                name="certificates_transition_moves",
            ),
        ]

    def __str__(self) -> str:
        return f"{self.request} · {self.from_status or '—'} ← {self.to_status}"


class DuesReview(models.Model):
    """What finance found the student owed when it reviewed a request: nothing, or how much.

    Nothing owed clears the request; anything owed sends it back to settle in full.
    There is no waiver and no partial clearance. A review is never changed or removed.
    """

    class Outcome(models.TextChoices):
        CLEARED = "cleared", "خالي الطرف"
        SETTLEMENT = "settlement", "عليه مستحقات"

    request = models.ForeignKey(
        CertificateRequest,
        verbose_name="الطلب",
        on_delete=models.PROTECT,
        related_name="dues_reviews",
    )
    outcome = models.CharField("النتيجة", max_length=16, choices=Outcome.choices)
    owed = models.DecimalField("المستحق", max_digits=MONEY_DIGITS, decimal_places=MONEY_PLACES)
    currency = models.ForeignKey(
        "treasury.Currency",
        verbose_name="العملة",
        to_field="code",
        on_delete=models.PROTECT,
        related_name="+",
    )
    reviewed_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, verbose_name="راجعه", on_delete=models.PROTECT, related_name="+"
    )
    reviewed_at = models.DateTimeField("وقت المراجعة", default=timezone.now)

    class Meta:
        verbose_name = "مراجعة مستحقات"
        verbose_name_plural = "مراجعات المستحقات"
        ordering: ClassVar = ["request", "id"]
        constraints: ClassVar = [
            # Cleared only with nothing owed; sent to settle only with something owed.
            models.CheckConstraint(
                condition=(Q(outcome="cleared") & Q(owed=0))
                | (Q(outcome="settlement") & Q(owed__gt=0)),
                name="certificates_dues_outcome_follows_owed",
            ),
        ]

    def __str__(self) -> str:
        return f"{self.request} · {self.get_outcome_display()} · {self.owed} {self.currency_id}"
