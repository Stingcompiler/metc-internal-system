"""The college directory: departments and programs, years and terms, and the fee guide."""

from datetime import date
from decimal import Decimal
from typing import Any, ClassVar

from django.conf import settings
from django.db import models
from django.db.models import F, Q, Value
from django.db.models.functions import Lower, Round, Trim, Upper
from django.utils import timezone

from apps.kernel.money import MONEY_DIGITS, MONEY_PLACES

# The currencies students are charged in: the pound, or the dollar for holders of a
# non-Sudanese certificate. Every tariff and every registration fee has both values.
CHARGING_CURRENCIES: tuple[str, ...] = ("SDG", "USD")


class Department(models.Model):
    code = models.CharField(
        "الرمز", max_length=8, unique=True, help_text="يدخل في رقم النظام للطالب، مثل IT."
    )
    name = models.CharField("الاسم", max_length=120, unique=True)
    is_active = models.BooleanField("نشط", default=True)

    class Meta:
        verbose_name = "قسم"
        verbose_name_plural = "الأقسام"
        ordering: ClassVar = ["code"]
        constraints: ClassVar = [
            models.CheckConstraint(
                condition=models.Q(code=Upper("code")) & ~models.Q(code=""),
                name="college_department_code_upper",
            ),
            models.CheckConstraint(
                condition=~models.Q(name=""), name="college_department_name_not_blank"
            ),
            # It begins every student's system number: a letter, then letters or digits.
            models.CheckConstraint(
                condition=models.Q(code__regex=r"^[A-Z][A-Z0-9]{1,7}$"),
                name="college_department_code_shape",
            ),
        ]

    def __str__(self) -> str:
        return self.name

    def save(self, *args: Any, **kwargs: Any) -> None:
        self.code = self.code.strip().upper()
        self.name = self.name.strip()
        super().save(*args, **kwargs)


class Program(models.Model):
    class Degree(models.TextChoices):
        DIPLOMA = "diploma", "دبلوم"
        BACHELOR = "bachelor", "بكالوريوس"
        HIGHER_DIPLOMA = "higher_diploma", "دبلوم عالٍ"
        MASTER = "master", "ماجستير"

    department = models.ForeignKey(
        Department, verbose_name="القسم", on_delete=models.PROTECT, related_name="programs"
    )
    name = models.CharField("الاسم", max_length=120)
    degree_level = models.CharField("الدرجة", max_length=20, choices=Degree.choices)
    last_semester_no = models.PositiveSmallIntegerField(
        "آخر فصل معتمد", help_text="من ١ إلى ١٠. يوقف الترحيل عنده."
    )
    is_active = models.BooleanField("نشط", default=True)

    class Meta:
        verbose_name = "برنامج"
        verbose_name_plural = "البرامج"
        ordering: ClassVar = ["department__code", "name", "id"]
        constraints: ClassVar = [
            models.UniqueConstraint(
                fields=["department", "name", "degree_level"],
                name="college_program_one_per_department_name_degree",
            ),
            models.CheckConstraint(
                condition=Q(last_semester_no__gte=1, last_semester_no__lte=10),
                name="college_program_last_semester_in_range",
            ),
            models.CheckConstraint(condition=~Q(name=""), name="college_program_name_not_blank"),
        ]

    def __str__(self) -> str:
        return f"{self.name} ({self.get_degree_level_display()})"


class AcademicYear(models.Model):
    """One year for every department. Historical years enter closed."""

    class Status(models.TextChoices):
        OPEN = "open", "مفتوح"
        CLOSED = "closed", "مغلق"

    start_year = models.PositiveSmallIntegerField(
        "سنة البداية", unique=True, help_text="٢٠٢٦ للعام ٢٠٢٦-٢٠٢٧."
    )
    status = models.CharField("الحالة", max_length=8, choices=Status.choices, default=Status.OPEN)
    opened_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, verbose_name="فتحه", on_delete=models.PROTECT, related_name="+"
    )
    opened_at = models.DateTimeField("وقت الفتح", default=timezone.now)
    close_reference = models.CharField("مرجع الإقفال", max_length=120, blank=True)
    closed_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        verbose_name="أقفله",
        on_delete=models.PROTECT,
        related_name="+",
        null=True,
        blank=True,
    )
    closed_at = models.DateTimeField("وقت الإقفال", null=True, blank=True)
    studied = models.BooleanField(
        "دُرس",
        default=True,
        help_text="عام توقفت فيه الدراسة في الكلية كلها يُسجَّل مغلقاً ولم يُدرس، فلا يُعدّ "
        "فصلاه في تاريخ أي طالب، ولا يُقيَّد فيهما أحد.",
    )
    not_studied_reason = models.CharField("سبب توقف الدراسة", max_length=300, blank=True)

    class Meta:
        verbose_name = "عام دراسي"
        verbose_name_plural = "الأعوام الدراسية"
        ordering: ClassVar = ["-start_year"]
        constraints: ClassVar = [
            models.CheckConstraint(
                condition=Q(start_year__gte=2000, start_year__lte=2100),
                name="college_year_start_in_range",
            ),
            # A closed year names its reference, who closed it and when; an open one none of them.
            models.CheckConstraint(
                condition=(
                    Q(status="closed", closed_by__isnull=False, closed_at__isnull=False)
                    & ~Q(close_reference="")
                )
                | Q(
                    status="open",
                    close_reference="",
                    closed_by__isnull=True,
                    closed_at__isnull=True,
                ),
                name="college_year_closed_with_reference",
            ),
            # A year without study is closed, and says why; a year studied says nothing of it.
            models.CheckConstraint(
                condition=Q(studied=True, not_studied_reason="")
                | (Q(studied=False, status="closed") & ~Q(not_studied_reason="")),
                name="college_year_not_studied_is_closed_with_reason",
            ),
        ]

    def __str__(self) -> str:
        return self.name

    @property
    def name(self) -> str:
        return f"{self.start_year}-{self.start_year + 1}"

    @property
    def is_open(self) -> bool:
        return self.status == self.Status.OPEN


