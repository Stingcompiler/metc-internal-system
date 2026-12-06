"""A student the college already had, opened as its records stood at start-up (plan §14).

The file comes from `students.open_imported_file`, the figures from
`fees.open_balance`. The import's posting command calls both in one
transaction, holding the permission and the approvals; these tests call them
as it does.
"""

from datetime import date
from decimal import Decimal
from typing import Any

import pytest
from django.db import IntegrityError, connection, transaction

from apps.college.models import AcademicYear, FeeType, Program, Term
from apps.college.tests.closing import as_closed
from apps.fees import services
from apps.fees.models import Charge, CreditEntry, OpeningBalance
from apps.fees.services import OpeningLine
from apps.identity.models import User
from apps.kernel.errors import Conflict, InvalidInput, InvalidState, NotAllowed
from apps.payments.services import _left_on
from apps.students import services as students
from apps.students.models import Enrollment, TermRegistration
from apps.students.tests.conftest import certificate
from conftest import Assign, MakeUser

TUITION = Decimal("500000.00")


@pytest.fixture
def last_year(chief: User) -> AcademicYear:
    """The year before the open one, closed before the college began on the system."""
    year = AcademicYear.objects.create(start_year=2025, opened_by=chief, **as_closed(chief))
    for half in Term.Half:
        Term.objects.create(year=year, half=half)
    return year


def term(year: AcademicYear, half: int) -> Term:
    return year.terms.get(half=half)


def open_file(actor: User, program: Program, admitted: AcademicYear, **changes: Any) -> Enrollment:
    """The same synthetic student each time: admitted a year ago, two terms studied."""
    values: dict[str, Any] = {
        "program_id": program.pk,
        "admission_year_id": admitted.pk,
        "study_start_year_id": admitted.pk,
        "identity": {
            "name_ar": "سلمى عثمان الطيب",
            "name_en": "Salma Osman Altayeb",
            "birth_date": date(2005, 9, 1),
            "nationality": "سودانية",
            "id_document_kind": "national_id",
            "id_document_no": "220-1111-0001",
            "university_no": "",
        },
        "contact": {
            "phone": "0911 000 111",
            "email": "",
            "guardian_name": "عثمان الطيب",
            "guardian_phone": "0912 000 222",
            "guardian_address": "",
            "guardian_occupation": "",
        },
        "prior_certificate_type_id": certificate("sudanese").pk,
        "prior_certificate_date": date(2024, 6, 30),
        "tuition_annual_base": TUITION,
        "entry_discount": Decimal("0.00"),
        "registrations": [(term(admitted, 1).pk, 1), (term(admitted, 2).pk, 2)],
    }
    return students.open_imported_file(actor=actor, **{**values, **changes})


# The file.


def test_a_file_opens_in_a_closed_year_and_the_next_term_follows_its_last(
    chief: User, program: Program, last_year: AcademicYear, first_term: Term
) -> None:
    enrollment = open_file(chief, program, last_year)

    assert enrollment.admin_status == Enrollment.Admin.ACTIVE
    assert enrollment.currency_id == "SDG"
    assert enrollment.tuition_annual_net == TUITION
    assert enrollment.student.system_no.startswith("IT-")
    studied = list(TermRegistration.objects.filter(enrollment=enrollment).order_by("term__half"))
    assert [(row.semester_no, row.kind) for row in studied] == [
        (1, TermRegistration.Kind.HISTORICAL),
        (2, TermRegistration.Kind.HISTORICAL),
    ]

    # The system's own next registration is the semester after the last one imported.
    with pytest.raises(InvalidState) as refused:
        services.register_for_term(
            actor=chief, enrollment_id=enrollment.pk, term_id=first_term.pk, semester_no=5
        )
    assert refused.value.code == "SEMESTER_NOT_NEXT"
    services.register_for_term(
        actor=chief, enrollment_id=enrollment.pk, term_id=first_term.pk, semester_no=3
    )
    # Its charges come from the annual tuition the college charged, not a tariff.
    tuition = Charge.objects.get(enrollment=enrollment, term=first_term, fee_type="tuition")
    assert tuition.original == TUITION / 2


def test_a_department_registrar_opens_no_file_outside_their_departments(
    registrar: User, ba_program: Program, last_year: AcademicYear
) -> None:
    with pytest.raises(InvalidState) as refused:
        open_file(registrar, ba_program, last_year)
    assert refused.value.code == "PROGRAM_NOT_FOUND"


