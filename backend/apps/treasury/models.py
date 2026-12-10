"""Money as the college holds it: currencies, the cash box day by day, and the ledger.

The college has one cash box. It is opened for a day with what is counted in
it, takes cash only while open, and is closed with a count compared with what
the ledger says should be there. Every amount that enters or leaves is a row
in the ledger, and a row is never changed.
"""

from datetime import date, datetime, timedelta
from decimal import Decimal
from typing import Any, ClassVar

from django.conf import settings
from django.db import models
from django.db.models import F, Q
from django.db.models.functions import Trim, Upper
from django.utils import timezone

from apps.kernel.money import MONEY_DIGITS, MONEY_PLACES


class Currency(models.Model):
    """A currency the college charges or holds. Rows, not code: adding one needs no release."""

    code = models.CharField("الرمز", max_length=3, unique=True, help_text="مثل SDG أو USD.")
    name = models.CharField("الاسم", max_length=60, unique=True)
    is_base = models.BooleanField(
        "عملة الأساس", default=False, help_text="العملة التي تُقوَّم بها بقية العملات."
    )
    is_active = models.BooleanField("نشطة", default=True)

    class Meta:
        verbose_name = "عملة"
        verbose_name_plural = "العملات"
        ordering: ClassVar = ["-is_base", "code"]
        constraints: ClassVar = [
            models.CheckConstraint(
                condition=models.Q(code=Upper("code")) & models.Q(code__regex=r"^[A-Z]{3}$"),
                name="treasury_currency_code_three_capitals",
            ),
            models.CheckConstraint(
                condition=~models.Q(name=""), name="treasury_currency_name_not_blank"
            ),
            models.UniqueConstraint(
                fields=["is_base"],
                condition=models.Q(is_base=True),
                name="treasury_currency_single_base",
            ),
        ]

    def __str__(self) -> str:
        return self.code

    def save(self, *args: Any, **kwargs: Any) -> None:
        self.code = self.code.strip().upper()
        self.name = self.name.strip()
        super().save(*args, **kwargs)


SESSION_HOURS = 24
"""How long the cash box stays open once opened. After it the session closes on its own."""


class CashSession(models.Model):
    """One opening of the cash box, from its opening count to its closing.

    The box is opened and closed at any time, as often as the work needs (the
    developer's instruction of 2026-12-10). A session left open closes on its
    own `SESSION_HOURS` after it opened, uncounted: `closed_automatically`,
    by no one, and the next opening counts what the box holds against what
    the ledger says it should. `business_date` is the day it was opened; its
    documents carry the day they were written, that day or the one after.
    """

    class Status(models.TextChoices):
        OPEN = "open", "مفتوحة"
        CLOSED = "closed", "مقفلة"

    business_date = models.DateField("يوم الفتح", db_index=True)
    status = models.CharField("الحالة", max_length=6, choices=Status.choices, default=Status.OPEN)
    opened_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, verbose_name="فتحها", on_delete=models.PROTECT, related_name="+"
    )
    opened_at = models.DateTimeField("وقت الفتح", default=timezone.now)
    closed_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        verbose_name="أقفلها",
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="+",
    )
    closed_at = models.DateTimeField("وقت الإقفال", null=True, blank=True)
    closed_automatically = models.BooleanField("أُقفلت تلقائياً", default=False)

    class Meta:
        verbose_name = "جلسة خزينة"
        verbose_name_plural = "جلسات الخزينة"
        ordering: ClassVar = ["-opened_at", "-id"]
        constraints: ClassVar = [
            # One cash box, open once at a time.
            models.UniqueConstraint(
                fields=["status"], condition=Q(status="open"), name="treasury_session_single_open"
            ),
            # Closed by whoever counted it, or on its own by no one.
            models.CheckConstraint(
                condition=Q(
                    status="closed",
                    closed_by__isnull=False,
                    closed_at__isnull=False,
                    closed_automatically=False,
                )
                | Q(
                    status="closed",
                    closed_by__isnull=True,
                    closed_at__isnull=False,
                    closed_automatically=True,
                )
                | Q(
                    status="open",
                    closed_by__isnull=True,
                    closed_at__isnull=True,
                    closed_automatically=False,
                ),
                name="treasury_session_closed_by_someone_or_on_its_own",
            ),
        ]

    def __str__(self) -> str:
        return f"خزينة {self.business_date}"

    @property
    def is_open(self) -> bool:
        return self.status == self.Status.OPEN

    @property
    def closes_on(self) -> date:
        """The last day it holds: the day after it opened."""
        return self.business_date + timedelta(days=1)

    @property
    def closes_at(self) -> datetime:
        """When the session closes on its own if no one closes it before."""
        return self.opened_at + timedelta(hours=SESSION_HOURS)


