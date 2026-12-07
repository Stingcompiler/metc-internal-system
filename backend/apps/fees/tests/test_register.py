"""Registering a student for a term, and the charges the registration raises."""

import threading
import time
from datetime import date
from decimal import Decimal
from typing import Any

import pytest
from django.db import IntegrityError, connection, transaction
from django.utils import timezone

from apps.access.models import DiscountDelegation
from apps.audit.models import AuditEvent
from apps.college.models import AcademicYear, Department, FeeRate, Program, ProgramTariff, Term
from apps.college.tests.closing import as_closed
from apps.fees import services
from apps.fees.models import Charge, Discount
from apps.fees.tests.conftest import set_fee
from apps.identity.models import User
from apps.kernel.errors import Conflict, DomainError, InvalidInput, InvalidState, NotAllowed
from apps.payments.tests.paying import pay
from apps.students.models import Enrollment, TermRegistration
from apps.students.tests.conftest import admit, priced


def register(actor: User, enrollment: Enrollment, term: Term, semester_no: int = 1) -> Any:
    return services.register_for_term(
        actor=actor, enrollment_id=enrollment.pk, term_id=term.pk, semester_no=semester_no
    )


def charges(enrollment: Enrollment) -> list[tuple[int, str, str, Decimal]]:
    """Each charge as (half, fee type, currency, net), in the order of the statement."""
    return [
        (charge.term.half, charge.fee_type, charge.currency_id, charge.net)
        for charge in Charge.objects.filter(enrollment=enrollment).order_by(
            "term__year__start_year", "term__half", "fee_type"
        )
    ]


def nothing_written() -> bool:
    return not (
        TermRegistration.objects.exists()
        or Charge.objects.exists()
        or AuditEvent.objects.filter(action__in=_ACTIONS).exists()
    )


_ACTIONS = ("students.registration.open", "fees.charges.raise")


# What a registration raises.


@pytest.mark.django_db
def test_registering_for_the_first_term_raises_both_terms_of_the_year(
    registrar: User, enrollment: Enrollment, first_term: Term
) -> None:
    registration = register(registrar, enrollment, first_term)

    assert (registration.enrollment, registration.term) == (enrollment, first_term)
    assert (registration.level_no, registration.semester_no, registration.kind) == (
        1,
        1,
        "regular",
    )
    assert (registration.academic_decision, registration.payment_status) == (
        "approved",
        "unregistered",
    )
    assert registration.created_by == registrar
    assert charges(enrollment) == [
        (1, "registration", "SDG", Decimal("50000.00")),
        (1, "tuition", "SDG", Decimal("300000.00")),
        (2, "registration", "SDG", Decimal("50000.00")),
        (2, "tuition", "SDG", Decimal("300000.00")),
    ]
    assert {(c.original, c.discount, c.paid, c.origin) for c in Charge.objects.all()} == {
        (Decimal("50000.00"), Decimal("0.00"), Decimal("0.00"), "regular"),
        (Decimal("300000.00"), Decimal("0.00"), Decimal("0.00"), "regular"),
    }
    # Charges for the second term do not register the student in it.
    assert TermRegistration.objects.count() == 1
    opened = AuditEvent.objects.get(action="students.registration.open")
    raised = AuditEvent.objects.get(action="fees.charges.raise")
    assert (opened.actor, opened.object_id) == (registrar, str(registration.pk))
    assert opened.data["semester_no"] == 1
    assert (raised.object_id, raised.data["currency"]) == (str(enrollment.pk), "SDG")
    assert [row["amount"] for row in raised.data["charges"]] == [
        "50000.00",
        "300000.00",
        "50000.00",
        "300000.00",
    ]


@pytest.mark.django_db
def test_the_plans_example_tuition_600_and_registration_100_is_350_a_term(
    registrar: User, dollar_enrollment: Enrollment, first_term: Term
) -> None:
    register(registrar, dollar_enrollment, first_term)

    assert charges(dollar_enrollment) == [
        (1, "registration", "USD", Decimal("50.00")),
        (1, "tuition", "USD", Decimal("300.00")),
        (2, "registration", "USD", Decimal("50.00")),
        (2, "tuition", "USD", Decimal("300.00")),
    ]


