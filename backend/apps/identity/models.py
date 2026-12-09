"""Staff accounts.

The custom user model is fixed before the first migration because changing
AUTH_USER_MODEL later is costly. Roles, assignments and delegations build on it.
"""

import uuid
from typing import Any, ClassVar

from django.conf import settings
from django.contrib.auth.base_user import AbstractBaseUser, BaseUserManager
from django.contrib.auth.models import PermissionsMixin
from django.db import models
from django.db.models.functions import Lower
from django.utils import timezone


class UserManager(BaseUserManager["User"]):
    use_in_migrations = True

    def _create(self, email: str, full_name: str, password: str | None, **extra: Any) -> "User":
        if not email:
            raise ValueError("An email address is required.")
        if not full_name or not full_name.strip():
            raise ValueError("The full name is required; it is printed on receipts.")
        user = self.model(
            email=self.normalize_email(email).lower(),
            full_name=full_name.strip(),
            **extra,
        )
        user.set_password(password)
        user.full_clean(exclude=["password"])
        user.save(using=self._db)
        return user

    def create_user(
        self, email: str, full_name: str, password: str | None = None, **extra: Any
    ) -> "User":
        extra.setdefault("is_staff", False)
        extra.setdefault("is_superuser", False)
        return self._create(email, full_name, password, **extra)

    def create_superuser(
        self, email: str, full_name: str, password: str | None = None, **extra: Any
    ) -> "User":
        extra["is_staff"] = True
        extra["is_superuser"] = True
        return self._create(email, full_name, password, **extra)


class User(AbstractBaseUser, PermissionsMixin):
    class Theme(models.TextChoices):
        SYSTEM = "system", "حسب الجهاز"
        LIGHT = "light", "فاتح"
        DARK = "dark", "داكن"
        WARM = "warm", "دافئ"

    email = models.EmailField("البريد الإلكتروني", unique=True)
    full_name = models.CharField("الاسم الكامل", max_length=150)
    is_active = models.BooleanField("نشط", default=True)
    is_staff = models.BooleanField("دخول لوحة الإدارة التقنية", default=False)
    ui_theme = models.CharField(
        "وضع الواجهة", max_length=10, choices=Theme.choices, default=Theme.SYSTEM
    )
    date_joined = models.DateTimeField("تاريخ الإنشاء", default=timezone.now)

    objects: ClassVar[UserManager] = UserManager()

    USERNAME_FIELD = "email"
    REQUIRED_FIELDS: ClassVar[list[str]] = ["full_name"]

    class Meta:
        verbose_name = "مستخدم"
        verbose_name_plural = "المستخدمون"
        constraints: ClassVar = [
            models.CheckConstraint(
                condition=~models.Q(full_name=""), name="identity_user_full_name_not_blank"
            ),
            # The unique index on email is case-sensitive, so the stored form is always lowercase.
            models.CheckConstraint(
                condition=models.Q(email=Lower("email")), name="identity_user_email_lowercase"
            ),
        ]

    def __str__(self) -> str:
        return self.full_name

    def get_full_name(self) -> str:
        return self.full_name

    def get_short_name(self) -> str:
        return self.full_name


class RotatedRefreshToken(models.Model):
    """A refresh token that was just exchanged for a new one.

    If the response carrying the new token never reaches the browser, the old
    token is all it has. For a short grace period the old token is accepted
    once more, so a dropped connection does not sign the employee out.
    """

    jti = models.CharField("معرّف الرمز", max_length=64, unique=True)
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL, verbose_name="الموظف", on_delete=models.CASCADE, related_name="+"
    )
    rotated_at = models.DateTimeField("وقت الاستبدال", default=timezone.now)

    class Meta:
        verbose_name = "رمز تجديد مستبدَل"
        verbose_name_plural = "رموز التجديد المستبدَلة"
        indexes: ClassVar = [
            models.Index(fields=["rotated_at"], name="identity_rotated_at_idx"),
        ]

    def __str__(self) -> str:
        return self.jti


class LoginAttempt(models.Model):
    """Every sign-in attempt, kept to lock an address out after repeated failures."""

    email = models.CharField("البريد المُدخل", max_length=254)
    succeeded = models.BooleanField("نجحت")
    ip_address = models.GenericIPAddressField("عنوان الشبكة", null=True, blank=True)
    at = models.DateTimeField("الوقت", default=timezone.now)

    class Meta:
        verbose_name = "محاولة دخول"
        verbose_name_plural = "محاولات الدخول"
        indexes: ClassVar = [
            models.Index(fields=["email", "at"], name="identity_login_email_at_idx")
        ]

    def __str__(self) -> str:
        return f"{self.email} · {'نجحت' if self.succeeded else 'فشلت'}"


