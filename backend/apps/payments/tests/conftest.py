from decimal import Decimal
from typing import Any

import pytest

from apps.access.models import Role
from apps.college.models import Department, Term
from apps.fees.tests.conftest import (  # noqa: F401 - fixtures shared with the fees tests
    dollar_enrollment,
    enrollment,
    fee,
    first_term,
    second_term,
)
from apps.identity.models import User
from apps.payments import services
from apps.payments.models import Receipt
from apps.permits.models import Permit
from apps.permits.tests.conftest import (  # noqa: F401 - fixtures shared with the permits tests
    ba_registrar,
    finance_manager,
    issue,
    registered,
)
from apps.students.models import Enrollment
from apps.students.tests.conftest import (  # noqa: F401 - fixtures shared with the students tests
    accountant,
    ba_program,
    chief,
    program,
    registrar,
    year,
)
from apps.treasury.models import CashSession
from apps.treasury.tests.conftest import keeper, open_today  # noqa: F401
from conftest import Assign, MakeUser

KEY = "receipt-attempt-key-0001"
OTHER_KEY = "receipt-attempt-key-0002"


def cash(amount: str, currency: str = "USD") -> list[services.Part]:
    return [services.Part("cash", currency, Decimal(amount))]


def collect(actor: User, permit: Permit, **changes: Any) -> Receipt:
    """Collect the whole permit in cash, unless told otherwise."""
    values: dict[str, Any] = {
        "permit_id": permit.pk,
        "parts": cash(str(permit.total), permit.currency_id),
        "attempt_key": KEY,
    }
    return services.collect(actor=actor, **{**values, **changes})


@pytest.fixture
def box(keeper: User) -> CashSession:  # noqa: F811
    """Today's cash box, open with nothing in it."""
    return open_today(keeper)


@pytest.fixture
def permit(registrar: User, registered: Enrollment, first_term: Term) -> Permit:  # noqa: F811
    """The plan's example: a permit for the first term's 50 registration and 300 tuition."""
    return issue(registrar, registered, first_term)


@pytest.fixture
def ba_accountant(make_user: MakeUser, assign: Assign, business_department: Department) -> User:
    user = make_user("محاسب إدارة الأعمال")
    assign(user, Role.ACCOUNTANT, business_department)
    return user
