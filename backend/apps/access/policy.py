"""Who may do what, read from the database at the moment of the action.

Nothing here trusts a token or a cached session: withdrawing an assignment
takes effect on the very next command.
"""

from datetime import datetime

from django.conf import settings
from django.db.models import Exists, OuterRef, Q, QuerySet

from apps.access.models import (
    DEPARTMENT_SCOPED_ROLES,
    NEVER_DIRECT,
    OFFICE_MANAGER_FOR,
    PRIVILEGED_ROLES,
    SINGLE_HOLDER_ROLES,
    DiscountDelegation,
    DiscountDelegationQuerySet,
    Role,
    RoleAssignment,
    RoleGrantRequest,
)
from apps.audit.models import AuditEvent
from apps.college.models import Department, Program
from apps.identity.models import User
from apps.kernel.errors import NotAllowed


def has_role(
    user: User,
    role: str,
    *,
    department: Department | None = None,
    at: datetime | None = None,
) -> bool:
    """True when the user holds the role now.

    With a department, an assignment for all departments or for that one counts.
    Without one, any assignment of the role counts.
    """
    if not user.is_active:
        return False
    assignments = RoleAssignment.objects.active(at).filter(user=user, role=role)
    if department is None:
        return assignments.exists()
    return assignments.filter(department__isnull=True).exists() or (
        assignments.filter(department=department).exists()
    )


def department_scope(user: User, role: str, *, at: datetime | None = None) -> set[int] | None:
    """Departments the user may act on under this role.

    Returns None for every department, an empty set for none at all, otherwise
    the department ids. Querysets are filtered with this, so data outside the
    scope is never loaded in the first place.
    """
    if not user.is_active:
        return set()
    rows = list(
        RoleAssignment.objects.active(at)
        .filter(user=user, role=role)
        .values_list("department_id", flat=True)
    )
    if not rows:
        return set()
    if any(department_id is None for department_id in rows):
        return None
    return {department_id for department_id in rows if department_id is not None}


def require_role(user: User, role: str, *, department: Department | None = None) -> None:
    if not has_role(user, role, department=department):
        raise NotAllowed(
            "ROLE_REQUIRED",
            f"هذا الإجراء يتطلب دور «{Role(role).label}» ضمن نطاقك.",
            required_role=role,
        )


def offered(role: str) -> bool:
    """A role behind an add-on that is off is not granted (F-060)."""
    return role != Role.DEAN or dean_approval_on()


def dean_approval_on() -> bool:
    """The dean's own account, approving spending in the system (a priced add-on)."""
    return bool(settings.FEATURE_DEAN_APPROVAL)


def can_decide_as_dean(user: User) -> bool:
    """The dean, or a stand-in granted the dean's role for a while, while the add-on is on."""
    return dean_approval_on() and has_role(user, Role.DEAN)


def can_request_grant(actor: User, role: str) -> bool:
    """The system administrator prepares any request; an office manager only for own staff."""
    if not offered(role):
        return False
    if has_role(actor, Role.SYSTEM_ADMIN):
        return True
    manager_role = OFFICE_MANAGER_FOR.get(role)
    return manager_role is not None and has_role(actor, manager_role)


def approver_suspended() -> bool:
    """While direct grants are on, the role approver's decisions are suspended (2026-12-09)."""
    return bool(settings.FEATURE_DIRECT_GRANTS)


def can_grant_directly(actor: User, role: str) -> bool:
    """While direct grants are on, the administrator grants any role but the two sensitive ones."""
    return (
        approver_suspended()
        and offered(role)
        and role not in NEVER_DIRECT
        and has_role(actor, Role.SYSTEM_ADMIN)
    )


def can_decide_grant(actor: User, role: str) -> bool:
    """A role approver decides any grant; an office manager decides own staff roles."""
    if not approver_suspended() and has_role(actor, Role.ROLE_APPROVER):
        return True
    manager_role = OFFICE_MANAGER_FOR.get(role)
    return manager_role is not None and has_role(actor, manager_role)