class RecoveryCode(models.Model):
    """A one-time code that stands in for the authenticator app when the phone is lost.

    Only a hash is stored. The codes are shown once, when the second factor is set up.
    """

    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        verbose_name="الموظف",
        on_delete=models.CASCADE,
        related_name="recovery_codes",
    )
    code_hash = models.CharField("بصمة الرمز", max_length=64, unique=True)
    used_at = models.DateTimeField("استُعمل في", null=True, blank=True)
    created_at = models.DateTimeField("أُنشئ في", default=timezone.now)

    class Meta:
        verbose_name = "رمز استرداد"
        verbose_name_plural = "رموز الاسترداد"

    def __str__(self) -> str:
        return f"{self.user} · {'مستعمل' if self.used_at else 'متاح'}"


class SessionPolicy(models.Model):
    """How long a screen may stay idle before it locks, and how long a session lasts.

    One row for the college, kept by the system admin: a value, not a deploy.
    """

    idle_lock_minutes = models.PositiveSmallIntegerField("دقائق الخمول قبل القفل", default=10)
    session_hours = models.PositiveSmallIntegerField("ساعات الجلسة", default=8)
    updated_at = models.DateTimeField("آخر تعديل", default=timezone.now)

    class Meta:
        verbose_name = "سياسة الجلسات"
        verbose_name_plural = "سياسة الجلسات"
        constraints: ClassVar = [
            models.CheckConstraint(condition=models.Q(id=1), name="identity_policy_single_row"),
            models.CheckConstraint(
                condition=models.Q(idle_lock_minutes__gte=1, idle_lock_minutes__lte=120),
                name="identity_policy_idle_range",
            ),
            models.CheckConstraint(
                condition=models.Q(session_hours__gte=1, session_hours__lte=24),
                name="identity_policy_hours_range",
            ),
        ]

    def __str__(self) -> str:
        return f"{self.idle_lock_minutes} د · {self.session_hours} س"

    @classmethod
    def current(cls) -> "SessionPolicy":
        policy, _ = cls.objects.get_or_create(id=1)
        return policy


class TrustedDevice(models.Model):
    """A device its owner chose to trust at sign-in: there a security PIN may unlock the screen.

    Never on its own: the device only lets a PIN open a session that is still alive. Its
    identifier travels in an HttpOnly cookie; the owner can revoke it from any device.
    """

    id = models.UUIDField("المعرّف", primary_key=True, default=uuid.uuid4, editable=False)
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        verbose_name="الموظف",
        on_delete=models.CASCADE,
        related_name="trusted_devices",
    )
    label = models.CharField("الجهاز", max_length=160, blank=True)
    created_at = models.DateTimeField("وُثق في", default=timezone.now)
    last_used_at = models.DateTimeField("آخر استعمال", default=timezone.now)
    revoked_at = models.DateTimeField("أُلغي في", null=True, blank=True)

    class Meta:
        verbose_name = "جهاز موثوق"
        verbose_name_plural = "الأجهزة الموثوقة"

    def __str__(self) -> str:
        return f"{self.user} · {self.label}"


class AccountSession(models.Model):
    """One sign-in, followed across every renewal of its refresh token.

    The server knows whether it is locked, when it started and whether it ended, so a lock
    is not a screen the browser may skip: a locked session renews nothing until unlocked.
    """

    id = models.UUIDField("المعرّف", primary_key=True, default=uuid.uuid4, editable=False)
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        verbose_name="الموظف",
        on_delete=models.CASCADE,
        related_name="account_sessions",
    )
    device = models.ForeignKey(
        TrustedDevice,
        verbose_name="الجهاز الموثوق",
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="sessions",
    )
    started_at = models.DateTimeField("بدأت في", default=timezone.now)
    locked_at = models.DateTimeField("قُفلت في", null=True, blank=True)
    ended_at = models.DateTimeField("انتهت في", null=True, blank=True)
    pin_failures = models.PositiveSmallIntegerField("محاولات الرمز الفاشلة", default=0)
    pin_retry_at = models.DateTimeField("الرمز متاح بعد", null=True, blank=True)

    class Meta:
        verbose_name = "جلسة"
        verbose_name_plural = "الجلسات"
        indexes: ClassVar = [
            models.Index(fields=["user", "ended_at"], name="identity_session_user_idx")
        ]

    def __str__(self) -> str:
        return f"{self.user} · {self.started_at:%Y-%m-%d %H:%M}"


class SecurityPin(models.Model):
    """The employee's own security PIN, six or eight digits. Only its hash is kept."""

    user = models.OneToOneField(
        settings.AUTH_USER_MODEL,
        verbose_name="الموظف",
        on_delete=models.CASCADE,
        related_name="security_pin",
    )
    pin_hash = models.CharField("بصمة الرمز", max_length=128)
    length = models.PositiveSmallIntegerField("عدد الأرقام")
    updated_at = models.DateTimeField("آخر تغيير", default=timezone.now)

    class Meta:
        verbose_name = "رمز أمان"
        verbose_name_plural = "رموز الأمان"
        constraints: ClassVar = [
            models.CheckConstraint(
                condition=models.Q(length__in=(6, 8)), name="identity_pin_length_6_or_8"
            ),
        ]

    def __str__(self) -> str:
        return f"{self.user} · {self.length}"
