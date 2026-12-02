from decimal import Decimal

import pytest

from apps.access.models import Role
from apps.college.models import AcademicYear, Department, Program, Term
from apps.identity.models import User
from conftest import Assign, MakeUser

FEE = {"SDG": Decimal("100000.00"), "USD": Decimal("100.00")}
TUITION = {"SDG": Decimal("600000.00"), "USD": Decimal("600.00")}


@pytest.fixture
def chief(make_user: MakeUser, assign: Assign) -> User:
    user = make_user("كبير المسجلين")
    assign(user, Role.CHIEF_REGISTRAR)
    return user


@pytest.fixture
def registrar(make_user: MakeUser, assign: Assign, it_department: Department) -> User:
    """A department registrar: inside the registry, yet not its chief."""
    user = make_user("مسجل القسم")
    assign(user, Role.REGISTRAR, it_department)
    return user


@pytest.fixture
def program(it_department: Department) -> Program:
    return Program.objects.create(
        department=it_department,
        name="علوم الحاسوب",
        degree_level=Program.Degree.BACHELOR,
        last_semester_no=8,
    )


@pytest.fixture
def year(chief: User) -> AcademicYear:
    """An open year made directly, for tests that are not about opening one."""
    year = AcademicYear.objects.create(start_year=2026, opened_by=chief)
    for half in Term.Half:
        Term.objects.create(year=year, half=half)
    return year