def test_finance_opens_no_file(
    make_user: MakeUser, assign: Assign, program: Program, last_year: AcademicYear
) -> None:
    manager = make_user("المدير المالي")
    assign(manager, "finance_manager")
    with pytest.raises(NotAllowed):
        open_file(manager, program, last_year)
    assert not Enrollment.objects.exists()


def test_a_student_already_on_file_is_not_opened_twice(
    chief: User, program: Program, last_year: AcademicYear
) -> None:
    open_file(chief, program, last_year)
    with pytest.raises(Conflict) as refused:
        open_file(chief, program, last_year)
    assert refused.value.code == "STUDENT_EXISTS"
    assert Enrollment.objects.count() == 1


@pytest.mark.parametrize(
    ("studied", "code"),
    [
        ([(1, 2)], "SEMESTER_TERM_MISMATCH"),
        ([(1, 1), (1, 1)], "TERMS_INVALID"),
        ([(1, 3), (2, 2)], "SEMESTERS_GO_BACK"),
        ([(1, 9)], "SEMESTER_OUT_OF_RANGE"),
    ],
)
def test_the_terms_studied_are_checked(
    chief: User,
    program: Program,
    last_year: AcademicYear,
    studied: list[tuple[int, int]],
    code: str,
) -> None:
    registrations = [(term(last_year, half).pk, semester) for half, semester in studied]
    with pytest.raises(InvalidInput) as refused:
        open_file(chief, program, last_year, registrations=registrations)
    assert refused.value.code == code
    assert not Enrollment.objects.exists()


def test_a_term_before_the_study_began_is_refused(
    chief: User, program: Program, last_year: AcademicYear, year: AcademicYear
) -> None:
    with pytest.raises(InvalidInput) as refused:
        open_file(chief, program, last_year, study_start_year_id=year.pk)
    assert refused.value.code == "TERM_BEFORE_STUDY_START"


def test_a_tuition_below_its_discount_is_refused(
    chief: User, program: Program, last_year: AcademicYear
) -> None:
    with pytest.raises(InvalidInput) as refused:
        open_file(chief, program, last_year, entry_discount=TUITION + 1)
    assert refused.value.code == "TUITION_INVALID"


# The balance.


def lines(last_year: AcademicYear, **paid: Decimal) -> list[OpeningLine]:
    """The second term's two shares: registration 50,000 and tuition 250,000."""
    second = term(last_year, 2).pk
    return [
        OpeningLine(second, FeeType.REGISTRATION, Decimal("50000.00"), paid.get("reg", Decimal(0))),
        OpeningLine(second, FeeType.TUITION, Decimal("250000.00"), paid.get("tuition", Decimal(0))),
    ]


def test_an_opening_balance_owes_what_is_left_and_traces_what_was_paid(
    chief: User, program: Program, last_year: AcademicYear
) -> None:
    enrollment = open_file(chief, program, last_year)
    opening = services.open_balance(
        actor=chief,
        enrollment=enrollment,
        reference="  سجل الحسابات   ٢٠٢٥ ",
        lines=lines(last_year, reg=Decimal("50000.00"), tuition=Decimal("100000.00")),
        credit=Decimal("20000.00"),
    )

    assert opening.reference == "سجل الحسابات ٢٠٢٥"
    charges = {charge.fee_type: charge for charge in opening.charges.all()}
    assert {fee: (c.net, c.paid, c.origin) for fee, c in charges.items()} == {
        "registration": (Decimal("50000.00"), Decimal("50000.00"), "opening"),
        "tuition": (Decimal("250000.00"), Decimal("100000.00"), "opening"),
    }
    # What was paid came in as credit this document names, and went out to the charges.
    rows = list(CreditEntry.objects.filter(enrollment=enrollment).values_list("source", "amount"))
    assert rows == [
        ("opening", Decimal("170000.00")),
        ("applied", Decimal("-50000.00")),
        ("applied", Decimal("-100000.00")),
    ]
    assert services.credit_balance(enrollment) == Decimal("20000.00")
    assert services.owed(enrollment) == Decimal("150000.00")
    # Every paid amount is traced, so a paid move could take it off.
    for charge in charges.values():
        assert sum(left for _, left in _left_on(charge)) == charge.paid
    studied = TermRegistration.objects.get(enrollment=enrollment, term=term(last_year, 2))
    assert studied.payment_status == TermRegistration.Payment.REGISTERED
    first = TermRegistration.objects.get(enrollment=enrollment, term=term(last_year, 1))
    assert first.payment_status == TermRegistration.Payment.UNREGISTERED