class CashCount(models.Model):
    """What was counted in the box in one currency, at opening or at closing.

    `expected` is what should have been there: at opening the last closing
    count, at closing the opening count with the day's cash in and out.
    """

    class Kind(models.TextChoices):
        OPENING = "opening", "فتح"
        CLOSING = "closing", "إقفال"

    session = models.ForeignKey(
        CashSession, verbose_name="الجلسة", on_delete=models.PROTECT, related_name="counts"
    )
    currency = models.ForeignKey(
        Currency, verbose_name="العملة", to_field="code", on_delete=models.PROTECT, related_name="+"
    )
    kind = models.CharField("الجرد", max_length=8, choices=Kind.choices)
    counted = models.DecimalField("المعدود", max_digits=MONEY_DIGITS, decimal_places=MONEY_PLACES)
    expected = models.DecimalField("المتوقع", max_digits=MONEY_DIGITS, decimal_places=MONEY_PLACES)
    difference = models.DecimalField("الفرق", max_digits=MONEY_DIGITS, decimal_places=MONEY_PLACES)
    explanation = models.TextField("تفسير الفرق", blank=True)

    class Meta:
        verbose_name = "جرد خزينة"
        verbose_name_plural = "جرد الخزينة"
        ordering: ClassVar = ["session_id", "kind", "currency_id"]
        constraints: ClassVar = [
            models.UniqueConstraint(
                fields=["session", "currency", "kind"], name="treasury_count_once_per_currency"
            ),
            models.CheckConstraint(
                condition=Q(counted__gte=0), name="treasury_count_counted_not_negative"
            ),
            models.CheckConstraint(
                condition=Q(difference=F("counted") - F("expected")),
                name="treasury_count_difference_is_counted_less_expected",
            ),
            # A difference is kept with what explains it.
            models.CheckConstraint(
                condition=Q(difference=0) | ~Q(explanation=""),
                name="treasury_count_difference_explained",
            ),
        ]

    def __str__(self) -> str:
        return f"{self.session} · {self.get_kind_display()} · {self.counted} {self.currency_id}"


class BankAccount(models.Model):
    """An account of the college at a bank, in one currency.

    Its balance is the sum of its rows in the ledger, the opening balance among
    them, and is shown as «رصيد حركات النظام»: salaries are paid outside the
    system, so the bank's own balance may differ.
    """

    bank_name = models.CharField("البنك", max_length=120)
    account_name = models.CharField("اسم الحساب", max_length=160)
    account_no = models.CharField("رقم الحساب", max_length=40)
    currency = models.ForeignKey(
        Currency, verbose_name="العملة", to_field="code", on_delete=models.PROTECT, related_name="+"
    )
    is_active = models.BooleanField("نشط", default=True)
    opening_date = models.DateField("تاريخ الرصيد الافتتاحي")
    opening_reference = models.CharField(
        "مستند الرصيد الافتتاحي",
        max_length=120,
        blank=True,
        help_text="كشف البنك أو المستند الذي أُخذ منه الرصيد الافتتاحي.",
    )
    opened_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, verbose_name="أضافه", on_delete=models.PROTECT, related_name="+"
    )
    opened_at = models.DateTimeField("وقت الإضافة", default=timezone.now)

    class Meta:
        verbose_name = "حساب بنكي"
        verbose_name_plural = "الحسابات البنكية"
        ordering: ClassVar = ["bank_name", "account_name", "id"]
        constraints: ClassVar = [
            models.UniqueConstraint(
                fields=["bank_name", "account_no"], name="treasury_bank_account_once_per_bank"
            ),
            models.CheckConstraint(
                condition=~Q(bank_name="") & ~Q(account_name="") & ~Q(account_no=""),
                name="treasury_bank_account_named",
            ),
        ]

    def __str__(self) -> str:
        return f"{self.bank_name} · {self.account_name} ({self.currency_id})"

    @property
    def label(self) -> str:
        """How the account is named wherever money is shown moving in or out of it."""
        return str(self)