def can_revoke(actor: User, role: str) -> bool:
    """Removing access is always allowed to the administrator as well as to deciders."""
    return has_role(actor, Role.SYSTEM_ADMIN) or can_decide_grant(actor, role)


def visible_departments(user: User) -> set[int] | None:
    """Departments the user works in under any role.

    None means every department: the user holds at least one role that covers
    the college. An empty set means none, which is what a user without any
    assignment gets.
    """
    if not user.is_active:
        return set()
    rows = list(
        RoleAssignment.objects.active().filter(user=user).values_list("department_id", flat=True)
    )
    if not rows:
        return set()
    if any(department_id is None for department_id in rows):
        return None
    return {department_id for department_id in rows if department_id is not None}


# Student files: the registry writes them, and finance reads them to collect.
STUDENT_FILE_WRITERS: tuple[str, ...] = (Role.CHIEF_REGISTRAR.value, Role.REGISTRAR.value)
STUDENT_FILE_READERS: tuple[str, ...] = (
    *STUDENT_FILE_WRITERS,
    Role.FINANCE_MANAGER.value,
    Role.ACCOUNTANT.value,
)


def student_files_scope(user: User, *, write: bool = False) -> set[int] | None:
    """Departments whose student files the user may read, or write.

    None means every department. A user with no such role is refused here, so a
    list never answers an outsider with a misleading "nothing found".
    """
    roles = STUDENT_FILE_WRITERS if write else STUDENT_FILE_READERS
    # `active()` already leaves out the assignments of a deactivated account.
    rows = list(
        RoleAssignment.objects.active()
        .filter(user=user, role__in=roles)
        .values_list("department_id", flat=True)
    )
    if not rows:
        raise NotAllowed(
            "ROLE_REQUIRED",
            "فتح ملفات الطلاب وتعديلها للمسجل ضمن أقسامه."
            if write
            else "ملفات الطلاب يطّلع عليها التسجيل والحسابات، كلٌّ ضمن أقسامه.",
            required_roles=list(roles),
        )
    if any(department_id is None for department_id in rows):
        return None
    return {department_id for department_id in rows if department_id is not None}


# The cash box: one for the college, so no department narrows it. Finance keeps
# it; an accountant reads it, since collecting cash needs it open.
TREASURY_KEEPERS: tuple[str, ...] = (Role.FINANCE_MANAGER.value, Role.TREASURY_OPERATOR.value)
TREASURY_READERS: tuple[str, ...] = (*TREASURY_KEEPERS, Role.ACCOUNTANT.value)


def can_read_treasury(user: User) -> bool:
    return any(has_role(user, role) for role in TREASURY_READERS)


def can_keep_treasury(user: User) -> bool:
    return any(has_role(user, role) for role in TREASURY_KEEPERS)


def require_treasury(user: User, *, keep: bool = False) -> None:
    """Refuse whoever has no part in the cash box: to read it, or to open and close it."""
    if can_keep_treasury(user) if keep else can_read_treasury(user):
        return
    roles = TREASURY_KEEPERS if keep else TREASURY_READERS
    raise NotAllowed(
        "ROLE_REQUIRED",
        "فتح الخزينة وإقفالها للمدير المالي ومن له صلاحية الخزينة."
        if keep
        else "الخزينة يطّلع عليها المدير المالي وموظفو الحسابات ومن له صلاحية الخزينة.",
        required_roles=list(roles),
    )


# Spending: finance prepares and pays from the box, the finance manager alone keeps
# the list of the kinds of expense.
SPENDERS: tuple[str, ...] = TREASURY_KEEPERS


def can_spend(user: User) -> bool:
    return any(has_role(user, role) for role in SPENDERS)


def can_read_spending(user: User) -> bool:
    """Finance, and the dean while the dean's account is on: the requests and their vouchers."""
    return can_spend(user) or can_decide_as_dean(user)


