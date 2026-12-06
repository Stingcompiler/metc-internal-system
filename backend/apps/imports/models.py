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
    class Status(models.TextChoices):
        PROBLEMS = "problems", "فيه أخطاء"
        READY = "ready", "جاهز للتجربة"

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
