"""Shared fixtures. Setup data is created directly; behaviour is tested through services."""

from collections.abc import Callable
from typing import Any

import pytest
from django.core.cache import cache
from rest_framework.test import APIClient
from rest_framework_simplejwt.tokens import RefreshToken

from apps.access.models import RoleAssignment
from apps.college.models import Department
from apps.identity.models import User

MakeUser = Callable[..., User]
Assign = Callable[..., RoleAssignment]
ClientFor = Callable[[User], APIClient]


@pytest.fixture(autouse=True)
def _clear_throttle_counters() -> None:
    """Rate-limit counters live in the cache; one test must not use up another's allowance."""
    cache.clear()


@pytest.fixture(autouse=True)
def _fast_password_hashing(settings: Any) -> None:
    """Hashing strength is not under test here, and Argon2 would slow every sign-in."""
    settings.PASSWORD_HASHERS = ["django.contrib.auth.hashers.MD5PasswordHasher"]


@pytest.fixture
def api() -> APIClient:
    return APIClient()


@pytest.fixture
def client_for(db: None) -> ClientFor:
    """A client carrying a real access token for the user, as the web app would send it."""

    def _client(user: User) -> APIClient:
        client = APIClient()
        token = RefreshToken.for_user(user).access_token
        client.credentials(HTTP_AUTHORIZATION=f"Bearer {token}")
        return client

    return _client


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
