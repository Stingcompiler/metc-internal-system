"""The student file and the enrollment that carries a student's fees.

A student is one person. An enrollment is that person in one program, admitted
in one year: it fixes the currency and the annual tuition for as long as the
student stays in the program.
"""

from typing import ClassVar

from django.conf import settings
from django.db import models
from django.db.models import F, Q
from django.db.models.functions import Upper
from django.utils import timezone

from apps.college.models import CHARGING_CURRENCIES
from apps.kernel.money import MONEY_DIGITS, MONEY_PLACES

FIRST_LEVEL, LAST_LEVEL = 1, 5
FIRST_SEMESTER, LAST_SEMESTER = 1, 10


class PriorCertificateType(models.Model):
    """The kind of certificate a student was admitted with. It decides their currency.

    Rows, not code: a new kind is added with the currency its holders are charged in.
    """

    code = models.CharField("الرمز", max_length=30, unique=True)
    name = models.CharField("الاسم", max_length=80, unique=True)
    currency = models.ForeignKey(
        "treasury.Currency",
        verbose_name="عملة رسوم حامليها",
        to_field="code",
        on_delete=models.PROTECT,
        related_name="+",
    )
    is_active = models.BooleanField("نشط", default=True)

    class Meta:
        verbose_name = "نوع شهادة سابقة"
        verbose_name_plural = "أنواع الشهادات السابقة"
        ordering: ClassVar = ["id"]
        constraints: ClassVar = [
            models.CheckConstraint(
                condition=~Q(code="") & ~Q(name=""),
                name="students_certificate_type_named",
            ),
            models.CheckConstraint(
                condition=Q(currency__in=CHARGING_CURRENCIES),
                name="students_certificate_type_charging_currency",
            ),
        ]

    def __str__(self) -> str:
        return self.name


class Student(models.Model):
    class IdDocument(models.TextChoices):
        NATIONAL_ID = "national_id", "الرقم الوطني"
        PASSPORT = "passport", "جواز السفر"

    system_no = models.CharField(
        "رقم النظام", max_length=20, unique=True, help_text="رمز القسم ثم تسلسله، مثل IT-00001."
    )
    university_no = models.CharField(
        "الرقم الجامعي", max_length=30, blank=True, help_text="فارغ حتى يُعطى للطالب."
    )
    name_ar = models.CharField("الاسم بالعربية", max_length=150)
    name_en = models.CharField("الاسم بالإنجليزية", max_length=150)
    name_search = models.CharField(
        "الاسم للبحث", max_length=320, help_text="الاسمان مطبَّعين، يُبنى عند كل حفظ للاسم."
    )
    birth_date = models.DateField("تاريخ الميلاد")
    nationality = models.CharField("الجنسية", max_length=60)
    id_document_kind = models.CharField(
        "نوع إثبات الهوية", max_length=20, choices=IdDocument.choices
    )
    id_document_no = models.CharField("رقم إثبات الهوية", max_length=40, unique=True)
    phone = models.CharField("الهاتف", max_length=20)
    email = models.EmailField("البريد الإلكتروني", blank=True)
    guardian_name = models.CharField("اسم ولي الأمر", max_length=150)
    guardian_phone = models.CharField("هاتف ولي الأمر", max_length=20)
    guardian_address = models.CharField("عنوان ولي الأمر", max_length=200, blank=True)
    guardian_occupation = models.CharField("مهنة ولي الأمر", max_length=100, blank=True)
    prior_certificate_type = models.ForeignKey(
        PriorCertificateType,
        verbose_name="نوع الشهادة السابقة",
        on_delete=models.PROTECT,
        related_name="+",
    )
    prior_certificate_date = models.DateField("تاريخ الشهادة السابقة")
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        verbose_name="فتح الملف",
        on_delete=models.PROTECT,
        related_name="+",
    )
    created_at = models.DateTimeField("وقت فتح الملف", default=timezone.now)

    class Meta:
        verbose_name = "طالب"
        verbose_name_plural = "الطلاب"
        ordering: ClassVar = ["system_no"]
        constraints: ClassVar = [
            models.UniqueConstraint(
                fields=["university_no"],
                condition=~Q(university_no=""),
                name="students_student_university_no_unique",
            ),
            models.CheckConstraint(
                condition=~Q(system_no="")
                & ~Q(name_ar="")
                & ~Q(name_en="")
                & ~Q(name_search="")
                & ~Q(id_document_no="")
                & ~Q(nationality="")
                & ~Q(phone="")
                & ~Q(guardian_name="")
                & ~Q(guardian_phone=""),
                name="students_student_required_text",
            ),
            models.CheckConstraint(
                condition=Q(id_document_no=Upper("id_document_no"))
                & Q(university_no=Upper("university_no")),
                name="students_student_numbers_upper",
            ),
        ]

    def __str__(self) -> str:
        return f"{self.system_no} · {self.name_ar}"


