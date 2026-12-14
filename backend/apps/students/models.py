"""The student file and the enrollment that carries a student's fees.

A student is one person. An enrollment is that person in one program, admitted
in one year: it fixes the currency and the annual tuition for as long as the
student stays in the program. The tuition is corrected for the terms not yet
charged by a tuition correction, which the enrollment keeps beside it.
"""

from decimal import Decimal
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
    name_en = models.CharField("الاسم بالإنجليزية", max_length=150, blank=True)
    name_search = models.CharField(
        "الاسم للبحث", max_length=320, help_text="الاسمان مطبَّعين، يُبنى عند كل حفظ للاسم."
    )
    birth_date = models.DateField("تاريخ الميلاد", null=True, blank=True)
    nationality = models.CharField("الجنسية", max_length=60, blank=True)
    id_document_kind = models.CharField(
        "نوع إثبات الهوية", max_length=20, choices=IdDocument.choices, blank=True
    )
    id_document_no = models.CharField("رقم إثبات الهوية", max_length=40, blank=True)
    phone = models.CharField("الهاتف", max_length=20, blank=True)
    email = models.EmailField("البريد الإلكتروني", blank=True)
    guardian_name = models.CharField("اسم ولي الأمر", max_length=150, blank=True)
    guardian_phone = models.CharField("هاتف ولي الأمر", max_length=20, blank=True)
    guardian_address = models.CharField("عنوان ولي الأمر", max_length=200, blank=True)
    guardian_occupation = models.CharField("مهنة ولي الأمر", max_length=100, blank=True)
    prior_certificate_type = models.ForeignKey(
        PriorCertificateType,
        verbose_name="نوع الشهادة السابقة",
        on_delete=models.PROTECT,
        related_name="+",
    )
    prior_certificate_date = models.DateField("تاريخ الشهادة السابقة", null=True, blank=True)
    incomplete = models.BooleanField(
        "بيانات ناقصة",
        default=False,
        # The database's own default too: the release before this one writes no such column.
        db_default=False,
        help_text="ملف فُتح من قائمة باسم الطالب ورقمه الجامعي فقط. يكمله المسجل بأمر "
        "واحد عند حضور الطالب، ولا يعود ناقصاً بعدها.",
    )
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
            models.CheckConstraint(
                condition=Q(id_document_kind__in=["", "national_id", "passport"]),
                name="students_student_id_document_kind_or_none",
            ),
            # Two files never share an identity document. An incomplete file has none yet.
            models.UniqueConstraint(
                fields=["id_document_no"],
                condition=~Q(id_document_no=""),
                name="students_student_id_document_no_unique",
            ),
            models.UniqueConstraint(
                fields=["university_no"],
                condition=~Q(university_no=""),
                name="students_student_university_no_unique",
            ),
            models.CheckConstraint(
                condition=~Q(system_no="") & ~Q(name_ar="") & ~Q(name_search=""),
                name="students_student_named",
            ),
            # A file holds all of who the student is, or says that it does not. The
            # incomplete one is found by its university number, the one thing its list gave.
            models.CheckConstraint(
                condition=(Q(incomplete=True) & ~Q(university_no=""))
                | (
                    Q(incomplete=False)
                    & ~Q(name_en="")
                    & ~Q(id_document_no="")
                    & ~Q(nationality="")
                    & ~Q(phone="")
                    & ~Q(guardian_name="")
                    & ~Q(guardian_phone="")
                    & Q(id_document_kind__in=["national_id", "passport"])
                    & Q(birth_date__isnull=False)
                    & Q(prior_certificate_date__isnull=False)
                ),
                name="students_student_complete_or_marked",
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
        TRANSFERRED = "transferred", "محوَّل"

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
    transferred_from = models.OneToOneField(
        "self",
        verbose_name="محوَّل من",
        on_delete=models.PROTECT,
        related_name="transferred_to",
        null=True,
        blank=True,
        help_text="الالتحاق الذي حُوِّل منه الطالب إلى هذا البرنامج.",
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
            # The words the commands write, and no other.
            models.CheckConstraint(
                condition=Q(admission_path__in=["regular", "transfer", "bridging"]),
                name="students_enrollment_admission_path_known",
            ),
            models.CheckConstraint(
                condition=Q(docs_status__in=["complete", "pending"]),
                name="students_enrollment_docs_status_known",
            ),
            models.CheckConstraint(
                condition=Q(
                    admin_status__in=[
                        "active",
                        "frozen",
                        "withdrawn",
                        "graduated",
                        "financially_suspended",
                        "transferred",
                    ]
                ),
                name="students_enrollment_admin_status_known",
            ),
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
            # An internal transfer is admitted on the transfer path (migration 0012).
            models.CheckConstraint(
                condition=Q(transferred_from__isnull=True) | Q(admission_path="transfer"),
                name="students_enrollment_transferred_on_the_transfer_path",
            ),
            models.CheckConstraint(
                condition=Q(docs_status="complete", docs_note="")
                | (Q(docs_status="pending") & ~Q(docs_note="")),
                name="students_enrollment_pending_names_the_document",
            ),
        ]

    def __str__(self) -> str:
        return f"{self.student} · {self.program}"

    @property
    def tuition_now(self) -> tuple[Decimal, Decimal]:
        """The annual tuition before and after the entry discount that charges are raised on now.

        The latest tuition correction's, or the admission's when there is none. Reads
        the corrections prefetched with the enrollment when there are.
        """
        corrections = list(self.tuition_corrections.all())
        if not corrections:
            return self.tuition_annual_base, self.tuition_annual_net
        latest = max(corrections, key=lambda row: row.pk)
        return latest.tuition_annual_base, latest.tuition_annual_net

    @property
    def tuition_now_base(self) -> Decimal:
        return self.tuition_now[0]

    @property
    def tuition_now_net(self) -> Decimal:
        return self.tuition_now[1]


class RegistrationQuerySet(models.QuerySet["TermRegistration"]):
    def studied(self) -> "RegistrationQuerySet":
        """The registrations of terms studied: a cancelled one stays on record, not studied."""
        return self.exclude(academic_decision=TermRegistration.Academic.CANCELLED)


class TermRegistration(models.Model):
    """A student studying one term: which semester of the program, and how it stands.

    Three things are kept apart here and never folded into one field: the kind
    of registration, the academic decision, and how far the term is paid.

    A registration that a move between years opened, and an academic suspension
    then took back, is cancelled: it stays, since the move that opened it is
    never removed, and it is no term studied. So is a past term written for an
    old student who had not studied it (2026-12-14): its correction says why.
    What counts as studied reads `TermRegistration.objects.studied()`.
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
        CANCELLED = "cancelled", "ملغى"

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

    objects: ClassVar[RegistrationQuerySet] = RegistrationQuerySet.as_manager()  # type: ignore[assignment]

    class Meta:
        verbose_name = "قيد فصلي"
        verbose_name_plural = "القيود الفصلية"
        ordering: ClassVar = ["term__year__start_year", "term__half", "id"]
        constraints: ClassVar = [
            # The words the commands write, and no other.
            models.CheckConstraint(
                condition=Q(kind__in=["regular", "repeat", "historical"]),
                name="students_registration_kind_known",
            ),
            models.CheckConstraint(
                condition=Q(
                    academic_decision__in=[
                        "pending_review",
                        "approved",
                        "repeat",
                        "suspended_academic",
                        "cancelled",
                    ]
                ),
                name="students_registration_academic_decision_known",
            ),
            models.CheckConstraint(
                condition=Q(payment_status__in=["unregistered", "registered", "fully_registered"]),
                name="students_registration_payment_status_known",
            ),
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
            # A cancelled registration is paid nothing: what it was paid became credit.
            models.CheckConstraint(
                condition=~Q(academic_decision="cancelled") | Q(payment_status="unregistered"),
                name="students_registration_cancelled_is_unpaid",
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


class RegistrationCorrection(models.Model):
    """A registration corrected on the academic review that came after it was opened.

    The registration keeps its one row for the term, with its charges and
    whatever was paid of them; this row keeps what it was, what it became, and
    on what reference. A correction is never changed or removed (migration 0015).
    """

    class Outcome(models.TextChoices):
        APPROVED = "approved", "اعتماد الترحيل"
        REPEAT = "repeat", "إعادة المستوى"
        SUSPENDED = "suspended", "تعليق أكاديمي"
        HISTORY = "history", "تصحيح الفصل الحالي"

    registration = models.ForeignKey(
        TermRegistration,
        verbose_name="القيد",
        on_delete=models.PROTECT,
        related_name="corrections",
    )
    outcome = models.CharField("التصحيح", max_length=12, choices=Outcome.choices)
    from_level_no = models.PositiveSmallIntegerField("المستوى قبل التصحيح")
    from_semester_no = models.PositiveSmallIntegerField("الفصل الدراسي قبل التصحيح")
    from_kind = models.CharField("نوع القيد قبل التصحيح", max_length=12)
    from_academic_decision = models.CharField("القرار الأكاديمي قبل التصحيح", max_length=20)
    to_level_no = models.PositiveSmallIntegerField("المستوى بعد التصحيح")
    to_semester_no = models.PositiveSmallIntegerField("الفصل الدراسي بعد التصحيح")
    to_kind = models.CharField("نوع القيد بعد التصحيح", max_length=12)
    to_academic_decision = models.CharField("القرار الأكاديمي بعد التصحيح", max_length=20)
    reason = models.CharField("السبب", max_length=300)
    reference = models.CharField("مرجع الكشف", max_length=200)
    corrected_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        verbose_name="صحّحه",
        on_delete=models.PROTECT,
        related_name="+",
    )
    corrected_at = models.DateTimeField("وقت التصحيح", default=timezone.now)

    class Meta:
        verbose_name = "تصحيح قيد"
        verbose_name_plural = "تصحيحات القيود"
        ordering: ClassVar = ["registration", "corrected_at", "id"]
        constraints: ClassVar = [
            models.CheckConstraint(
                condition=~Q(reason="") & ~Q(reference=""),
                name="students_correction_on_reference",
            ),
            # A correction changes something: the semester, the kind or the decision.
            models.CheckConstraint(
                condition=~Q(
                    from_semester_no=F("to_semester_no"),
                    from_kind=F("to_kind"),
                    from_academic_decision=F("to_academic_decision"),
                ),
                name="students_correction_changes_something",
            ),
        ]

    def __str__(self) -> str:
        return f"{self.registration} · {self.get_outcome_display()}"


class TuitionCorrection(models.Model):
    """An enrollment's annual tuition corrected for the terms not yet charged (2026-12-10).

    The enrollment keeps the tuition its admission fixed (migration 0018); the
    charges raised after this row take its amounts instead. Charges raised before
    it stay as they are and are corrected by a counter document. The entry
    discount is kept, so the net moves with the base. A correction is never
    changed or removed (migration 0020).
    """

    enrollment = models.ForeignKey(
        Enrollment,
        verbose_name="الالتحاق",
        on_delete=models.PROTECT,
        related_name="tuition_corrections",
    )
    from_base = models.DecimalField(
        "الرسوم قبل التصحيح", max_digits=MONEY_DIGITS, decimal_places=MONEY_PLACES
    )
    from_net = models.DecimalField(
        "الصافي قبل التصحيح", max_digits=MONEY_DIGITS, decimal_places=MONEY_PLACES
    )
    tuition_annual_base = models.DecimalField(
        "الرسوم بعد التصحيح", max_digits=MONEY_DIGITS, decimal_places=MONEY_PLACES
    )
    tuition_annual_net = models.DecimalField(
        "الصافي بعد التصحيح", max_digits=MONEY_DIGITS, decimal_places=MONEY_PLACES
    )
    reason = models.CharField("السبب", max_length=300)
    reference = models.CharField("المرجع", max_length=200, blank=True)
    corrected_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        verbose_name="صحّحه",
        on_delete=models.PROTECT,
        related_name="+",
    )
    corrected_at = models.DateTimeField("وقت التصحيح", default=timezone.now)

    class Meta:
        verbose_name = "تصحيح رسوم دراسية"
        verbose_name_plural = "تصحيحات الرسوم الدراسية"
        ordering: ClassVar = ["enrollment", "id"]
        constraints: ClassVar = [
            models.CheckConstraint(
                condition=~Q(reason=""), name="students_tuition_correction_has_reason"
            ),
            models.CheckConstraint(
                condition=Q(tuition_annual_base__gt=0)
                & Q(tuition_annual_net__gte=0)
                & Q(from_base__gt=0)
                & Q(from_net__gte=0),
                name="students_tuition_correction_amounts",
            ),
            # The entry discount stays: what lies between base and net is the same after.
            models.CheckConstraint(
                condition=Q(
                    tuition_annual_net=F("tuition_annual_base") - F("from_base") + F("from_net")
                ),
                name="students_tuition_correction_keeps_the_discount",
            ),
            models.CheckConstraint(
                condition=~Q(tuition_annual_base=F("from_base")),
                name="students_tuition_correction_changes_the_amount",
            ),
        ]

    def __str__(self) -> str:
        return f"{self.enrollment} · {self.from_base} ← {self.tuition_annual_base}"


class StatusDecision(models.Model):
    """A decision that changes an enrollment's administrative status, and why.

    A voluntary withdrawal (and later a freeze) is requested, then paid for,
    then approved: the request issues a permit, and collecting it approves the
    decision. A withdrawal on death or dropout is recorded on its reference and
    approved at once. A return is approved at once, and so is a graduation, on
    its academic reference and in the last term studied. A financial suspension is
    written when a year is closed, on the close's reference, for a student who owed
    both its terms and paid nothing; the registrar lifts it on a reference of their
    own. A decision is never removed,
    and once approved or cancelled it never changes (migration 0008).
    """

    class Kind(models.TextChoices):
        FREEZE = "freeze", "تجميد"
        UNFREEZE = "unfreeze", "فك التجميد"
        WITHDRAWAL = "withdrawal", "انسحاب"
        RETURN = "return", "عودة بعد الانسحاب"
        GRADUATION = "graduation", "تخرج"
        SUSPENSION = "suspension", "إيقاف مالي"
        UNSUSPEND = "unsuspend", "رفع الإيقاف المالي"
        TRANSFER = "transfer", "تحويل داخلي"
        ACADEMIC_SUSPENSION = "academic_suspension", "تعليق أكاديمي"

    class Cause(models.TextChoices):
        NONE = "", "—"
        VOLUNTARY = "voluntary", "انسحاب اختياري"
        DEATH = "death", "وفاة"
        DROPOUT = "dropout", "انقطاع"

    class State(models.TextChoices):
        AWAITING_PAYMENT = "awaiting_payment", "بانتظار السداد"
        APPROVED = "approved", "معتمد"
        CANCELLED = "cancelled", "ملغى"

    class Timing(models.TextChoices):
        NONE = "", "—"
        BEFORE = "before", "قبل الحد الفاصل"
        AFTER = "after", "بعد الحد الفاصل"

    enrollment = models.ForeignKey(
        Enrollment,
        verbose_name="الالتحاق",
        on_delete=models.PROTECT,
        related_name="status_decisions",
    )
    kind = models.CharField("نوع القرار", max_length=20, choices=Kind.choices)
    cause = models.CharField(
        "سبب الانسحاب", max_length=10, choices=Cause.choices, blank=True, default=Cause.NONE
    )
    state = models.CharField("الحالة", max_length=20, choices=State.choices)
    term = models.ForeignKey(
        "college.Term",
        verbose_name="الفصل",
        on_delete=models.PROTECT,
        related_name="+",
        null=True,
        blank=True,
        help_text="الفصل الذي يُحسب الرسم بحدّه الفاصل.",
    )
    timing = models.CharField(
        "التوقيت", max_length=8, choices=Timing.choices, blank=True, default=Timing.NONE
    )
    reason = models.CharField("السبب", max_length=300)
    reference = models.CharField("المرجع", max_length=200, blank=True)
    requested_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, verbose_name="طلبه", on_delete=models.PROTECT, related_name="+"
    )
    requested_at = models.DateTimeField("وقت الطلب", default=timezone.now)
    approved_at = models.DateTimeField("وقت الاعتماد", null=True, blank=True)
    cancelled_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        verbose_name="ألغاه",
        on_delete=models.PROTECT,
        related_name="+",
        null=True,
        blank=True,
    )
    cancelled_at = models.DateTimeField("وقت الإلغاء", null=True, blank=True)
    cancel_reason = models.CharField("سبب الإلغاء", max_length=300, blank=True)

    class Meta:
        verbose_name = "قرار حالة"
        verbose_name_plural = "قرارات الحالة"
        ordering: ClassVar = ["enrollment", "requested_at", "id"]
        constraints: ClassVar = [
            # One request waits for payment at a time, whatever its kind.
            models.UniqueConstraint(
                fields=["enrollment"],
                condition=Q(state="awaiting_payment"),
                name="students_decision_one_pending_per_enrollment",
            ),
            models.CheckConstraint(condition=~Q(reason=""), name="students_decision_has_reason"),
            # A withdrawal says why; nothing else does.
            models.CheckConstraint(
                condition=Q(kind="withdrawal", cause__in=["voluntary", "death", "dropout"])
                | (~Q(kind="withdrawal") & Q(cause="")),
                name="students_decision_cause_for_withdrawal_only",
            ),
            # Death and dropout are recorded on a reference, without payment.
            models.CheckConstraint(
                condition=~Q(cause__in=["death", "dropout"])
                | (~Q(reference="") & Q(state__in=["approved"])),
                name="students_decision_unpaid_withdrawal_on_reference",
            ),
            # What is paid for is measured against a term's cutoff.
            models.CheckConstraint(
                condition=(
                    Q(cause="voluntary", term__isnull=False, timing__in=["before", "after"])
                    | (~Q(cause="voluntary") & ~Q(kind="freeze") & Q(timing=""))
                    | (Q(kind="freeze") & Q(term__isnull=False, timing__in=["before", "after"]))
                ),
                name="students_decision_paid_kinds_have_term_and_timing",
            ),
            # A graduation is documented on an academic reference, in the term it
            # closes, and approved at once (migration 0009).
            models.CheckConstraint(
                condition=~Q(kind="graduation")
                | (~Q(reference="") & Q(term__isnull=False, state="approved")),
                name="students_decision_graduation_on_reference",
            ),
            # A financial suspension is written by the year's close, on its reference,
            # in the year's last term, and approved at once (migration 0010).
            models.CheckConstraint(
                condition=~Q(kind="suspension")
                | (~Q(reference="") & Q(term__isnull=False, state="approved")),
                name="students_decision_suspension_on_close",
            ),
            # An internal transfer is decided on a reference, in the term it
            # happens, and approved at once (migration 0012).
            models.CheckConstraint(
                condition=~Q(kind="transfer")
                | (~Q(reference="") & Q(term__isnull=False, state="approved")),
                name="students_decision_transfer_on_reference",
            ),
            # An academic suspension that takes back a move between years is
            # decided on the review's reference, in the term it takes back, and
            # approved at once (migration 0016).
            models.CheckConstraint(
                condition=~Q(kind="academic_suspension")
                | (~Q(reference="") & Q(term__isnull=False, state="approved")),
                name="students_decision_academic_suspension_on_reference",
            ),
            # Only what is paid for waits for payment.
            models.CheckConstraint(
                condition=~Q(state="awaiting_payment")
                | Q(kind="freeze")
                | Q(kind="withdrawal", cause="voluntary"),
                name="students_decision_only_paid_kinds_wait",
            ),
            models.CheckConstraint(
                condition=(
                    Q(
                        state="awaiting_payment",
                        approved_at__isnull=True,
                        cancelled_by__isnull=True,
                        cancelled_at__isnull=True,
                        cancel_reason="",
                    )
                    | Q(
                        state="approved",
                        approved_at__isnull=False,
                        cancelled_by__isnull=True,
                        cancelled_at__isnull=True,
                        cancel_reason="",
                    )
                    | (
                        Q(
                            state="cancelled",
                            approved_at__isnull=True,
                            cancelled_by__isnull=False,
                            cancelled_at__isnull=False,
                        )
                        & ~Q(cancel_reason="")
                    )
                ),
                name="students_decision_state_has_its_fields",
            ),
        ]

    def __str__(self) -> str:
        return f"{self.get_kind_display()} · {self.enrollment} · {self.get_state_display()}"


class ExternalExaminee(models.Model):
    """A student who sits a year's exams without studying its terms: an optional annual status.

    For that year the student is registered in none of its terms, so nothing of
    its tuition or registration fee is raised, no batch permit reaches them, and
    no promotion moves them into it. They pay the exam fee alone, on a permit
    of its own. The status ends when the year closes, or earlier on a reason; the
    row stays as the record of that year. It is never removed, and only its end
    is ever written after it (migration 0011).
    """

    enrollment = models.ForeignKey(
        Enrollment,
        verbose_name="الالتحاق",
        on_delete=models.PROTECT,
        related_name="examinee_years",
    )
    year = models.ForeignKey(
        "college.AcademicYear", verbose_name="العام", on_delete=models.PROTECT, related_name="+"
    )
    reason = models.CharField("السبب", max_length=300)
    reference = models.CharField("المرجع", max_length=200)
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, verbose_name="سجّله", on_delete=models.PROTECT, related_name="+"
    )
    created_at = models.DateTimeField("وقت التسجيل", default=timezone.now)
    ends_on = models.DateField(
        "انتهى في", null=True, blank=True, help_text="فارغ ما دامت الصفة قائمة."
    )
    end_reason = models.CharField("سبب الانتهاء", max_length=300, blank=True)
    ended_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        verbose_name="أنهاه",
        on_delete=models.PROTECT,
        related_name="+",
        null=True,
        blank=True,
    )

    class Meta:
        verbose_name = "ممتحن من الخارج"
        verbose_name_plural = "الممتحنون من الخارج"
        ordering: ClassVar = ["enrollment", "year__start_year"]
        constraints: ClassVar = [
            models.UniqueConstraint(
                fields=["enrollment", "year"], name="students_examinee_once_per_year"
            ),
            models.CheckConstraint(
                condition=~Q(reason="") & ~Q(reference=""), name="students_examinee_on_reference"
            ),
            # Ended says when, why and by whom; standing says none of them.
            models.CheckConstraint(
                condition=Q(ends_on__isnull=True, end_reason="", ended_by__isnull=True)
                | (Q(ends_on__isnull=False, ended_by__isnull=False) & ~Q(end_reason="")),
                name="students_examinee_end_has_its_fields",
            ),
        ]

    def __str__(self) -> str:
        return f"ممتحن من الخارج · {self.enrollment} · {self.year}"
