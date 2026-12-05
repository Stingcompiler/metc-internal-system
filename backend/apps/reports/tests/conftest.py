"""The certificates tests' people, programs and kinds, shared with the reports tests."""

from apps.certificates.tests.conftest import (
    academic,
    ba_enrollment,
    ba_registrar,
    enrollment,
    finance_manager,
    graduation,
    transcript,
)
from apps.fees.tests.conftest import dollar_enrollment, fee, first_term, second_term
from apps.students.tests.conftest import (
    accountant,
    ba_program,
    chief,
    program,
    registrar,
    year,
)

__all__ = [
    "academic",
    "accountant",
    "ba_enrollment",
    "ba_program",
    "ba_registrar",
    "chief",
    "dollar_enrollment",
    "enrollment",
    "fee",
    "finance_manager",
    "first_term",
    "graduation",
    "program",
    "registrar",
    "second_term",
    "transcript",
    "year",
]
