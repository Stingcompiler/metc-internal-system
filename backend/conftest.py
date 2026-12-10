"""Shared fixtures. Setup data is created directly; behaviour is tested through services."""

import time
from collections.abc import Callable
from typing import Any

import pytest
from django.core.cache import cache
from django_otp.oath import TOTP
from django_otp.plugins.otp_totp.models import TOTPDevice
from rest_framework.test import APIClient
from rest_framework_simplejwt.tokens import RefreshToken

from apps.access.models import PRIVILEGED_ROLES, RoleAssignment
from apps.college.models import Department
from apps.identity.models import User


def enable_second_factor(user: User) -> TOTPDevice:
    device, _ = TOTPDevice.objects.get_or_create(
        user=user, confirmed=True, defaults={"name": "authenticator"}
    )
    return device


def code_for(user: User, *, steps_ahead: int = 0, confirmed: bool = True) -> str:
    """The code the user's authenticator app would show now, or a few steps from now."""
    device = TOTPDevice.objects.get(user=user, confirmed=confirmed)
    totp = TOTP(device.bin_key, device.step, device.t0, device.digits, device.drift)
    totp.time = time.time() + steps_ahead * device.step
    return str(totp.token()).zfill(device.digits)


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
        # Most tests are not about the second factor, so privileged users get one here.
        if extra.pop("mfa", True) and role in PRIVILEGED_ROLES:
            enable_second_factor(user)
        return RoleAssignment.objects.create(user=user, role=role, department=department, **extra)

    return _assign


@pytest.fixture
def it_department(db: None) -> Department:
    return Department.objects.create(code="IT", name="تقانة المعلومات")


@pytest.fixture
def business_department(db: None) -> Department:
    return Department.objects.create(code="BA", name="إدارة الأعمال")


def enroll_directly(
    program: Any, year: Any, actor: User, *, serial: int = 1, **changes: Any
) -> Any:
    """A student file with one enrollment, made directly for tests that are not about admission."""
    from apps.students.models import Enrollment, PriorCertificateType, Student

    certificate = PriorCertificateType.objects.get(code="sudanese")
    code = program.department.code
    student = Student.objects.create(
        system_no=f"{code}-{serial:05d}",
        name_ar=changes.pop("name_ar", "سارة عثمان الطيب"),
        name_en=changes.pop("name_en", "Sara Osman Eltayeb"),
        name_search=changes.pop("name_search", "ساره عثمان الطيب sara osman eltayeb"),
        birth_date="2006-03-14",
        nationality="سودانية",
        id_document_kind="national_id",
        id_document_no=f"{code}{serial:09d}",
        phone="0912345678",
        guardian_name="عثمان الطيب",
        guardian_phone="0123456789",
        prior_certificate_type=certificate,
        prior_certificate_date="2025-06-30",
        created_by=actor,
    )
    return Enrollment.objects.create(
        student=student,
        program=program,
        admission_year=year,
        study_start_year=year,
        admission_path="regular",
        currency_id=changes.pop("currency_id", "SDG"),
        tuition_annual_base=changes.pop("tuition_annual_base", "600000.00"),
        tuition_annual_net=changes.pop("tuition_annual_net", "600000.00"),
        created_by=actor,
        **changes,
    )
