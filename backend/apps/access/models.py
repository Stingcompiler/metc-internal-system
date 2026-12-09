"""Roles, assignments and the two-person grant of a role.

A role reaches a user only through an approved grant request, and the person
who approves is never the person who receives it nor the one who asked.
"""

from datetime import date, datetime
from typing import ClassVar

from django.conf import settings
from django.db import models
from django.db.models import F, Q
from django.utils import timezone


class Role(models.TextChoices):
    SYSTEM_ADMIN = "system_admin", "مدير النظام"
    ROLE_APPROVER = "role_approver", "معتمِد الأدوار"
    CHIEF_REGISTRAR = "chief_registrar", "كبير المسجلين"
    REGISTRAR = "registrar", "مسجل القسم"
    FINANCE_MANAGER = "finance_manager", "المدير المالي"
    ACCOUNTANT = "accountant", "موظف الحسابات"
    TREASURY_OPERATOR = "treasury_operator", "صلاحية الخزينة والبنوك"
    ACADEMIC_AFFAIRS = "academic_affairs", "الشؤون العلمية"
    DEAN = "dean", "العميد"
    REVIEWER = "reviewer", "مراجع"


# One active holder at a time: each office has exactly one manager.
SINGLE_HOLDER_ROLES: tuple[str, ...] = (Role.CHIEF_REGISTRAR.value, Role.FINANCE_MANAGER.value)

# Roles that may be limited to one department. All other roles cover the college.
DEPARTMENT_SCOPED_ROLES: tuple[str, ...] = (Role.REGISTRAR.value, Role.ACCOUNTANT.value)

# Roles never granted directly, even while direct grants are on: who manages access, and who
# approves it, are always approved by someone else.
NEVER_DIRECT: tuple[str, ...] = (Role.SYSTEM_ADMIN.value, Role.ROLE_APPROVER.value)

# Roles whose holders must sign in with a second factor.
PRIVILEGED_ROLES: tuple[str, ...] = (
    Role.SYSTEM_ADMIN.value,
    Role.ROLE_APPROVER.value,
    Role.CHIEF_REGISTRAR.value,
    Role.FINANCE_MANAGER.value,
    Role.DEAN.value,
)

# Staff role -> the office manager who distributes it.
OFFICE_MANAGER_FOR: dict[str, str] = {
    Role.REGISTRAR.value: Role.CHIEF_REGISTRAR.value,
    Role.ACCOUNTANT.value: Role.FINANCE_MANAGER.value,
    Role.TREASURY_OPERATOR.value: Role.FINANCE_MANAGER.value,
}


class RoleAssignmentQuerySet(models.QuerySet["RoleAssignment"]):
    def active(self, at: datetime | None = None) -> "RoleAssignmentQuerySet":
        moment = at or timezone.now()
        return self.filter(
            Q(ends_at__isnull=True) | Q(ends_at__gt=moment),
            revoked_at__isnull=True,
            starts_at__lte=moment,
            user__is_active=True,
        )


