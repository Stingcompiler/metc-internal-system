"""Synthetic people and departments for development and end-to-end tests.

Nothing here is real data. Every account shares one known password, and the
second-factor keys are derived from the address, so the dataset can be rebuilt
identically and tests can compute the codes. For that reason the seed refuses
to run outside debug mode.
"""

import hashlib
from dataclasses import dataclass

from django.conf import settings
from django.db import transaction
from django_otp.plugins.otp_totp.models import TOTPDevice

from apps.access.models import PRIVILEGED_ROLES, Role, RoleAssignment
from apps.college.models import Department
from apps.identity.models import User

DEMO_PASSWORD = "metc-demo-passphrase-1"  # noqa: S105 - synthetic accounts only

DEPARTMENTS: tuple[tuple[str, str], ...] = (
    ("IT", "تقانة المعلومات"),
    ("BA", "إدارة الأعمال"),
    ("EE", "الهندسة الكهربائية"),
)


@dataclass(frozen=True)
class Person:
    email: str
    full_name: str
    role: str | None = None
    department: str | None = None
    extra_role: str | None = None
    second_factor: bool = True


PEOPLE: tuple[Person, ...] = (
    Person("admin@demo.metc", "مدير النظام التجريبي", Role.SYSTEM_ADMIN),
    Person("approver@demo.metc", "معتمِد الأدوار التجريبي", Role.ROLE_APPROVER),
    Person("chief@demo.metc", "كبير المسجلين التجريبي", Role.CHIEF_REGISTRAR),
    Person("finance@demo.metc", "المدير المالي التجريبي", Role.FINANCE_MANAGER),
    Person("registrar.it@demo.metc", "مسجل قسم التقانة", Role.REGISTRAR, "IT"),
    Person("registrar.ba@demo.metc", "مسجل قسم إدارة الأعمال", Role.REGISTRAR, "BA"),
    Person(
        "accountant@demo.metc",
        "موظف الحسابات التجريبي",
        Role.ACCOUNTANT,
        "BA",
        extra_role=Role.TREASURY_OPERATOR,
    ),
    Person("academic@demo.metc", "موظف الشؤون العلمية التجريبي", Role.ACADEMIC_AFFAIRS),
    # Holds a privileged role but has not set up a second factor yet.
    Person("dean@demo.metc", "العميد التجريبي", Role.DEAN, second_factor=False),
    Person("newcomer@demo.metc", "موظف جديد بلا دور"),
)

# Enough further accounts to push the accounts list past one page. They hold no
# role and have no password yet, like accounts created and not handed over.
EXTRA_STAFF = 55
EXTRA_STAFF_NAME = "موظف اصطناعي"
ACCOUNTS = len(PEOPLE) + EXTRA_STAFF


def second_factor_key(email: str) -> str:
    """The seeded device key for an address, as hex. Tests derive the same value."""
    return hashlib.sha1(f"metc-seed:{email}".encode(), usedforsecurity=False).hexdigest()


def has_data() -> bool:
    return User.objects.exists() or Department.objects.exists()


@transaction.atomic
def seed(*, code_window_steps: int = 1) -> dict[str, int]:
    """Create the dataset. `code_window_steps` widens how many time steps a code may be off.

    End-to-end tests sign the same person in many times within seconds; a wider
    window lets each sign-in use a different, still unused, step.
    """
    if not settings.DEBUG:
        raise RuntimeError("The demo seed runs only in debug mode.")

    departments = {
        code: Department.objects.create(code=code, name=name) for code, name in DEPARTMENTS
    }
    for person in PEOPLE:
        user = User.objects.create_user(
            email=person.email, full_name=person.full_name, password=DEMO_PASSWORD
        )
        roles = [role for role in (person.role, person.extra_role) if role]
        if person.second_factor and any(role in PRIVILEGED_ROLES for role in roles):
            TOTPDevice.objects.create(
                user=user,
                name="authenticator",
                confirmed=True,
                key=second_factor_key(person.email),
                tolerance=code_window_steps,
            )
        for role in roles:
            scoped = role in (Role.REGISTRAR, Role.ACCOUNTANT) and person.department
            RoleAssignment.objects.create(
                user=user,
                role=role,
                department=departments[person.department] if scoped and person.department else None,
            )
    for number in range(1, EXTRA_STAFF + 1):
        User.objects.create_user(
            email=f"staff.{number:02d}@demo.metc", full_name=f"{EXTRA_STAFF_NAME} {number:02d}"
        )
    return {"departments": len(departments), "accounts": ACCOUNTS}
