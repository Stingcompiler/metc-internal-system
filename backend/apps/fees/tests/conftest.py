from datetime import date
from decimal import Decimal

import pytest

from apps.college.models import AcademicYear, FeeRate, FeeType, Program, Term
from apps.identity.models import User
from apps.students.models import Enrollment
from apps.students.tests.conftest import (  # noqa: F401 - fixtures shared with the students tests
    accountant,
    admit,
    ba_program,
    certificate,
    chief,
    program,
    registrar,
    year,
)

FEE = {"SDG": Decimal("100000.00"), "USD": Decimal("100.00")}


def set_fee(
    year: AcademicYear,  # noqa: F811 - the argument, not the fixture
    actor: User,
    amounts: dict[str, Decimal] | None = None,
    *,
    on: date = date(2026, 1, 1),
) -> None:
    for currency, amount in (amounts or FEE).items():
        FeeRate.objects.create(
            fee_type=FeeType.REGISTRATION,
            year=year,
            currency_id=currency,
            amount=amount,
            effective_from=on,
            set_by=actor,
        )


@pytest.fixture
def fee(year: AcademicYear, chief: User) -> dict[str, Decimal]:  # noqa: F811
    set_fee(year, chief)
    return FEE


@pytest.fixture
def first_term(year: AcademicYear, fee: dict[str, Decimal]) -> Term:  # noqa: F811
    return year.terms.get(half=1)


@pytest.fixture
def second_term(year: AcademicYear, fee: dict[str, Decimal]) -> Term:  # noqa: F811
    return year.terms.get(half=2)


@pytest.fixture
def enrollment(registrar: User, program: Program, year: AcademicYear) -> Enrollment:  # noqa: F811
    """A Sudanese-certificate student in the IT program: tuition 600,000 pounds a year."""
    return admit(registrar, program, year).enrollments.get()


@pytest.fixture
def dollar_enrollment(
    registrar: User,  # noqa: F811
    program: Program,  # noqa: F811
    year: AcademicYear,  # noqa: F811
) -> Enrollment:
    """The plan's example: tuition 600 and registration 100 a year, in dollars."""
    student = admit(
        registrar,
        program,
        year,
        id_document_no="P7700001",
        name_ar="منى خالد عبد الله",
        name_en="Mona Khalid Abdalla",
        prior_certificate_type_id=certificate("foreign").pk,
    )
    return student.enrollments.get()
