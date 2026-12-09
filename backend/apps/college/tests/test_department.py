import pytest
from django.db import IntegrityError, transaction

from apps.college.models import Department


@pytest.mark.django_db
def test_code_is_stored_in_upper_case_and_trimmed() -> None:
    department = Department.objects.create(code=" it ", name="  تقانة المعلومات ")

    assert department.code == "IT"
    assert department.name == "تقانة المعلومات"
    assert str(department) == "تقانة المعلومات"


@pytest.mark.django_db
def test_code_is_unique() -> None:
    Department.objects.create(code="IT", name="تقانة المعلومات")

    with pytest.raises(IntegrityError), transaction.atomic():
        Department.objects.create(code="it", name="قسم آخر")


@pytest.mark.django_db
def test_database_rejects_a_lowercase_code_even_if_code_skips_save() -> None:
    with pytest.raises(IntegrityError), transaction.atomic():
        Department.objects.bulk_create([Department(code="it", name="قسم")])


@pytest.mark.django_db
def test_database_rejects_a_blank_name() -> None:
    with pytest.raises(IntegrityError), transaction.atomic():
        Department.objects.bulk_create([Department(code="XX", name="")])
