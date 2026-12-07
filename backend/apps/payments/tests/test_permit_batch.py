"""Issuing the permits of a semester at once.

The plan (§4.1): the chief registrar issues the permits once for each year and
numbered semester. The execution report shows who was issued a permit, and who
was left out and why. The button stops after success. A batch that broke off
goes on with the same operation and repeats nothing. Each permit is in the
student's currency. The student who paid ahead in full is left out, and one
who paid part is asked for the rest. An individual permit stays open for late
registration. A closed year is barred from both.
"""

import threading
import time
from collections.abc import Callable
from datetime import timedelta
from decimal import Decimal
from typing import Any

import pytest
from django.db import IntegrityError, connection, transaction
from django.utils import timezone

from apps.audit.models import AuditEvent
from apps.college.models import AcademicYear, Program, Term
from apps.college.tests.closing import close_directly
from apps.fees import services as fees
from apps.identity.models import User
from apps.kernel.errors import DomainError
from apps.payments.tests.conftest import collect
from apps.permits import services
from apps.permits.models import Permit, PermitBatch, PermitBatchRow
from apps.permits.tests.conftest import issue, next_week
from apps.students.models import Enrollment, TermRegistration
from apps.students.tests.conftest import admit, certificate
from apps.treasury.models import CashSession
from conftest import ClientFor

KEY = "batch-attempt-key-0001"
OTHER_KEY = "batch-attempt-key-0002"
TERM_DUE = {"SDG": Decimal("350000.00"), "USD": Decimal("350.00")}
"""Half the year's registration fee and half its tuition, in each currency."""


def refusal(action: Callable[[], Any]) -> str:
    with pytest.raises(DomainError) as caught:
        action()
    return caught.value.code


def start(chief: User, year: AcademicYear, semester_no: int = 1, **changes: Any) -> PermitBatch:
    values: dict[str, Any] = {
        "year_id": year.pk,
        "semester_no": semester_no,
        "expires_on": next_week(),
        "attempt_key": KEY,
    }
    return services.start_batch(actor=chief, **{**values, **changes})


def issue_batch(
    chief: User, year: AcademicYear, semester_no: int = 1, **changes: Any
) -> PermitBatch:
    batch = start(chief, year, semester_no, **changes)
    return services.run_batch(actor=chief, batch_id=batch.pk)


def student(
    registrar: User, program: Program, year: AcademicYear, n: int, **changes: Any
) -> Enrollment:
    return admit(
        registrar,
        program,
        year,
        id_document_no=f"P55000{n:02d}",
        name_ar=f"طالب الإصدار {n}",
        name_en=f"Batch Student {n}",
        **changes,
    ).enrollments.get()


def register(registrar: User, enrollment: Enrollment, term: Term, semester_no: int = 1) -> None:
    fees.register_for_term(
        actor=registrar, enrollment_id=enrollment.pk, term_id=term.pk, semester_no=semester_no
    )


def in_third_semester(
    registrar: User, program: Program, year: AcademicYear, first_term: Term
) -> Enrollment:
    """A student who transferred in at the second level, registered in the third semester."""
    enrollment = student(
        registrar,
        program,
        year,
        9,
        admission_path="transfer",
        entry_level_no=2,
        prior_qualification="المستوى الأول من كلية أخرى",
        entry_decision_reference="قرار معادلة للاختبار",
    )
    register(registrar, enrollment, first_term, semester_no=3)
    return enrollment


def outcomes(batch: PermitBatch) -> dict[int, tuple[str, str]]:
    """Each enrollment's outcome in the batch, and the reason it was left out."""
    return {
        row.registration.enrollment_id: (row.outcome, row.reason)
        for row in batch.rows.select_related("registration")
    }


@pytest.fixture
def five(
    registrar: User, program: Program, year: AcademicYear, first_term: Term
) -> list[Enrollment]:
    """Five students in the first semester: four paying in pounds, the last in dollars."""
    found = []
    for n in range(5):
        changes = {"prior_certificate_type_id": certificate("foreign").pk} if n == 4 else {}
        enrollment = student(registrar, program, year, n, **changes)
        register(registrar, enrollment, first_term)
        found.append(enrollment)
    return found


