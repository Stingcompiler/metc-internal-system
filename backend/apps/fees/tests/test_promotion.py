"""Within the year, students move from the odd semester to the even one.

The plan: students in all three payment states move on directly, and those in
an administrative state that stops them stay. The new term's status comes from
its own payments, and what is owed for the earlier term stays in that term.
"""

import threading
import time
from collections.abc import Callable
from decimal import Decimal
from functools import partial
from typing import Any

import pytest
from django.db import IntegrityError, connection, transaction
from django.db.models import F

from apps.access.models import Role
from apps.audit.models import AuditEvent
from apps.college.models import AcademicYear, Department, Program, Term
from apps.fees import services
from apps.fees.models import Charge
from apps.identity.models import User
from apps.kernel.errors import DomainError, InvalidState
from apps.students.models import Enrollment, PromotionDecision, TermRegistration
from apps.students.tests.conftest import admit, priced
from conftest import Assign, ClientFor, MakeUser


def register(registrar: User, enrollment: Enrollment, term: Term, semester_no: int = 1) -> None:
    services.register_for_term(
        actor=registrar, enrollment_id=enrollment.pk, term_id=term.pk, semester_no=semester_no
    )


def student(registrar: User, program: Program, year: AcademicYear, n: int) -> Enrollment:
    return admit(
        registrar,
        program,
        year,
        id_document_no=f"P55000{n:02d}",
        name_ar=f"طالب تجريبي {n}",
        name_en=f"Test Student {n}",
    ).enrollments.get()


def refusal(action: Callable[[], Any]) -> str:
    with pytest.raises(DomainError) as caught:
        action()
    return caught.value.code


@pytest.fixture
def three(
    registrar: User, program: Program, year: AcademicYear, first_term: Term
) -> list[Enrollment]:
    """Three students of the first term: one unpaid, one paid in part, one paid in full."""
    enrollments = [student(registrar, program, year, n) for n in (1, 2, 3)]
    for enrollment in enrollments:
        register(registrar, enrollment, first_term)
    shares = Charge.objects.filter(term=first_term)
    shares.filter(enrollment=enrollments[1], fee_type="registration").update(paid=Decimal("20"))
    shares.filter(enrollment=enrollments[2]).update(paid=F("net"))
    TermRegistration.objects.filter(enrollment=enrollments[1]).update(payment_status="registered")
    TermRegistration.objects.filter(enrollment=enrollments[2]).update(
        payment_status="fully_registered"
    )
    return enrollments


def second_registration(enrollment: Enrollment, term: Term) -> TermRegistration:
    return TermRegistration.objects.get(enrollment=enrollment, term=term)


# The preview.


@pytest.mark.django_db
def test_the_preview_names_who_moves_and_changes_nothing(
    chief: User, three: list[Enrollment], first_term: Term
) -> None:
    preview = services.promotion_preview(chief, first_term.year_id)

    assert [row.source.enrollment_id for row in preview.moving] == [e.pk for e in three]
    assert {row.to_semester for row in preview.moving} == {2}
    assert preview.excluded == []
    assert preview.already == 0
    assert TermRegistration.objects.count() == 3


@pytest.mark.django_db
def test_a_student_in_a_stopping_state_stays_with_the_reason(
    chief: User, three: list[Enrollment], first_term: Term
) -> None:
    Enrollment.objects.filter(pk=three[0].pk).update(admin_status=Enrollment.Admin.FROZEN)

    preview = services.promotion_preview(chief, first_term.year_id)

    assert [row.source.enrollment_id for row in preview.excluded] == [three[0].pk]
    assert preview.excluded[0].excluded == "ENROLLMENT_NOT_ACTIVE"
    assert Enrollment.Admin.FROZEN.label in preview.excluded[0].reason
    assert len(preview.moving) == 2


@pytest.mark.django_db
def test_a_student_at_the_programs_last_semester_stays_for_review(
    registrar: User,
    chief: User,
    it_department: Department,
    year: AcademicYear,
    first_term: Term,
) -> None:
    short = priced(it_department, year, chief, name="دبلوم قصير", last_semester_no=5)
    enrollment = student(registrar, short, year, 9)
    TermRegistration.objects.create(
        enrollment=enrollment, term=first_term, level_no=3, semester_no=5, created_by=registrar
    )

    preview = services.promotion_preview(chief, first_term.year_id)

    assert [(row.excluded, row.to_semester) for row in preview.excluded] == [("LAST_SEMESTER", 6)]
    assert preview.moving == []


# Moving on.


@pytest.mark.django_db
def test_every_active_student_moves_to_the_next_semester_in_the_second_term(
    chief: User, three: list[Enrollment], first_term: Term, second_term: Term
) -> None:
    done = services.promote_within_year(actor=chief, year_id=first_term.year_id)

    assert len(done.moving) == 3
    for enrollment in three:
        moved = second_registration(enrollment, second_term)
        assert (moved.semester_no, moved.level_no) == (2, 1)
        assert moved.kind == TermRegistration.Kind.REGULAR
        assert moved.academic_decision == TermRegistration.Academic.APPROVED
        decision = PromotionDecision.objects.get(target=moved)
        assert decision.source == TermRegistration.objects.get(
            enrollment=enrollment, term=first_term
        )
        assert decision.method == PromotionDecision.Method.WITHIN_YEAR
        assert decision.decided_by == chief
    event = AuditEvent.objects.get(action="fees.promotion.within_year")
    assert sorted(event.data["moved"]) == sorted(e.pk for e in three)