class Enrollment(models.Model):
    """One student in one program. Fees are raised against it, in its currency."""

    class Path(models.TextChoices):
        REGULAR = "regular", "قبول جديد"
        TRANSFER = "transfer", "تحويل"
        BRIDGING = "bridging", "تجسير"

    class Docs(models.TextChoices):
        COMPLETE = "complete", "مستندات القبول مكتملة"
        PENDING = "pending", "بانتظار مستند القبول"

    class Admin(models.TextChoices):
        ACTIVE = "active", "نشط"
        FROZEN = "frozen", "مجمَّد"
        WITHDRAWN = "withdrawn", "منسحب"
        GRADUATED = "graduated", "متخرج"
        FINANCIALLY_SUSPENDED = "financially_suspended", "موقوف مالياً"

    student = models.ForeignKey(
        Student, verbose_name="الطالب", on_delete=models.PROTECT, related_name="enrollments"
    )
    program = models.ForeignKey(
        "college.Program",
        verbose_name="البرنامج",
        on_delete=models.PROTECT,
        related_name="enrollments",
    )
    admission_year = models.ForeignKey(
        "college.AcademicYear",
        verbose_name="عام القبول",
        on_delete=models.PROTECT,
        related_name="+",
        help_text="دفعة الطالب: منها تؤخذ تعرفته.",
    )
    study_start_year = models.ForeignKey(
        "college.AcademicYear",
        verbose_name="عام بدء الدراسة الفعلي",
        on_delete=models.PROTECT,
        related_name="+",
    )
    admission_path = models.CharField("مسار الالتحاق", max_length=20, choices=Path.choices)
    prior_qualification = models.CharField(
        "المؤهل السابق", max_length=150, blank=True, help_text="للمحوَّل وطالب التجسير."
    )
    entry_level_no = models.PositiveSmallIntegerField("مستوى الدخول", default=FIRST_LEVEL)
    entry_decision_reference = models.CharField(
        "مرجع قرار القبول", max_length=80, blank=True, help_text="للمحوَّل وطالب التجسير."
    )
    currency = models.ForeignKey(
        "treasury.Currency",
        verbose_name="عملة الطالب",
        to_field="code",
        on_delete=models.PROTECT,
        related_name="+",
        help_text="تُثبَّت عند القبول من نوع الشهادة، ولا تتغير إلا بتصحيح موثّق.",
    )
    tuition_annual_base = models.DecimalField(
        "رسوم الدراسة السنوية قبل التخفيض",
        max_digits=MONEY_DIGITS,
        decimal_places=MONEY_PLACES,
        help_text="منسوخة من تعرفة الدفعة عند القبول.",
    )
    entry_discount = models.DecimalField(
        "تخفيض الدخول", max_digits=MONEY_DIGITS, decimal_places=MONEY_PLACES, default=0
    )
    tuition_annual_net = models.DecimalField(
        "رسوم الدراسة السنوية", max_digits=MONEY_DIGITS, decimal_places=MONEY_PLACES
    )
    docs_status = models.CharField(
        "مستندات القبول", max_length=10, choices=Docs.choices, default=Docs.COMPLETE
    )
    docs_note = models.CharField(
        "المستند الناقص", max_length=200, blank=True, help_text="يُكتب ما دام مستند ناقصاً."
    )
    admin_status = models.CharField(
        "الحالة الإدارية", max_length=24, choices=Admin.choices, default=Admin.ACTIVE
    )
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        verbose_name="قيّده",
        on_delete=models.PROTECT,
        related_name="+",
    )
    created_at = models.DateTimeField("وقت القبول", default=timezone.now)

    class Meta:
        verbose_name = "التحاق"
        verbose_name_plural = "الالتحاقات"
        ordering: ClassVar = ["-admission_year__start_year", "id"]
        constraints: ClassVar = [
            models.UniqueConstraint(
                fields=["student", "program", "admission_year"],
                name="students_enrollment_one_per_program_and_year",
            ),
            models.CheckConstraint(
                condition=Q(currency__in=CHARGING_CURRENCIES),
                name="students_enrollment_charging_currency",
            ),
            models.CheckConstraint(
                condition=Q(tuition_annual_base__gt=0)
                & Q(entry_discount__gte=0)
                & Q(tuition_annual_net__gte=0)
                & Q(tuition_annual_net=F("tuition_annual_base") - F("entry_discount")),
                name="students_enrollment_net_is_base_less_discount",
            ),
            models.CheckConstraint(
                condition=Q(entry_level_no__gte=FIRST_LEVEL) & Q(entry_level_no__lte=LAST_LEVEL),
                name="students_enrollment_entry_level_in_range",
            ),
            models.CheckConstraint(
                condition=Q(admission_path="regular", entry_level_no=FIRST_LEVEL)
                | (
                    ~Q(admission_path="regular")
                    & ~Q(prior_qualification="")
                    & ~Q(entry_decision_reference="")
                ),
                name="students_enrollment_transfer_is_documented",
            ),
            models.CheckConstraint(
                condition=Q(docs_status="complete", docs_note="")
                | (Q(docs_status="pending") & ~Q(docs_note="")),
                name="students_enrollment_pending_names_the_document",
            ),
        ]

    def __str__(self) -> str:
        return f"{self.student} · {self.program}"