def test_an_unpaid_opening_balance_leaves_the_term_unregistered_and_brings_no_credit(
    chief: User, program: Program, last_year: AcademicYear
) -> None:
    enrollment = open_file(chief, program, last_year)
    services.open_balance(
        actor=chief,
        enrollment=enrollment,
        reference="سجل الحسابات",
        lines=lines(last_year),
        credit=Decimal("0"),
    )
    assert not CreditEntry.objects.filter(enrollment=enrollment).exists()
    assert services.owed(enrollment) == Decimal("300000.00")
    assert (
        TermRegistration.objects.get(enrollment=enrollment, term=term(last_year, 2)).payment_status
        == TermRegistration.Payment.UNREGISTERED
    )


def test_credit_alone_is_an_opening_balance(
    chief: User, program: Program, last_year: AcademicYear
) -> None:
    enrollment = open_file(chief, program, last_year)
    services.open_balance(
        actor=chief,
        enrollment=enrollment,
        reference="سجل الحسابات",
        lines=[],
        credit=Decimal("75000.00"),
    )
    assert services.credit_balance(enrollment) == Decimal("75000.00")
    assert not Charge.objects.filter(enrollment=enrollment).exists()


@pytest.mark.parametrize(
    ("change", "code"),
    [
        ({"fee_type": "exam"}, "FEE_TYPE_NOT_OPENED"),
        ({"paid": Decimal("300000.00")}, "AMOUNT_INVALID"),
        ({"owed": Decimal("0")}, "AMOUNT_INVALID"),
        ({"owed": Decimal("10.005")}, "AMOUNT_INVALID"),
        ({"term": "open year"}, "TERM_NOT_REGISTERED"),
    ],
)
def test_each_line_is_checked(
    chief: User,
    program: Program,
    last_year: AcademicYear,
    first_term: Term,
    change: dict[str, Any],
    code: str,
) -> None:
    enrollment = open_file(chief, program, last_year)
    line: dict[str, Any] = {
        "term_id": term(last_year, 2).pk,
        "fee_type": "tuition",
        "owed": Decimal("250000.00"),
        "paid": Decimal("0"),
    }
    if change.pop("term", None):
        line["term_id"] = first_term.pk
    line.update(change)
    with pytest.raises(InvalidInput) as refused:
        services.open_balance(
            actor=chief,
            enrollment=enrollment,
            reference="سجل الحسابات",
            lines=[OpeningLine(**line)],
            credit=Decimal("0"),
        )
    assert refused.value.code == code
    assert not OpeningBalance.objects.exists()


@pytest.mark.parametrize(
    ("given", "code"),
    [
        ({"reference": " "}, "REFERENCE_REQUIRED"),
        ({"lines": [], "credit": Decimal("0")}, "OPENING_EMPTY"),
        ({"credit": Decimal("-1")}, "AMOUNT_INVALID"),
        ({"repeat": True}, "LINE_REPEATED"),
    ],
)
def test_the_balance_as_a_whole_is_checked(
    chief: User, program: Program, last_year: AcademicYear, given: dict[str, Any], code: str
) -> None:
    enrollment = open_file(chief, program, last_year)
    values: dict[str, Any] = {
        "reference": "سجل الحسابات",
        "lines": lines(last_year),
        "credit": Decimal("0"),
    }
    if given.pop("repeat", False):
        values["lines"] = values["lines"] + values["lines"][:1]
    values.update(given)
    with pytest.raises(InvalidInput) as refused:
        services.open_balance(actor=chief, enrollment=enrollment, **values)
    assert refused.value.code == code


def test_one_opening_balance_per_enrollment(
    chief: User, program: Program, last_year: AcademicYear
) -> None:
    enrollment = open_file(chief, program, last_year)
    services.open_balance(
        actor=chief, enrollment=enrollment, reference="أ", lines=[], credit=Decimal("1.00")
    )
    with pytest.raises(IntegrityError), transaction.atomic():
        services.open_balance(
            actor=chief, enrollment=enrollment, reference="ب", lines=[], credit=Decimal("1.00")
        )


# What the database keeps, whatever the code does.


