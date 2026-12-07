from typing import Any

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


def refused_as(message: str, action: Any) -> None:
    """The database refuses the write, and for this reason."""
    with pytest.raises(IntegrityError, match=message), transaction.atomic():
        action()


@pytest.mark.django_db
def test_a_currency_is_never_removed_and_keeps_its_code() -> None:
    Currency.objects.create(code="SAR", name="الريال السعودي")
    riyal = Currency.objects.filter(code="SAR")

    refused_as("currency SAR is never removed", riyal.delete)
    refused_as("currency SAR keeps its code", lambda: riyal.update(code="SAX"))
    refused_as("currency SAR keeps its code", lambda: riyal.update(id=riyal.get().pk + 100))

    # Its name and whether it is in use are the college's to change.
    assert riyal.update(name="ريال", is_active=False) == 1


@pytest.mark.django_db
def test_the_base_currency_stays_the_base() -> None:
    # Review finding F-014: with the mark lifted nothing is the base and every stored
    # rate has nothing to be read against; set on the dollar, every rate reads upside down.
    refused_as(
        "which currency is the base never changes",
        lambda: Currency.objects.filter(code="SDG").update(is_base=False),
    )
    refused_as(
        "which currency is the base never changes",
        lambda: Currency.objects.filter(code="USD").update(is_base=True),
    )

    assert list(Currency.objects.values_list("code", "is_base")) == [("SDG", True), ("USD", False)]


# Emptying the tables is what `make seed` and every transactional test do.
@pytest.mark.django_db(transaction=True)
def test_the_two_currencies_are_back_after_the_tables_are_emptied() -> None:
    Currency.objects.create(code="SAR", name="الريال السعودي")

    call_command("flush", interactive=False, verbosity=0)

    assert list(Currency.objects.values_list("code", "is_base")) == [("SDG", True), ("USD", False)]