@pytest.mark.parametrize(
    ("annual", "shares"),
    [
        ("600.00", ("300.00", "300.00")),
        ("600000.01", ("300000.00", "300000.01")),
        ("0.01", ("0.00", "0.01")),
        ("0.03", ("0.01", "0.02")),
    ],
)
def test_an_annual_amount_splits_over_two_terms_with_the_odd_cent_on_the_second(
    annual: str, shares: tuple[str, str]
) -> None:
    first, second = services.term_shares(Decimal(annual))

    assert (first, second) == (Decimal(shares[0]), Decimal(shares[1]))
    assert first + second == Decimal(annual)


@pytest.mark.django_db
def test_tuition_that_does_not_halve_keeps_every_cent(
    registrar: User, program: Program, year: AcademicYear, first_term: Term
) -> None:
    # Priced with an odd cent before the student is admitted: an enrollment keeps the
    # tuition its admission fixed.
    ProgramTariff.objects.filter(program=program, cohort_year=year, currency_id="SDG").update(
        annual_amount=Decimal("600000.01")
    )
    enrollment = admit(registrar, program, year).enrollments.get()

    register(registrar, enrollment, first_term)

    tuition = [net for _, fee_type, _, net in charges(enrollment) if fee_type == "tuition"]
    assert tuition == [Decimal("300000.00"), Decimal("300000.01")]


@pytest.mark.django_db
def test_registering_for_the_second_term_later_raises_nothing_twice(
    registrar: User, enrollment: Enrollment, first_term: Term, second_term: Term
) -> None:
    register(registrar, enrollment, first_term)

    second = register(registrar, enrollment, second_term, semester_no=2)

    assert (second.level_no, second.semester_no) == (1, 2)
    assert TermRegistration.objects.count() == 2
    assert Charge.objects.count() == 4
    assert AuditEvent.objects.filter(action="fees.charges.raise").count() == 1


@pytest.mark.django_db
def test_a_student_who_starts_in_the_second_term_owes_that_term_only(
    registrar: User, enrollment: Enrollment, second_term: Term
) -> None:
    register(registrar, enrollment, second_term, semester_no=2)

    assert charges(enrollment) == [
        (2, "registration", "SDG", Decimal("50000.00")),
        (2, "tuition", "SDG", Decimal("300000.00")),
    ]


@pytest.mark.django_db
def test_a_fee_changed_later_reaches_new_registrations_and_leaves_raised_charges(
    registrar: User,
    chief: User,
    program: Program,
    year: AcademicYear,
    enrollment: Enrollment,
    first_term: Term,
    second_term: Term,
) -> None:
    register(registrar, enrollment, first_term)
    set_fee(
        year, chief, {"SDG": Decimal("120000.00"), "USD": Decimal("120.00")}, on=date(2026, 6, 1)
    )
    later = admit(registrar, program, year, id_document_no="A2").enrollments.get()

    register(registrar, later, first_term)
    register(registrar, enrollment, second_term, semester_no=2)

    assert {net for _, kind, _, net in charges(enrollment) if kind == "registration"} == {
        Decimal("50000.00")
    }
    assert {net for _, kind, _, net in charges(later) if kind == "registration"} == {
        Decimal("60000.00")
    }


@pytest.mark.django_db
def test_the_next_year_continues_with_the_next_semester_and_that_years_fee(
    registrar: User,
    chief: User,
    enrollment: Enrollment,
    first_term: Term,
    second_term: Term,
) -> None:
    following = AcademicYear.objects.create(start_year=2027, opened_by=chief)
    for half in Term.Half:
        Term.objects.create(year=following, half=half)
    set_fee(following, chief, {"SDG": Decimal("140000.00"), "USD": Decimal("140.00")})
    register(registrar, enrollment, first_term)
    register(registrar, enrollment, second_term, semester_no=2)

    third = register(registrar, enrollment, following.terms.get(half=1), semester_no=3)

    assert (third.level_no, third.semester_no) == (2, 3)
    assert Charge.objects.filter(term__year=following, fee_type="registration").count() == 2
    assert set(Charge.objects.filter(term__year=following).values_list("fee_type", "net")) == {
        ("registration", Decimal("70000.00")),
        ("tuition", Decimal("300000.00")),
    }