def require_reading_spending(user: User) -> None:
    if can_read_spending(user):
        return
    if dean_approval_on():
        raise NotAllowed(
            "ROLE_REQUIRED",
            "طلبات الصرف وسنداتها للمدير المالي ومن له صلاحية الخزينة، وللعميد.",
            required_roles=[*SPENDERS, Role.DEAN.value],
        )
    # While the add-on is off the refusal names no one it does not reach.
    require_spending(user)


def require_spending(user: User, *, manage: bool = False) -> None:
    """Refuse whoever has no part in spending: to read and prepare it, or to keep its kinds."""
    if manage:
        if has_role(user, Role.FINANCE_MANAGER):
            return
        raise NotAllowed(
            "ROLE_REQUIRED",
            "أنواع المصروفات يحددها المدير المالي.",
            required_roles=[Role.FINANCE_MANAGER.value],
        )
    if can_spend(user):
        return
    raise NotAllowed(
        "ROLE_REQUIRED",
        "المنصرفات للمدير المالي ومن له صلاحية الخزينة.",
        required_roles=list(SPENDERS),
    )


def require_budget(user: User) -> None:
    """The monthly budget weighs the college's revenue against its spending, across every
    department, so it is the finance manager's alone."""
    if has_role(user, Role.FINANCE_MANAGER):
        return
    raise NotAllowed(
        "ROLE_REQUIRED",
        "الموازنة الشهرية للمدير المالي: تجمع إيرادات الأقسام كلها والمنصرفات.",
        required_roles=[Role.FINANCE_MANAGER.value],
    )


# Collecting: finance takes what a permit says, an accountant within own departments.
COLLECTORS: tuple[str, ...] = (Role.FINANCE_MANAGER.value, Role.ACCOUNTANT.value)


def collection_scope(user: User) -> set[int] | None:
    """Departments whose permits the user may collect and whose receipts the user may read.

    None means every department. A user with no such role is refused here.
    """
    rows = list(
        RoleAssignment.objects.active()
        .filter(user=user, role__in=COLLECTORS)
        .values_list("department_id", flat=True)
    )
    if not rows:
        raise NotAllowed(
            "ROLE_REQUIRED",
            "التحصيل والإيصالات للمدير المالي وموظفي الحسابات، كلٌّ ضمن أقسامه.",
            required_roles=list(COLLECTORS),
        )
    if any(department_id is None for department_id in rows):
        return None
    return {department_id for department_id in rows if department_id is not None}


def can_collect(user: User) -> bool:
    return any(has_role(user, role) for role in COLLECTORS)


def collectors() -> QuerySet[User]:
    """Everyone who collects now, by name: the people a paper book may be handed to."""
    holding = RoleAssignment.objects.active().filter(role__in=COLLECTORS)
    return User.objects.filter(is_active=True, pk__in=holding.values("user_id")).order_by(
        "full_name", "id"
    )


# Certificates: academic affairs decides whether a student is eligible, for the whole college.
REVIEWS_ELIGIBILITY: tuple[str, ...] = (Role.ACADEMIC_AFFAIRS.value,)


def can_review_eligibility(user: User) -> bool:
    return any(has_role(user, role) for role in REVIEWS_ELIGIBILITY)


def require_eligibility_reviewer(user: User) -> None:
    if not can_review_eligibility(user):
        raise NotAllowed(
            "ROLE_REQUIRED",
            "قرار الأهلية للشهادة للشؤون العلمية.",
            required_roles=list(REVIEWS_ELIGIBILITY),
        )


# Discounts on tuition: academic affairs delegates them, a registrar grants them
# within the delegation. The chief registrar oversees the registrars, so sees
# every delegation too.
DELEGATES_DISCOUNTS: tuple[str, ...] = (Role.ACADEMIC_AFFAIRS.value,)
SEES_ALL_DELEGATIONS: tuple[str, ...] = (*DELEGATES_DISCOUNTS, Role.CHIEF_REGISTRAR.value)