@pytest.fixture
def opened(chief: User, program: Program, last_year: AcademicYear) -> OpeningBalance:
    enrollment = open_file(chief, program, last_year)
    return services.open_balance(
        actor=chief,
        enrollment=enrollment,
        reference="سجل الحسابات",
        lines=lines(last_year, tuition=Decimal("1000.00")),
        credit=Decimal("0"),
    )


def other_enrollment(chief: User, program: Program, year: AcademicYear) -> Enrollment:
    return open_file(
        chief,
        program,
        year,
        identity={
            "name_ar": "مريم آدم",
            "name_en": "Mariam Adam",
            "birth_date": date(2006, 1, 1),
            "nationality": "سودانية",
            "id_document_kind": "national_id",
            "id_document_no": "220-2222-0002",
            "university_no": "",
        },
    )


def _execute(sql: str, *params: int) -> None:
    with connection.cursor() as cursor:
        cursor.execute(sql, params)


def test_the_database_keeps_an_opening_balance_as_written(opened: OpeningBalance) -> None:
    fixed = "an opening balance is never changed or removed"
    with pytest.raises(IntegrityError, match=fixed), transaction.atomic():
        OpeningBalance.objects.filter(pk=opened.pk).update(reference="غيره")
    with pytest.raises(IntegrityError, match=fixed), transaction.atomic():
        _execute("DELETE FROM fees_openingbalance WHERE id = %s", opened.pk)
    charge = opened.charges.first()
    assert charge is not None
    # The origin with it is refused before this is looked at (test_charge_is_kept.py).
    opening = f"the opening balance of fees_charge {charge.pk} is never changed"
    with pytest.raises(IntegrityError, match=opening), transaction.atomic():
        Charge.objects.filter(pk=charge.pk).update(opening=None)


def test_the_database_refuses_an_opening_charge_without_its_balance(
    opened: OpeningBalance, chief: User
) -> None:
    with pytest.raises(IntegrityError), transaction.atomic():
        Charge.objects.create(
            enrollment=opened.enrollment,
            term=Term.objects.get(year__start_year=2025, half=1),
            fee_type="tuition",
            currency_id="SDG",
            original=Decimal("1.00"),
            net=Decimal("1.00"),
            origin="opening",
            created_by=chief,
        )
    with pytest.raises(IntegrityError), transaction.atomic():
        CreditEntry.objects.create(
            enrollment=opened.enrollment,
            currency_id="SDG",
            amount=Decimal("1.00"),
            source="opening",
            created_by=chief,
        )


def test_the_database_brings_the_credit_of_an_opening_balance_once(
    opened: OpeningBalance, chief: User
) -> None:
    # Review finding F-012: the row could be written again for the same balance, and the
    # student's credit, which is the sum of the rows, doubled from one document.
    brought = CreditEntry.objects.get(source="opening")
    assert (brought.opening, brought.amount) == (opened, Decimal("1000.00"))

    once = "fees_credit_once_per_opening_balance"
    with pytest.raises(IntegrityError, match=once), transaction.atomic():
        CreditEntry.objects.create(
            enrollment=opened.enrollment,
            currency_id="SDG",
            amount=brought.amount,
            source="opening",
            opening=opened,
            created_by=chief,
        )
    with pytest.raises(IntegrityError, match=once), transaction.atomic():
        _execute(
            "INSERT INTO fees_creditentry"
            " (enrollment_id, currency_id, amount, source, opening_id, created_by_id, created_at)"
            " SELECT enrollment_id, currency_id, 1, source, opening_id, created_by_id, created_at"
            " FROM fees_creditentry WHERE id = %s",
            brought.pk,
        )

    assert CreditEntry.objects.filter(source="opening").count() == 1


def test_the_database_refuses_an_opening_named_by_another_enrollment(
    opened: OpeningBalance, chief: User, program: Program, last_year: AcademicYear
) -> None:
    other = other_enrollment(chief, program, last_year)
    with pytest.raises(IntegrityError), transaction.atomic():
        CreditEntry.objects.create(
            enrollment=other,
            currency_id="SDG",
            amount=Decimal("1.00"),
            source="opening",
            opening=opened,
            created_by=chief,
        )
    with pytest.raises(IntegrityError), transaction.atomic():
        Charge.objects.create(
            enrollment=other,
            term=term(last_year, 1),
            fee_type="tuition",
            currency_id="SDG",
            original=Decimal("1.00"),
            net=Decimal("1.00"),
            origin="opening",
            opening=opened,
            created_by=chief,
        )
