"""The student list by what is owed: narrowed to who owes or not, ordered by it, and summed.

The charges are made directly: these tests are about reading them, not raising them.
"""

from decimal import Decimal

import pytest

from apps.access.models import Role
from apps.college.models import AcademicYear, Program, Term
from apps.fees.models import Charge
from apps.identity.models import User
from apps.payments.tests.paying import pay
from apps.students.models import Enrollment
from conftest import Assign, ClientFor, MakeUser, enroll_directly

BY_OWED = "/api/v1/fees/students/"
TOTAL = "/api/v1/fees/students/owed-total/"


def charge(enrollment: Enrollment, net: str, paid: str = "0.00", *, half: int = 1) -> None:
    """A charge on the enrollment, and what of it was paid, paid by a receipt as at the desk."""
    made = Charge.objects.create(
        enrollment=enrollment,
        term=Term.objects.get(year=enrollment.admission_year, half=half),
        fee_type="tuition",
        currency_id=enrollment.currency_id,
        original=Decimal(net),
        net=Decimal(net),
        created_by=enrollment.created_by,
    )
    if Decimal(paid) > 0:
        pay(enrollment.created_by, [made], paid)


def numbers(answer) -> list[str]:  # type: ignore[no-untyped-def]
    assert answer.status_code == 200, answer.content
    return [row["system_no"] for row in answer.json()["results"]]


@pytest.fixture
def owing(
    chief: User, program: Program, ba_program: Program, year: AcademicYear
) -> list[Enrollment]:
    """Five students: two owe pounds, one dollars, one paid all, one has no charge; one in BA."""
    small = enroll_directly(program, year, chief)
    large = enroll_directly(program, year, chief, serial=2)
    dollars = enroll_directly(program, year, chief, serial=3, currency_id="USD")
    settled = enroll_directly(program, year, chief, serial=4)
    enroll_directly(program, year, chief, serial=5)
    outside = enroll_directly(ba_program, year, chief)
    charge(small, "100000.00", "70000.00")
    charge(large, "300000.00")
    charge(large, "200000.00", "50000.00", half=2)
    charge(dollars, "700.00")
    charge(settled, "50000.00", "50000.00")
    charge(outside, "900000.00")
    return [small, large, dollars, settled, outside]


@pytest.mark.django_db
def test_the_list_narrows_to_who_owes_and_to_who_owes_nothing(
    client_for: ClientFor, chief: User, owing: list[Enrollment]
) -> None:
    client = client_for(chief)

    assert numbers(client.get(BY_OWED, {"owes": "yes"})) == [
        "BA-00001",
        "IT-00001",
        "IT-00002",
        "IT-00003",
    ]
    # Paid in full, and never charged, owe nothing alike.
    assert numbers(client.get(BY_OWED, {"owes": "no"})) == ["IT-00004", "IT-00005"]
    assert len(numbers(client.get(BY_OWED, {"owes": "nonsense"}))) == 6
    # The filters of the student list still apply under it.
    assert numbers(client.get(BY_OWED, {"owes": "yes", "q": "IT-00002"})) == ["IT-00002"]


@pytest.mark.django_db
def test_ordered_by_what_is_owed_currency_by_currency_the_largest_first(
    client_for: ClientFor, chief: User, owing: list[Enrollment]
) -> None:
    answer = client_for(chief).get(BY_OWED, {"order": "owed"})

    # Pounds first by the code, the largest first, then dollars: two currencies never compared.
    # Owing nothing, by number, closes the pounds.
    assert numbers(answer) == [
        "BA-00001",
        "IT-00002",
        "IT-00001",
        "IT-00004",
        "IT-00005",
        "IT-00003",
    ]


@pytest.mark.django_db
def test_the_total_is_the_whole_list_currency_by_currency(
    client_for: ClientFor, chief: User, registrar: User, owing: list[Enrollment]
) -> None:
    assert client_for(chief).get(TOTAL).json() == [
        {"currency": "SDG", "owed": "1380000.00"},
        {"currency": "USD", "owed": "700.00"},
    ]
    # Inside the caller's departments: the IT registrar does not count the BA student.
    assert client_for(registrar).get(TOTAL).json() == [
        {"currency": "SDG", "owed": "480000.00"},
        {"currency": "USD", "owed": "700.00"},
    ]
    # Narrowed as the list is: one student, one currency.
    assert client_for(chief).get(TOTAL, {"q": "IT-00001"}).json() == [
        {"currency": "SDG", "owed": "30000.00"}
    ]
    assert client_for(chief).get(TOTAL, {"owes": "no"}).json() == []


@pytest.mark.django_db
def test_out_of_scope_rows_are_left_out_and_a_reader_of_no_files_is_refused(
    client_for: ClientFor,
    make_user: MakeUser,
    assign: Assign,
    registrar: User,
    owing: list[Enrollment],
) -> None:
    assert "BA-00001" not in numbers(client_for(registrar).get(BY_OWED, {"owes": "yes"}))
    admin = make_user("مدير النظام")
    assign(admin, Role.SYSTEM_ADMIN)
    assert client_for(admin).get(BY_OWED).status_code == 403
    assert client_for(admin).get(TOTAL).status_code == 403
