"""A list of students the college hands over as an Excel file (2026-12-10).

The college's lists hold a name and a university number, no more. A roster is
one upload of such a list for one program and one admission year, with what is
chosen once for all its students: the kind of prior certificate, which decides
the currency, and the annual tuition. A list is of new students, registered
when it is posted, or of old ones, who studied since a year chosen for the list
and are registered later from their files (2026-12-11). Its rows are kept as read, each with what
the checks found and, once posted, what became of it.
"""

from typing import ClassVar

from django.conf import settings
from django.db import models
from django.db.models import Q
from django.utils import timezone

from apps.kernel.money import MONEY_DIGITS, MONEY_PLACES


class Roster(models.Model):
    """One uploaded list of students, new or old, and whether it was posted.

    A list with a line in error goes no further: the file is corrected and
    uploaded again as a new roster. A clean one is posted by whoever may open
    the program's files. Each line of a list of new students opens an
    incomplete file and registers the student in the first term of the
    admission year. Each line of a list of old students opens an incomplete
    file with the terms studied since the year the study began, and registers
    the student in none: the registrar does, from the file.
    """

    class Kind(models.TextChoices):
        NEW = "new", "طلاب جدد"
        OLD = "old", "طلاب قدامى"

    class Status(models.TextChoices):
        PROBLEMS = "problems", "فيها أخطاء"
        READY = "ready", "جاهزة للترحيل"
        POSTED = "posted", "رُحِّلت"

    kind = models.CharField(
        "نوع القائمة", max_length=3, choices=Kind.choices, default=Kind.NEW, db_default=Kind.NEW
    )
    program = models.ForeignKey(
        "college.Program", verbose_name="البرنامج", on_delete=models.PROTECT, related_name="+"
    )
    admission_year = models.ForeignKey(
        "college.AcademicYear",
        verbose_name="دفعة القبول",
        on_delete=models.PROTECT,
        related_name="+",
    )
    term = models.ForeignKey(
        "college.Term",
        verbose_name="فصل القيد",
        on_delete=models.PROTECT,
        related_name="+",
        null=True,
        blank=True,
        help_text="لقائمة الطلاب الجدد: الفصل الأول من عام القبول، يُقيَّد فيه كل طالب عند الترحيل.",
    )
    study_start_year = models.ForeignKey(
        "college.AcademicYear",
        verbose_name="سنة بدء الدراسة",
        on_delete=models.PROTECT,
        related_name="+",
        null=True,
        blank=True,
        help_text="لقائمة الطلاب القدامى: تُكتب فصول الأعوام المغلقة منذه فصولاً سابقة.",
    )
    prior_certificate_type = models.ForeignKey(
        "students.PriorCertificateType",
        verbose_name="نوع الشهادة السابقة",
        on_delete=models.PROTECT,
        related_name="+",
    )
    currency = models.ForeignKey(
        "treasury.Currency",
        verbose_name="عملة الرسوم",
        to_field="code",
        on_delete=models.PROTECT,
        related_name="+",
    )
    tuition_annual = models.DecimalField(
        "الرسوم الدراسية السنوية لكل طالب", max_digits=MONEY_DIGITS, decimal_places=MONEY_PLACES
    )
    file_name = models.CharField("اسم الملف", max_length=200)
    file_sha256 = models.CharField("بصمة الملف", max_length=64)
    status = models.CharField("الحالة", max_length=8, choices=Status.choices)
    uploaded_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        verbose_name="رفعها",
        on_delete=models.PROTECT,
        related_name="+",
    )
    uploaded_at = models.DateTimeField("وقت الرفع", default=timezone.now)
    posted_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        verbose_name="رحّلها",
        on_delete=models.PROTECT,
        related_name="+",
        null=True,
        blank=True,
    )
    posted_at = models.DateTimeField("وقت اكتمال الترحيل", null=True, blank=True)

    class Meta:
        verbose_name = "قائمة طلاب"
        verbose_name_plural = "قوائم الطلاب"
        ordering: ClassVar = ["-id"]
        constraints: ClassVar = [
            models.CheckConstraint(
                condition=Q(status__in=["problems", "ready", "posted"]),
                name="rosters_roster_status_known",
            ),
            models.CheckConstraint(
                condition=Q(kind="new", term__isnull=False, study_start_year__isnull=True)
                | Q(kind="old", term__isnull=True, study_start_year__isnull=False),
                name="rosters_roster_kind_with_its_year",
            ),
            models.CheckConstraint(
                condition=Q(file_sha256__regex=r"^[0-9a-f]{64}$"),
                name="rosters_roster_sha256_is_hex",
            ),
            models.CheckConstraint(
                condition=Q(tuition_annual__gt=0), name="rosters_roster_tuition_positive"
            ),
            models.CheckConstraint(
                condition=Q(status="posted", posted_by__isnull=False, posted_at__isnull=False)
                | (~Q(status="posted") & Q(posted_by__isnull=True, posted_at__isnull=True)),
                name="rosters_roster_posted_by_someone",
            ),
        ]

    def __str__(self) -> str:
        return f"{self.file_name} ({self.uploaded_at:%Y-%m-%d})"


