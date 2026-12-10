"""The registrar corrects a typed tuition for the terms not yet charged (2026-12-10).

The enrollment keeps what its admission fixed; the correction is a row of its own
that the charges raised after it take their amounts from. Charges raised before it
stay, to be corrected by a counter document.
"""

from collections.abc import Callable
from decimal import Decimal
from typing import Any

import pytest
from django.db import IntegrityError, transaction

from apps.audit.models import AuditEvent
from apps.college.models import AcademicYear, FeeType, Program, Term
from apps.fees import services as fees
from apps.fees.models import Charge
from apps.fees.tests.conftest import (  # noqa: F401 - fixtures shared with the fees tests
    dollar_enrollment,
    fee,
    first_term,
)
from apps.identity.models import User
from apps.kernel.errors import Conflict, DomainError, InvalidInput, InvalidState
from apps.permits.tests.conftest import ba_registrar  # noqa: F401
from apps.students import services
from apps.students.models import Enrollment, TuitionCorrection
from conftest import enroll_directly

D = Decimal


def correct(actor: User, enrollment: Enrollment, amount: str, **changes: Any) -> TuitionCorrection:
    values: dict[str, Any] = {
        "enrollment_id": enrollment.pk,
        "tuition_annual": D(amount),
        "reason": "خطأ في كتابة الرسوم عند القبول",
        "reference": "مذكرة اصطناعية ٣",
    }
    return services.correct_tuition(actor=actor, **{**values, **changes})


def tuition(enrollment: Enrollment) -> list[tuple[int, Decimal]]:
    """Each tuition share as (half, net), in term order."""
    return [
        (charge.term.half, charge.net)
        for charge in Charge.objects.filter(enrollment=enrollment, fee_type=FeeType.TUITION)
        .select_related("term")
        .order_by("term__half")
    ]


def refused(action: Callable[[], Any]) -> bool:
    try:
        with transaction.atomic():
            action()
    except IntegrityError:
        return True
    return False


@pytest.mark.django_db
def test_charges_raised_after_a_correction_take_the_corrected_tuition(
    registrar: User,
    dollar_enrollment: Enrollment,  # noqa: F811
    first_term: Term,  # noqa: F811
) -> None:
    correction = correct(registrar, dollar_enrollment, "800.00")
    fees.register_for_term(
        actor=registrar, enrollment_id=dollar_enrollment.pk, term_id=first_term.pk, semester_no=1
    )

    assert (correction.from_base, correction.from_net) == (D("600.00"), D("600.00"))
    assert tuition(dollar_enrollment) == [(1, D("400.00")), (2, D("400.00"))]
    dollar_enrollment.refresh_from_db()
    # The enrollment keeps what its admission fixed.
    assert dollar_enrollment.tuition_annual_net == D("600.00")
    assert dollar_enrollment.tuition_now == (D("800.00"), D("800.00"))
    event = AuditEvent.objects.get(action="students.tuition.correct")
    assert (event.data["from_base"], event.data["tuition_annual_base"]) == ("600.00", "800.00")
    assert event.data["reason"] == "خطأ في كتابة الرسوم عند القبول"


@pytest.mark.django_db
def test_charges_raised_before_a_correction_stay_as_they_are(
    registrar: User,
    dollar_enrollment: Enrollment,  # noqa: F811
    first_term: Term,  # noqa: F811
) -> None:
    fees.register_for_term(
        actor=registrar, enrollment_id=dollar_enrollment.pk, term_id=first_term.pk, semester_no=1
    )
    correct(registrar, dollar_enrollment, "800.00")
    # Registering the year's terms again raises nothing new: both shares are held.
    assert tuition(dollar_enrollment) == [(1, D("300.00")), (2, D("300.00"))]


@pytest.mark.django_db
def test_the_entry_discount_stays_and_the_net_moves_with_the_base(
    registrar: User, program: Program, year: AcademicYear
) -> None:
    discounted = enroll_directly(
        program,
        year,
        registrar,
        serial=7,
        tuition_annual_base="600000.00",
        entry_discount="100000.00",
        tuition_annual_net="500000.00",
    )

    correction = correct(registrar, discounted, "700000.00")
    with pytest.raises(InvalidInput) as below:
        correct(registrar, discounted, "50000.00")

    assert (correction.tuition_annual_base, correction.tuition_annual_net) == (
        D("700000.00"),
        D("600000.00"),
    )
    assert below.value.code == "TUITION_BELOW_DISCOUNT"
    # A second correction starts from the first.
    again = correct(registrar, discounted, "650000.00")
    assert (again.from_base, again.from_net, again.tuition_annual_net) == (
        D("700000.00"),
        D("600000.00"),
        D("550000.00"),
    )


