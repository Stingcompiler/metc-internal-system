"""Shared fixtures. Setup data is created directly; behaviour is tested through services."""

from collections.abc import Callable
from typing import Any

import pytest

from apps.access.models import RoleAssignment
from apps.college.models import Department
from apps.identity.models import User

MakeUser = Callable[..., User]
Assign = Callable[..., RoleAssignment]


@pytest.fixture
def make_user(db: None) -> MakeUser:
    counter = {"n": 0}

    def _make(full_name: str = "موظف", **extra: Any) -> User:
        counter["n"] += 1
        email = extra.pop("email", f"user{counter['n']}@example.com")
        return User.objects.create_user(email=email, full_name=full_name, **extra)

    return _make


@pytest.fixture
def assign(db: None) -> Assign:
    def _assign(
        user: User, role: str, department: Department | None = None, **extra: Any
    ) -> RoleAssignment:
        return RoleAssignment.objects.create(user=user, role=role, department=department, **extra)

    return _assign


@pytest.fixture
def it_department(db: None) -> Department:
    return Department.objects.create(code="IT", name="تقانة المعلومات")


@pytest.fixture
def business_department(db: None) -> Department:
    return Department.objects.create(code="BA", name="إدارة الأعمال")