class Term(models.Model):
    """One half of a year. Both are created with the year."""

    class Half(models.IntegerChoices):
        FIRST = 1, "الفصل الأول"
        SECOND = 2, "الفصل الثاني"

    year = models.ForeignKey(
        AcademicYear, verbose_name="العام", on_delete=models.PROTECT, related_name="terms"
    )
    half = models.PositiveSmallIntegerField("الفصل", choices=Half.choices)
    actual_start = models.DateField("بداية الدراسة الفعلية", null=True, blank=True)
    cutoff_date = models.DateField(
        "الحد الفاصل",
        null=True,
        blank=True,
        help_text="لرسوم التجميد والانسحاب. فارغ = بداية الفصل.",
    )

    class Meta:
        verbose_name = "فصل"
        verbose_name_plural = "الفصول"
        ordering: ClassVar = ["year", "half"]
        constraints: ClassVar = [
            models.UniqueConstraint(fields=["year", "half"], name="college_term_one_per_half"),
            models.CheckConstraint(
                condition=Q(half__in=[1, 2]), name="college_term_half_is_1_or_2"
            ),
        ]

    def __str__(self) -> str:
        return f"{self.year} · {self.get_half_display()}"

    @property
    def effective_cutoff(self) -> date | None:
        return self.cutoff_date or self.actual_start


class ProgramTariff(models.Model):
    """A year of study in a program, for students admitted in one year, in one currency.

    An enrollment copies the amount when it is created, so a later change here
    reaches only students admitted after it.
    """

    program = models.ForeignKey(
        Program, verbose_name="البرنامج", on_delete=models.PROTECT, related_name="tariffs"
    )
    cohort_year = models.ForeignKey(
        AcademicYear, verbose_name="عام القبول", on_delete=models.PROTECT, related_name="+"
    )
    currency = models.ForeignKey(
        "treasury.Currency",
        verbose_name="العملة",
        to_field="code",
        on_delete=models.PROTECT,
        related_name="+",
    )
    annual_amount = models.DecimalField(
        "رسوم الدراسة السنوية", max_digits=MONEY_DIGITS, decimal_places=MONEY_PLACES
    )
    set_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, verbose_name="حدّده", on_delete=models.PROTECT, related_name="+"
    )
    set_at = models.DateTimeField("وقت التحديد", default=timezone.now)

    class Meta:
        verbose_name = "تعرفة برنامج"
        verbose_name_plural = "تعرفات البرامج"
        ordering: ClassVar = ["program", "cohort_year", "currency"]
        constraints: ClassVar = [
            models.UniqueConstraint(
                fields=["program", "cohort_year", "currency"],
                name="college_tariff_one_per_program_cohort_currency",
            ),
            models.CheckConstraint(
                condition=Q(annual_amount__gt=0), name="college_tariff_amount_positive"
            ),
        ]

    def __str__(self) -> str:
        return f"{self.program} · {self.cohort_year} · {self.annual_amount} {self.currency_id}"


