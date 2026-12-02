import pytest
from django.core.management import call_command
from django.db import DataError, IntegrityError, transaction

from apps.treasury.models import Currency


@pytest.mark.django_db
def test_the_college_starts_with_the_pound_as_base_and_the_dollar() -> None:
    assert list(Currency.objects.values_list("code", "is_base")) == [("SDG", True), ("USD", False)]


@pytest.mark.django_db
def test_a_currency_is_added_as_a_row_and_its_code_is_kept_in_capitals() -> None:
    riyal = Currency.objects.create(code=" sar ", name="الريال السعودي")

    assert riyal.code == "SAR"
    assert Currency.objects.filter(is_active=True).count() == 3


@pytest.mark.django_db
def test_there_is_only_one_base_currency() -> None:
    with pytest.raises(IntegrityError), transaction.atomic():
        Currency.objects.create(code="EUR", name="اليورو", is_base=True)


@pytest.mark.django_db
@pytest.mark.parametrize("code", ["US", "USDT", "U$D", "123", ""])
def test_a_code_that_is_not_three_letters_is_refused_by_the_database(code: str) -> None:
    with pytest.raises((IntegrityError, DataError)), transaction.atomic():
        Currency.objects.create(code=code, name="عملة")


@pytest.mark.django_db
def test_two_currencies_cannot_share_a_code_or_a_name() -> None:
    with pytest.raises(IntegrityError), transaction.atomic():
        Currency.objects.create(code="USD", name="دولار آخر")
    with pytest.raises(IntegrityError), transaction.atomic():
        Currency.objects.create(code="USX", name="الدولار الأمريكي")


# Emptying the tables is what `make seed` and every transactional test do.
@pytest.mark.django_db(transaction=True)
def test_the_two_currencies_are_back_after_the_tables_are_emptied() -> None:
    Currency.objects.create(code="SAR", name="الريال السعودي")

    call_command("flush", interactive=False, verbosity=0)

    assert list(Currency.objects.values_list("code", "is_base")) == [("SDG", True), ("USD", False)]