class DocumentKind(models.Model):
    """A kind of document that moves the college's money: the ledger takes rows for no other.

    A row, not code: a new kind of document comes with the migration that brings its table.
    The code is the model's label, as `MoneyMovement.document_type` writes it.
    """

    code = models.CharField("الرمز", max_length=60, primary_key=True)

    class Meta:
        verbose_name = "نوع مستند مالي"
        verbose_name_plural = "أنواع المستندات المالية"
        ordering: ClassVar = ["code"]

    def __str__(self) -> str:
        return self.code


class MoneyMovement(models.Model):
    """One amount entering or leaving an account of the college. The ledger: added to, never edited.

    An account is the cash box or one bank account. The balance of an account is the sum
    of its rows. No balance is stored anywhere.
    """

    class Account(models.TextChoices):
        CASH = "cash", "الخزينة"
        BANK = "bank", "بنك"

    class Direction(models.TextChoices):
        IN = "in", "دخول"
        OUT = "out", "خروج"

    document_type = models.CharField(
        "نوع المستند",
        max_length=60,
        help_text="المستند الذي نشأت عنه الحركة، مثل payments.receipt.",
    )
    document_id = models.PositiveBigIntegerField("معرّف المستند")
    account_kind = models.CharField("الحساب", max_length=8, choices=Account.choices)
    currency = models.ForeignKey(
        Currency, verbose_name="العملة", to_field="code", on_delete=models.PROTECT, related_name="+"
    )
    direction = models.CharField("الاتجاه", max_length=3, choices=Direction.choices)
    amount = models.DecimalField("المبلغ", max_digits=MONEY_DIGITS, decimal_places=MONEY_PLACES)
    bank_account = models.ForeignKey(
        BankAccount,
        verbose_name="الحساب البنكي",
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="movements",
    )
    business_date = models.DateField("يوم العمل")
    session = models.ForeignKey(
        CashSession,
        verbose_name="جلسة الخزينة",
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="movements",
    )
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, verbose_name="سجّلها", on_delete=models.PROTECT, related_name="+"
    )
    created_at = models.DateTimeField("وقت التسجيل", default=timezone.now)

    class Meta:
        verbose_name = "حركة أموال"
        verbose_name_plural = "دفتر حركة الأموال"
        ordering: ClassVar = ["-id"]
        constraints: ClassVar = [
            models.CheckConstraint(
                condition=Q(amount__gt=0), name="treasury_movement_amount_positive"
            ),
            models.CheckConstraint(
                condition=Q(direction__in=["in", "out"]), name="treasury_movement_in_or_out"
            ),
            # Cash moves only through a session of the box.
            models.CheckConstraint(
                condition=~Q(account_kind="cash") | Q(session__isnull=False),
                name="treasury_movement_cash_has_a_session",
            ),
            # A bank movement names its account and has no cash session; cash names no account.
            models.CheckConstraint(
                condition=Q(account_kind="cash", bank_account__isnull=True)
                | Q(account_kind="bank", bank_account__isnull=False, session__isnull=True),
                name="treasury_movement_bank_names_its_account",
            ),
            models.CheckConstraint(
                condition=~Q(document_type=""), name="treasury_movement_names_its_document"
            ),
            # What an account opened with is one row into that account. The row is the only
            # record of the opening balance, so a second one would be a second balance.
            models.UniqueConstraint(
                fields=["document_id"],
                condition=Q(document_type="treasury.bankaccount"),
                name="treasury_movement_one_opening_per_account",
            ),
            models.CheckConstraint(
                condition=~Q(document_type="treasury.bankaccount")
                | Q(account_kind="bank", direction="in", bank_account=F("document_id")),
                name="treasury_movement_opening_into_its_account",
            ),
        ]
        indexes: ClassVar = [
            models.Index(
                fields=["document_type", "document_id"], name="treasury_movement_document"
            ),
        ]

    def __str__(self) -> str:
        return f"{self.get_direction_display()} {self.amount} {self.currency_id}"


RATE_DIGITS = 18
RATE_PLACES = 6


