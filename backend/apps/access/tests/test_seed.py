import pytest
from django.core.management import call_command
from django.core.management.base import CommandError
from django.test import override_settings
from rest_framework.test import APIClient

from apps.access import policy, seed
from apps.access.models import Role
from apps.college import services as college
from apps.college.models import AcademicYear, Department, Program, ProgramTariff
from apps.identity import mfa
from apps.identity.models import User
from conftest import code_for


@pytest.fixture
def debug(settings) -> None:  # type: ignore[no-untyped-def]
    settings.DEBUG = True


@pytest.mark.django_db
def test_seed_builds_a_dataset_where_every_role_is_usable(debug: None, api: APIClient) -> None:
    call_command("seed_demo")

    assert Department.objects.count() == 3
    assert User.objects.count() == seed.ACCOUNTS
    admin = User.objects.get(email="admin@demo.metc")
    clerk = User.objects.get(email="registrar.it@demo.metc")
    assert policy.has_role(admin, Role.SYSTEM_ADMIN)
    assert policy.department_scope(clerk, Role.REGISTRAR) == {Department.objects.get(code="IT").pk}
    assert mfa.is_enabled(admin)
    assert not mfa.is_enabled(User.objects.get(email="dean@demo.metc"))
    # The accounts list needs more than one page of fifty for paging to be tried by hand.
    assert seed.ACCOUNTS > 50
    assert not User.objects.get(email="staff.01@demo.metc").has_usable_password()
    # The directory a registrar needs before the first student: an open year and priced programs.
    year = AcademicYear.objects.get()
    assert (year.name, year.status, year.terms.count()) == ("2026-2027", "open", 2)
    assert college.registration_fee(year) == seed.REGISTRATION_FEE
    assert Program.objects.count() == len(seed.PROGRAMS)
    assert ProgramTariff.objects.count() == 2 * sum(1 for c in seed.PROGRAMS if c.tuition)

    plain = api.post(
        "/api/v1/auth/login/",
        {"email": "registrar.it@demo.metc", "password": seed.DEMO_PASSWORD},
        format="json",
    )
    privileged = APIClient().post(
        "/api/v1/auth/login/",
        {"email": "admin@demo.metc", "password": seed.DEMO_PASSWORD, "otp": code_for(admin)},
        format="json",
    )
    assert plain.status_code == 200
    assert privileged.status_code == 200


# Resetting truncates tables, which PostgreSQL refuses inside the transaction that
# normally wraps a test.
@pytest.mark.django_db(transaction=True)
def test_seed_refuses_to_mix_with_existing_data_unless_reset(debug: None) -> None:
    call_command("seed_demo")
    User.objects.create_user(email="extra@example.com", full_name="إضافي")

    with pytest.raises(CommandError):
        call_command("seed_demo")
    assert User.objects.filter(email="extra@example.com").exists()

    call_command("seed_demo", reset=True)
    assert not User.objects.filter(email="extra@example.com").exists()
    assert User.objects.count() == seed.ACCOUNTS


@pytest.mark.django_db
@override_settings(DEBUG=False)
def test_seed_and_code_helper_never_run_outside_debug() -> None:
    with pytest.raises(CommandError):
        call_command("seed_demo")
    with pytest.raises(CommandError):
        call_command("dev_code", "admin@demo.metc")
    with pytest.raises(RuntimeError):
        seed.seed()
    assert not User.objects.exists()


@pytest.mark.django_db
def test_the_code_helper_prints_a_code_the_server_accepts(
    debug: None, api: APIClient, capsys: pytest.CaptureFixture[str]
) -> None:
    call_command("seed_demo", e2e=True)
    capsys.readouterr()  # drop the seed's own message

    for _ in range(3):
        call_command("dev_code", "finance@demo.metc")
        code = capsys.readouterr().out.strip()
        response = APIClient().post(
            "/api/v1/auth/login/",
            {"email": "finance@demo.metc", "password": seed.DEMO_PASSWORD, "otp": code},
            format="json",
        )
        assert response.status_code == 200, "Each call offers a code that was not used yet."