class CertificateKind(models.Model):
    """A kind of certificate the college issues: a row, so adding one needs no release.

    Its fee is a fee-guide row per year and currency (`FeeRate` with this type). A kind
    is never deleted: it is put out of use, and requests made under it keep its name.
    `needs_passport` asks the request for the name as written in the passport.
    """

    name = models.CharField("الاسم", max_length=120)
    needs_passport = models.BooleanField("يحتاج بيانات الجواز", default=False)
    is_active = models.BooleanField("قيد الاستعمال", default=True)
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, verbose_name="أضافه", on_delete=models.PROTECT, related_name="+"
    )
    created_at = models.DateTimeField("أُضيف في", auto_now_add=True)

    class Meta:
        verbose_name = "نوع شهادة"
        verbose_name_plural = "أنواع الشهادات"
        ordering: ClassVar = ["name", "id"]
        constraints: ClassVar = [
            models.UniqueConstraint(Lower("name"), name="college_certificate_kind_name_once"),
            models.CheckConstraint(
                condition=~Q(name="") & Q(name=Trim("name")),
                name="college_certificate_kind_named",
            ),
        ]

    def __str__(self) -> str:
        return self.name


class FeeType(models.TextChoices):
    """What a charge is for. Each kind has its own rules; the amounts are rows."""

    REGISTRATION = "registration", "رسوم التسجيل"
    TUITION = "tuition", "رسوم الدراسة"
    WITHDRAWAL = "withdrawal", "رسوم الانسحاب"
    EXAM = "exam", "رسوم الامتحانات"
    CERTIFICATE = "certificate", "رسوم الشهادة"
    LATE_FINE = "late_fine", "غرامة التأخير"


class FeeRate(models.Model):
    """The amount of a fee for a year, in one currency, from a date onward.

    Changing an amount adds a row with a later date. Charges already raised keep
    the amount they were raised with. The withdrawal fee has two amounts, one
    for a request before the term's cutoff and one after; no other fee has a timing.
    """

    class Timing(models.TextChoices):
        NONE = "", "—"
        BEFORE = "before", "قبل الحد الفاصل"
        AFTER = "after", "بعد الحد الفاصل"

    fee_type = models.CharField("نوع الرسم", max_length=16, choices=FeeType.choices)
    timing = models.CharField(
        "التوقيت",
        max_length=8,
        choices=Timing.choices,
        blank=True,
        default=Timing.NONE,
        db_default=Timing.NONE,
    )
    year = models.ForeignKey(
        AcademicYear, verbose_name="العام", on_delete=models.PROTECT, related_name="fee_rates"
    )
    certificate_kind = models.ForeignKey(
        CertificateKind,
        verbose_name="نوع الشهادة",
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="fee_rates",
        help_text="لرسم الشهادة وحده، وإلزامي فيه.",
    )
    currency = models.ForeignKey(
        "treasury.Currency",
        verbose_name="العملة",
        to_field="code",
        on_delete=models.PROTECT,
        related_name="+",
    )
    amount = models.DecimalField("المبلغ", max_digits=MONEY_DIGITS, decimal_places=MONEY_PLACES)
    effective_from = models.DateField("نافذ من")
    set_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, verbose_name="حدّده", on_delete=models.PROTECT, related_name="+"
    )
    created_at = models.DateTimeField("وقت الإدخال", default=timezone.now)

    class Meta:
        verbose_name = "قيمة رسم"
        verbose_name_plural = "دليل الرسوم"
        ordering: ClassVar = ["year", "fee_type", "currency", "-effective_from"]
        constraints: ClassVar = [
            # A fee without a certificate kind counts as one fee, not as many distinct nulls.
            models.UniqueConstraint(
                fields=[
                    "fee_type",
                    "timing",
                    "certificate_kind",
                    "year",
                    "currency",
                    "effective_from",
                ],
                name="college_fee_rate_one_per_type_kind_year_currency_date",
                nulls_distinct=False,
            ),
            models.CheckConstraint(condition=Q(amount__gt=0), name="college_fee_rate_positive"),
            # Only the withdrawal fee is told apart by when it is asked for, and it always is.
            models.CheckConstraint(
                condition=Q(fee_type="withdrawal", timing__in=["before", "after"])
                | (~Q(fee_type="withdrawal") & Q(timing="")),
                name="college_fee_rate_timing_for_withdrawal_only",
            ),
            # Only the certificate fee names a kind of certificate, and it always does.
            models.CheckConstraint(
                condition=Q(fee_type="certificate", certificate_kind__isnull=False)
                | (~Q(fee_type="certificate") & Q(certificate_kind__isnull=True)),
                name="college_fee_rate_kind_for_certificate_only",
            ),
            # The annual registration fee is split over two terms with nothing left over.
            models.CheckConstraint(
                condition=~Q(fee_type="registration")
                | Q(amount=Round(F("amount") / Value(Decimal(2)), precision=2) * Value(Decimal(2))),
                name="college_fee_rate_registration_halves_evenly",
            ),
        ]

    def __str__(self) -> str:
        return f"{self.get_fee_type_display()} · {self.year} · {self.amount} {self.currency_id}"
