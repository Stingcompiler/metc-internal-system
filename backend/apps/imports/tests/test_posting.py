"""Trying, approving and posting a batch: the files and balances the college had, once."""

from datetime import date
from decimal import Decimal
from typing import Any

import pytest
from django.db import IntegrityError, connection, transaction
from django.utils import timezone

from apps.access.models import Role
from apps.audit.models import AuditEvent, DocumentCounter
from apps.college.models import AcademicYear, Program
from apps.fees.models import Charge, CreditEntry, OpeningBalance
from apps.identity.models import User
from apps.imports import services
from apps.imports.models import ImportBatch, ImportedStudent, ImportRow
from apps.imports.tests.conftest import Book, good, workbook
from apps.kernel.errors import InvalidInput, InvalidState, NotAllowed
from apps.students.models import Enrollment, Student, TermRegistration
from apps.treasury.models import BankAccount, CashCount, CashSession
from apps.treasury.services import (
    Count,
    NewAccountTransfer,
    NewBankAccount,
    bank_balance,
    close_session,
    move_between_accounts,
    open_bank_account,
    open_session,
)
from apps.treasury.tests.conftest import past_day
from conftest import Assign, enroll_directly

REGISTRY = services.REGISTRY
FINANCE = services.FINANCE


def uploaded(chief: User, book: Book | None = None) -> ImportBatch:
    return services.upload(
        actor=chief,
        file_name="سجلات.xlsx",
        content=workbook(book or good()),
        reference="سجلات ٣٠ نوفمبر ٢٠٢٦",
    )


def tried(chief: User, book: Book | None = None) -> ImportBatch:
    return services.try_batch(actor=chief, batch_id=uploaded(chief, book).pk)


def approved(chief: User, finance_manager: User, book: Book | None = None) -> ImportBatch:
    batch = tried(chief, book)
    services.approve(
        actor=chief, batch_id=batch.pk, part=REGISTRY, attempt_key=f"import-attempt-r{batch.pk}"
    )
    return services.approve(
        actor=finance_manager,
        batch_id=batch.pk,
        part=FINANCE,
        attempt_key=f"import-attempt-f{batch.pk}",
    )


def posted(chief: User, finance_manager: User, book: Book | None = None) -> ImportBatch:
    batch = approved(chief, finance_manager, book)
    return services.post_batch(actor=chief, batch_id=batch.pk)


def outcome(batch: ImportBatch, field: str) -> dict[str, Any]:
    """Each student line's trial or posting outcome, by key."""
    return {row.key: getattr(row, field) for row in batch.rows.filter(sheet="students")}


def nothing_written() -> bool:
    return not (
        Student.objects.exists()
        or Charge.objects.exists()
        or CreditEntry.objects.exists()
        or OpeningBalance.objects.exists()
        or ImportedStudent.objects.exists()
    )


@pytest.fixture
def both(chief: User, assign: Assign) -> User:
    """The chief registrar, who is the finance manager too."""
    assign(chief, Role.FINANCE_MANAGER)
    return chief


# Trying.


def test_a_trial_measures_each_student_and_writes_nothing(chief: User, system: Program) -> None:
    batch = tried(chief)

    assert batch.status == ImportBatch.Status.TRIED
    assert batch.tried_at is not None
    assert outcome(batch, "tried") == {
        "OLD-001": {
            "department": "IT",
            "currency": "SDG",
            "owed": "300000.00",
            "paid": "100000.00",
            "credit": "0.00",
        },
        "OLD-002": {
            "department": "IT",
            "currency": "SDG",
            "owed": "0.00",
            "paid": "0.00",
            "credit": "0.00",
        },
    }
    assert nothing_written()
    assert not DocumentCounter.objects.filter(last_number__gt=0).exists()
    event = AuditEvent.objects.get(action=services.TRY)
    assert event.data["students"] == 2
    assert event.data["tried_refused"] == 0