@pytest.mark.django_db
def test_students_move_in_every_payment_state_and_what_they_owe_stays_in_its_term(
    chief: User, three: list[Enrollment], first_term: Term, second_term: Term
) -> None:
    owed_before = {
        e.pk: sum(c.remaining for c in Charge.objects.filter(enrollment=e, term=first_term))
        for e in three
    }

    services.promote_within_year(actor=chief, year_id=first_term.year_id)

    for enrollment in three:
        first = TermRegistration.objects.get(enrollment=enrollment, term=first_term)
        assert first.payment_status in {"unregistered", "registered", "fully_registered"}
        owed = sum(
            c.remaining for c in Charge.objects.filter(enrollment=enrollment, term=first_term)
        )
        assert owed == owed_before[enrollment.pk]
        assert second_registration(enrollment, second_term).payment_status == "unregistered"


@pytest.mark.django_db
def test_a_term_paid_in_advance_arrives_paid(
    chief: User, three: list[Enrollment], first_term: Term, second_term: Term
) -> None:
    ahead = Charge.objects.filter(enrollment=three[0], term=second_term)
    ahead.filter(fee_type="registration").update(paid=Decimal("50000.00"))
    ahead.filter(fee_type="tuition").update(paid=Decimal("300000.00"))
    Charge.objects.filter(enrollment=three[1], term=second_term, fee_type="registration").update(
        paid=Decimal("10000.00")
    )

    done = services.promote_within_year(actor=chief, year_id=first_term.year_id)

    expected = ["fully_registered", "registered", "unregistered"]
    assert [second_registration(e, second_term).payment_status for e in three] == expected
    # What the run answers with is what was written, not the row as first opened.
    answered = {r.source.enrollment_id: r.target.payment_status for r in done.moving if r.target}
    assert [answered[e.pk] for e in three] == expected


@pytest.mark.django_db
def test_a_registrar_registering_a_term_paid_in_advance_sees_it_paid(
    registrar: User, three: list[Enrollment], first_term: Term, second_term: Term
) -> None:
    Charge.objects.filter(enrollment=three[0], term=second_term, fee_type="registration").update(
        paid=Decimal("10000.00")
    )

    register(registrar, three[0], second_term, semester_no=2)

    assert second_registration(three[0], second_term).payment_status == "registered"


@pytest.mark.django_db
def test_run_again_it_moves_only_who_is_left(
    registrar: User,
    chief: User,
    program: Program,
    year: AcademicYear,
    three: list[Enrollment],
    first_term: Term,
) -> None:
    services.promote_within_year(actor=chief, year_id=first_term.year_id)
    late = student(registrar, program, year, 7)
    register(registrar, late, first_term)

    again = services.promote_within_year(actor=chief, year_id=first_term.year_id)

    assert [row.source.enrollment_id for row in again.moving] == [late.pk]
    assert again.excluded == []
    assert again.already == 3
    assert PromotionDecision.objects.count() == 4
    second_run = AuditEvent.objects.filter(action="fees.promotion.within_year").latest("pk")
    assert second_run.data == {"moved": [late.pk], "excluded": [], "already": 3}