def can_delegate_discounts(user: User) -> bool:
    return any(has_role(user, role) for role in DELEGATES_DISCOUNTS)


def delegable_registrars(user: User) -> list[tuple[User, list[str]]]:
    """Whom the user may delegate discounts to, each with the departments they write in.

    Empty for anyone who does not delegate. An empty list of departments means all of them.
    The grant command checks again: this only fills the form.
    """
    if not user.is_active or not can_delegate_discounts(user):
        return []
    held = (
        RoleAssignment.objects.active()
        .filter(role__in=STUDENT_FILE_WRITERS)
        .exclude(user=user)
        .select_related("user", "department")
        .order_by("user__full_name", "user_id", "department__name")
    )
    found: dict[int, tuple[User, list[str]]] = {}
    every: set[int] = set()
    for one in held:
        found.setdefault(one.user_id, (one.user, []))
        if one.department is None:
            every.add(one.user_id)
        else:
            # One open assignment per person, role and department: the database sees to it.
            found[one.user_id][1].append(one.department.name)
    return [(person, [] if person.pk in every else names) for person, names in found.values()]


def delegations_for(user: User) -> DiscountDelegationQuerySet:
    """Delegations the user may see: all to academic affairs and the chief registrar, else own."""
    delegations = DiscountDelegation.objects.select_related("registrar", "granted_by", "revoked_by")
    if any(has_role(user, role) for role in SEES_ALL_DELEGATIONS):
        return delegations
    return delegations.filter(registrar=user)


def can_discount(user: User) -> bool:
    """A registrar with a delegation in force today. The command checks the rest."""
    return (
        can_write_student_files(user)
        and DiscountDelegation.objects.in_force().filter(registrar=user).exists()
    )


def can_read_student_files(user: User) -> bool:
    return any(has_role(user, role) for role in STUDENT_FILE_READERS)


def can_write_student_files(user: User) -> bool:
    return any(has_role(user, role) for role in STUDENT_FILE_WRITERS)


def departments_for(user: User) -> QuerySet[Department]:
    """Active departments inside the user's scope. Use it instead of Department.objects."""
    departments = Department.objects.filter(is_active=True)
    scope = visible_departments(user)
    return departments if scope is None else departments.filter(pk__in=scope)


def programs_for(user: User) -> QuerySet[Program]:
    """Programs of the departments inside the user's scope."""
    programs = Program.objects.select_related("department")
    scope = visible_departments(user)
    return programs if scope is None else programs.filter(department_id__in=scope)


def _managed_roles(user: User) -> list[str]:
    return [
        staff_role
        for staff_role, manager_role in OFFICE_MANAGER_FOR.items()
        if has_role(user, manager_role)
    ]


def _oversees_access(user: User) -> bool:
    return any(
        has_role(user, role) for role in (Role.SYSTEM_ADMIN, Role.ROLE_APPROVER, Role.REVIEWER)
    )


def grant_requests_for(user: User) -> QuerySet[RoleGrantRequest]:
    """Requests the user may see: all for overseers, own office for managers, own otherwise."""
    requests = RoleGrantRequest.objects.select_related(
        "target_user", "requested_by", "decided_by", "department"
    )
    if _oversees_access(user):
        return requests
    return requests.filter(
        Q(role__in=_managed_roles(user)) | Q(target_user=user) | Q(requested_by=user)
    )


def assignments_for(user: User) -> QuerySet[RoleAssignment]:
    """Assignments the user may see, by the same rule as grant requests."""
    assignments = RoleAssignment.objects.select_related("user", "department", "revoked_by")
    if _oversees_access(user):
        return assignments
    return assignments.filter(Q(role__in=_managed_roles(user)) | Q(user=user))