class ExchangeRate(models.Model):
    """What one unit of a currency is worth in the base currency, from a moment on.

    The finance manager approves a rate; it holds until the next one for that
    currency. A rate row is never changed or removed, so a document that names
    the rate it used reads the same worth for ever.
    """

    currency = models.ForeignKey(
        Currency, verbose_name="العملة", to_field="code", on_delete=models.PROTECT, related_name="+"
    )
    rate = models.DecimalField(
        "السعر",
        max_digits=RATE_DIGITS,
        decimal_places=RATE_PLACES,
        help_text="قيمة وحدة واحدة من العملة بعملة الأساس.",
    )
    effective_at = models.DateTimeField("نافذ من", default=timezone.now)
    set_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, verbose_name="اعتمده", on_delete=models.PROTECT, related_name="+"
    )
    note = models.TextField("ملاحظة", blank=True)

    class Meta:
        verbose_name = "سعر معتمد"
        verbose_name_plural = "الأسعار المعتمدة"
        ordering: ClassVar = ["currency_id", "-effective_at", "-id"]
        constraints: ClassVar = [
            models.CheckConstraint(condition=Q(rate__gt=0), name="treasury_rate_positive"),
            models.UniqueConstraint(
                fields=["currency", "effective_at"], name="treasury_rate_one_per_moment"
            ),
        ]
        indexes: ClassVar = [
            models.Index(fields=["currency", "-effective_at"], name="treasury_rate_latest"),
        ]

    def __str__(self) -> str:
        return f"{self.currency_id} = {self.rate} من {self.effective_at:%Y-%m-%d %H:%M}"


# How many days after the deposit the bank may enter it. A deposit made at the end
# of the day is entered the next working day; a holiday or a weekend adds a few.
BANK_DATE_LAG_DAYS = 14


class Transfer(models.Model):
    """Money moved between two accounts of the college: neither collected nor spent.

    Its two rows in the ledger, out of one account and into the other, name it
    and are written in the same transaction. A deposit takes cash from the box
    into a bank account of the same currency, out of the day's session and into
    the account on the day the bank enters it. A transfer between two bank
    accounts leaves one today and enters the other on the bank's day; across
    currencies it keeps the rate in force and what actually arrived. What the
    bank charged for it is a fee of its own, out of the account that bore it.
    """

    class Kind(models.TextChoices):
        DEPOSIT = "deposit", "إيداع في البنك"
        BETWEEN = "between", "تحويل بين حسابين"

    kind = models.CharField("النوع", max_length=10, choices=Kind.choices)
    from_account = models.ForeignKey(
        BankAccount,
        verbose_name="الحساب المحوِّل",
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="transfers_out",
    )
    session = models.ForeignKey(
        CashSession,
        verbose_name="جلسة الخزينة",
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="transfers",
    )
    business_date = models.DateField("يوم العمل")
    to_account = models.ForeignKey(
        BankAccount,
        verbose_name="الحساب المستلم",
        on_delete=models.PROTECT,
        related_name="transfers_in",
    )
    currency = models.ForeignKey(
        Currency, verbose_name="العملة", to_field="code", on_delete=models.PROTECT, related_name="+"
    )
    amount = models.DecimalField("المبلغ", max_digits=MONEY_DIGITS, decimal_places=MONEY_PLACES)
    received_amount = models.DecimalField(
        "المبلغ المستلم",
        max_digits=MONEY_DIGITS,
        decimal_places=MONEY_PLACES,
        null=True,
        blank=True,
        help_text="ما دخل الحساب المستلم بعملته، في التحويل بين حسابين.",
    )
    rate = models.ForeignKey(
        "ExchangeRate",
        verbose_name="السعر المعتمد",
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="+",
        help_text="السعر النافذ وقت التحويل بين عملتين.",
    )
    reference = models.CharField("المرجع", max_length=60, help_text="رقم إشعار البنك.")
    bank_date = models.DateField(
        "تاريخ القيد البنكي", help_text="اليوم الذي يقيد فيه البنك المبلغ في الحساب."
    )
    note = models.TextField("ملاحظة", blank=True)
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, verbose_name="سجّله", on_delete=models.PROTECT, related_name="+"
    )
    created_at = models.DateTimeField("وقت التسجيل", default=timezone.now)

    class Meta:
        verbose_name = "تحويل بين حسابات الكلية"
        verbose_name_plural = "التحويلات بين حسابات الكلية"
        ordering: ClassVar = ["-created_at", "-id"]
        constraints: ClassVar = [
            models.CheckConstraint(
                condition=Q(kind__in=["deposit", "between"]), name="treasury_transfer_kind_known"
            ),
            # A deposit comes out of the box: no account sends it, and what arrives is what left.
            models.CheckConstraint(
                condition=~Q(kind="deposit")
                | Q(from_account__isnull=True, received_amount__isnull=True, rate__isnull=True),
                name="treasury_deposit_from_the_box_only",
            ),
            # Between two bank accounts: no session, two different accounts, and what arrived.
            models.CheckConstraint(
                condition=~Q(kind="between")
                | (
                    Q(
                        session__isnull=True,
                        from_account__isnull=False,
                        received_amount__isnull=False,
                        received_amount__gt=0,
                    )
                    & ~Q(from_account=F("to_account"))
                ),
                name="treasury_between_two_accounts",
            ),
            models.CheckConstraint(
                condition=Q(amount__gt=0), name="treasury_transfer_amount_positive"
            ),
            models.CheckConstraint(
                condition=~Q(reference=""), name="treasury_transfer_names_its_reference"
            ),
            models.CheckConstraint(
                condition=~Q(kind="deposit") | Q(session__isnull=False),
                name="treasury_deposit_leaves_a_session",
            ),
            models.CheckConstraint(
                condition=Q(bank_date__gte=F("business_date"))
                & Q(bank_date__lte=F("business_date") + timedelta(days=BANK_DATE_LAG_DAYS)),
                name="treasury_transfer_bank_date_near",
            ),
            models.UniqueConstraint(
                fields=["to_account", "reference"],
                name="treasury_transfer_reference_once_per_account",
            ),
        ]

    def __str__(self) -> str:
        return f"{self.get_kind_display()} {self.amount} {self.currency_id} · {self.reference}"

    @property
    def pending_reconciliation(self) -> bool:
        """The bank enters it on another day than it left, so the two are matched later:
        until the receiving account is reconciled through the day it entered.

        A reading that lists transfers annotates `reconciled`, so this asks the
        database only for a transfer read on its own.
        """
        if self.bank_date == self.business_date:
            return False
        reconciled = getattr(self, "reconciled", None)
        if reconciled is None:
            reconciled = BankReconciliation.objects.filter(
                bank_account_id=self.to_account_id, statement_date__gte=self.bank_date
            ).exists()
        return not reconciled

    @property
    def received(self) -> Decimal:
        """What entered the receiving account, in its currency."""
        return self.amount if self.received_amount is None else self.received_amount