@pytest.mark.django_db
def test_each_student_of_the_semester_gets_a_permit_in_their_currency(
    chief: User, five: list[Enrollment], year: AcademicYear, first_term: Term
) -> None:
    before = timezone.now()

    batch = issue_batch(chief, year)

    assert batch.status == PermitBatch.Status.DONE
    assert batch.finished_at is not None
    assert batch.finished_at >= before
    assert batch.term == first_term
    for enrollment in five:
        permit = Permit.objects.get(enrollment=enrollment)
        assert permit.kind == Permit.Kind.BATCH
        assert permit.status == Permit.Status.ISSUED
        assert permit.currency_id == enrollment.currency_id
        assert permit.total == TERM_DUE[enrollment.currency_id]
        assert permit.expires_on == batch.expires_on
        assert permit.year == year
        assert permit.created_by == chief
        assert {line.charge.term_id for line in permit.lines.all()} == {first_term.pk}
        assert permit.batch_row.batch == batch
    assert [p.currency_id for p in Permit.objects.order_by("enrollment_id")] == [
        "SDG",
        "SDG",
        "SDG",
        "SDG",
        "USD",
    ]
    report = services.batch_report(chief, batch.pk)
    assert (report.issued, report.excluded, report.waiting) == (5, 0, 0)
    assert AuditEvent.objects.filter(action="permits.issue").count() == 5
    event = AuditEvent.objects.get(action="permits.issue", object_id=str(five[0].permits.get().pk))
    assert event.data["batch_id"] == batch.pk
    assert event.data["kind"] == "batch"
    started = AuditEvent.objects.get(action="permits.batch.start")
    assert started.actor == chief
    assert started.data["semester_no"] == 1
    finished = AuditEvent.objects.get(action="permits.batch.finish")
    assert finished.data == {"issued": 5, "excluded": 0}


@pytest.mark.django_db
def test_who_is_left_out_and_why(
    chief: User,
    registrar: User,
    accountant: User,
    five: list[Enrollment],
    year: AcademicYear,
    first_term: Term,
    box: CashSession,
) -> None:
    frozen, pending, holding, paid, part = five
    Enrollment.objects.filter(pk=frozen.pk).update(admin_status=Enrollment.Admin.FROZEN)
    Enrollment.objects.filter(pk=pending.pk).update(docs_status="pending", docs_note="أصل الشهادة")
    held = issue(registrar, holding, first_term)
    collect(accountant, issue(registrar, paid, first_term, attempt_key="permit-attempt-key-0003"))
    collect(
        accountant,
        issue(
            registrar,
            part,
            first_term,
            amount=Decimal("100.00"),
            attempt_key="permit-attempt-key-0004",
        ),
        attempt_key="receipt-attempt-key-0003",
    )

    batch = issue_batch(chief, year)

    assert outcomes(batch) == {
        frozen.pk: ("excluded", "ENROLLMENT_NOT_ACTIVE"),
        pending.pk: ("excluded", "DOCS_PENDING"),
        holding.pk: ("excluded", "PERMIT_OPEN"),
        paid.pk: ("excluded", "NOTHING_DUE"),
        part.pk: ("issued", ""),
    }
    rows = {
        row.registration.enrollment_id: row for row in batch.rows.select_related("registration")
    }
    assert str(held.number) in rows[holding.pk].note
    assert "أصل الشهادة" in rows[pending.pk].note
    assert rows[paid.pk].note == "لا متبقٍّ على الطالب في هذا الفصل."
    # Who paid part of the term is asked for the rest of it, and no more.
    asked = rows[part.pk].permit
    assert asked is not None
    assert asked.total == TERM_DUE["USD"] - Decimal("100.00")
    assert Permit.objects.filter(enrollment=holding).get() == held
    report = services.batch_report(chief, batch.pk)
    assert (report.issued, report.excluded) == (1, 4)