def accounts_for(user: User) -> QuerySet[User]:
    """Accounts the user may look up: all for overseers, the office for its manager.

    A manager's office is whoever was ever given, or asked for, a role the manager
    oversees, and with them whoever has no role at all yet: a new account has to be
    found before it can be asked a role for. An account that belongs, or belonged,
    to another office is not the manager's to see.
    """
    accounts = User.objects.all()
    if _oversees_access(user):
        return accounts
    managed = _managed_roles(user)
    assignments = RoleAssignment.objects.filter(user=OuterRef("pk"))
    requests = RoleGrantRequest.objects.filter(target_user=OuterRef("pk"))
    in_office = Exists(assignments.filter(role__in=managed)) | Exists(
        requests.filter(role__in=managed)
    )
    placed = Exists(assignments) | Exists(requests)
    return accounts.filter(Q(pk=user.pk) | in_office | ~placed)


# The registry office: its manager and its staff.
REGISTRY_OFFICE: tuple[str, ...] = (Role.CHIEF_REGISTRAR.value, Role.REGISTRAR.value)

# What each office's log holds goes by what was done as well as by who did it (F-076):
# someone who holds a role in both offices shows in each only with that office's work.
# A name ending in "." covers every action under it; any other name is one action.
# Accounts and sign-in are the system administrator's (ACCESS_ACTIONS below), and an
# action a test finds in no list fails it, so a new command is placed when it is written.
REGISTRY_ACTIONS: tuple[str, ...] = (
    "students.",
    "fees.charges.",
    "fees.discount",
    "fees.promotion.",
    "fees.opening_balance",
    "permits.",
    "certificates.request.submit",
    "certificates.request.change",
    "certificates.request.cancel",
    "certificates.request.refer_to_finance",
    "certificates.request.refer_to_academic",
    "certificates.request.issue_fee_permit",
    "certificates.request.record_print",
    "certificates.request.deliver",
    "college.",
    "imports.",
    "rosters.",
    "payments.transfer",
    "payments.academic_suspension",
    "payments.prior.record",
    # The student list leaves the system from either office: each log shows its own staff's.
    "fees.students.export",
    "fees.students.print",
    # The chief registrar delegates the power to discount; the grant is also an access event.
    "access.discount_delegat",
)
FINANCE_ACTIONS: tuple[str, ...] = (
    "payments.collect",
    "payments.emergency.",
    "payments.prior.approve",
    "payments.prior.reject",
    "treasury.",
    "expenses.",
    "certificates.request.review_dues",
    "certificates.request.confirm_fee",
    "imports.",
    "fees.opening_balance",
    "fees.students.export",
    "fees.students.print",
)
# Decided by academic affairs, which keeps no log of its own yet.
ACADEMIC_ACTIONS: tuple[str, ...] = ("certificates.request.decide",)


def actions_matching(names: tuple[str, ...]) -> Q:
    """The audit events whose action is one of these names, or under one ending in "."."""
    matching = Q(pk__in=[])
    for name in names:
        matching |= Q(action__startswith=name) if name.endswith(".") else Q(action=name)
    return matching


def office_of(action: str) -> list[str]:
    """The logs an action belongs to, by the lists above: for the test that places them all."""

    def holds(names: tuple[str, ...]) -> bool:
        return any(
            action.startswith(name) if name.endswith(".") else action == name for name in names
        )

    logs = [
        log
        for log, names in (
            ("registry", REGISTRY_ACTIONS),
            ("finance", FINANCE_ACTIONS),
            ("academic", ACADEMIC_ACTIONS),
        )
        if holds(names)
    ]
    if any(action.startswith(prefix) for prefix in ACCESS_ACTIONS):
        logs.append("access")
    return logs


def reads_registry_reports(user: User) -> bool:
    return any(has_role(user, role) for role in REGISTRY_OFFICE)


