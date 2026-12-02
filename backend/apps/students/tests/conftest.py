from datetime import date
from decimal import Decimal
from typing import Any

import pytest

from apps.access.models import Role
from apps.college.models import AcademicYear, Department, Program, ProgramTariff, Term
from apps.identity.models import User
from apps.students import services
from apps.students.models import PriorCertificateType, Student
from conftest import Assign, MakeUser

TUITION = {"SDG": Decimal("600000.00"), "USD": Decimal("600.00")}


@pytest.fixture
def chief(make_user: MakeUser, assign: Assign) -> User:
    user = make_user("كبير المسجلين")
    assign(user, Role.CHIEF_REGISTRAR)
    return user


@pytest.fixture
def registrar(make_user: MakeUser, assign: Assign, it_department: Department) -> User:
    user = make_user("مسجل تقانة المعلومات")
    assign(user, Role.REGISTRAR, it_department)
    return user


@pytest.fixture
def accountant(make_user: MakeUser, assign: Assign, it_department: Department) -> User:
    user = make_user("محاسب تقانة المعلومات")
    assign(user, Role.ACCOUNTANT, it_department)
    return user


@pytest.fixture
def year(chief: User) -> AcademicYear:
    year = AcademicYear.objects.create(start_year=2026, opened_by=chief)
    for half in Term.Half:
        Term.objects.create(year=year, half=half)
    return year


def priced(department: Department, year: AcademicYear, chief: User, **changes: Any) -> Program:
    program = Program.objects.create(
        department=department,
        name=changes.pop("name", "علوم الحاسوب"),
        degree_level=Program.Degree.BACHELOR,
        last_semester_no=changes.pop("last_semester_no", 8),
    )
    for currency, amount in TUITION.items():
        ProgramTariff.objects.create(
            program=program,
            cohort_year=year,
            currency_id=currency,
            annual_amount=amount,
            set_by=chief,
        )
    return program


@pytest.fixture
def program(it_department: Department, year: AcademicYear, chief: User) -> Program:
    return priced(it_department, year, chief)


@pytest.fixture
def ba_program(business_department: Department, year: AcademicYear, chief: User) -> Program:
    return priced(business_department, year, chief, name="إدارة الأعمال")


def certificate(code: str) -> PriorCertificateType:
    return PriorCertificateType.objects.get(code=code)


def admit(actor: User, program: Program, year: AcademicYear, **changes: Any) -> Student:
    """Admit the same synthetic student each time, with whatever the test changes."""
    values: dict[str, Any] = {
        "program_id": program.pk,
        "admission_year_id": year.pk,
        "name_ar": "أحمد إبراهيم مصطفى",
        "name_en": "Ahmed Ibrahim Mustafa",
        "birth_date": date(2006, 3, 14),
        "nationality": "سوداني",
        "id_document_kind": "national_id",
        "id_document_no": "119-8765-4321",
        "phone": "0912 345 678",
        "guardian_name": "إبراهيم مصطفى",
        "guardian_phone": "+249123456789",
        "prior_certificate_type_id": certificate("sudanese").pk,
        "prior_certificate_date": date(2025, 6, 30),
    }
    return services.admit_student(actor=actor, **{**values, **changes})