@pytest.mark.django_db
def test_a_transfer_starts_at_the_semester_of_the_entry_level(
    registrar: User, program: Program, year: AcademicYear, first_term: Term
) -> None:
    transfer = admit(
        registrar,
        program,
        year,
        admission_path="transfer",
        entry_level_no=3,
        prior_qualification="دبلوم تقني",
        entry_decision_reference="ق/2026/17",
    ).enrollments.get()

    with pytest.raises(InvalidInput) as too_low:
        register(registrar, transfer, first_term, semester_no=1)
    registration = register(registrar, transfer, first_term, semester_no=5)

    assert too_low.value.code == "SEMESTER_OUTSIDE_ENTRY_LEVEL"
    assert (registration.level_no, registration.semester_no) == (3, 5)


@pytest.mark.django_db
def test_an_awaited_admission_document_does_not_stop_registration(
    registrar: User, program: Program, year: AcademicYear, first_term: Term
) -> None:
    pending = admit(
        registrar, program, year, docs_complete=False, docs_note="أصل الشهادة"
    ).enrollments.get()

    register(registrar, pending, first_term)

    assert Charge.objects.filter(enrollment=pending).count() == 4


# Who may.


@pytest.mark.django_db
def test_registration_is_the_registrys_and_within_its_departments(
    registrar: User,
    accountant: User,
    chief: User,
    ba_program: Program,
    year: AcademicYear,
    enrollment: Enrollment,
    first_term: Term,
) -> None:
    outside = admit(chief, ba_program, year, id_document_no="B1").enrollments.get()

    with pytest.raises(NotAllowed) as reader:
        register(accountant, enrollment, first_term)
    with pytest.raises(InvalidState) as hidden:
        register(registrar, outside, first_term)

    assert (reader.value.code, hidden.value.code) == ("ROLE_REQUIRED", "ENROLLMENT_NOT_FOUND")
    assert nothing_written()
    assert register(chief, outside, first_term).semester_no == 1


# Sending it twice.


@pytest.mark.django_db
def test_sending_the_same_registration_twice_names_it_and_adds_nothing(
    registrar: User, enrollment: Enrollment, first_term: Term
) -> None:
    first = register(registrar, enrollment, first_term)

    with pytest.raises(Conflict) as refusal:
        register(registrar, enrollment, first_term)

    assert refusal.value.code == "REGISTRATION_EXISTS"
    assert refusal.value.state == {"registration_id": first.pk, "semester_no": 1}
    assert (TermRegistration.objects.count(), Charge.objects.count()) == (1, 4)
    assert all(AuditEvent.objects.filter(action=action).count() == 1 for action in _ACTIONS)


@pytest.mark.django_db(transaction=True)
def test_two_registrations_of_one_student_at_once_leave_one_set_of_charges(
    registrar: User, chief: User, enrollment: Enrollment, first_term: Term
) -> None:
    start = threading.Barrier(2)
    outcomes: list[str] = []

    def attempt(actor: User) -> None:
        try:
            start.wait(timeout=10)
            register(actor, enrollment, first_term)
            outcomes.append("registered")
        except DomainError as error:
            outcomes.append(error.code)
        finally:
            connection.close()

    threads = [threading.Thread(target=attempt, args=(actor,)) for actor in (registrar, chief)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=20)

    assert sorted(outcomes) == ["REGISTRATION_EXISTS", "registered"]
    assert (TermRegistration.objects.count(), Charge.objects.count()) == (1, 4)


@pytest.mark.django_db(transaction=True)
def test_a_registration_waits_for_a_change_to_the_enrollment_and_then_sees_it(
    registrar: User, enrollment: Enrollment, first_term: Term
) -> None:
    """Whoever freezes a student holds the enrollment; a registration must not slip in beside it."""
    holding = threading.Event()
    outcomes: list[str] = []

    def freeze() -> None:
        try:
            with transaction.atomic():
                held = Enrollment.objects.select_for_update().get(pk=enrollment.pk)
                held.admin_status = Enrollment.Admin.FROZEN
                held.save(update_fields=["admin_status"])
                holding.set()
                time.sleep(0.5)
        finally:
            connection.close()

    def attempt() -> None:
        try:
            holding.wait(timeout=10)
            register(registrar, enrollment, first_term)
            outcomes.append("registered")
        except DomainError as error:
            outcomes.append(error.code)
        finally:
            connection.close()

    threads = [threading.Thread(target=freeze), threading.Thread(target=attempt)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=20)

    assert outcomes == ["ENROLLMENT_NOT_ACTIVE"]
    assert nothing_written()


