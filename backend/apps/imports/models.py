"""The start-up data the college hands over, as it was read, checked and posted (plan §14).

A batch is one upload of the template. Its rows are kept as read, each with what
the checks found, so the registry and finance approve what they saw. Posting
writes each student through the registry's and finance's own commands, and
`ImportedStudent` ties the template's key to the file it opened: a key is posted
once, whichever batch brings it again.
"""

from typing import ClassVar

from django.conf import settings
from django.db import models
from django.db.models import Q
from django.utils import timezone


class ImportBatch(models.Model):
    """One upload of the template, and the way it went from there.

    A batch whose file is clean is tried: each student is written as posting
    would write them, measured, and rolled back. A clean trial is approved
    twice, the registry's counts by the chief registrar and the balances by the
    finance manager, two different people. Then the chief registrar posts it.
    A batch with problems goes no further: the file is corrected and uploaded
    again as a new batch.
    """

    class Status(models.TextChoices):
        PROBLEMS = "problems", "فيه أخطاء"
        READY = "ready", "جاهز للتجربة"
        TRIED = "tried", "ينتظر الاعتماد"
        APPROVED = "approved", "معتمد للترحيل"
        POSTED = "posted", "رُحِّل"

    file_name = models.CharField("اسم الملف", max_length=200)
    file_sha256 = models.CharField("بصمة الملف", max_length=64)
    reference = models.CharField(
        "مستند المصدر",
        max_length=200,
        help_text="السجلات التي أُخذ منها القالب وتاريخها، ويحمله كل رصيد افتتاحي يُرحَّل منه.",
    )
    status = models.CharField("الحالة", max_length=12, choices=Status.choices)
    uploaded_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, verbose_name="رفعه", on_delete=models.PROTECT, related_name="+"
    )
    uploaded_at = models.DateTimeField("وقت الرفع", default=timezone.now)
    tried_at = models.DateTimeField("وقت اكتمال التجربة", null=True, blank=True)
    registry_approved_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        verbose_name="اعتمد الأعداد",
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="+",
    )
    registry_approved_at = models.DateTimeField("وقت اعتماد الأعداد", null=True, blank=True)
    finance_approved_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        verbose_name="اعتمد الأرصدة",
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="+",
    )
    finance_approved_at = models.DateTimeField("وقت اعتماد الأرصدة", null=True, blank=True)
    posted_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        verbose_name="رحّله",
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="+",
    )
    posted_at = models.DateTimeField("وقت اكتمال الترحيل", null=True, blank=True)

    class Meta:
        verbose_name = "دفعة استيراد"
        verbose_name_plural = "دفعات الاستيراد"
        ordering: ClassVar = ["-id"]
        constraints: ClassVar = [
            models.CheckConstraint(condition=~Q(reference=""), name="imports_batch_has_reference"),
            models.CheckConstraint(
                condition=Q(file_sha256__regex=r"^[0-9a-f]{64}$"),
                name="imports_batch_sha256_is_hex",
            ),
            models.CheckConstraint(
                condition=Q(registry_approved_by__isnull=True, registry_approved_at__isnull=True)
                | Q(
                    registry_approved_by__isnull=False,
                    registry_approved_at__isnull=False,
                    tried_at__isnull=False,
                ),
                name="imports_batch_registry_approves_a_trial",
            ),
            models.CheckConstraint(
                condition=Q(finance_approved_by__isnull=True, finance_approved_at__isnull=True)
                | Q(
                    finance_approved_by__isnull=False,
                    finance_approved_at__isnull=False,
                    tried_at__isnull=False,
                ),
                name="imports_batch_finance_approves_a_trial",
            ),
            models.CheckConstraint(
                condition=~Q(registry_approved_by=models.F("finance_approved_by")),
                name="imports_batch_two_approvers",
            ),
            models.CheckConstraint(
                condition=Q(status__in=["problems", "ready"], tried_at__isnull=True)
                | Q(status="problems", tried_at__isnull=False)
                | Q(
                    status="tried",
                    tried_at__isnull=False,
                    registry_approved_at__isnull=True,
                    finance_approved_at__isnull=True,
                )
                | Q(
                    status="tried",
                    tried_at__isnull=False,
                    registry_approved_at__isnull=True,
                    finance_approved_at__isnull=False,
                )
                | Q(
                    status="tried",
                    tried_at__isnull=False,
                    registry_approved_at__isnull=False,
                    finance_approved_at__isnull=True,
                )
                | Q(
                    status__in=["approved", "posted"],
                    registry_approved_at__isnull=False,
                    finance_approved_at__isnull=False,
                ),
                name="imports_batch_status_follows_its_steps",
            ),
            models.CheckConstraint(
                condition=Q(status="posted", posted_by__isnull=False, posted_at__isnull=False)
                | (~Q(status="posted") & Q(posted_by__isnull=True, posted_at__isnull=True)),
                name="imports_batch_posted_by_someone",
            ),
        ]

    def __str__(self) -> str:
        return f"{self.file_name} ({self.uploaded_at:%Y-%m-%d})"


