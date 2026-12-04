import pytest

from apps.access.models import Role
from apps.college import services as college
from apps.college.models import AcademicYear, CertificateKind, Department, Program
from apps.identity.models import User
from apps.students.models import Enrollment
from apps.students.tests.conftest import (  # noqa: F401 - fixtures shared with the students tests
    accountant,
    admit,
    ba_program,
    chief,
    program,
    registrar,
    year,
)
from conftest import Assign, MakeUser


@pytest.fixture
def ba_registrar(make_user: MakeUser, assign: Assign, business_department: Department) -> User:
    user = make_user("مسجل إدارة الأعمال")
    assign(user, Role.REGISTRAR, business_department)
    return user


@pytest.fixture
def finance_manager(make_user: MakeUser, assign: Assign) -> User:
    user = make_user("المدير المالي")
    assign(user, Role.FINANCE_MANAGER)
    return user


@pytest.fixture
def academic(make_user: MakeUser, assign: Assign) -> User:
    user = make_user("الشؤون العلمية")
    assign(user, Role.ACADEMIC_AFFAIRS)
    return user


@pytest.fixture
def enrollment(registrar: User, program: Program, year: AcademicYear) -> Enrollment:  # noqa: F811
    """A student of information technology."""
    return admit(registrar, program, year).enrollments.get()


@pytest.fixture
def ba_enrollment(
    chief: User,  # noqa: F811
    ba_program: Program,  # noqa: F811
    year: AcademicYear,  # noqa: F811
) -> Enrollment:
    """A student of business administration, outside the IT registrar's departments."""
    student = admit(
        chief,
        ba_program,
        year,
        id_document_no="119-0000-0002",
        name_ar="سارة عمر حسن",
        name_en="Sara Omar Hassan",
    )
    return student.enrollments.get()


@pytest.fixture
def transcript(chief: User) -> CertificateKind:  # noqa: F811
    return college.add_certificate_kind(actor=chief, name="كشف درجات")


@pytest.fixture
def graduation(chief: User) -> CertificateKind:  # noqa: F811
    """A kind printed with the passport number."""
    return college.add_certificate_kind(actor=chief, name="شهادة تخرج", needs_passport=True)