class RosterRow(models.Model):
    """One line of the list as it was read, and what posting made of it."""

    class Outcome(models.TextChoices):
        OPENED = "opened", "فُتح ملفه"
        ON_FILE = "on_file", "له ملف من قبل"
        REFUSED = "refused", "رُفض"

    roster = models.ForeignKey(
        Roster, verbose_name="القائمة", on_delete=models.CASCADE, related_name="rows"
    )
    row_no = models.PositiveIntegerField("رقم السطر", help_text="كما في الملف.")
    name_ar = models.CharField("الاسم", max_length=200, blank=True)
    university_no = models.CharField("الرقم الجامعي", max_length=60, blank=True)
    current_semester = models.PositiveSmallIntegerField(
        "الفصل الحالي",
        null=True,
        blank=True,
        help_text="لقائمة القدامى: الفصل الذي يدرسه الطالب الآن، إن كُتب في الملف.",
    )
    problems = models.JSONField("الأخطاء", default=list, blank=True)
    notes = models.JSONField(
        "تنبيهات",
        default=list,
        db_default=models.Value([], output_field=models.JSONField()),
        blank=True,
        help_text="ما يُقال عن السطر ولا يمنع ترحيله، كتاريخ يملأ البرنامج كله.",
    )
    outcome = models.CharField(
        "ما آل إليه", max_length=8, choices=Outcome.choices, blank=True, default=""
    )
    student = models.ForeignKey(
        "students.Student",
        verbose_name="ملف الطالب",
        on_delete=models.PROTECT,
        related_name="+",
        null=True,
        blank=True,
        help_text="الملف الذي فتحه السطر، أو الملف الذي وُجد بالرقم الجامعي نفسه.",
    )
    refusal = models.JSONField(
        "سبب الرفض", default=dict, blank=True, help_text="رمز الرفض ورسالته كما قالها الأمر."
    )

    class Meta:
        verbose_name = "سطر قائمة"
        verbose_name_plural = "سطور القوائم"
        ordering: ClassVar = ["roster_id", "row_no"]
        constraints: ClassVar = [
            models.UniqueConstraint(
                fields=["roster", "row_no"], name="rosters_row_once_in_its_roster"
            ),
            models.CheckConstraint(
                condition=Q(outcome__in=["", "opened", "on_file", "refused"]),
                name="rosters_row_outcome_known",
            ),
            models.CheckConstraint(
                condition=Q(outcome__in=["opened", "on_file"], student__isnull=False)
                | Q(outcome__in=["", "refused"], student__isnull=True),
                name="rosters_row_names_its_file",
            ),
            models.CheckConstraint(
                condition=Q(outcome="refused") | Q(refusal={}),
                name="rosters_row_refusal_with_its_outcome",
            ),
            models.CheckConstraint(
                condition=Q(current_semester__isnull=True)
                | Q(current_semester__gte=1, current_semester__lte=10),
                name="rosters_row_current_semester_in_range",
            ),
        ]

    def __str__(self) -> str:
        return f"{self.roster_id}:{self.row_no}"