@pytest.mark.django_db
def test_the_preview_shows_what_the_batch_will_do_and_writes_nothing(
    chief: User, registrar: User, five: list[Enrollment], year: AcademicYear, first_term: Term
) -> None:
    Enrollment.objects.filter(pk=five[0].pk).update(admin_status=Enrollment.Admin.FROZEN)
    held = issue(registrar, five[1], first_term)

    preview = services.batch_preview(chief, year.pk, 1)

    assert preview.batch is None
    assert preview.term == first_term
    assert [c.registration.enrollment_id for c in preview.to_issue] == [e.pk for e in five[2:]]
    assert [c.due for c in preview.to_issue] == [
        TERM_DUE["SDG"],
        TERM_DUE["SDG"],
        TERM_DUE["USD"],
    ]
    assert [(c.registration.enrollment_id, c.reason) for c in preview.excluded] == [
        (five[0].pk, "ENROLLMENT_NOT_ACTIVE"),
        (five[1].pk, "PERMIT_OPEN"),
    ]
    assert str(held.number) in preview.excluded[1].note
    assert PermitBatch.objects.count() == 0
    assert Permit.objects.count() == 1

    batch = issue_batch(chief, year)

    assert services.batch_preview(chief, year.pk, 1).batch == batch


@pytest.mark.django_db
def test_the_preview_leaves_out_who_owes_nothing(
    chief: User,
    registrar: User,
    accountant: User,
    five: list[Enrollment],
    year: AcademicYear,
    first_term: Term,
    box: CashSession,
) -> None:
    collect(accountant, issue(registrar, five[4], first_term))

    preview = services.batch_preview(chief, year.pk, 1)

    assert [(c.registration.enrollment_id, c.reason, c.due) for c in preview.excluded] == [
        (five[4].pk, "NOTHING_DUE", Decimal("0.00"))
    ]
    assert preview.excluded[0].note == "لا متبقٍّ على الطالب في هذا الفصل."


@pytest.mark.django_db
def test_only_the_semester_asked_for(
    chief: User,
    registrar: User,
    program: Program,
    five: list[Enrollment],
    year: AcademicYear,
    first_term: Term,
    second_term: Term,
) -> None:
    third = in_third_semester(registrar, program, year, first_term)

    first = issue_batch(chief, year)

    assert set(outcomes(first)) == {e.pk for e in five}
    assert not Permit.objects.filter(enrollment=third).exists()

    other = issue_batch(chief, year, 3, attempt_key=OTHER_KEY)

    assert set(outcomes(other)) == {third.pk}
    assert other.term == first_term
    # An even semester falls in the second term.
    assert refusal(lambda: start(chief, year, 2, attempt_key="batch-attempt-key-0003")) == (
        "NO_REGISTRATIONS"
    )
    assert refusal(lambda: services.batch_preview(chief, year.pk, 0)) == "SEMESTER_INVALID"
    assert services.batch_preview(chief, year.pk, 2).term == second_term


@pytest.mark.django_db
def test_a_second_batch_for_the_semester_is_refused(
    chief: User, five: list[Enrollment], year: AcademicYear
) -> None:
    batch = issue_batch(chief, year)

    with pytest.raises(DomainError) as caught:
        start(chief, year, attempt_key=OTHER_KEY)

    assert caught.value.code == "BATCH_EXISTS"
    assert caught.value.state == {"batch_id": batch.pk, "status": "done"}
    assert refusal(lambda: services.run_batch(actor=chief, batch_id=batch.pk)) == "BATCH_DONE"
    assert Permit.objects.count() == 5
    assert PermitBatch.objects.count() == 1


@pytest.mark.django_db
def test_sent_again_with_the_same_key_it_answers_with_the_same_batch(
    chief: User, five: list[Enrollment], year: AcademicYear
) -> None:
    batch = issue_batch(chief, year)

    again = start(chief, year)

    assert again == batch
    assert Permit.objects.count() == 5
    assert AuditEvent.objects.filter(action="permits.batch.start").count() == 1
    assert refusal(lambda: start(chief, year, expires_on=next_week() + timedelta(1))) == (
        "ATTEMPT_KEY_REUSED"
    )