class ImportRow(models.Model):
    """One row of one sheet as it was read, with what the checks found on it.

    Row 0 of a sheet carries what concerns the sheet as a whole, such as a
    missing column.
    """

    class Sheet(models.TextChoices):
        STUDENTS = "students", "الطلاب"
        CHARGES = "charges", "المستحقات"
        BANKS = "banks", "البنوك"
        CASH = "cash", "الخزينة"

    batch = models.ForeignKey(
        ImportBatch, verbose_name="الدفعة", on_delete=models.CASCADE, related_name="rows"
    )
    sheet = models.CharField("الورقة", max_length=10, choices=Sheet.choices)
    row_no = models.PositiveIntegerField("رقم السطر", help_text="كما في الملف، والعناوين سطر ١.")
    key = models.CharField("المفتاح", max_length=60, blank=True)
    values = models.JSONField("القيم", default=dict, help_text="بعد التنظيف: نصوص وأرقام كنصوص.")
    problems = models.JSONField("الأخطاء", default=list)
    warnings = models.JSONField("التنبيهات", default=list)
    tried = models.JSONField(
        "نتيجة التجربة",
        null=True,
        blank=True,
        help_text="لسطر طالب: ما كتبته التجربة له ثم تراجعت عنه، أو الخطأ الذي رُفض به.",
    )
    posted = models.JSONField(
        "نتيجة الترحيل",
        null=True,
        blank=True,
        help_text="لسطر طالب: ما كتبه الترحيل، أو الخطأ الذي رُفض به، أو أنه رُحِّل من قبل.",
    )

    class Meta:
        verbose_name = "سطر استيراد"
        verbose_name_plural = "أسطر الاستيراد"
        ordering: ClassVar = ["batch", "sheet", "row_no"]
        constraints: ClassVar = [
            models.UniqueConstraint(
                fields=["batch", "sheet", "row_no"], name="imports_row_one_per_line"
            ),
        ]

    def __str__(self) -> str:
        return f"{self.get_sheet_display()} · {self.row_no}"


class ImportedStudent(models.Model):
    """A key of the template, and the file its posting opened. A key is posted once.

    Never changed or removed (trigger): later batches that bring the key again
    leave the file as it is, and say whether the line has changed since.
    """

    key = models.CharField("المفتاح", max_length=60, unique=True)
    batch = models.ForeignKey(
        ImportBatch, verbose_name="الدفعة", on_delete=models.PROTECT, related_name="imported"
    )
    row = models.ForeignKey(
        ImportRow, verbose_name="السطر", on_delete=models.PROTECT, related_name="+"
    )
    enrollment = models.OneToOneField(
        "students.Enrollment",
        verbose_name="الالتحاق",
        on_delete=models.PROTECT,
        related_name="imported_from",
    )
    values_sha256 = models.CharField(
        "بصمة السطر", max_length=64, help_text="بصمة قيم سطر الطالب وأسطر مستحقاته كما رُحِّلت."
    )
    posted_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, verbose_name="رحّله", on_delete=models.PROTECT, related_name="+"
    )
    posted_at = models.DateTimeField("وقت الترحيل", default=timezone.now)

    class Meta:
        verbose_name = "طالب مستورد"
        verbose_name_plural = "الطلاب المستوردون"
        ordering: ClassVar = ["batch", "key"]
        constraints: ClassVar = [
            models.CheckConstraint(condition=~Q(key=""), name="imports_imported_has_key"),
            models.CheckConstraint(
                condition=Q(values_sha256__regex=r"^[0-9a-f]{64}$"),
                name="imports_imported_sha256_is_hex",
            ),
        ]

    def __str__(self) -> str:
        return self.key