class BankFee(models.Model):
    """What a bank charged for a transfer, out of the account that bore it.

    A line of its own, so the transfer neither grows nor shrinks: what left one
    account and what arrived in the other stay as the banks wrote them. Its one
    row in the ledger leaves the account on the day that account moved: the day
    of the transfer for the sending account, the bank's day for the receiving one.
    """

    transfer = models.ForeignKey(
        Transfer, verbose_name="التحويل", on_delete=models.PROTECT, related_name="fees"
    )
    bank_account = models.ForeignKey(
        BankAccount,
        verbose_name="الحساب الذي تحملها",
        on_delete=models.PROTECT,
        related_name="fees",
    )
    currency = models.ForeignKey(
        Currency, verbose_name="العملة", to_field="code", on_delete=models.PROTECT, related_name="+"
    )
    amount = models.DecimalField("المبلغ", max_digits=MONEY_DIGITS, decimal_places=MONEY_PLACES)
    business_date = models.DateField("يوم الخصم")
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, verbose_name="سجّلها", on_delete=models.PROTECT, related_name="+"
    )
    created_at = models.DateTimeField("وقت التسجيل", default=timezone.now)

    class Meta:
        verbose_name = "عمولة بنكية"
        verbose_name_plural = "العمولات البنكية"
        ordering: ClassVar = ["id"]
        constraints: ClassVar = [
            models.CheckConstraint(condition=Q(amount__gt=0), name="treasury_fee_amount_positive"),
            models.UniqueConstraint(
                fields=["transfer", "bank_account"], name="treasury_fee_once_per_side"
            ),
        ]

    def __str__(self) -> str:
        return f"عمولة {self.amount} {self.currency_id} · {self.transfer_id}"