def registry_reports_scope(user: User) -> set[int] | None:
    """Departments whose registry reports the user reads, or None for every department.

    The plan (§7) gives the registry office its reports: student counts, moves, freezes
    and withdrawals, awaiting payment, permits, pending documents and graduates. Finance
    reads student files to collect, not to report on the registry's work (F-080).
    """
    rows = list(
        RoleAssignment.objects.active()
        .filter(user=user, role__in=REGISTRY_OFFICE)
        .values_list("department_id", flat=True)
    )
    if not rows:
        raise NotAllowed(
            "ROLE_REQUIRED",
            "تقارير التسجيل لمكتب التسجيل، كلٌّ ضمن أقسامه.",
            required_roles=list(REGISTRY_OFFICE),
        )
    if any(department_id is None for department_id in rows):
        return None
    return {department_id for department_id in rows if department_id is not None}


def require_decisions_reader(user: User) -> None:
    """Academic affairs' decisions are reported to academic affairs and the registry (§7)."""
    if not (can_review_eligibility(user) or reads_registry_reports(user)):
        raise NotAllowed(
            "ROLE_REQUIRED",
            "تقرير قرارات الشؤون العلمية للشؤون العلمية ومكتب التسجيل.",
            required_roles=[*REVIEWS_ELIGIBILITY, *REGISTRY_OFFICE],
        )


def can_read_registry_audit(user: User) -> bool:
    return has_role(user, Role.CHIEF_REGISTRAR)


def _done_in_office(roles: tuple[str, ...], actions: tuple[str, ...]) -> QuerySet[AuditEvent]:
    """The office's own work, done by someone holding one of its roles at the moment.

    What the same person did before the role, or after it ended, stays out, and
    so does everything the system did by itself. So does what they did in
    another office's role, or to their own account: only the office's actions count.
    """
    moment = OuterRef("at")
    in_office = RoleAssignment.objects.filter(
        Q(ends_at__isnull=True) | Q(ends_at__gt=moment),
        Q(revoked_at__isnull=True) | Q(revoked_at__gt=moment),
        user=OuterRef("actor_id"),
        role__in=roles,
        starts_at__lte=moment,
    )
    return AuditEvent.objects.select_related("actor").filter(
        actions_matching(actions), Exists(in_office)
    )


def registry_audit_for(user: User) -> QuerySet[AuditEvent]:
    """What the registry office did, newest first, for the chief registrar alone."""
    if not can_read_registry_audit(user):
        raise NotAllowed("ROLE_REQUIRED", "سجل تدقيق مكتب التسجيل لكبير المسجلين.")
    return _done_in_office(REGISTRY_OFFICE, REGISTRY_ACTIONS)


# The finance office: its manager and its staff.
FINANCE_OFFICE: tuple[str, ...] = (
    Role.FINANCE_MANAGER.value,
    Role.ACCOUNTANT.value,
    Role.TREASURY_OPERATOR.value,
)


# Done by no one: the cash box closing itself 24 hours after it opened. It is the one
# thing the system does to the office's own books, so the office's log tells it.
BOX_CLOSED_ON_ITS_OWN = "treasury.session.close_automatically"


def can_read_finance_audit(user: User) -> bool:
    return has_role(user, Role.FINANCE_MANAGER)


def finance_audit_for(user: User) -> QuerySet[AuditEvent]:
    """What the finance office did, newest first, for the finance manager alone."""
    if not can_read_finance_audit(user):
        raise NotAllowed("ROLE_REQUIRED", "سجل تدقيق المالية للمدير المالي.")
    return _done_in_office(FINANCE_OFFICE, FINANCE_ACTIONS) | AuditEvent.objects.select_related(
        "actor"
    ).filter(action=BOX_CLOSED_ON_ITS_OWN)


# What the system administrator keeps: accounts, roles and sign-in, whoever acted.
ACCESS_ACTIONS: tuple[str, ...] = ("access.", "auth.")


def can_read_access_audit(user: User) -> bool:
    return has_role(user, Role.SYSTEM_ADMIN)