class RoleGrantRequest(models.Model):
    class Status(models.TextChoices):
        PENDING = "pending", "بانتظار الاعتماد"
        APPROVED = "approved", "معتمد"
        REJECTED = "rejected", "مرفوض"
        CANCELLED = "cancelled", "ملغى"

    target_user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        verbose_name="الموظف",
        on_delete=models.PROTECT,
        related_name="role_grant_requests",
    )
    role = models.CharField("الدور", max_length=32, choices=Role.choices)
    department = models.ForeignKey(
        "college.Department",
        verbose_name="القسم",
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="+",
        help_text="فارغ = كل الأقسام.",
    )
    ends_at = models.DateTimeField("ينتهي التكليف في", null=True, blank=True)
    reason = models.CharField("سبب الطلب", max_length=300)
    requested_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        verbose_name="طالب المنح",
        on_delete=models.PROTECT,
        related_name="+",
    )
    requested_at = models.DateTimeField("وقت الطلب", default=timezone.now)
    status = models.CharField(
        "الحالة", max_length=12, choices=Status.choices, default=Status.PENDING
    )
    decided_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        verbose_name="صاحب القرار",
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="+",
    )
    decided_at = models.DateTimeField("وقت القرار", null=True, blank=True)
    decision_note = models.CharField("ملاحظة القرار", max_length=300, blank=True)

    class Meta:
        verbose_name = "طلب منح دور"
        verbose_name_plural = "طلبات منح الأدوار"
        ordering: ClassVar = ["-requested_at", "-id"]
        constraints: ClassVar = [
            models.CheckConstraint(
                condition=Q(status="cancelled") | ~Q(decided_by=F("target_user")),
                name="access_grant_not_decided_by_target",
            ),
            models.CheckConstraint(
                condition=Q(status="cancelled") | ~Q(decided_by=F("requested_by")),
                name="access_grant_not_approved_by_requester",
            ),
            models.CheckConstraint(
                condition=Q(status="pending", decided_by__isnull=True)
                | Q(status__in=["approved", "rejected", "cancelled"], decided_by__isnull=False),
                name="access_grant_decision_matches_status",
            ),
            models.CheckConstraint(
                condition=Q(department__isnull=True) | Q(role__in=DEPARTMENT_SCOPED_ROLES),
                name="access_grant_department_only_for_scoped_roles",
            ),
            models.UniqueConstraint(
                fields=["target_user", "role", "department"],
                condition=Q(status="pending", department__isnull=False),
                name="access_grant_one_pending_per_department",
            ),
            models.UniqueConstraint(
                fields=["target_user", "role"],
                condition=Q(status="pending", department__isnull=True),
                name="access_grant_one_pending_all_departments",
            ),
        ]

    def __str__(self) -> str:
        return f"{self.get_role_display()} ← {self.target_user}"


class RoleAssignment(models.Model):
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        verbose_name="الموظف",
        on_delete=models.PROTECT,
        related_name="role_assignments",
    )
    role = models.CharField("الدور", max_length=32, choices=Role.choices)
    department = models.ForeignKey(
        "college.Department",
        verbose_name="القسم",
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="+",
        help_text="فارغ = كل الأقسام.",
    )
    starts_at = models.DateTimeField("يبدأ في", default=timezone.now)
    ends_at = models.DateTimeField("ينتهي في", null=True, blank=True)
    grant = models.OneToOneField(
        RoleGrantRequest,
        verbose_name="طلب المنح",
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="assignment",
        help_text="فارغ للحسابين الأولين اللذين ينشئهما أمر التهيئة.",
    )
    # A direct grant (FEATURE_DIRECT_GRANTS): who granted it and why, in place of a request.
    granted_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        verbose_name="منحه مباشرة",
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="+",
    )
    grant_reason = models.CharField("سبب المنح المباشر", max_length=300, blank=True)
    revoked_at = models.DateTimeField("أُنهي في", null=True, blank=True)
    revoked_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        verbose_name="أنهاه",
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="+",
    )
    revoke_reason = models.CharField("سبب الإنهاء", max_length=300, blank=True)

    objects = RoleAssignmentQuerySet.as_manager()

    class Meta:
        verbose_name = "تكليف"
        verbose_name_plural = "التكليفات"
        ordering: ClassVar = ["-starts_at", "-id"]
        constraints: ClassVar = [
            models.UniqueConstraint(
                fields=["role"],
                condition=Q(revoked_at__isnull=True, role__in=SINGLE_HOLDER_ROLES),
                name="access_assignment_one_open_office_manager",
            ),
            models.UniqueConstraint(
                fields=["user", "role", "department"],
                condition=Q(revoked_at__isnull=True, department__isnull=False),
                name="access_assignment_one_open_per_department",
            ),
            models.UniqueConstraint(
                fields=["user", "role"],
                condition=Q(revoked_at__isnull=True, department__isnull=True),
                name="access_assignment_one_open_all_departments",
            ),
            models.CheckConstraint(
                condition=Q(department__isnull=True) | Q(role__in=DEPARTMENT_SCOPED_ROLES),
                name="access_assignment_department_only_for_scoped_roles",
            ),
            models.CheckConstraint(
                condition=Q(ends_at__isnull=True) | Q(ends_at__gt=F("starts_at")),
                name="access_assignment_ends_after_start",
            ),
            models.CheckConstraint(
                condition=Q(revoked_at__isnull=True) | ~Q(revoke_reason=""),
                name="access_assignment_revocation_has_reason",
            ),
            # A direct grant is the grant: never one beside an approved request.
            models.CheckConstraint(
                condition=Q(granted_by__isnull=True) | Q(grant__isnull=True),
                name="access_assignment_direct_or_requested",
            ),
            models.CheckConstraint(
                condition=Q(granted_by__isnull=True) | ~Q(grant_reason=""),
                name="access_assignment_direct_has_reason",
            ),
            # No one grants a role to themself, directly any more than by approval.
            models.CheckConstraint(
                condition=Q(granted_by__isnull=True) | ~Q(granted_by=F("user")),
                name="access_assignment_direct_not_to_self",
            ),
            models.CheckConstraint(
                condition=Q(granted_by__isnull=True) | ~Q(role__in=NEVER_DIRECT),
                name="access_assignment_direct_not_sensitive",
            ),
        ]

    def __str__(self) -> str:
        return f"{self.get_role_display()} · {self.user}"