@pytest.mark.django_db
def test_a_student_the_registration_refuses_stays_and_the_rest_move(
    chief: User,
    three: list[Enrollment],
    first_term: Term,
    second_term: Term,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    original = services._raise_charges

    def raise_charges(actor: User, enrollment: Enrollment, term: Term) -> list[Charge]:
        if enrollment.pk == three[1].pk:
            raise InvalidState("REGISTRATION_FEE_NOT_SET", "لم يُحدَّد رسم التسجيل.")
        return original(actor, enrollment, term)

    monkeypatch.setattr(services, "_raise_charges", raise_charges)

    done = services.promote_within_year(actor=chief, year_id=first_term.year_id)

    assert [row.source.enrollment_id for row in done.excluded] == [three[1].pk]
    assert done.excluded[0].excluded == "REGISTRATION_FEE_NOT_SET"
    assert not TermRegistration.objects.filter(enrollment=three[1], term=second_term).exists()
    assert not PromotionDecision.objects.filter(source__enrollment=three[1]).exists()
    assert len(done.moving) == 2


# Who may, and when.


@pytest.mark.django_db
def test_only_the_chief_registrar_moves_the_year(
    registrar: User, accountant: User, three: list[Enrollment], first_term: Term
) -> None:
    year_id = first_term.year_id
    for outsider in (registrar, accountant):
        assert refusal(partial(services.promotion_preview, outsider, year_id)) == "ROLE_REQUIRED"
        assert (
            refusal(partial(services.promote_within_year, actor=outsider, year_id=year_id))
            == "ROLE_REQUIRED"
        )
    assert TermRegistration.objects.count() == 3


@pytest.mark.django_db
def test_a_closed_or_unknown_year_is_not_moved(
    chief: User, three: list[Enrollment], first_term: Term
) -> None:
    year_id = first_term.year_id
    assert refusal(lambda: services.promotion_preview(chief, year_id + 99)) == "YEAR_NOT_FOUND"
    AcademicYear.objects.filter(pk=year_id).update(status=AcademicYear.Status.CLOSED)

    assert refusal(lambda: services.promotion_preview(chief, year_id)) == "YEAR_CLOSED"
    assert refusal(lambda: services.promote_within_year(actor=chief, year_id=year_id)) == (
        "YEAR_CLOSED"
    )
    assert TermRegistration.objects.count() == 3


@pytest.mark.django_db(transaction=True)
def test_two_runs_at_once_move_each_student_once(
    make_user: MakeUser,
    assign: Assign,
    chief: User,
    three: list[Enrollment],
    first_term: Term,
    second_term: Term,
) -> None:
    """The second run waits for the first to commit, then finds everyone moved.

    Without the year lock it would plan to move all three before the first
    commits, and then list each of them as refused.
    """
    held = threading.Event()
    outcomes: list[services.Promotion] = []

    def first() -> None:
        try:
            with transaction.atomic():
                outcomes.append(
                    services.promote_within_year(actor=chief, year_id=first_term.year_id)
                )
                held.set()
                time.sleep(0.5)
        finally:
            connection.close()

    def second() -> None:
        try:
            held.wait(timeout=10)
            outcomes.append(services.promote_within_year(actor=chief, year_id=first_term.year_id))
        finally:
            connection.close()

    threads = [threading.Thread(target=first), threading.Thread(target=second)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=30)

    assert [(len(o.moving), len(o.excluded), o.already) for o in outcomes] == [
        (3, 0, 0),
        (0, 0, 3),
    ]
    assert TermRegistration.objects.filter(term=second_term).count() == 3
    assert PromotionDecision.objects.count() == 3


# Through the API.


@pytest.mark.django_db
def test_the_endpoint_previews_then_moves(
    chief: User, three: list[Enrollment], first_term: Term, client_for: ClientFor
) -> None:
    Enrollment.objects.filter(pk=three[2].pk).update(admin_status=Enrollment.Admin.WITHDRAWN)
    client = client_for(chief)
    url = f"/api/v1/college/years/{first_term.year_id}/promotion/"

    preview = client.get(url)
    done = client.post(url)

    assert preview.status_code == 200, preview.content
    body = preview.json()
    assert [row["enrollment_id"] for row in body["moves"]] == [three[0].pk, three[1].pk]
    assert body["moves"][0]["registration"] is None
    assert body["moves"][0]["department"] == "IT"
    assert body["excluded"][0]["excluded"] == "ENROLLMENT_NOT_ACTIVE"
    assert done.status_code == 200, done.content
    moved = done.json()["moves"]
    assert [row["registration"]["semester_no"] for row in moved] == [2, 2]
    assert client.get(url).json()["already"] == 2


@pytest.mark.django_db
def test_the_endpoint_refuses_a_registrar(
    assign: Assign,
    make_user: MakeUser,
    it_department: Department,
    three: list[Enrollment],
    first_term: Term,
    client_for: ClientFor,
) -> None:
    clerk = make_user("مسجل")
    assign(clerk, Role.REGISTRAR, it_department)

    response = client_for(clerk).post(f"/api/v1/college/years/{first_term.year_id}/promotion/")

    assert response.status_code == 403
    assert response.json()["code"] == "ROLE_REQUIRED"


# What the database refuses on its own.


def _refused(action: Callable[[], Any]) -> bool:
    try:
        with transaction.atomic():
            action()
    except IntegrityError:
        return True
    return False


@pytest.mark.django_db
def test_the_database_keeps_a_promotion_within_its_enrollment_forward_and_fixed(
    registrar: User, chief: User, three: list[Enrollment], first_term: Term, second_term: Term
) -> None:
    for enrollment in three[:2]:
        register(registrar, enrollment, second_term, semester_no=2)
    first, second = (
        TermRegistration.objects.get(enrollment=three[0], term=term)
        for term in (first_term, second_term)
    )
    others_second = TermRegistration.objects.get(enrollment=three[1], term=second_term)
    decision = PromotionDecision.objects.create(
        source=first, target=second, method="within_year", decided_by=chief
    )

    def across_enrollments() -> None:
        PromotionDecision.objects.create(
            source=first, target=others_second, method="within_year", decided_by=chief
        )

    def backwards() -> None:
        PromotionDecision.objects.create(
            source=second, target=first, method="within_year", decided_by=chief
        )

    def change() -> None:
        PromotionDecision.objects.filter(pk=decision.pk).update(reference="غير")

    def remove() -> None:
        PromotionDecision.objects.filter(pk=decision.pk).delete()

    assert _refused(across_enrollments)
    assert _refused(backwards)
    assert _refused(change)
    assert _refused(remove)