@pytest.mark.django_db
def test_a_registration_whose_charges_cannot_be_raised_is_not_kept(
    registrar: User, enrollment: Enrollment, year: AcademicYear, first_term: Term
) -> None:
    FeeRate.objects.filter(year=year, currency_id="SDG").delete()

    with pytest.raises(InvalidState) as refusal:
        register(registrar, enrollment, first_term)

    assert refusal.value.code == "REGISTRATION_FEE_NOT_SET"
    assert nothing_written()


# What is refused.


@pytest.mark.django_db
@pytest.mark.parametrize(
    ("semester_no", "half", "code"),
    [
        (9, 1, "SEMESTER_OUT_OF_RANGE"),
        (0, 1, "SEMESTER_OUT_OF_RANGE"),
        (2, 1, "SEMESTER_TERM_MISMATCH"),
        (1, 2, "SEMESTER_TERM_MISMATCH"),
        (3, 1, "SEMESTER_OUTSIDE_ENTRY_LEVEL"),
        (4, 2, "SEMESTER_OUTSIDE_ENTRY_LEVEL"),
    ],
)
def test_a_first_registration_in_a_semester_that_cannot_be_is_refused(
    registrar: User,
    enrollment: Enrollment,
    first_term: Term,
    second_term: Term,
    semester_no: int,
    half: int,
    code: str,
) -> None:
    with pytest.raises(InvalidInput) as refusal:
        register(registrar, enrollment, first_term if half == 1 else second_term, semester_no)

    assert refusal.value.code == code
    assert nothing_written()


@pytest.mark.django_db
def test_a_later_registration_is_the_next_semester_in_a_later_term(
    registrar: User, chief: User, it_department: Department, first_term: Term
) -> None:
    following = AcademicYear.objects.create(start_year=2027, opened_by=chief)
    earlier = AcademicYear.objects.create(start_year=2025, opened_by=chief)
    for target in (following, earlier):
        for half in Term.Half:
            Term.objects.create(year=target, half=half)
        set_fee(target, chief)
    # Admitted the year before, so a term of that year is not before the study began.
    old_program = priced(it_department, earlier, chief, name="نظم المعلومات")
    enrollment = admit(registrar, old_program, earlier).enrollments.get()
    register(registrar, enrollment, first_term)

    attempts = {
        "skipping a semester": (following.terms.get(half=1), 3),
        "the next semester in an earlier term": (earlier.terms.get(half=2), 2),
        "the same semester again": (following.terms.get(half=1), 1),
    }
    for attempt, (term, semester_no) in attempts.items():
        with pytest.raises(InvalidState) as refusal:
            register(registrar, enrollment, term, semester_no)
        assert refusal.value.code == "SEMESTER_NOT_NEXT", attempt
        assert refusal.value.state == {"latest_semester_no": 1}

    assert TermRegistration.objects.count() == 1


@pytest.mark.django_db
def test_registration_needs_an_open_year_an_active_student_and_a_term_not_before_the_start(
    registrar: User, chief: User, enrollment: Enrollment, first_term: Term
) -> None:
    closed = AcademicYear.objects.create(start_year=2028, opened_by=chief, **as_closed(chief))
    earlier = AcademicYear.objects.create(start_year=2025, opened_by=chief)
    for target in (closed, earlier):
        Term.objects.create(year=target, half=1)
        set_fee(target, chief)

    with pytest.raises(InvalidState) as shut:
        register(registrar, enrollment, closed.terms.get())
    with pytest.raises(InvalidState) as early:
        register(registrar, enrollment, earlier.terms.get())
    with pytest.raises(InvalidState) as missing:
        services.register_for_term(
            actor=registrar, enrollment_id=enrollment.pk, term_id=999999, semester_no=1
        )
    Enrollment.objects.filter(pk=enrollment.pk).update(admin_status="frozen")
    with pytest.raises(InvalidState) as frozen:
        register(registrar, enrollment, first_term)

    assert [refusal.value.code for refusal in (shut, early, missing, frozen)] == [
        "YEAR_CLOSED",
        "TERM_BEFORE_STUDY_START",
        "TERM_NOT_FOUND",
        "ENROLLMENT_NOT_ACTIVE",
    ]
    assert frozen.value.state == {"admin_status": "frozen"}
    assert nothing_written()