@pytest.mark.django_db
def test_a_late_registration_gets_an_individual_permit(
    chief: User,
    registrar: User,
    program: Program,
    five: list[Enrollment],
    year: AcademicYear,
    first_term: Term,
) -> None:
    issue_batch(chief, year)
    late = student(registrar, program, year, 8)
    register(registrar, late, first_term)

    permit = issue(registrar, late, first_term, attempt_key="permit-attempt-key-0005")

    assert permit.kind == Permit.Kind.INDIVIDUAL
    assert permit.total == TERM_DUE["SDG"]


@pytest.mark.django_db
def test_a_batch_permit_is_replaced_by_another_of_its_kind(
    chief: User, registrar: User, five: list[Enrollment], year: AcademicYear
) -> None:
    issue_batch(chief, year)
    original = five[0].permits.get()

    replacement = services.replace_permit(
        actor=registrar,
        permit_id=original.pk,
        reason="تقسيط",
        expires_on=next_week(),
        attempt_key="permit-attempt-key-0006",
        amount=Decimal("1000.00"),
    )

    assert replacement.kind == Permit.Kind.BATCH
    assert replacement.replaces == original


@pytest.mark.django_db
def test_only_the_chief_registrar_issues_at_once(
    chief: User, registrar: User, five: list[Enrollment], year: AcademicYear
) -> None:
    assert refusal(lambda: start(registrar, year)) == "ROLE_REQUIRED"
    assert refusal(lambda: services.batch_preview(registrar, year.pk, 1)) == "ROLE_REQUIRED"
    batch = start(chief, year)
    assert refusal(lambda: services.run_batch(actor=registrar, batch_id=batch.pk)) == (
        "ROLE_REQUIRED"
    )
    assert refusal(lambda: services.batch_report(registrar, batch.pk)) == "ROLE_REQUIRED"
    assert refusal(lambda: services.batches(registrar)) == "ROLE_REQUIRED"
    assert Permit.objects.count() == 0


@pytest.mark.django_db
def test_what_the_batch_is_started_with_is_checked(
    chief: User, five: list[Enrollment], year: AcademicYear
) -> None:
    yesterday = timezone.localdate() - timedelta(1)

    assert refusal(lambda: start(chief, year, expires_on=yesterday)) == "EXPIRY_IN_PAST"
    assert refusal(lambda: start(chief, year, 0)) == "SEMESTER_INVALID"
    assert refusal(lambda: start(chief, year, 5)) == "NO_REGISTRATIONS"
    assert refusal(lambda: services.batch_preview(chief, 999999, 1)) == "YEAR_NOT_FOUND"
    assert refusal(lambda: services.run_batch(actor=chief, batch_id=999999)) == "BATCH_NOT_FOUND"
    assert refusal(lambda: services.batch_report(chief, 999999)) == "BATCH_NOT_FOUND"
    assert PermitBatch.objects.count() == 0


@pytest.mark.django_db
def test_a_closed_year_is_barred(chief: User, five: list[Enrollment], year: AcademicYear) -> None:
    batch = start(chief, year)
    close_directly(year.pk)

    assert refusal(lambda: services.run_batch(actor=chief, batch_id=batch.pk)) == "YEAR_CLOSED"
    assert refusal(lambda: start(chief, year, attempt_key=OTHER_KEY)) == "YEAR_CLOSED"
    assert refusal(lambda: services.batch_preview(chief, year.pk, 1)) == "YEAR_CLOSED"
    assert Permit.objects.count() == 0


@pytest.mark.django_db
def test_an_unfinished_batch_keeps_the_year_open(
    chief: User, five: list[Enrollment], year: AcademicYear
) -> None:
    batch = start(chief, year)

    assert [b.pk for b in services.year_close_preview(chief, year.pk).running_batches] == [batch.pk]
    with pytest.raises(DomainError) as caught:
        services.close_year(actor=chief, year_id=year.pk, reference="محضر")

    assert caught.value.code == "BATCH_RUNNING"
    assert caught.value.state == {"semesters": [1]}
    year.refresh_from_db()
    assert year.is_open


