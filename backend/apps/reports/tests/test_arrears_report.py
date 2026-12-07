"""Arrears (plan §7, finance): what students owe today on every charge due, by fee and in
each currency apart, narrowed by the student's standing. A term's shares are due once the
student is registered in it, not when the first term raised them for paying in advance.
Nothing is written off, so a debt stays whatever became of the student. Every number
opens the students it is made of."""

from decimal import Decimal
from typing import Any

import pytest

from apps.college import services as college
from apps.college.models import AcademicYear, CertificateKind, Program, Term
from apps.fees import services as fees
from apps.identity.models import User
from apps.kernel.errors import NotAllowed
from apps.payments import services as payments
from apps.payments.tests.conftest import collect
from apps.payments.tests.test_transfer import program_at
from apps.permits.tests.conftest import issue
from apps.reports import services
from apps.students.models import Enrollment
from apps.students.tests.conftest import admit, certificate
from apps.treasury.tests.conftest import keeper, open_today  # noqa: F401 - opens the box
from conftest import ClientFor

D = Decimal
REPORT = "/api/v1/reports/arrears/"
STUDENTS = "/api/v1/reports/arrears/students/"


def student(
    registrar: User, program: Program, year: AcademicYear, n: int, **changes: Any
) -> Enrollment:
    return admit(
        registrar,
        program,
        year,
        id_document_no=f"P57000{n:02d}",
        name_ar=f"طالب المتأخرات {n}",
        name_en=f"Arrears Student {n}",
        **changes,
    ).enrollments.get()


@pytest.fixture
def owing(
    registrar: User,
    chief: User,
    accountant: User,
    keeper: User,  # noqa: F811
    program: Program,
    ba_enrollment: Enrollment,
    year: AcademicYear,
    first_term: Term,
    second_term: Term,
    transcript: CertificateKind,
) -> dict[str, Enrollment]:
    """What students owe today, each term 50 of registration and 300 of tuition, in thousands
    of pounds or in dollars:

    Registering for the first term raised the second term's shares for everyone, unpaid.

    - an IT student who has since withdrawn owes the first term in pounds;
    - an IT dollar student paid the first term and owes the second;
    - another IT dollar student owes both terms;
    - a business student owes the first term in pounds, and a transcript's 40,000 raised on
      the second term, in which they are not registered: a fee is due once raised.
    """
    open_today(keeper)
    left = student(registrar, program, year, 1)
    foreign = certificate("foreign").pk
    paid, both = (
        student(registrar, program, year, n, prior_certificate_type_id=foreign) for n in (2, 3)
    )
    for enrollment in (left, paid, both, ba_enrollment):
        fees.register_for_term(
            actor=chief, enrollment_id=enrollment.pk, term_id=first_term.pk, semester_no=1
        )
    for enrollment in (paid, both):
        fees.register_for_term(
            actor=chief, enrollment_id=enrollment.pk, term_id=second_term.pk, semester_no=2
        )
    permit = issue(registrar, paid, first_term, attempt_key="report-arrears-key-1")
    collect(
        accountant,
        permit,
        parts=[payments.Part("cash", "USD", permit.total)],
        attempt_key="report-arrears-pay-1",
    )
    college.set_certificate_fee(
        actor=chief,
        year_id=year.pk,
        certificate_kind_id=transcript.pk,
        amounts={"SDG": D("40000.00"), "USD": D("40.00")},
    )
    fees.raise_certificate_charge(
        actor=chief, enrollment=ba_enrollment, term=second_term, kind=transcript
    )
    Enrollment.objects.filter(pk=left.pk).update(admin_status=Enrollment.Admin.WITHDRAWN)
    return {"left": left, "paid": paid, "both": both, "ba": ba_enrollment}


def fee_rows(found: services.Arrears) -> list[tuple[str, str, str, int, Decimal]]:
    return [
        (row.fee_type, row.fee_label, row.currency, row.students, row.amount) for row in found.fees
    ]


def totals(found: services.Arrears) -> list[tuple[str, int, Decimal]]:
    return [(row.currency, row.students, row.amount) for row in found.totals]


@pytest.mark.django_db
def test_finance_counts_what_is_owed_by_fee_each_currency_apart(
    finance_manager: User, owing: dict[str, Enrollment]
) -> None:
    found = services.arrears(finance_manager)

    assert fee_rows(found) == [
        ("certificate", "رسوم الشهادة", "SDG", 1, D("40000.00")),
        ("registration", "رسوم التسجيل", "SDG", 2, D("100000.00")),
        ("tuition", "رسوم الدراسة", "SDG", 2, D("600000.00")),
        ("registration", "رسوم التسجيل", "USD", 2, D("150.00")),
        ("tuition", "رسوم الدراسة", "USD", 2, D("900.00")),
    ]
    # A student owing both fees, or two terms, is one student.
    assert totals(found) == [("SDG", 2, D("740000.00")), ("USD", 2, D("1050.00"))]


@pytest.mark.django_db
def test_a_student_owing_on_two_enrollments_after_a_transfer_is_one_student(
    registrar: User,
    chief: User,
    finance_manager: User,
    owing: dict[str, Enrollment],
    second_term: Term,
) -> None:
    """Moved to another program from the second term, the student still owes the first term
    on the old enrollment and owes the second on the new one. The report counted enrollments,
    and so counted them twice (review finding F-022)."""
    old = owing["both"]
    dearer = program_at(old.program.department, old, chief, "400.00")
    new = payments.transfer_program(
        actor=registrar,
        enrollment_id=old.pk,
        program_id=dearer.pk,
        term_id=second_term.pk,
        reason="رغبة الطالب",
        reference="قرار تحويل اصطناعي ٩",
        attempt_key="report-arrears-move-1",
    )

    found = services.arrears(finance_manager)

    # The first term's 50 and 300 stay on the old enrollment; the new one owes 50 and 200.
    assert [row for row in fee_rows(found) if row[2] == "USD"] == [
        ("registration", "رسوم التسجيل", "USD", 2, D("150.00")),
        ("tuition", "رسوم الدراسة", "USD", 2, D("800.00")),
    ]
    assert totals(found)[1] == ("USD", 2, D("950.00"))
    # Behind the number each enrollment is its own line, with its own program and debt.
    behind: list[Any] = list(services.arrears_behind(finance_manager, currency="USD"))
    assert sorted((row.pk, row.owed) for row in behind) == sorted(
        [(old.pk, D("350.00")), (owing["paid"].pk, D("350.00")), (new.pk, D("250.00"))]
    )