def access_audit_for(user: User) -> QuerySet[AuditEvent]:
    """Every event about accounts, roles and sign-in, for the system administrator alone.

    It goes by what was done, not by who did it: a grant an office manager
    decided and an assignment the system ended by itself are both here. Student
    files and money are not the administrator's to see, so nothing else is.
    """
    if not can_read_access_audit(user):
        raise NotAllowed("ROLE_REQUIRED", "سجل تدقيق الحسابات والصلاحيات لمدير النظام.")
    about_access = Q()
    for prefix in ACCESS_ACTIONS:
        about_access |= Q(action__startswith=prefix)
    return AuditEvent.objects.select_related("actor").filter(about_access)


def can_browse_accounts(user: User) -> bool:
    """Whoever prepares or decides grants needs to look people up by name."""
    return _oversees_access(user) or bool(_managed_roles(user))


def permissions_for(user: User) -> list[str]:
    """What the interface may offer this user. The server still checks every command."""
    granted: list[str] = []
    if can_browse_accounts(user):
        granted.append("accounts.browse")
    if has_role(user, Role.SYSTEM_ADMIN):
        granted.append("accounts.manage")
    if any(can_request_grant(user, role) for role in Role.values):
        granted.append("grants.request")
    if any(can_decide_grant(user, role) for role in Role.values):
        granted.append("grants.decide")
    if any(can_grant_directly(user, role) for role in Role.values):
        granted.append("grants.direct")
    if approver_suspended() and has_role(user, Role.ROLE_APPROVER):
        # Not a power: it tells the approver why there is nothing to decide (2026-12-09).
        granted.append("grants.suspended")
    if any(can_revoke(user, role) for role in Role.values):
        granted.append("assignments.revoke")
    if can_read_registry_audit(user):
        granted.append("audit.registry")
    if can_read_finance_audit(user):
        granted.append("audit.finance")
    if can_read_access_audit(user):
        granted.append("audit.access")
    if has_role(user, Role.CHIEF_REGISTRAR):
        granted.append("college.manage")
        granted.append("imports.read")
        granted.append("imports.run")
    if can_read_student_files(user):
        granted.append("students.read")
    if can_write_student_files(user):
        granted.append("students.write")
    if reads_registry_reports(user):
        granted.append("reports.registry")
    if can_read_treasury(user):
        granted.append("treasury.read")
    if can_keep_treasury(user):
        granted.append("treasury.keep")
    if has_role(user, Role.FINANCE_MANAGER):
        granted.append("rates.set")
        granted.append("banks.open")
        granted.append("banks.reconcile")
    if can_collect(user):
        granted.append("payments.collect")
    if can_spend(user):
        granted.append("expenses.spend")
    if can_decide_as_dean(user):
        granted.append("expenses.decide")
    if has_role(user, Role.FINANCE_MANAGER):
        granted.append("expenses.types")
        granted.append("expenses.approve")
        granted.append("payments.prior")
        granted.append("payments.paper_credit")
        granted.append("payments.paper_books")
        granted.append("reports.budget")
        granted.append("imports.read")
        granted.append("imports.balances")
    if can_review_eligibility(user):
        granted.append("certificates.decide")
    if can_delegate_discounts(user):
        granted.append("discounts.delegate")
    if can_discount(user):
        granted.append("discounts.grant")
    return granted


def role_catalogue(user: User) -> list[dict[str, object]]:
    """Every role with what this user may do about it, for building forms."""
    return [
        {
            "role": role.value,
            "role_label": str(role.label),
            "department_scoped": role.value in DEPARTMENT_SCOPED_ROLES,
            "single_holder": role.value in SINGLE_HOLDER_ROLES,
            "can_request": can_request_grant(user, role.value),
            "can_decide": can_decide_grant(user, role.value),
            "can_revoke": can_revoke(user, role.value),
            "can_grant_directly": can_grant_directly(user, role.value),
        }
        for role in Role
        if offered(role.value)
    ]


def mfa_required(user: User) -> bool:
    """True when the user holds a role that demands a second factor."""
    if not user.is_active:
        return False
    return RoleAssignment.objects.active().filter(user=user, role__in=PRIVILEGED_ROLES).exists()