# What the tables themselves refuse.


def _refused_by_the_table(model: Any, pk: int, **values: Any) -> bool:
    try:
        with transaction.atomic():
            model.objects.filter(pk=pk).update(**values)
            connection.check_constraints()
    except IntegrityError:
        return True
    return False


@pytest.mark.django_db
@pytest.mark.parametrize(
    ("fee_type", "values"),
    [
        ("tuition", {"net": Decimal("299999.99")}),
        ("tuition", {"original": Decimal("0.00"), "net": Decimal("0.00")}),
        ("tuition", {"discount": Decimal("-1.00"), "net": Decimal("300001.00")}),
        ("tuition", {"discount": Decimal("300001.00"), "net": Decimal("-1.00")}),
        ("tuition", {"paid": Decimal("300000.01")}),
        ("tuition", {"paid": Decimal("-0.01")}),
        ("tuition", {"fee_type": "registration"}),
        ("registration", {"discount": Decimal("1.00"), "net": Decimal("49999.00")}),
        ("registration", {"currency_id": "EUR"}),
    ],
)
def test_the_charge_table_refuses_what_no_command_should_write(
    registrar: User, enrollment: Enrollment, first_term: Term, fee_type: str, values: dict[str, Any]
) -> None:
    from apps.treasury.models import Currency

    Currency.objects.get_or_create(code="EUR", defaults={"name": "اليورو"})
    register(registrar, enrollment, first_term)
    charge = Charge.objects.get(enrollment=enrollment, term=first_term, fee_type=fee_type)

    assert _refused_by_the_table(Charge, charge.pk, **values)


@pytest.mark.django_db
def test_the_charge_table_accepts_a_discounted_and_partly_paid_tuition(
    registrar: User, chief: User, enrollment: Enrollment, first_term: Term
) -> None:
    register(registrar, enrollment, first_term)
    charge = Charge.objects.get(enrollment=enrollment, term=first_term, fee_type="tuition")
    # A charge is reduced only with the discount that says so (migration fees 0003).
    today = timezone.localdate()
    Discount.objects.create(
        charge=charge,
        percent=Decimal("33.33"),
        amount=Decimal("99990.00"),
        delegation=DiscountDelegation.objects.create(
            registrar=registrar,
            max_percent=Decimal("50"),
            valid_from=today,
            valid_to=today,
            reference="قرار",
            granted_by=chief,
        ),
        reason="سبب",
        decided_by=registrar,
    )

    refused = _refused_by_the_table(
        Charge, charge.pk, discount=Decimal("99990.00"), net=Decimal("200010.00")
    )
    # Paid by a receipt: what a charge has paid is what its documents say (payments 0014).
    pay(registrar, [charge])

    charge.refresh_from_db()
    assert not refused
    assert charge.remaining == Decimal("0.00")


@pytest.mark.django_db
@pytest.mark.parametrize(
    "values",
    [{"semester_no": 0, "level_no": 0}, {"semester_no": 11, "level_no": 6}, {"level_no": 2}],
)
def test_the_registration_table_refuses_a_semester_out_of_range_or_a_level_that_does_not_fit(
    registrar: User, enrollment: Enrollment, first_term: Term, values: dict[str, int]
) -> None:
    registration = register(registrar, enrollment, first_term)

    assert _refused_by_the_table(TermRegistration, registration.pk, **values)


@pytest.mark.django_db
def test_one_registration_per_enrollment_and_term(
    registrar: User, enrollment: Enrollment, first_term: Term
) -> None:
    register(registrar, enrollment, first_term)

    with pytest.raises(IntegrityError), transaction.atomic():
        TermRegistration.objects.create(
            enrollment=enrollment, term=first_term, level_no=1, semester_no=1, created_by=registrar
        )
