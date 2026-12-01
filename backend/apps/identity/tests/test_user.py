import pytest
from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError
from django.db import IntegrityError, transaction

from apps.identity.models import User


def test_the_project_uses_the_custom_user_model() -> None:
    assert get_user_model() is User


@pytest.mark.django_db
def test_create_user_normalises_email_and_keeps_the_full_name() -> None:
    user = User.objects.create_user(
        email="Amna@Example.COM", full_name="  آمنة محمد أحمد  ", password="a-long-passphrase"
    )

    assert user.email == "amna@example.com"
    assert user.full_name == "آمنة محمد أحمد"
    assert str(user) == "آمنة محمد أحمد"
    assert user.check_password("a-long-passphrase")
    assert user.is_active
    assert not user.is_staff
    assert not user.is_superuser
    assert user.ui_theme == User.Theme.SYSTEM


@pytest.mark.django_db
def test_full_name_is_required_because_it_is_printed_on_receipts() -> None:
    with pytest.raises(ValueError, match="full name"):
        User.objects.create_user(email="a@example.com", full_name="   ")


@pytest.mark.django_db
def test_database_rejects_a_blank_full_name_even_if_code_skips_validation() -> None:
    with pytest.raises(IntegrityError), transaction.atomic():
        User.objects.bulk_create([User(email="b@example.com", full_name="")])


@pytest.mark.django_db
def test_email_is_unique_regardless_of_case() -> None:
    User.objects.create_user(email="one@example.com", full_name="موظف أول")

    with pytest.raises(ValidationError):
        User.objects.create_user(email="ONE@example.com", full_name="موظف ثانٍ")


@pytest.mark.django_db
def test_database_rejects_an_email_that_is_not_lowercase() -> None:
    with pytest.raises(IntegrityError), transaction.atomic():
        User.objects.bulk_create([User(email="Mixed@Example.com", full_name="موظف")])


@pytest.mark.django_db
def test_unknown_theme_is_rejected() -> None:
    with pytest.raises(ValidationError):
        User.objects.create_user(email="c@example.com", full_name="موظف", ui_theme="neon")


@pytest.mark.django_db
def test_create_superuser_sets_both_flags() -> None:
    admin = User.objects.create_superuser(
        email="admin@example.com", full_name="مدير النظام", password="a-long-passphrase"
    )

    assert admin.is_staff
    assert admin.is_superuser