@pytest.mark.django_db
def test_a_batch_that_is_done_does_not_keep_the_year_open(
    chief: User, registrar: User, five: list[Enrollment], year: AcademicYear
) -> None:
    issue_batch(chief, year)
    for permit in Permit.objects.all():
        services.cancel_permit(actor=registrar, permit_id=permit.pk, reason="للاختبار")

    assert services.year_close_preview(chief, year.pk).running_batches == []
    services.close_year(actor=chief, year_id=year.pk, reference="محضر")

    year.refresh_from_db()
    assert not year.is_open


@pytest.mark.django_db
def test_a_batch_resumed_after_its_last_day_leaves_the_rest_out(
    chief: User, five: list[Enrollment], year: AcademicYear, monkeypatch: pytest.MonkeyPatch
) -> None:
    """No permit is issued already expired; the batch still completes, so the year can close."""
    batch = start(chief, year, expires_on=timezone.localdate())
    tomorrow = timezone.localdate() + timedelta(1)
    monkeypatch.setattr(timezone, "localdate", lambda *args, **kwargs: tomorrow)

    done = services.run_batch(actor=chief, batch_id=batch.pk)

    assert done.status == PermitBatch.Status.DONE
    assert set(outcomes(done).values()) == {("excluded", "BATCH_EXPIRED")}
    assert Permit.objects.count() == 0
    assert all("إذن فردي" in row.note for row in done.rows.all())


@pytest.mark.django_db
def test_a_batch_on_its_last_day_still_issues(
    chief: User, five: list[Enrollment], year: AcademicYear
) -> None:
    done = issue_batch(chief, year, expires_on=timezone.localdate())

    assert set(outcomes(done).values()) == {("issued", "")}