class TermRegistration(models.Model):
    """A student studying one term: which semester of the program, and how it stands.

    Three things are kept apart here and never folded into one field: the kind
    of registration, the academic decision, and how far the term is paid.
    """

    class Kind(models.TextChoices):
        REGULAR = "regular", "عادي"
        REPEAT = "repeat", "إعادة"
        HISTORICAL = "historical", "تاريخي"

    class Academic(models.TextChoices):
        PENDING_REVIEW = "pending_review", "بانتظار المراجعة الأكاديمية"
        APPROVED = "approved", "معتمد"
        REPEAT = "repeat", "معيد"
        SUSPENDED = "suspended_academic", "معلَّق أكاديمياً"

    class Payment(models.TextChoices):
        UNREGISTERED = "unregistered", "غير مسجل"
        REGISTERED = "registered", "مسجل"
        FULLY_REGISTERED = "fully_registered", "تم التسجيل"

    enrollment = models.ForeignKey(
        Enrollment, verbose_name="الالتحاق", on_delete=models.PROTECT, related_name="registrations"
    )
    term = models.ForeignKey(
        "college.Term", verbose_name="الفصل", on_delete=models.PROTECT, related_name="+"
    )
    level_no = models.PositiveSmallIntegerField("المستوى")
    semester_no = models.PositiveSmallIntegerField(
        "الفصل الدراسي في البرنامج", help_text="من ١ إلى ١٠. الفردي في الفصل الأول من العام."
    )
    kind = models.CharField("نوع القيد", max_length=12, choices=Kind.choices, default=Kind.REGULAR)
    academic_decision = models.CharField(
        "القرار الأكاديمي", max_length=20, choices=Academic.choices, default=Academic.APPROVED
    )
    payment_status = models.CharField(
        "سداد الفصل",
        max_length=20,
        choices=Payment.choices,
        default=Payment.UNREGISTERED,
        help_text="مشتق من التخصيصات، ويُحدَّث داخل معاملة التحصيل.",
    )
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        verbose_name="قيّده",
        on_delete=models.PROTECT,
        related_name="+",
    )
    created_at = models.DateTimeField("وقت القيد", default=timezone.now)

    class Meta:
        verbose_name = "قيد فصلي"
        verbose_name_plural = "القيود الفصلية"
        ordering: ClassVar = ["term__year__start_year", "term__half", "id"]
        constraints: ClassVar = [
            models.UniqueConstraint(
                fields=["enrollment", "term"], name="students_registration_one_per_term"
            ),
            models.CheckConstraint(
                condition=Q(semester_no__gte=FIRST_SEMESTER) & Q(semester_no__lte=LAST_SEMESTER),
                name="students_registration_semester_in_range",
            ),
            # Two semesters to a level: semesters 5 and 6 are level 3.
            models.CheckConstraint(
                condition=Q(semester_no=F("level_no") * 2) | Q(semester_no=F("level_no") * 2 - 1),
                name="students_registration_level_matches_semester",
            ),
            # A repeat registration is the repeater's, and only it carries that decision.
            models.CheckConstraint(
                condition=Q(kind="repeat", academic_decision="repeat")
                | (~Q(kind="repeat") & ~Q(academic_decision="repeat")),
                name="students_registration_repeat_is_a_repeater",
            ),
        ]

    def __str__(self) -> str:
        return f"{self.enrollment} · {self.term} · الفصل {self.semester_no}"


class PromotionDecision(models.Model):
    """Why a registration exists: the one it was moved on from, and how.

    It keeps the origin of a registration when the move is corrected later. A
    decision is never changed or removed, and both registrations belong to one
    enrollment (migration 0004).
    """

    class Method(models.TextChoices):
        WITHIN_YEAR = "within_year", "من الفصل الأول إلى الثاني في العام"
        BETWEEN_YEARS = "between_years", "من العام إلى العام التالي"
        REPEAT = "repeat", "إعادة المستوى في العام التالي"

    source = models.ForeignKey(
        TermRegistration,
        verbose_name="القيد السابق",
        on_delete=models.PROTECT,
        related_name="promotions",
    )
    target = models.OneToOneField(
        TermRegistration,
        verbose_name="القيد الجديد",
        on_delete=models.PROTECT,
        related_name="promoted_from",
    )
    method = models.CharField("طريقة الترحيل", max_length=16, choices=Method.choices)
    reference = models.CharField("المرجع", max_length=200, blank=True)
    decided_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        verbose_name="رحّله",
        on_delete=models.PROTECT,
        related_name="+",
    )
    decided_at = models.DateTimeField("وقت الترحيل", default=timezone.now)

    class Meta:
        verbose_name = "قرار ترحيل"
        verbose_name_plural = "قرارات الترحيل"
        constraints: ClassVar = [
            models.CheckConstraint(
                condition=~Q(source=F("target")), name="students_promotion_moves_somewhere"
            ),
        ]

    def __str__(self) -> str:
        return f"{self.source} ← {self.target}"