class DiscountDelegationQuerySet(models.QuerySet["DiscountDelegation"]):
    def in_force(self, on: date | None = None) -> "DiscountDelegationQuerySet":
        """Delegations not withdrawn whose days include the given one, today by default."""
        day = on or timezone.localdate()
        return self.filter(revoked_at__isnull=True, valid_from__lte=day, valid_to__gte=day)


class DiscountDelegation(models.Model):
    """Academic affairs lets a registrar reduce tuition, up to a ceiling, for a period.

    Its terms never change once granted: a different ceiling or period is a new
    delegation after this one is withdrawn. Two delegations of one registrar never
    cover the same day, a rule the database holds (migration 0002).
    """

    registrar = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        verbose_name="المسجل",
        on_delete=models.PROTECT,
        related_name="discount_delegations",
    )
    max_percent = models.DecimalField(
        "سقف التخفيض (٪)", max_digits=5, decimal_places=2, help_text="من رسوم دراسة الفصل."
    )
    valid_from = models.DateField("يسري من")
    valid_to = models.DateField("يسري حتى", help_text="آخر يوم يُمنح فيه تخفيض بهذا التفويض.")
    reference = models.CharField("مرجع القرار", max_length=200)
    granted_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        verbose_name="منحه",
        on_delete=models.PROTECT,
        related_name="+",
    )
    granted_at = models.DateTimeField("وقت المنح", default=timezone.now)
    revoked_at = models.DateTimeField("سُحب في", null=True, blank=True)
    revoked_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        verbose_name="سحبه",
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="+",
    )
    revoke_reason = models.CharField("سبب السحب", max_length=300, blank=True)

    objects = DiscountDelegationQuerySet.as_manager()

    class Meta:
        verbose_name = "تفويض تخفيض"
        verbose_name_plural = "تفويضات التخفيض"
        ordering: ClassVar = ["-valid_from", "-id"]
        constraints: ClassVar = [
            models.CheckConstraint(
                condition=Q(max_percent__gt=0) & Q(max_percent__lte=100),
                name="access_delegation_ceiling_is_a_percent",
            ),
            models.CheckConstraint(
                condition=Q(valid_to__gte=F("valid_from")),
                name="access_delegation_ends_after_start",
            ),
            models.CheckConstraint(
                condition=~Q(registrar=F("granted_by")),
                name="access_delegation_not_to_oneself",
            ),
            models.CheckConstraint(
                condition=~Q(reference=""),
                name="access_delegation_has_reference",
            ),
            models.CheckConstraint(
                condition=(
                    Q(revoked_at__isnull=True, revoked_by__isnull=True, revoke_reason="")
                    | (Q(revoked_at__isnull=False, revoked_by__isnull=False) & ~Q(revoke_reason=""))
                ),
                name="access_delegation_revocation_is_whole",
            ),
        ]

    def __str__(self) -> str:
        return f"تفويض تخفيض {self.max_percent}٪ · {self.registrar}"
