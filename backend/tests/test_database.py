"""Guarantees the rest of the system relies on from the database itself.

If one of these fails, the environment is wrong, not the application: the
database must be PostgreSQL, UTF-8, and created with a locale in which Arabic
letters count as letters (so trigram search on names works).
"""

import pytest
from django.db import connection


@pytest.mark.django_db
def test_database_is_postgresql_in_utf8() -> None:
    assert connection.vendor == "postgresql"
    with connection.cursor() as cursor:
        cursor.execute("SHOW server_encoding")
        assert cursor.fetchone() == ("UTF8",)


@pytest.mark.django_db
def test_locale_treats_arabic_letters_as_letters() -> None:
    with connection.cursor() as cursor:
        cursor.execute("SELECT datctype FROM pg_database WHERE datname = current_database()")
        (ctype,) = cursor.fetchone()
    assert ctype not in {"C", "POSIX"}, "With a C locale, trigram search ignores Arabic letters."


@pytest.mark.django_db
def test_trigram_similarity_works_on_arabic_names() -> None:
    with connection.cursor() as cursor:
        cursor.execute("CREATE EXTENSION IF NOT EXISTS pg_trgm")
        cursor.execute("SELECT similarity('محمد احمد علي', 'محمد احمد عثمان')")
        (near,) = cursor.fetchone()
        cursor.execute("SELECT similarity('محمد احمد علي', 'ساره عثمان حسن')")
        (far,) = cursor.fetchone()
        cursor.execute("SELECT array_length(show_trgm('محمد'), 1)")
        (trigram_count,) = cursor.fetchone()

    assert trigram_count is not None
    assert trigram_count > 0
    assert near > 0.4
    assert far < near


@pytest.mark.django_db
def test_decimal_amounts_round_trip_without_float_error() -> None:
    with connection.cursor() as cursor:
        cursor.execute("SELECT (0.10::numeric(18,2) + 0.20::numeric(18,2))::text")
        assert cursor.fetchone() == ("0.30",)
