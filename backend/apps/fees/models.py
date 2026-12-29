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
    relief = models.DecimalField(
        "الإعفاء",
        max_digits=MONEY_DIGITS,
        decimal_places=MONEY_PLACES,
        default=0,
        db_default=0,
        help_text="ما رُفع عن البند بقرار، كتجميد أو إلغاء طلب. لا يُحذف البند.",
    )
    net = models.DecimalField("المستحق", max_digits=MONEY_DIGITS, decimal_places=MONEY_PLACES)
    paid = models.DecimalField(
        "المسدَّد",
        max_digits=MONEY_DIGITS,
        decimal_places=MONEY_PLACES,
        default=0,
        help_text=("مجموع ما خُصِّص لهذا البند، ناقصاً ما نُقل منه، وزائداً ما خُصم له من الرصيد."),
    )
    origin = models.CharField(
        "المصدر", max_length=10, choices=Origin.choices, default=Origin.REGULAR
    )
    opening = models.ForeignKey(
        "fees.OpeningBalance",
        verbose_name="الرصيد الافتتاحي",
        on_delete=models.PROTECT,
        related_name="charges",
        null=True,
        blank=True,
        help_text="للبند الذي جاء رصيداً افتتاحياً وحده: المستند الذي أدخله.",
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
            # An external examinee pays a term's exam fee once (migration 0006).
            models.UniqueConstraint(
                fields=["enrollment", "term"],
                condition=Q(fee_type="exam"),
                name="fees_charge_one_exam_fee_per_term",
            ),
            models.CheckConstraint(
                condition=Q(original__gt=0)
                & Q(discount__gte=0)
                & Q(relief__gte=0)
                & Q(net__gte=0)
                & Q(net=F("original") - F("discount") - F("relief")),
                name="fees_charge_net_is_original_less_discount_and_relief",
            ),
            # Relief reaches tuition (a freeze), the withdrawal fee (a request
            # cancelled before it was paid), and on an internal transfer the
            # registration share too, owed instead in the new program (migration 0009).
            models.CheckConstraint(
                condition=Q(relief=0) | Q(fee_type__in=["registration", "tuition", "withdrawal"]),
                name="fees_charge_relief_on_shares_or_withdrawal",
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
            # An opening charge names the opening balance that brought it, and only it does
            # (migration 0015).
            models.CheckConstraint(
                condition=Q(origin="opening", opening__isnull=False)
                | (~Q(origin="opening") & Q(opening__isnull=True)),
                name="fees_charge_opening_names_its_balance",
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


class ChargeRelief(models.Model):
    """What a status decision lifts off one charge, so it is no longer owed.

    The charge stays on record and carries in `relief` what its reliefs lift
    together; the database keeps the two equal (migration 0005). Relief never
    goes below what was paid: what was paid stays the college's. A relief is
    never changed or removed.

    A charge may be relieved more than once, each time by another decision: a
    freeze lifts what nobody paid of a share, and a transfer after the student
    is back moves what was paid of it and lifts the rest (review finding F-046).
    """

    class Reason(models.TextChoices):
        FREEZE = "freeze", "تجميد: لا يُطالب بها"
        REQUEST_CANCELLED = "request_cancelled", "أُلغي الطلب قبل السداد"
        TRANSFER = "transfer", "تحويل داخلي: يُستحق في البرنامج الجديد"
        ACADEMIC_SUSPENSION = "academic_suspension", "تعليق أكاديمي: أُلغي قيد العام"

    charge = models.ForeignKey(
        Charge, verbose_name="البند", on_delete=models.PROTECT, related_name="relief_records"
    )
    amount = models.DecimalField("المبلغ", max_digits=MONEY_DIGITS, decimal_places=MONEY_PLACES)
    reason = models.CharField("السبب", max_length=20, choices=Reason.choices)
    decision = models.ForeignKey(
        "students.StatusDecision",
        verbose_name="القرار",
        on_delete=models.PROTECT,
        related_name="reliefs",
    )
    decided_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        verbose_name="قرّره",
        on_delete=models.PROTECT,
        related_name="+",
    )
    decided_at = models.DateTimeField("وقت القرار", default=timezone.now)

    class Meta:
        verbose_name = "إعفاء بند"
        verbose_name_plural = "إعفاءات البنود"
        constraints: ClassVar = [
            models.CheckConstraint(condition=Q(amount__gt=0), name="fees_relief_amount_positive"),
            models.UniqueConstraint(
                fields=["charge", "decision"], name="fees_relief_once_per_charge_and_decision"
            ),
        ]

    def __str__(self) -> str:
        return f"{self.get_reason_display()} · {self.charge}"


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


class OpeningBalance(models.Model):
    """What an enrollment owed, had paid and held in credit when the college began on the system.

    The document of a student's opening figures, read from the start-up template
    and approved by the registry and finance. Its charges carry the origin
    «رصيد افتتاحي». What was paid on them before the system comes in as credit
    this document names and goes out to them at once, so every paid amount is
    traced to a document, as a receipt's allocation is. Credit the student held
    comes in the same way and stays. One per enrollment; never changed or removed
    (migration 0015).
    """

    enrollment = models.OneToOneField(
        "students.Enrollment",
        verbose_name="الالتحاق",
        on_delete=models.PROTECT,
        related_name="opening_balance",
    )
    reference = models.CharField(
        "مستند المصدر", max_length=200, help_text="السجل الذي أُخذت منه الأرقام، كما في القالب."
    )
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        verbose_name="أدخله",
        on_delete=models.PROTECT,
        related_name="+",
    )
    created_at = models.DateTimeField("وقت الإدخال", default=timezone.now)

    class Meta:
        verbose_name = "رصيد افتتاحي"
        verbose_name_plural = "الأرصدة الافتتاحية"
        constraints: ClassVar = [
            models.CheckConstraint(
                condition=~Q(reference=""), name="fees_opening_balance_has_reference"
            ),
        ]

    def __str__(self) -> str:
        return f"رصيد افتتاحي · {self.enrollment}"


class CreditEntry(models.Model):
    """One movement of an enrollment's credit: money it has paid and no charge holds.

    The balance is the sum of the rows, never a stored figure, and never below
    zero (migration 0007). Paid money moved off a charge comes in as a positive
    row, which the paid-move document that brought it names (payments, migration
    0004); so does a bank transfer larger than its permit, which the receipt
    names (payments, migration 0007). Credit spent on a charge goes out as a
    negative row that names the charge, and adds to what the charge has paid. A
    row is never changed or removed.
    """

    class Source(models.TextChoices):
        PAID_MOVE = "paid_move", "نقل المدفوع"
        OVERPAID = "overpaid", "زيادة تحويل بنكي"
        EMERGENCY = "emergency", "إيصال طوارئ قيد المراجعة"
        APPLIED = "applied", "خُصم من بند"
        OPENING = "opening", "رصيد افتتاحي"

    enrollment = models.ForeignKey(
        "students.Enrollment",
        verbose_name="الالتحاق",
        on_delete=models.PROTECT,
        related_name="credit_entries",
    )
    currency = models.ForeignKey(
        "treasury.Currency",
        verbose_name="العملة",
        to_field="code",
        on_delete=models.PROTECT,
        related_name="+",
    )
    amount = models.DecimalField(
        "المبلغ",
        max_digits=MONEY_DIGITS,
        decimal_places=MONEY_PLACES,
        help_text="موجب لما يدخل الرصيد، وسالب لما يُخصم منه.",
    )
    source = models.CharField("المصدر", max_length=12, choices=Source.choices)
    charge = models.ForeignKey(
        Charge,
        verbose_name="البند",
        on_delete=models.PROTECT,
        related_name="credit_applied",
        null=True,
        blank=True,
        help_text="البند الذي خُصم الرصيد له، للخصم وحده.",
    )
    opening = models.ForeignKey(
        OpeningBalance,
        verbose_name="الرصيد الافتتاحي",
        on_delete=models.PROTECT,
        related_name="credit_entries",
        null=True,
        blank=True,
        help_text="للرصيد الذي دخل من رصيد افتتاحي وحده.",
    )
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        verbose_name="أنشأه",
        on_delete=models.PROTECT,
        related_name="+",
    )
    created_at = models.DateTimeField("وقت الإنشاء", default=timezone.now)

    class Meta:
        verbose_name = "حركة رصيد"
        verbose_name_plural = "حركات رصيد الطلاب"
        ordering: ClassVar = ["id"]
        constraints: ClassVar = [
            # Money comes in from a paid move, a receipt, a paper receipt posted later or an
            # opening balance, and goes out to one named charge.
            models.CheckConstraint(
                condition=(
                    Q(
                        source__in=["paid_move", "overpaid", "emergency", "opening"],
                        amount__gt=0,
                        charge__isnull=True,
                    )
                    | Q(source="applied", amount__lt=0, charge__isnull=False)
                ),
                name="fees_credit_in_from_a_document_out_to_a_charge",
            ),
            models.CheckConstraint(
                condition=Q(source="opening", opening__isnull=False)
                | (~Q(source="opening") & Q(opening__isnull=True)),
                name="fees_credit_opening_names_its_balance",
            ),
            models.CheckConstraint(
                condition=Q(currency__in=CHARGING_CURRENCIES),
                name="fees_credit_charging_currency",
            ),
            # An opening balance brings its credit in one row: a second would be the same
            # document's money a second time.
            models.UniqueConstraint(
                fields=["opening"],
                condition=Q(source="opening"),
                name="fees_credit_once_per_opening_balance",
            ),
        ]

    def __str__(self) -> str:
        return f"{self.get_source_display()} · {self.amount} {self.currency_id}"


class CreditRelease(models.Model):
    """Credit held for review made the student's to spend, by a decision on its paper.

    What a paper receipt could not put on its permit is the student's credit and
    counts in the balance, but it is held: the plan, section 3, has credit under
    review spent once it is decided. This row is that decision reaching the credit
    row it names. It is written once by the decision on the paper (payments), which
    names it, and is never changed or removed (migration 0021).
    """

    entry = models.OneToOneField(
        CreditEntry,
        verbose_name="حركة الرصيد",
        on_delete=models.PROTECT,
        related_name="release",
        help_text="رصيد دخل من إيصال طوارئ وكان قيد المراجعة.",
    )
    released_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        verbose_name="أجازه",
        on_delete=models.PROTECT,
        related_name="+",
    )
    released_at = models.DateTimeField("وقت الإجازة", default=timezone.now)

    class Meta:
        verbose_name = "إجازة رصيد"
        verbose_name_plural = "إجازات أرصدة الطلاب"
        ordering: ClassVar = ["id"]

    def __str__(self) -> str:
        return f"إجازة {self.entry}"