def test_what_the_commands_refuse_leaves_the_batch_with_problems(
    chief: User, system: Program
) -> None:
    book = good()
    book["الطلاب"][1].update({"الفصل الدراسي": 12})
    batch = tried(chief, book)

    assert batch.status == ImportBatch.Status.PROBLEMS
    assert batch.tried_at is not None
    assert outcome(batch, "tried")["OLD-002"] == {"problem": "SEMESTER_OUT_OF_RANGE"}
    [problem] = batch.rows.get(key="OLD-002", sheet="students").problems
    assert problem["code"] == "SEMESTER_OUT_OF_RANGE"
    assert problem["message"].startswith("رفضته التجربة: ")
    assert nothing_written()
    with pytest.raises(InvalidState) as refused:
        services.approve(
            actor=chief, batch_id=batch.pk, part=REGISTRY, attempt_key="import-attempt-a"
        )
    assert refused.value.code == "BATCH_NOT_TRIED"


def test_a_trial_goes_on_where_it_stopped(
    chief: User, system: Program, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(services, "CHUNK", 1)
    monkeypatch.setattr(services, "BUDGET_SECONDS", 0.0)
    batch = uploaded(chief)

    first = services.try_batch(actor=chief, batch_id=batch.pk)
    assert first.status == ImportBatch.Status.READY
    assert services.progress(first).tried == 1
    second = services.try_batch(actor=chief, batch_id=batch.pk)
    assert services.progress(second).tried == 2
    assert second.status == ImportBatch.Status.READY
    third = services.try_batch(actor=chief, batch_id=batch.pk)
    assert third.status == ImportBatch.Status.TRIED
    assert AuditEvent.objects.filter(action=services.TRY).count() == 1


def test_only_a_ready_batch_is_tried_and_only_by_the_chief_registrar(
    chief: User, finance_manager: User, system: Program
) -> None:
    book = good()
    book["الطلاب"][0]["البرنامج"] = "الطب"
    with_problems = uploaded(chief, book)
    with pytest.raises(InvalidState) as refused:
        services.try_batch(actor=chief, batch_id=with_problems.pk)
    assert refused.value.code == "BATCH_NOT_READY"
    with pytest.raises(NotAllowed):
        services.try_batch(actor=finance_manager, batch_id=uploaded(chief).pk)
    with pytest.raises(InvalidState) as missing:
        services.try_batch(actor=chief, batch_id=999)
    assert missing.value.code == "BATCH_NOT_FOUND"


# Approving.


def test_the_registry_and_finance_approve_and_then_the_batch_may_be_posted(
    chief: User, finance_manager: User, system: Program
) -> None:
    batch = tried(chief)
    half = services.approve(
        actor=chief, batch_id=batch.pk, part=REGISTRY, attempt_key="import-attempt-r"
    )
    assert half.status == ImportBatch.Status.TRIED
    assert (half.registry_approved_by, half.finance_approved_by) == (chief, None)

    whole = services.approve(
        actor=finance_manager, batch_id=batch.pk, part=FINANCE, attempt_key="import-attempt-f"
    )
    assert whole.status == ImportBatch.Status.APPROVED
    assert whole.finance_approved_by == finance_manager
    assert AuditEvent.objects.filter(action=services.APPROVE).count() == 2


def test_each_part_is_approved_by_its_own_office(
    chief: User, finance_manager: User, system: Program
) -> None:
    batch = tried(chief)
    with pytest.raises(NotAllowed):
        services.approve(
            actor=finance_manager, batch_id=batch.pk, part=REGISTRY, attempt_key="import-attempt-a"
        )
    with pytest.raises(NotAllowed):
        services.approve(
            actor=chief, batch_id=batch.pk, part=FINANCE, attempt_key="import-attempt-b"
        )
    with pytest.raises(InvalidInput) as unknown:
        services.approve(actor=chief, batch_id=batch.pk, part="all", attempt_key="import-attempt-c")
    assert unknown.value.code == "PART_UNKNOWN"


def test_one_person_does_not_approve_both_parts(both: User, system: Program) -> None:
    batch = tried(both)
    services.approve(actor=both, batch_id=batch.pk, part=REGISTRY, attempt_key="import-attempt-r")
    with pytest.raises(NotAllowed) as refused:
        services.approve(
            actor=both, batch_id=batch.pk, part=FINANCE, attempt_key="import-attempt-f"
        )
    assert refused.value.code == "SAME_APPROVER"
    batch.refresh_from_db()
    assert batch.status == ImportBatch.Status.TRIED


def test_an_approval_sent_twice_is_recorded_once(chief: User, system: Program) -> None:
    batch = tried(chief)
    first = services.approve(
        actor=chief, batch_id=batch.pk, part=REGISTRY, attempt_key="import-attempt-same"
    )
    again = services.approve(
        actor=chief, batch_id=batch.pk, part=REGISTRY, attempt_key="import-attempt-same"
    )
    assert again == first
    assert AuditEvent.objects.filter(action=services.APPROVE).count() == 1
    with pytest.raises(InvalidState) as refused:
        services.approve(
            actor=chief, batch_id=batch.pk, part=REGISTRY, attempt_key="import-attempt-other"
        )
    assert refused.value.code == "ALREADY_APPROVED"


# Posting.


def test_posting_opens_each_file_and_balance_as_the_records_stood(
    chief: User, finance_manager: User, system: Program, last_year: AcademicYear
) -> None:
    batch = posted(chief, finance_manager)

    assert batch.status == ImportBatch.Status.POSTED
    assert (batch.posted_by, batch.posted_at is not None) == (chief, True)
    salma = ImportedStudent.objects.get(key="OLD-001").enrollment
    assert salma.student.system_no == "IT-00001"
    assert salma.admission_year == last_year
    assert list(
        TermRegistration.objects.filter(enrollment=salma).values_list("semester_no", "kind")
    ) == [(2, TermRegistration.Kind.HISTORICAL)]
    charges = {
        charge.fee_type: (charge.net, charge.paid)
        for charge in Charge.objects.filter(enrollment=salma)
    }
    assert charges == {
        "tuition": (Decimal("250000.00"), Decimal("100000.00")),
        "registration": (Decimal("50000.00"), Decimal("0.00")),
    }
    assert OpeningBalance.objects.get(enrollment=salma).reference == "سجلات ٣٠ نوفمبر ٢٠٢٦"
    assert outcome(batch, "posted")["OLD-001"]["enrollment_id"] == salma.pk
    assert services.progress(batch).posted == 2
    event = AuditEvent.objects.get(action=services.POST)
    assert (event.data["posted"], event.data["posted_refused"]) == (2, 0)


def test_posting_waits_for_both_approvals_and_happens_once(
    chief: User, finance_manager: User, system: Program
) -> None:
    batch = tried(chief)
    services.approve(actor=chief, batch_id=batch.pk, part=REGISTRY, attempt_key="import-attempt-r")
    with pytest.raises(InvalidState) as early:
        services.post_batch(actor=chief, batch_id=batch.pk)
    assert early.value.code == "BATCH_NOT_APPROVED"
    services.approve(
        actor=finance_manager, batch_id=batch.pk, part=FINANCE, attempt_key="import-attempt-f"
    )
    with pytest.raises(NotAllowed):
        services.post_batch(actor=finance_manager, batch_id=batch.pk)
    services.post_batch(actor=chief, batch_id=batch.pk)
    with pytest.raises(InvalidState) as again:
        services.post_batch(actor=chief, batch_id=batch.pk)
    assert again.value.code == "BATCH_POSTED"
    assert Student.objects.count() == 2


def test_posting_goes_on_where_it_stopped(
    chief: User, finance_manager: User, system: Program, monkeypatch: pytest.MonkeyPatch
) -> None:
    batch = approved(chief, finance_manager)
    monkeypatch.setattr(services, "CHUNK", 1)
    monkeypatch.setattr(services, "BUDGET_SECONDS", 0.0)

    first = services.post_batch(actor=chief, batch_id=batch.pk)
    assert (first.status, Student.objects.count()) == (ImportBatch.Status.APPROVED, 1)
    services.post_batch(actor=chief, batch_id=batch.pk)
    last = services.post_batch(actor=chief, batch_id=batch.pk)
    assert (last.status, Student.objects.count()) == (ImportBatch.Status.POSTED, 2)


def test_a_student_refused_at_posting_is_left_out_with_the_reason(
    chief: User, finance_manager: User, system: Program, last_year: AcademicYear
) -> None:
    batch = approved(chief, finance_manager)
    on_file = enroll_directly(system, last_year, chief, serial=90).student
    Student.objects.filter(pk=on_file.pk).update(
        id_document_no=services._id_number(
            batch.rows.get(key="OLD-002", sheet="students").values["id_document_no"]
        )
    )

    done = services.post_batch(actor=chief, batch_id=batch.pk)
    assert done.status == ImportBatch.Status.POSTED
    assert outcome(done, "posted")["OLD-002"] == {"problem": "STUDENT_EXISTS"}
    [problem] = done.rows.get(key="OLD-002", sheet="students").problems
    assert problem["code"] == "STUDENT_EXISTS"
    assert problem["message"].startswith("رفضه الترحيل: ")
    assert list(ImportedStudent.objects.values_list("key", flat=True)) == ["OLD-001"]
    progress = services.progress(done)
    assert (progress.posted, progress.posted_refused) == (1, 1)


# Running it again.


def test_the_same_file_again_posts_nothing_and_says_so(
    chief: User, finance_manager: User, system: Program
) -> None:
    posted(chief, finance_manager)
    again = uploaded(chief)
    assert again.status == ImportBatch.Status.READY
    codes = {row.key: [w["code"] for w in row.warnings] for row in again.rows.all() if row.warnings}
    assert codes == {"OLD-001": ["ALREADY_POSTED"], "OLD-002": ["ALREADY_POSTED"]}

    services.try_batch(actor=chief, batch_id=again.pk)
    services.approve(actor=chief, batch_id=again.pk, part=REGISTRY, attempt_key="import-attempt-r2")
    services.approve(
        actor=finance_manager, batch_id=again.pk, part=FINANCE, attempt_key="import-attempt-f2"
    )
    done = services.post_batch(actor=chief, batch_id=again.pk)

    assert done.status == ImportBatch.Status.POSTED
    assert services.progress(done).skipped == 2
    assert (Student.objects.count(), Charge.objects.count()) == (2, 2)
    assert outcome(done, "posted")["OLD-001"]["system_no"] == "IT-00001"


def test_a_posted_line_that_changed_is_a_warning_and_the_file_stays(
    chief: User, finance_manager: User, system: Program
) -> None:
    posted(chief, finance_manager)
    book = good()
    book["المستحقات"][0]["المسدد"] = 150000
    again = uploaded(chief, book)
    row = again.rows.get(key="OLD-001", sheet="students")
    assert [warning["code"] for warning in row.warnings] == ["POSTED_AND_CHANGED"]
    assert not row.problems


def test_a_new_key_in_a_later_file_is_posted_beside_the_earlier_ones(
    chief: User, finance_manager: User, system: Program
) -> None:
    posted(chief, finance_manager)
    book = good()
    book["الطلاب"].append(
        {
            **book["الطلاب"][1],
            "المفتاح": "OLD-003",
            "الاسم بالعربية": "هبة النور",
            "رقم الهوية": "3",
        }
    )
    done = posted(chief, finance_manager, book)
    progress = services.progress(done)
    assert (progress.posted, progress.skipped) == (1, 2)
    assert ImportedStudent.objects.get(key="OLD-003").batch == done


# Checks at upload that posting relies on.


def test_a_university_number_twice_or_already_on_file_is_a_problem(
    chief: User, system: Program, last_year: AcademicYear
) -> None:
    on_file = enroll_directly(system, last_year, chief, serial=80).student
    Student.objects.filter(pk=on_file.pk).update(university_no="U9")
    book = good()
    book["الطلاب"][0]["الرقم الجامعي"] = "u 9"
    book["الطلاب"][1]["الرقم الجامعي"] = "U9"
    batch = uploaded(chief, book)
    codes = {
        row.key: [problem["code"] for problem in row.problems]
        for row in batch.rows.filter(sheet="students")
    }
    assert codes["OLD-001"] == ["UNIVERSITY_NO_REPEATED", "UNIVERSITY_NO_TAKEN"]
    assert codes["OLD-002"] == ["UNIVERSITY_NO_REPEATED", "UNIVERSITY_NO_TAKEN"]


# The differences.


def by_label(found: services.Differences) -> dict[tuple[str, str, str], tuple[Any, Any]]:
    return {
        (line.group, line.label, line.currency): (line.file, line.system) for line in found.lines
    }


def test_the_differences_set_the_file_beside_the_trial_and_then_the_posting(
    chief: User, finance_manager: User, system: Program
) -> None:
    book = good()
    book["الطلاب"][1]["الرصيد الدائن"] = 5000
    batch = tried(chief, book)
    trial = services.differences(finance_manager, batch.pk)
    assert trial.basis == "tried"
    lines = by_label(trial)
    assert lines[("students", "IT", "")] == (2, 2)
    assert lines[("money", "المستحق", "SDG")] == (Decimal("300000.00"), Decimal("300000.00"))
    assert lines[("money", "المسدد", "SDG")] == (Decimal("100000.00"), Decimal("100000.00"))
    assert lines[("money", "الرصيد الدائن", "SDG")] == (Decimal("5000.00"), Decimal("5000.00"))
    assert lines[("banks", "بنك الخرطوم 1234", "SDG")] == (Decimal("900000.00"), None)
    assert lines[("cash", "الخزينة", "SDG")] == (Decimal("120000.50"), None)

    services.approve(actor=chief, batch_id=batch.pk, part=REGISTRY, attempt_key="import-attempt-r")
    services.approve(
        actor=finance_manager, batch_id=batch.pk, part=FINANCE, attempt_key="import-attempt-f"
    )
    services.post_batch(actor=chief, batch_id=batch.pk)
    after = services.differences(chief, batch.pk)
    assert after.basis == "posted"
    assert by_label(after)[("students", "IT", "")] == (2, 2)
    assert all(line.difference == 0 for line in after.lines if line.group in {"students", "money"})


def test_the_banks_and_cash_are_shown_to_the_finance_manager_alone(
    chief: User, finance_manager: User, system: Program
) -> None:
    """F-079: the balances are the finance manager's to approve, and so to read; the
    chief registrar reads the students and what they owe."""
    batch = tried(chief, good())

    def groups(actor: User) -> set[str]:
        return {line.group for line in services.differences(actor, batch.pk).lines}

    assert groups(finance_manager) == {"students", "money", "banks", "cash"}
    assert groups(chief) == {"students", "money"}


def test_the_banks_and_cash_are_set_beside_their_opening_in_the_system(
    chief: User, finance_manager: User, system: Program
) -> None:
    open_bank_account(
        actor=finance_manager,
        new=NewBankAccount(
            bank_name="بنك  الخرطوم",
            account_name="حساب الإيداع",
            account_no="1234",
            currency="SDG",
            opening_balance=Decimal("850000.00"),
            opening_date=date(2026, 11, 30),
            opening_reference="كشف البنك ٣٠ نوفمبر ٢٠٢٦",
        ),
        attempt_key="import-attempt-bank",
    )
    session = CashSession.objects.create(business_date=date(2026, 12, 1), opened_by=chief)
    CashCount.objects.create(
        session=session,
        currency_id="SDG",
        kind=CashCount.Kind.OPENING,
        counted="120000.50",
        expected="0.00",
        difference="120000.50",
        explanation="أول جرد للخزينة",
    )
    batch = uploaded(chief)
    lines = by_label(services.differences(finance_manager, batch.pk))
    assert lines[("banks", "بنك الخرطوم 1234", "SDG")] == (
        Decimal("900000.00"),
        Decimal("850000.00"),
    )
    assert lines[("cash", "الخزينة", "SDG")] == (Decimal("120000.50"), Decimal("120000.50"))


def khartoum(finance_manager: User, currency: str = "SDG") -> BankAccount:
    """The account the file names, opened on the day of its statement."""
    return open_bank_account(
        actor=finance_manager,
        new=NewBankAccount(
            bank_name="بنك الخرطوم",
            account_name="حساب الإيداع",
            account_no="1234",
            currency=currency,
            opening_balance=Decimal("850000.00"),
            opening_date=date(2026, 11, 30),
            opening_reference="كشف البنك ٣٠ نوفمبر ٢٠٢٦",
        ),
        attempt_key="import-attempt-bank",
    )


def test_an_account_in_another_currency_is_not_the_one_the_file_names(
    chief: User, finance_manager: User, system: Program
) -> None:
    khartoum(finance_manager, currency="USD")

    lines = by_label(services.differences(finance_manager, uploaded(chief).pk))

    # 850,000 dollars are not the 900,000 pounds of the file's line: nothing is set beside it.
    assert lines[("banks", "بنك الخرطوم 1234", "SDG")] == (Decimal("900000.00"), None)


def test_the_bank_is_set_beside_what_it_held_on_its_opening_day_whatever_moved_since(
    chief: User, finance_manager: User, system: Program
) -> None:
    account = khartoum(finance_manager)
    other = open_bank_account(
        actor=finance_manager,
        new=NewBankAccount(
            bank_name="بنك فيصل",
            account_name="حساب المصروفات",
            account_no="9981",
            currency="SDG",
            opening_balance=Decimal("0.00"),
            opening_date=date(2026, 11, 30),
            opening_reference="كشف البنك ٣٠ نوفمبر ٢٠٢٦",
        ),
        attempt_key="import-attempt-bank-2",
    )
    move_between_accounts(
        actor=finance_manager,
        new=NewAccountTransfer(
            from_account_id=account.pk,
            to_account_id=other.pk,
            amount=Decimal("300000.00"),
            reference="تحويل 5521",
        ),
        attempt_key="import-attempt-move",
    )
    assert bank_balance(account) == Decimal("550000.00")

    lines = by_label(services.differences(finance_manager, uploaded(chief).pk))

    assert lines[("banks", "بنك الخرطوم 1234", "SDG")] == (
        Decimal("900000.00"),
        Decimal("850000.00"),
    )


def test_the_bank_is_set_beside_its_opening_whatever_moved_on_the_opening_day_itself(
    chief: User, finance_manager: User, system: Program
) -> None:
    """Review 2026-12-29, finding 03: the file says 900,000 and the account opened with
    850,000. A transfer out on the opening day itself must not change what the file is
    set beside: the difference stays 50,000 whatever the account does afterwards."""
    today = timezone.localdate()
    account = open_bank_account(
        actor=finance_manager,
        new=NewBankAccount(
            bank_name="بنك الخرطوم",
            account_name="حساب الإيداع",
            account_no="1234",
            currency="SDG",
            opening_balance=Decimal("850000.00"),
            opening_date=today,
            opening_reference="كشف البنك يوم الفتح",
        ),
        attempt_key="import-attempt-bank",
    )
    other = open_bank_account(
        actor=finance_manager,
        new=NewBankAccount(
            bank_name="بنك فيصل",
            account_name="حساب المصروفات",
            account_no="9981",
            currency="SDG",
            opening_balance=Decimal("0.00"),
            opening_date=today,
            opening_reference="كشف البنك يوم الفتح",
        ),
        attempt_key="import-attempt-bank-2",
    )
    batch = uploaded(chief)
    before = by_label(services.differences(finance_manager, batch.pk))
    assert before[("banks", "بنك الخرطوم 1234", "SDG")] == (
        Decimal("900000.00"),
        Decimal("850000.00"),
    )

    move_between_accounts(
        actor=finance_manager,
        new=NewAccountTransfer(
            from_account_id=account.pk,
            to_account_id=other.pk,
            amount=Decimal("300000.00"),
            reference="تحويل 5521",
        ),
        attempt_key="import-attempt-move",
    )
    assert bank_balance(account) == Decimal("550000.00")

    after = by_label(services.differences(finance_manager, batch.pk))
    assert after[("banks", "بنك الخرطوم 1234", "SDG")] == (
        Decimal("900000.00"),
        Decimal("850000.00"),
    )


def test_the_cash_is_set_beside_the_first_count_of_the_box_not_a_later_one(
    chief: User, finance_manager: User, system: Program
) -> None:
    past_day(chief, 3, {"SDG": "120000.50"})
    past_day(chief, 1, {"SDG": "99.00"})

    lines = by_label(services.differences(finance_manager, uploaded(chief).pk))

    assert lines[("cash", "الخزينة", "SDG")] == (Decimal("120000.50"), Decimal("120000.50"))


def test_a_registrar_does_not_read_the_differences(
    chief: User, registrar: User, system: Program
) -> None:
    with pytest.raises(NotAllowed):
        services.differences(registrar, uploaded(chief).pk)


# What the database holds to.


def test_an_imported_student_is_never_changed_or_removed(
    chief: User, finance_manager: User, system: Program
) -> None:
    posted(chief, finance_manager)
    imported = ImportedStudent.objects.get(key="OLD-001")
    for statement in (
        "UPDATE imports_importedstudent SET key = 'X' WHERE id = %s",
        "DELETE FROM imports_importedstudent WHERE id = %s",
    ):
        with (
            pytest.raises(IntegrityError, match="never changed or removed"),
            transaction.atomic(),
            connection.cursor() as cursor,
        ):
            cursor.execute(statement, [imported.pk])


def test_an_imported_student_names_a_students_line_of_its_own_batch(
    chief: User, finance_manager: User, system: Program, last_year: AcademicYear
) -> None:
    batch = posted(chief, finance_manager)
    charge_line = batch.rows.filter(sheet="charges").first()
    assert charge_line is not None
    enrollment = enroll_directly(system, last_year, chief, serial=70)
    with pytest.raises(IntegrityError, match="outside the students sheet"), transaction.atomic():
        ImportedStudent.objects.create(
            key="OLD-900",
            batch=batch,
            row=charge_line,
            enrollment=enrollment,
            values_sha256="0" * 64,
            posted_by=chief,
        )


def test_the_two_approvals_are_two_people_in_the_database(both: User, system: Program) -> None:
    batch = tried(both)
    with pytest.raises(IntegrityError), transaction.atomic():
        ImportBatch.objects.filter(pk=batch.pk).update(
            registry_approved_by=both,
            registry_approved_at=batch.tried_at,
            finance_approved_by=both,
            finance_approved_at=batch.tried_at,
            status=ImportBatch.Status.APPROVED,
        )


def test_a_batch_is_not_approved_before_its_trial_in_the_database(
    chief: User, system: Program
) -> None:
    batch = uploaded(chief)
    with pytest.raises(IntegrityError), transaction.atomic():
        ImportBatch.objects.filter(pk=batch.pk).update(
            registry_approved_by=chief, registry_approved_at=batch.uploaded_at
        )


def test_a_batch_is_not_posted_without_both_approvals_in_the_database(
    chief: User, system: Program
) -> None:
    batch = tried(chief)
    with pytest.raises(IntegrityError), transaction.atomic():
        ImportBatch.objects.filter(pk=batch.pk).update(
            status=ImportBatch.Status.POSTED, posted_by=chief, posted_at=batch.tried_at
        )


def test_rows_keep_their_outcomes_apart(chief: User, system: Program) -> None:
    """A trial's outcome is never taken for a posting's."""
    batch = tried(chief)
    assert not ImportRow.objects.filter(batch=batch, posted__isnull=False).exists()
    assert Enrollment.objects.count() == 0


@pytest.mark.django_db
def test_the_cash_held_is_the_first_opening_count_when_the_box_opened_twice_that_day(
    chief: User, finance_manager: User, system: Program
) -> None:
    """Since the box opens at any time (#294) one day may have two sessions: the first counts."""
    first = open_session(
        actor=finance_manager,
        counts=[
            Count("SDG", Decimal("120000.50"), "أول جرد للخزينة"),
            Count("USD", Decimal("0.00"), ""),
        ],
    )
    close_session(
        actor=finance_manager,
        session_id=first.pk,
        counts=[
            Count("SDG", Decimal("90000.00"), "صُرف منها خارج النظام"),
            Count("USD", Decimal("0.00"), ""),
        ],
    )
    second = open_session(
        actor=finance_manager,
        counts=[Count("SDG", Decimal("90000.00"), ""), Count("USD", Decimal("0.00"), "")],
    )
    assert first.business_date == second.business_date
    batch = uploaded(chief)

    lines = by_label(services.differences(finance_manager, batch.pk))

    assert lines[("cash", "الخزينة", "SDG")] == (Decimal("120000.50"), Decimal("120000.50"))