@pytest.mark.django_db
def test_what_a_correction_refuses_leaves_the_tuition_as_it_was(
    registrar: User,
    dollar_enrollment: Enrollment,  # noqa: F811
) -> None:
    def code(amount: str, **changes: Any) -> str:
        with pytest.raises(DomainError) as caught:
            correct(registrar, dollar_enrollment, amount, **changes)
        return caught.value.code

    assert code("0") == "TUITION_NOT_POSITIVE"
    assert code("700.001") == "TUITION_PLACES"
    assert code("700.00", reason="  ") == "REASON_REQUIRED"
    assert code("600.00") == "TUITION_UNCHANGED"
    Enrollment.objects.filter(pk=dollar_enrollment.pk).update(admin_status="withdrawn")
    assert code("700.00") == "ENROLLMENT_ENDED"

    assert not TuitionCorrection.objects.exists()
    assert not AuditEvent.objects.filter(action="students.tuition.correct").exists()


@pytest.mark.django_db
def test_a_registrar_of_another_department_cannot_correct_the_tuition(
    ba_registrar: User,  # noqa: F811
    dollar_enrollment: Enrollment,  # noqa: F811
) -> None:
    with pytest.raises(InvalidState) as refusal:
        correct(ba_registrar, dollar_enrollment, "700.00")

    assert refusal.value.code == "ENROLLMENT_NOT_FOUND"
    assert not TuitionCorrection.objects.exists()


@pytest.mark.django_db
def test_sent_twice_the_second_finds_the_tuition_corrected_and_is_refused(
    registrar: User,
    dollar_enrollment: Enrollment,  # noqa: F811
) -> None:
    correct(registrar, dollar_enrollment, "700.00")
    with pytest.raises(Conflict) as again:
        correct(registrar, dollar_enrollment, "700.00")

    assert again.value.code == "TUITION_UNCHANGED"
    assert TuitionCorrection.objects.count() == 1
    assert AuditEvent.objects.filter(action="students.tuition.correct").count() == 1


@pytest.mark.django_db
def test_the_database_keeps_a_correction_as_it_was_written(
    registrar: User,
    dollar_enrollment: Enrollment,  # noqa: F811
) -> None:
    correction = correct(registrar, dollar_enrollment, "700.00")
    rows = TuitionCorrection.objects.filter(pk=correction.pk)

    assert refused(lambda: rows.update(reason="سبب آخر"))
    assert refused(lambda: rows.delete())
    assert refused(
        lambda: TuitionCorrection.objects.create(
            enrollment=dollar_enrollment,
            from_base=D("700.00"),
            from_net=D("700.00"),
            tuition_annual_base=D("800.00"),
            tuition_annual_net=D("750.00"),
            reason="يغيّر التخفيض",
            corrected_by=registrar,
        )
    )
    assert refused(
        lambda: TuitionCorrection.objects.create(
            enrollment=dollar_enrollment,
            from_base=D("700.00"),
            from_net=D("700.00"),
            tuition_annual_base=D("700.00"),
            tuition_annual_net=D("700.00"),
            reason="لا يغيّر شيئاً",
            corrected_by=registrar,
        )
    )
    assert refused(
        lambda: TuitionCorrection.objects.create(
            enrollment=dollar_enrollment,
            from_base=D("700.00"),
            from_net=D("700.00"),
            tuition_annual_base=D("800.00"),
            tuition_annual_net=D("800.00"),
            reason="",
            corrected_by=registrar,
        )
    )


@pytest.mark.django_db
def test_the_file_shows_the_tuition_now_and_each_correction(
    registrar: User,
    dollar_enrollment: Enrollment,  # noqa: F811
    client_for: Any,
) -> None:
    client = client_for(registrar)
    response = client.post(
        f"/api/v1/students/enrollments/{dollar_enrollment.pk}/tuition/",
        {"tuition_annual": "750.00", "reason": "خطأ في الكتابة"},
        format="json",
    )
    refused_number = client.post(
        f"/api/v1/students/enrollments/{dollar_enrollment.pk}/tuition/",
        {"tuition_annual": 760, "reason": "رقم لا نص"},
        format="json",
    )

    assert response.status_code == 200, response.json()
    [shown] = response.json()["enrollments"]
    assert (shown["tuition_annual_base"], shown["tuition_now_base"], shown["tuition_now_net"]) == (
        "600.00",
        "750.00",
        "750.00",
    )
    [row] = shown["tuition_corrections"]
    assert (row["from_base"], row["tuition_annual_base"], row["reference"]) == (
        "600.00",
        "750.00",
        "",
    )
    assert row["corrected_by"]["id"] == registrar.pk
    assert refused_number.status_code == 400
