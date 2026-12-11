import pytest

from apps.access.models import Role
from apps.college.models import Department
from apps.identity.models import User
from conftest import Assign, MakeUser


@pytest.fixture
def finance_manager(make_user: MakeUser, assign: Assign) -> User:
    user = make_user("المدير المالي")
    assign(user, Role.FINANCE_MANAGER)
    return user


@pytest.fixture
def keeper(make_user: MakeUser, assign: Assign) -> User:
    user = make_user("أمين الخزينة")
    assign(user, Role.TREASURY_OPERATOR)
    return user


@pytest.fixture
def accountant(make_user: MakeUser, assign: Assign, it_department: Department) -> User:
    user = make_user("محاسب تقانة المعلومات")
    assign(user, Role.ACCOUNTANT, it_department)
    return user


@pytest.fixture
def dean(make_user: MakeUser, assign: Assign) -> User:
    user = make_user("العميد")
    assign(user, Role.DEAN)
    return user