@pytest.mark.django_db(transaction=True)
def test_a_batch_cut_off_goes_on_from_where_it_stopped(
    chief: User, five: list[Enrollment], year: AcademicYear, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Two registrations to a part: the second part breaks, and the first stays issued."""
    monkeypatch.setattr(services, "BATCH_CHUNK", 2)
    write = services._write
    calls = 0

    def breaks_on_the_fourth(**kwargs: Any) -> Any:
        nonlocal calls
        calls += 1
        if calls == 4:
            raise RuntimeError("انقطع الاتصال")
        return write(**kwargs)

    monkeypatch.setattr(services, "_write", breaks_on_the_fourth)
    batch = start(chief, year)

    with pytest.raises(RuntimeError):
        services.run_batch(actor=chief, batch_id=batch.pk)

    report = services.batch_report(chief, batch.pk)
    assert report.batch.status == PermitBatch.Status.RUNNING
    assert (report.issued, report.excluded, report.waiting) == (2, 0, 3)
    assert Permit.objects.count() == 2

    monkeypatch.setattr(services, "_write", write)
    done = services.run_batch(actor=chief, batch_id=batch.pk)

    assert done.status == PermitBatch.Status.DONE
    assert sorted(outcomes(done)) == sorted(e.pk for e in five)
    for enrollment in five:
        assert enrollment.permits.count() == 1
    report = services.batch_report(chief, batch.pk)
    assert (report.issued, report.excluded, report.waiting) == (5, 0, 0)


@pytest.mark.django_db(transaction=True)
def test_two_runs_at_once_issue_each_student_once(
    chief: User, five: list[Enrollment], year: AcademicYear, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(services, "BATCH_CHUNK", 2)
    batch = start(chief, year)
    held = threading.Event()
    failures: list[BaseException] = []

    def first() -> None:
        try:
            with transaction.atomic():
                services._work_on(chief, batch.pk)
                held.set()
                time.sleep(0.5)
            services.run_batch(actor=chief, batch_id=batch.pk)
        except BaseException as error:
            failures.append(error)
        finally:
            held.set()
            connection.close()

    def second() -> None:
        try:
            held.wait(timeout=10)
            services.run_batch(actor=chief, batch_id=batch.pk)
        except DomainError as error:
            # Done by the first before the second looked: refused, nothing written.
            if error.code != "BATCH_DONE":
                failures.append(error)
        except BaseException as error:
            failures.append(error)
        finally:
            connection.close()

    threads = [threading.Thread(target=first), threading.Thread(target=second)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=30)

    assert failures == []
    assert PermitBatchRow.objects.count() == 5
    for enrollment in five:
        assert enrollment.permits.count() == 1
    assert PermitBatch.objects.get().status == PermitBatch.Status.DONE
    assert AuditEvent.objects.filter(action="permits.batch.finish").count() == 1


# What the database holds to, whatever writes to it.


def _db_refuses(action: Callable[[], Any]) -> None:
    with pytest.raises(IntegrityError), transaction.atomic():
        action()


@pytest.mark.django_db
def test_the_database_keeps_one_batch_per_semester_in_its_term(
    chief: User, five: list[Enrollment], year: AcademicYear, first_term: Term, second_term: Term
) -> None:
    values: dict[str, Any] = {
        "year": year,
        "term": first_term,
        "semester_no": 1,
        "expires_on": next_week(),
        "started_by": chief,
    }
    PermitBatch.objects.create(**values)

    _db_refuses(lambda: PermitBatch.objects.create(**values))
    _db_refuses(
        lambda: PermitBatch.objects.create(**{**values, "semester_no": 3, "term": second_term})
    )
    _db_refuses(lambda: PermitBatch.objects.create(**{**values, "semester_no": 2}))
    _db_refuses(
        lambda: PermitBatch.objects.create(**{**values, "semester_no": 0, "term": second_term})
    )
    _db_refuses(
        lambda: PermitBatch.objects.create(
            **{**values, "semester_no": 3, "finished_at": timezone.now()}
        )
    )
    later = AcademicYear.objects.create(start_year=2027, opened_by=chief)
    # The first term of another year.
    _db_refuses(lambda: PermitBatch.objects.create(**{**values, "year": later}))
    _db_refuses(
        lambda: PermitBatch.objects.create(**{**values, "semester_no": 3, "status": "done"})
    )
    PermitBatch.objects.create(**{**values, "semester_no": 2, "term": second_term})


@pytest.mark.django_db
def test_the_database_keeps_a_batch_as_it_was_started(
    chief: User, five: list[Enrollment], year: AcademicYear
) -> None:
    running = start(chief, year)
    batches = PermitBatch.objects.filter(pk=running.pk)

    _db_refuses(lambda: batches.update(expires_on=next_week() + timedelta(1)))
    _db_refuses(lambda: batches.update(started_at=timezone.now()))
    _db_refuses(lambda: batches.update(started_by=five[0].created_by))
    _db_refuses(lambda: batches.delete())

    services.run_batch(actor=chief, batch_id=running.pk)

    _db_refuses(lambda: batches.update(status="running", finished_at=None))
    _db_refuses(lambda: batches.update(finished_at=timezone.now()))


@pytest.mark.django_db
def test_the_database_keeps_the_rows_as_written(
    chief: User,
    registrar: User,
    program: Program,
    five: list[Enrollment],
    year: AcademicYear,
    first_term: Term,
) -> None:
    batch = issue_batch(chief, year)
    rows = PermitBatchRow.objects.filter(batch=batch)

    _db_refuses(lambda: rows.update(note="تغيّر"))
    _db_refuses(lambda: rows.delete())

    late = student(registrar, program, year, 8)
    register(registrar, late, first_term)
    registration = TermRegistration.objects.get(enrollment=late)
    # A batch that is done takes no more rows.
    _db_refuses(
        lambda: PermitBatchRow.objects.create(
            batch=batch, registration=registration, outcome="excluded", reason="X", note="س"
        )
    )


@pytest.mark.django_db
def test_the_database_ties_a_row_to_its_batch_and_permit(
    chief: User,
    registrar: User,
    program: Program,
    five: list[Enrollment],
    year: AcademicYear,
    first_term: Term,
) -> None:
    batch = start(chief, year)
    third = in_third_semester(registrar, program, year, first_term)
    mine, other = (
        TermRegistration.objects.get(enrollment=five[0]),
        TermRegistration.objects.get(enrollment=third),
    )
    individual = issue(registrar, five[0], first_term)
    excluded = {"outcome": "excluded", "reason": "X", "note": "س"}

    # Another semester's registration.
    _db_refuses(lambda: PermitBatchRow.objects.create(batch=batch, registration=other, **excluded))
    # A permit that is not a batch permit.
    _db_refuses(
        lambda: PermitBatchRow.objects.create(
            batch=batch, registration=mine, outcome="issued", permit=individual
        )
    )
    # Issued without a permit, or left out without a reason.
    _db_refuses(
        lambda: PermitBatchRow.objects.create(batch=batch, registration=mine, outcome="issued")
    )
    _db_refuses(
        lambda: PermitBatchRow.objects.create(
            batch=batch, registration=mine, outcome="excluded", reason="X"
        )
    )
    theirs = TermRegistration.objects.get(enrollment=five[2])
    permit, _lines = services._write(
        actor=chief,
        enrollment=five[2],
        year=year,
        terms=[first_term],
        amount=None,
        expires_on=next_week(),
        kind=Permit.Kind.BATCH,
    )
    # Issued with a reason, or left out with a permit.
    _db_refuses(
        lambda: PermitBatchRow.objects.create(
            batch=batch, registration=theirs, outcome="issued", permit=permit, reason="X", note="س"
        )
    )
    _db_refuses(
        lambda: PermitBatchRow.objects.create(
            batch=batch, registration=theirs, permit=permit, **excluded
        )
    )
    PermitBatchRow.objects.create(batch=batch, registration=theirs, outcome="issued", permit=permit)
    PermitBatchRow.objects.create(batch=batch, registration=mine, **excluded)
    _db_refuses(lambda: PermitBatchRow.objects.create(batch=batch, registration=mine, **excluded))


@pytest.mark.django_db
def test_the_database_refuses_a_batch_permit_of_another_student(
    chief: User,
    registrar: User,
    program: Program,
    five: list[Enrollment],
    year: AcademicYear,
    first_term: Term,
) -> None:
    issue_batch(chief, year, 1)
    # A replacement is a batch permit that no row holds yet.
    someone_elses = services.replace_permit(
        actor=registrar,
        permit_id=five[1].permits.get().pk,
        reason="تقسيط",
        expires_on=next_week(),
        attempt_key="permit-attempt-key-0007",
    )
    third = in_third_semester(registrar, program, year, first_term)
    other = start(chief, year, 3, attempt_key=OTHER_KEY)
    registration = TermRegistration.objects.get(enrollment=third)

    _db_refuses(
        lambda: PermitBatchRow.objects.create(
            batch=other, registration=registration, outcome="issued", permit=someone_elses
        )
    )


# HTTP.


@pytest.mark.django_db
def test_the_api_issues_once_and_answers_with_the_report(
    chief: User, five: list[Enrollment], year: AcademicYear, client_for: ClientFor
) -> None:
    client = client_for(chief)
    body = {
        "year_id": year.pk,
        "semester_no": 1,
        "expires_on": next_week().isoformat(),
        "attempt_key": KEY,
    }

    preview = client.get("/api/v1/permits/batches/preview/", {"year": year.pk, "semester_no": 1})
    assert preview.status_code == 200, preview.json()
    assert len(preview.json()["to_issue"]) == 5
    assert preview.json()["to_issue"][0]["due"] == "350000.00"
    assert preview.json()["batch"] is None

    answer = client.post("/api/v1/permits/batches/", body, format="json")

    assert answer.status_code == 201, answer.json()
    report = answer.json()
    assert (report["issued"], report["excluded"], report["waiting"]) == (5, 0, 0)
    assert report["status"] == "done"
    assert report["semester_no"] == 1
    assert report["half"] == 1
    assert report["year"]["id"] == year.pk
    row = report["rows"][-1]
    assert row["outcome"] == "issued"
    assert row["permit"]["currency"] == "USD"
    assert row["permit"]["total"] == "350.00"
    assert row["registration"]["student"]["name_ar"] == "طالب الإصدار 4"

    again = client.post("/api/v1/permits/batches/", body, format="json")
    assert again.status_code == 201
    assert again.json()["id"] == report["id"]

    other = client.post(
        "/api/v1/permits/batches/", {**body, "attempt_key": OTHER_KEY}, format="json"
    )
    assert other.status_code == 409
    assert other.json()["code"] == "BATCH_EXISTS"
    assert other.json()["current_state"]["batch_id"] == report["id"]

    resumed = client.post(f"/api/v1/permits/batches/{report['id']}/resume/")
    assert resumed.status_code == 409
    assert resumed.json()["code"] == "BATCH_DONE"

    listed = client.get("/api/v1/permits/batches/", {"year": year.pk})
    assert [(b["id"], b["issued"]) for b in listed.json()] == [(report["id"], 5)]
    assert client.get("/api/v1/permits/batches/", {"year": year.pk + 1}).json() == []
    detail = client.get(f"/api/v1/permits/batches/{report['id']}/")
    assert len(detail.json()["rows"]) == 5
    preview = client.get("/api/v1/permits/batches/preview/", {"year": year.pk, "semester_no": 1})
    assert preview.json()["batch"]["id"] == report["id"]
    assert Permit.objects.count() == 5


@pytest.mark.django_db
def test_the_api_resumes_a_batch_that_was_cut_off(
    chief: User, five: list[Enrollment], year: AcademicYear, client_for: ClientFor
) -> None:
    batch = start(chief, year)

    answer = client_for(chief).post(f"/api/v1/permits/batches/{batch.pk}/resume/")

    assert answer.status_code == 200, answer.json()
    assert (answer.json()["issued"], answer.json()["waiting"]) == (5, 0)


@pytest.mark.django_db
def test_the_api_asks_for_the_year_and_semester(chief: User, client_for: ClientFor) -> None:
    answer = client_for(chief).get("/api/v1/permits/batches/preview/", {"year": "x"})

    assert answer.status_code == 400
    assert answer.json()["code"] == "YEAR_AND_SEMESTER_REQUIRED"


@pytest.mark.django_db(transaction=True)
def test_a_run_holds_no_permit_number_while_it_waits_for_a_student(
    chief: User, five: list[Enrollment], year: AcademicYear
) -> None:
    """F-025: a permit of another year locks the student, then takes the next permit number.

    The run took the number for its first student and kept it while it waited for the
    next one, so the two waited for each other and PostgreSQL ended one of them.
    """
    from apps.audit.numbering import next_number

    batch = start(chief, year)
    last = max(e.pk for e in five)
    failures: list[BaseException] = []

    def run() -> None:
        try:
            services.run_batch(actor=chief, batch_id=batch.pk)
        except BaseException as error:
            failures.append(error)
        finally:
            connection.close()

    def waiting() -> int:
        with connection.cursor() as cursor:
            # Inside a transaction the activity view is read once and kept, unless cleared.
            cursor.execute("SELECT pg_stat_clear_snapshot()")
            cursor.execute(
                "SELECT count(*) FROM pg_stat_activity "
                "WHERE datname = current_database() AND wait_event_type = 'Lock'"
            )
            return int(cursor.fetchone()[0])

    thread = threading.Thread(target=run)
    with transaction.atomic():
        # As the issuer of another year's permit holds it: the student, then the number.
        Enrollment.objects.select_for_update().get(pk=last)
        thread.start()
        deadline = time.monotonic() + 10
        while not waiting() and time.monotonic() < deadline:
            time.sleep(0.05)
        assert waiting() == 1, "the run never reached the student that is held"
        next_number("permit")
    thread.join(timeout=30)

    assert failures == []
    assert PermitBatch.objects.get(pk=batch.pk).status == PermitBatch.Status.DONE
    for enrollment in five:
        assert enrollment.permits.count() == 1
