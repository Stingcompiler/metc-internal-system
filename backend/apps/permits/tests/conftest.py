from datetime import date, timedelta
from decimal import Decimal
from typing import Any

import pytest
from django.utils import timezone

from apps.access.models import Role
from apps.college.models import Department, Term
from apps.fees import services as fees
from apps.fees.tests.conftest import (  # noqa: F401 - fixtures shared with the fees tests
    dollar_enrollment,
    enrollment,
    fee,
    first_term,
    second_term,
)
from apps.identity.models import User
from apps.permits import services
from apps.permits.models import Permit
from apps.students.models import Enrollment
from apps.students.tests.conftest import (  # noqa: F401 - fixtures shared with the students tests
    accountant,
    ba_program,
    chief,
    program,
    registrar,
    year,
)
from conftest import Assign, MakeUser

KEY = "permit-attempt-key-0001"
OTHER_KEY = "permit-attempt-key-0002"


def next_week() -> date:
    return timezone.localdate() + timedelta(days=7)


def issue(actor: User, enrollment: Enrollment, term: Term, **changes: Any) -> Permit:  # noqa: F811
    values: dict[str, Any] = {
        "enrollment_id": enrollment.pk,
        "term_id": term.pk,
        "expires_on": next_week(),
        "attempt_key": KEY,
    }
    return services.issue_permit(actor=actor, **{**values, **changes})


def lines(permit: Permit) -> list[tuple[str, Decimal]]:
    """Each line as (fee type, amount), in the order written."""
    return [(line.charge.fee_type, line.amount) for line in permit.lines.order_by("id")]


@pytest.fixture
def registered(
    registrar: User,  # noqa: F811
    dollar_enrollment: Enrollment,  # noqa: F811
    first_term: Term,  # noqa: F811
) -> Enrollment:
    """The plan's example, registered: 50 registration and 300 tuition a term, in dollars."""
    fees.register_for_term(
        actor=registrar, enrollment_id=dollar_enrollment.pk, term_id=first_term.pk, semester_no=1
    )
    return dollar_enrollment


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