@pytest.mark.django_db
def test_the_standing_and_the_department_narrow_it(
    accountant: User, finance_manager: User, owing: dict[str, Enrollment]
) -> None:
    withdrawn = services.arrears(finance_manager, status="withdrawn")
    assert fee_rows(withdrawn) == [
        ("registration", "رسوم التسجيل", "SDG", 1, D("50000.00")),
        ("tuition", "رسوم الدراسة", "SDG", 1, D("300000.00")),
    ]
    assert totals(withdrawn) == [("SDG", 1, D("350000.00"))]
    assert totals(services.arrears(accountant)) == [
        ("SDG", 1, D("350000.00")),
        ("USD", 2, D("1050.00")),
    ]
    business = owing["ba"].program.department_id
    assert totals(services.arrears(finance_manager, department_id=business)) == [
        ("SDG", 1, D("390000.00")),
    ]
    assert services.arrears(finance_manager, status="graduated").totals == []


@pytest.mark.django_db
def test_who_does_not_collect_reads_no_arrears(
    registrar: User, owing: dict[str, Enrollment]
) -> None:
    with pytest.raises(NotAllowed):
        services.arrears(registrar)
    with pytest.raises(NotAllowed):
        services.arrears_behind(registrar)


@pytest.mark.django_db
def test_the_students_behind_a_number_the_largest_debt_first_since_their_oldest_term(
    accountant: User,
    finance_manager: User,
    owing: dict[str, Enrollment],
    first_term: Term,
    second_term: Term,
) -> None:
    found: list[Any] = list(services.arrears_behind(finance_manager, currency="USD"))

    assert [(row.pk, row.owed, row.since_term) for row in found] == [
        (owing["both"].pk, D("700.00"), first_term.pk),
        (owing["paid"].pk, D("350.00"), second_term.pk),
    ]
    assert found[1].since_half == 2
    assert found[1].since_year == second_term.year.start_year
    # What each owes is what it owes of the number opened.
    registration: list[Any] = list(
        services.arrears_behind(finance_manager, fee="registration", currency="SDG")
    )
    assert sorted((row.pk, row.owed) for row in registration) == sorted(
        [(owing["left"].pk, D("50000.00")), (owing["ba"].pk, D("50000.00"))]
    )
    assert [row.pk for row in services.arrears_behind(finance_manager, status="withdrawn")] == [
        owing["left"].pk
    ]
    assert {row.pk for row in services.arrears_behind(accountant)} == {
        owing["left"].pk,
        owing["paid"].pk,
        owing["both"].pk,
    }
    business = owing["ba"].program.department_id
    assert [row.pk for row in services.arrears_behind(finance_manager, department_id=business)] == [
        owing["ba"].pk
    ]


@pytest.mark.django_db
def test_the_report_and_its_students_over_the_api(
    client_for: ClientFor, finance_manager: User, owing: dict[str, Enrollment]
) -> None:
    client = client_for(finance_manager)
    body = client.get(REPORT, {"status": "withdrawn"}).json()
    assert body["status"] == "withdrawn"
    assert body["department"] is None
    assert body["fees"][1] == {
        "fee_type": "tuition",
        "fee_label": "رسوم الدراسة",
        "currency": "SDG",
        "students": 1,
        "amount": "300000.00",
    }
    assert body["totals"] == [{"currency": "SDG", "students": 1, "amount": "350000.00"}]
    business = owing["ba"].program.department_id
    narrowed = client.get(REPORT, {"department": str(business), "status": "gone"}).json()
    assert narrowed["department"] == business
    assert narrowed["status"] is None
    assert narrowed["totals"] == [{"currency": "SDG", "students": 1, "amount": "390000.00"}]

    listed = client.get(STUDENTS, {"currency": "usd", "fee": "tuition"})
    assert listed.status_code == 200
    first, second = listed.json()["results"]
    assert first["enrollment"] == owing["both"].pk
    assert first["student"] == owing["both"].student_id
    assert first["name_ar"] == "طالب المتأخرات 3"
    assert first["owed"] == "600.00"
    assert first["currency"] == "USD"
    assert first["fee_label"] == "رسوم الدراسة"
    assert first["since"]["half_label"] == "الفصل الأول"
    assert second["since"]["half_label"] == "الفصل الثاني"
    assert second["since"]["year_name"] == owing["paid"].admission_year.name
    [only] = client.get(STUDENTS, {"department": business}).json()["results"]
    assert only["enrollment"] == owing["ba"].pk
    assert only["fee_label"] == ""
    # What it does not know narrows nothing.
    assert (
        client.get(STUDENTS, {"fee": "gone", "status": "x", "currency": "1"}).json()["count"] == 4
    )


@pytest.mark.django_db
def test_who_does_not_collect_is_refused_over_the_api(
    client_for: ClientFor, registrar: User, owing: dict[str, Enrollment]
) -> None:
    client = client_for(registrar)
    assert client.get(REPORT).status_code == 403
    assert client.get(STUDENTS).status_code == 403