class BankReconciliation(models.Model):
    """The balance the bank's own statement shows for an account at the end of a day,
    beside what the ledger says it held then.

    The finance manager writes it from the bank's statement; the ledger's balance
    and the difference are taken when it is written, and a difference is
    explained, since salaries paid outside the system leave the bank lower. A day
    once reconciled is closed: no row of the account is dated on or before it.
    Never changed or removed.
    """

    bank_account = models.ForeignKey(
        BankAccount,
        verbose_name="الحساب البنكي",
        on_delete=models.PROTECT,
        related_name="reconciliations",
    )
    statement_date = models.DateField("يوم الكشف", help_text="آخر يوم في كشف البنك.")
    bank_balance = models.DecimalField(
        "رصيد البنك",
        max_digits=MONEY_DIGITS,
        decimal_places=MONEY_PLACES,
        help_text="كما في كشف البنك في آخر ذلك اليوم.",
    )
    ledger_balance = models.DecimalField(
        "رصيد حركات النظام",
        max_digits=MONEY_DIGITS,
        decimal_places=MONEY_PLACES,
        help_text="حركات الحساب في الدفتر حتى ذلك اليوم.",
    )
    difference = models.DecimalField(
        "الفرق",
        max_digits=MONEY_DIGITS,
        decimal_places=MONEY_PLACES,
        help_text="رصيد البنك ناقص رصيد حركات النظام.",
    )
    reference = models.CharField("مرجع الكشف", max_length=60, help_text="رقم كشف البنك أو تاريخه.")
    explanation = models.TextField("تفسير الفرق", blank=True)
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, verbose_name="سجّلها", on_delete=models.PROTECT, related_name="+"
    )
    created_at = models.DateTimeField("وقت التسجيل", default=timezone.now)

    class Meta:
        verbose_name = "مطابقة حساب بنكي"
        verbose_name_plural = "مطابقات الحسابات البنكية"
        ordering: ClassVar = ["-statement_date", "-id"]
        constraints: ClassVar = [
            models.UniqueConstraint(
                fields=["bank_account", "statement_date"],
                name="treasury_reconciliation_once_a_day",
            ),
            models.CheckConstraint(
                condition=Q(bank_balance__gte=0),
                name="treasury_reconciliation_balance_not_negative",
            ),
            models.CheckConstraint(
                condition=Q(difference=F("bank_balance") - F("ledger_balance")),
                name="treasury_reconciliation_difference_adds_up",
            ),
            models.CheckConstraint(
                condition=~Q(reference=""), name="treasury_reconciliation_names_its_statement"
            ),
            models.CheckConstraint(
                condition=Q(difference=0) | ~Q(explanation=""),
                name="treasury_reconciliation_difference_explained",
            ),
        ]

    def __str__(self) -> str:
        return f"مطابقة {self.bank_account} · {self.statement_date}"


class BankWithdrawal(models.Model):
    """Cash drawn from a bank account of the college into the day's box.

    Neither collected nor spent: what leaves the account is what enters the box,
    in the account's currency. It is written when the cash is received, so both
    rows fall on the box's day. It names the bank's reference for the withdrawal
    and the reference of the dean's paper approval for it. Never changed or removed.
    """

    from_account = models.ForeignKey(
        BankAccount,
        verbose_name="الحساب المسحوب منه",
        on_delete=models.PROTECT,
        related_name="withdrawals",
    )
    session = models.ForeignKey(
        CashSession,
        verbose_name="جلسة الخزينة",
        on_delete=models.PROTECT,
        related_name="withdrawals",
    )
    business_date = models.DateField("يوم العمل")
    currency = models.ForeignKey(
        Currency, verbose_name="العملة", to_field="code", on_delete=models.PROTECT, related_name="+"
    )
    amount = models.DecimalField("المبلغ", max_digits=MONEY_DIGITS, decimal_places=MONEY_PLACES)
    reference = models.CharField(
        "مرجع البنك", max_length=60, help_text="رقم الشيك أو إشعار السحب من البنك."
    )
    approval_reference = models.CharField(
        "مرجع التصديق", max_length=120, help_text="كما على ورقة التصديق التي وقّعها العميد."
    )
    note = models.CharField("ملاحظة", max_length=500, blank=True)
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, verbose_name="سجّله", on_delete=models.PROTECT, related_name="+"
    )
    created_at = models.DateTimeField("وقت التسجيل", default=timezone.now)

    class Meta:
        verbose_name = "سحب من البنك إلى الخزينة"
        verbose_name_plural = "السحوبات من البنك إلى الخزينة"
        ordering: ClassVar = ["-created_at", "-id"]
        constraints: ClassVar = [
            models.CheckConstraint(
                condition=Q(amount__gt=0), name="treasury_withdrawal_amount_positive"
            ),
            models.CheckConstraint(
                condition=~Q(reference="") & Q(reference=Trim("reference")),
                name="treasury_withdrawal_names_its_reference",
            ),
            models.CheckConstraint(
                condition=~Q(approval_reference="")
                & Q(approval_reference=Trim("approval_reference")),
                name="treasury_withdrawal_approved",
            ),
            models.CheckConstraint(
                condition=Q(note=Trim("note")), name="treasury_withdrawal_note_trimmed"
            ),
            models.UniqueConstraint(
                fields=["from_account", "reference"],
                name="treasury_withdrawal_reference_once_per_account",
            ),
        ]

    def __str__(self) -> str:
        return f"سحب {self.amount} {self.currency_id} · {self.reference}"
