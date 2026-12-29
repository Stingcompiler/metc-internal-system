"""Every endpoint, called as every kind of user, against the declared matrix.

`apps.access.matrix` says who may call what. These tests make that statement
true in three ways: no route exists without a row, every row answers each role
as declared, and the gates that are set on the view classes (public, open
before the second factor) match their rows.
"""

from collections.abc import Callable
from dataclasses import dataclass
from datetime import timedelta
from decimal import Decimal
from typing import Any

import pytest
from django.core.files.uploadedfile import SimpleUploadedFile
from django.urls import reverse
from django.utils import timezone
from django_otp.plugins.otp_totp.models import TOTPDevice
from rest_framework.permissions import AllowAny
from rest_framework.test import APIClient

from apps.access import matrix, policy
from apps.access.matrix import PUBLIC, RULES, Rule
from apps.access.models import (
    DEPARTMENT_SCOPED_ROLES,
    PRIVILEGED_ROLES,
    SINGLE_HOLDER_ROLES,
    DiscountDelegation,
    Role,
    RoleAssignment,
    RoleGrantRequest,
)
from apps.audit.numbering import next_number
from apps.certificates.models import CertificateRequest, CertificateTransition
from apps.college.models import (
    AcademicYear,
    CertificateKind,
    Department,
    FeeRate,
    FeeType,
    Program,
    ProgramTariff,
    Term,
)
from apps.expenses.models import ExpenseRequest, ExpenseType, ExpenseVoucher
from apps.fees.models import Charge, CreditEntry
from apps.identity import mfa
from apps.identity.models import TrustedDevice, User
from apps.imports import services as import_services
from apps.imports import template as import_template
from apps.imports.models import ImportBatch
from apps.payments import services as payment_services
from apps.payments.models import (
    Allocation,
    EmergencyReceipt,
    PaidMove,
    PaperBook,
    PriorPayment,
    Receipt,
    ReceiptPart,
)
from apps.payments.tests.paying import pay
from apps.permits import services as permit_services
from apps.permits.models import Permit, PermitBatch, PermitLine
from apps.rosters.models import Roster
from apps.rosters.tests.conftest import book as roster_book
from apps.students.models import (
    Enrollment,
    ExternalExaminee,
    PriorCertificateType,
    PromotionDecision,
    StatusDecision,
    Student,
    TermRegistration,
)
from apps.treasury.models import (
    BankAccount,
    BankWithdrawal,
    CashCount,
    CashSession,
    MoneyMovement,
    Transfer,
)
from apps.treasury.tests.conftest import stand_in
from config.urls import api_v1
from conftest import (
    Assign,
    ClientFor,
    MakeUser,
    code_for,
    enable_second_factor,
    enroll_directly,
)

ANONYMOUS = "anonymous"
NO_ROLE = "no_role"
SIGNED_IN_ACTORS: tuple[str, ...] = (NO_ROLE, *Role.values)
ACTORS: tuple[str, ...] = (ANONYMOUS, *SIGNED_IN_ACTORS)

PASSWORD = "matrix-passphrase-71"

# Refusals that mean "you may not", as opposed to "not now" or "not like this".
PERMISSION_CODES = {
    "ADMIN_REQUIRED",
    "CANNOT_BROWSE_ACCOUNTS",
    "CANNOT_REQUEST_GRANT",
    "CANNOT_DECIDE_GRANT",
    "CANNOT_GRANT_DIRECTLY",
    "CANNOT_CANCEL_GRANT",
    "CANNOT_REVOKE",
    "ROLE_REQUIRED",
}

# Rows whose answer depends on the object reached; they have their own tests below.
REACH_TESTED_SEPARATELY = {
    ("department", "GET"),
    ("program", "GET"),
    ("program-tariffs", "GET"),
}

NOTHING_COUNTED = [{"currency": "SDG", "counted": "0.00"}, {"currency": "USD", "counted": "0.00"}]

BOTH_CURRENCIES = [{"currency": "SDG", "amount": "600.00"}, {"currency": "USD", "amount": "300.00"}]


@dataclass
class World:
    it: Department
    business: Department
    preparer: User
    staff: User
    make_user: MakeUser
    assign: Assign
    client_for: ClientFor

    def department_for(self, role: str) -> Department | None:
        return self.it if role in DEPARTMENT_SCOPED_ROLES else None

    def actor(self, kind: str, *, second_factor: bool = True) -> tuple[User | None, APIClient]:
        if kind == ANONYMOUS:
            return None, APIClient()
        user = self.make_user("صاحب الطلب", password=PASSWORD)
        if kind != NO_ROLE:
            self.assign(user, kind, self.department_for(kind), mfa=second_factor)
        return user, self.client_for(user)

    def holder_of(self, role: str) -> RoleAssignment:
        return self.assign(self.make_user("حامل الدور"), role, self.department_for(role))

    def program(self, department: Department | None = None) -> Program:
        program, _ = Program.objects.get_or_create(
            department=department or self.it,
            name="علوم الحاسوب",
            degree_level=Program.Degree.BACHELOR,
            defaults={"last_semester_no": 8},
        )
        return program

    def year(self) -> AcademicYear:
        year, created = AcademicYear.objects.get_or_create(
            start_year=2026, defaults={"opened_by": self.preparer}
        )
        if created:
            for half in Term.Half:
                Term.objects.create(year=year, half=half)
        return year

    def next_year(self) -> AcademicYear:
        """The year after `year`, so last year's students have somewhere to move."""
        self.year()
        year, created = AcademicYear.objects.get_or_create(
            start_year=2027, defaults={"opened_by": self.preparer}
        )
        if created:
            for half in Term.Half:
                Term.objects.create(year=year, half=half)
        return year

    def first_term(self) -> Term:
        """The first term of a year whose registration fee is set, ready to register into."""
        year = self.year()
        for currency in ("SDG", "USD"):
            FeeRate.objects.get_or_create(
                fee_type=FeeType.REGISTRATION,
                year=year,
                currency_id=currency,
                effective_from="2026-01-01",
                defaults={"amount": "100.00", "set_by": self.preparer},
            )
        return year.terms.get(half=Term.Half.FIRST)

    def priced_program(self) -> Program:
        program, year = self.program(), self.year()
        for currency in ("SDG", "USD"):
            ProgramTariff.objects.get_or_create(
                program=program,
                cohort_year=year,
                currency_id=currency,
                defaults={"annual_amount": "600.00", "set_by": self.preparer},
            )
        return program

    def enrollment(self, department: Department | None = None) -> Enrollment:
        program = self.program(department)
        existing = Enrollment.objects.filter(program=program).first()
        return existing or enroll_directly(program, self.year(), self.preparer)

    def owing(self, department: Department | None = None) -> tuple[Enrollment, Charge]:
        """An enrollment registered in the first term, with its registration share still owed."""
        enrollment, term = self.enrollment(department), self.first_term()
        TermRegistration.objects.get_or_create(
            enrollment=enrollment,
            term=term,
            defaults={"level_no": 1, "semester_no": 1, "created_by": self.preparer},
        )
        charge, _ = Charge.objects.get_or_create(
            enrollment=enrollment,
            term=term,
            fee_type=FeeType.REGISTRATION,
            defaults={
                "currency_id": enrollment.currency_id,
                "original": "50.00",
                "net": "50.00",
                "created_by": self.preparer,
            },
        )
        return enrollment, charge

    def transferable(self) -> tuple[Enrollment, Program]:
        """An enrollment registered in the first term, and another priced program to move it to."""
        enrollment, _ = self.owing()
        target, _ = Program.objects.get_or_create(
            department=self.it,
            name="نظم المعلومات",
            degree_level=Program.Degree.BACHELOR,
            defaults={"last_semester_no": 8},
        )
        ProgramTariff.objects.get_or_create(
            program=target,
            cohort_year=self.year(),
            currency_id=enrollment.currency_id,
            defaults={"annual_amount": "400.00", "set_by": self.preparer},
        )
        return enrollment, target

    def credited(self) -> Enrollment:
        """The same student in another program, owing a registration share its credit covers.

        What the first enrollment paid for its share is moved to the second as credit,
        by the paid-move document, as a transfer moves it.
        """
        paid = self.receipt().allocations.get().charge
        old, target = self.transferable()
        term = self.first_term()
        new = Enrollment.objects.create(
            student=old.student,
            program=target,
            admission_year=old.admission_year,
            study_start_year=old.study_start_year,
            admission_path=old.admission_path,
            currency_id=old.currency_id,
            tuition_annual_base=old.tuition_annual_base,
            tuition_annual_net=old.tuition_annual_net,
            docs_status=old.docs_status,
            created_by=self.preparer,
        )
        TermRegistration.objects.create(
            enrollment=new, term=term, level_no=1, semester_no=1, created_by=self.preparer
        )
        Charge.objects.create(
            enrollment=new,
            term=term,
            fee_type=FeeType.REGISTRATION,
            currency_id=new.currency_id,
            original="50.00",
            net="50.00",
            created_by=self.preparer,
        )
        decision = StatusDecision.objects.create(
            enrollment=old,
            kind=StatusDecision.Kind.RETURN,
            state=StatusDecision.State.APPROVED,
            reason="للاختبار",
            requested_by=self.preparer,
            approved_at=timezone.now(),
        )
        payment_services.move_paid(
            actor=self.preparer,
            charge_id=paid.pk,
            to_enrollment=new,
            decision=decision,
            reason=PaidMove.Reason.TRANSFER,
        )
        return new

    def prior_payment(self) -> PriorPayment:
        """A payment before the system awaiting its decision, recorded by someone else."""
        enrollment, _charge = self.owing()
        prior, _ = PriorPayment.objects.get_or_create(
            enrollment=enrollment,
            defaults={
                "currency_id": enrollment.currency_id,
                "amount": "20.00",
                "reference": "إيصال ورقي اصطناعي 7",
                "recorded_by": self.preparer,
            },
        )
        return prior

    def permit(self, department: Department | None = None) -> Permit:
        """An issued permit for what that enrollment owes."""
        enrollment, charge = self.owing(department)
        existing = Permit.objects.filter(enrollment=enrollment).first()
        if existing is not None:
            return existing
        permit = Permit.objects.create(
            number=next_number(permit_services.DOCUMENT),
            enrollment=enrollment,
            year=charge.term.year,
            currency_id=enrollment.currency_id,
            total=charge.net,
            kind=Permit.Kind.INDIVIDUAL,
            expires_on="2099-12-31",
            created_by=self.preparer,
        )
        PermitLine.objects.create(permit=permit, charge=charge, amount=charge.net)
        return permit

    def withdrawn(self) -> Enrollment:
        """An enrollment whose student withdrew, so there is someone to bring back."""
        enrollment = self.enrollment()
        Enrollment.objects.filter(pk=enrollment.pk).update(admin_status=Enrollment.Admin.WITHDRAWN)
        return enrollment

    def frozen(self) -> Enrollment:
        """An enrollment whose student is frozen, so there is someone to unfreeze."""
        enrollment = self.enrollment()
        Enrollment.objects.filter(pk=enrollment.pk).update(admin_status=Enrollment.Admin.FROZEN)
        return enrollment

    def suspended(self) -> Enrollment:
        """An enrollment whose student is suspended financially, so there is one to lift."""
        enrollment = self.enrollment()
        Enrollment.objects.filter(pk=enrollment.pk).update(
            admin_status=Enrollment.Admin.FINANCIALLY_SUSPENDED
        )
        return enrollment

    def examinee(self) -> ExternalExaminee:
        """A standing external examinee year, so there is one to end."""
        enrollment = self.enrollment()
        examinee, _ = ExternalExaminee.objects.get_or_create(
            enrollment=enrollment,
            year=self.year(),
            defaults={"reason": "للاختبار", "reference": "قرار", "created_by": self.preparer},
        )
        return examinee

    def promoted(self) -> TermRegistration:
        """A registration moved on to next year's first term, awaiting its review, to correct."""
        enrollment = self.enrollment()
        year, following = self.year(), self.next_year()
        for half, semester in ((Term.Half.FIRST, 1), (Term.Half.SECOND, 2)):
            TermRegistration.objects.get_or_create(
                enrollment=enrollment,
                term=year.terms.get(half=half),
                defaults={"level_no": 1, "semester_no": semester, "created_by": self.preparer},
            )
        registration, _ = TermRegistration.objects.get_or_create(
            enrollment=enrollment,
            term=following.terms.get(half=Term.Half.FIRST),
            defaults={
                "level_no": 2,
                "semester_no": 3,
                "academic_decision": TermRegistration.Academic.PENDING_REVIEW,
                "created_by": self.preparer,
            },
        )
        return registration

    def moved_on(self) -> TermRegistration:
        """The promoted registration, opened by a move between years, for a suspension."""
        registration = self.promoted()
        source = TermRegistration.objects.get(
            enrollment=registration.enrollment,
            term=self.year().terms.get(half=Term.Half.SECOND),
        )
        PromotionDecision.objects.get_or_create(
            target=registration,
            defaults={
                "source": source,
                "method": PromotionDecision.Method.BETWEEN_YEARS,
                "decided_by": self.preparer,
            },
        )
        return registration

    def examining(self) -> Enrollment:
        """An external examinee of the year, with its exam fee set, so there is one to issue to."""
        year = self.year()
        for currency in ("SDG", "USD"):
            FeeRate.objects.get_or_create(
                fee_type=FeeType.EXAM,
                year=year,
                currency_id=currency,
                effective_from="2026-01-01",
                defaults={"amount": "30.00", "set_by": self.preparer},
            )
        return self.examinee().enrollment

    def with_past_terms(self) -> Enrollment:
        """An enrollment with one past term and no other, so there is one to take back."""
        from apps.college.tests.closing import closed_year

        enrollment = self.enrollment()
        past = AcademicYear.objects.filter(start_year=2020).first() or closed_year(
            self.preparer, 2020
        )
        TermRegistration.objects.get_or_create(
            enrollment=enrollment,
            term=Term.objects.get(year=past, half=Term.Half.FIRST),
            defaults={
                "level_no": 1,
                "semester_no": 1,
                "kind": TermRegistration.Kind.HISTORICAL,
                "created_by": self.preparer,
            },
        )
        return enrollment

    def finishing(self) -> Enrollment:
        """An enrollment registered in its program's last semester, so there is one to graduate."""
        enrollment, charge = self.owing()
        TermRegistration.objects.get_or_create(
            enrollment=enrollment,
            term=Term.objects.get(year=charge.term.year_id, half=Term.Half.SECOND),
            defaults={"level_no": 1, "semester_no": 2, "created_by": self.preparer},
        )
        Program.objects.filter(pk=enrollment.program_id).update(last_semester_no=2)
        return enrollment

    def freezable(self) -> tuple[Enrollment, Term]:
        """An enrollment owing its registration share, in a term that has begun."""
        enrollment, charge = self.owing()
        Term.objects.filter(pk=charge.term_id).update(
            actual_start=timezone.localdate() - timedelta(days=1)
        )
        return enrollment, charge.term

    def decision(self) -> StatusDecision:
        """A withdrawal request waiting for payment, with nothing issued for it yet."""
        enrollment, charge = self.owing()
        existing = StatusDecision.objects.filter(enrollment=enrollment).first()
        return existing or StatusDecision.objects.create(
            enrollment=enrollment,
            kind=StatusDecision.Kind.WITHDRAWAL,
            cause=StatusDecision.Cause.VOLUNTARY,
            state=StatusDecision.State.AWAITING_PAYMENT,
            term=charge.term,
            timing=StatusDecision.Timing.BEFORE,
            reason="للاختبار",
            requested_by=self.preparer,
        )

    def batch(self) -> PermitBatch:
        """A batch of the first semester, started and not run, so it can be read or resumed."""
        self.owing()
        existing = PermitBatch.objects.first()
        return existing or PermitBatch.objects.create(
            year=self.year(),
            term=self.first_term(),
            semester_no=1,
            expires_on="2099-12-31",
            started_by=self.preparer,
        )

    def import_batch(self) -> ImportBatch:
        """A batch uploaded from the blank template, so it can be read."""
        existing = ImportBatch.objects.first()
        return existing or ImportBatch.objects.create(
            file_name="قالب.xlsx",
            file_sha256="0" * 64,
            reference="سجلات للاختبار",
            status=ImportBatch.Status.READY,
            uploaded_by=self.preparer,
        )

    def roster(self) -> Roster:
        """A clean list with no lines, uploaded for the IT program: read, and posted at once."""
        existing = Roster.objects.first()
        return existing or Roster.objects.create(
            program=self.program(),
            admission_year=self.year(),
            term=self.first_term(),
            prior_certificate_type=PriorCertificateType.objects.get(code="sudanese"),
            currency_id="SDG",
            tuition_annual="600000.00",
            file_name="قائمة.xlsx",
            file_sha256="0" * 64,
            status=Roster.Status.READY,
            uploaded_by=self.preparer,
        )

    def tried_import_batch(self) -> ImportBatch:
        """A batch with no lines whose trial is done, waiting for both approvals."""
        batch = self.import_batch()
        if batch.status == ImportBatch.Status.READY:
            batch.status = ImportBatch.Status.TRIED
            batch.tried_at = timezone.now()
            batch.save(update_fields=["status", "tried_at"])
        return batch

    def approved_import_batch(self) -> ImportBatch:
        """A batch with no lines approved by two people, waiting to be posted."""
        batch = self.tried_import_batch()
        if batch.status == ImportBatch.Status.TRIED:
            batch.registry_approved_by = self.preparer
            batch.registry_approved_at = timezone.now()
            batch.finance_approved_by = self.staff
            batch.finance_approved_at = timezone.now()
            batch.status = ImportBatch.Status.APPROVED
            batch.save()
        return batch

    def delegate(self, registrar: User) -> DiscountDelegation:
        """A delegation in force today, granted by someone other than the registrar."""
        today = timezone.localdate()
        return DiscountDelegation.objects.create(
            registrar=registrar,
            max_percent="50",
            valid_from=today,
            valid_to=today,
            reference="قرار للاختبار",
            granted_by=self.preparer,
        )

    def session(self) -> CashSession:
        """Today's cash session, open with nothing in the box."""
        session, created = CashSession.objects.get_or_create(
            business_date=timezone.localdate(), defaults={"opened_by": self.preparer}
        )
        if created:
            for currency in ("SDG", "USD"):
                CashCount.objects.create(
                    session=session,
                    currency_id=currency,
                    kind="opening",
                    counted="0.00",
                    expected="0.00",
                    difference="0.00",
                )
        return session

    def bank_account(self) -> BankAccount:
        """An account in pounds, with nothing in it yet."""
        account, _ = BankAccount.objects.get_or_create(
            bank_name="بنك الخرطوم",
            account_no="0099887766",
            defaults={
                "account_name": "حساب الإيداع",
                "currency_id": "SDG",
                "opening_date": timezone.localdate(),
                "opened_by": self.preparer,
            },
        )
        return account

    def second_account(self) -> BankAccount:
        """Another account in pounds, to move money into from the first."""
        account, _ = BankAccount.objects.get_or_create(
            bank_name="بنك النيل",
            account_no="0055443322",
            defaults={
                "account_name": "حساب التشغيل",
                "currency_id": "SDG",
                "opening_date": timezone.localdate(),
                "opened_by": self.preparer,
            },
        )
        return account

    def older_account(self) -> BankAccount:
        """An account opened a month ago with nothing in it, to reconcile a past day of."""
        account, _ = BankAccount.objects.get_or_create(
            bank_name="بنك النيل",
            account_no="0011009988",
            defaults={
                "account_name": "حساب قديم",
                "currency_id": "SDG",
                "opening_date": timezone.localdate() - timedelta(days=30),
                "opened_by": self.preparer,
            },
        )
        return account

    def cash_in_box(self) -> CashSession:
        """Today's session with pounds in the box to deposit."""
        session = self.session()
        if not MoneyMovement.objects.filter(session=session, direction="in").exists():
            stand_in(session)
            MoneyMovement.objects.create(
                document_type="treasury.cashsession",
                document_id=session.pk,
                account_kind="cash",
                currency_id="SDG",
                direction="in",
                amount="1000.00",
                business_date=session.business_date,
                session=session,
                created_by=self.preparer,
            )
        return session

    def deposit(self) -> Transfer:
        """Pounds taken from that box into that account, written straight to the tables."""
        existing = Transfer.objects.first()
        if existing is not None:
            return existing
        session, account = self.cash_in_box(), self.bank_account()
        transfer = Transfer.objects.create(
            kind="deposit",
            session=session,
            business_date=session.business_date,
            to_account=account,
            currency_id="SDG",
            amount="400.00",
            reference="إشعار للاختبار",
            bank_date=session.business_date,
            created_by=self.preparer,
        )
        for kind, direction in (("cash", "out"), ("bank", "in")):
            MoneyMovement.objects.create(
                document_type="treasury.transfer",
                document_id=transfer.pk,
                account_kind=kind,
                currency_id="SDG",
                direction=direction,
                amount="400.00",
                business_date=session.business_date,
                session=session if kind == "cash" else None,
                bank_account=account if kind == "bank" else None,
                created_by=self.preparer,
            )
        return transfer

    def withdrawal(self) -> BankWithdrawal:
        """Pounds drawn from that account into that box, written straight to the tables."""
        existing = BankWithdrawal.objects.first()
        if existing is not None:
            return existing
        session, account = self.deposit().session, self.bank_account()
        assert session is not None
        withdrawal = BankWithdrawal.objects.create(
            from_account=account,
            session=session,
            business_date=session.business_date,
            currency_id="SDG",
            amount="150.00",
            reference="شيك للاختبار",
            approval_reference="ع/للاختبار",
            created_by=self.preparer,
        )
        for kind, direction in (("bank", "out"), ("cash", "in")):
            MoneyMovement.objects.create(
                document_type="treasury.bankwithdrawal",
                document_id=withdrawal.pk,
                account_kind=kind,
                currency_id="SDG",
                direction=direction,
                amount="150.00",
                business_date=session.business_date,
                session=session if kind == "cash" else None,
                bank_account=account if kind == "bank" else None,
                created_by=self.preparer,
            )
        return withdrawal

    def receipt(self, department: Department | None = None) -> Receipt:
        """That permit, collected in cash in today's session."""
        permit = self.permit(department)
        existing = Receipt.objects.filter(permit=permit).first()
        if existing is not None:
            return existing
        line = permit.lines.get()
        Permit.objects.filter(pk=permit.pk).update(status=Permit.Status.COLLECTED)
        receipt = Receipt.objects.create(
            number=Receipt.objects.count() + 1,
            permit=permit,
            enrollment=permit.enrollment,
            currency_id=permit.currency_id,
            total=permit.total,
            business_date=timezone.localdate(),
            session=self.session(),
            received_by=self.preparer,
        )
        ReceiptPart.objects.create(
            receipt=receipt, method="cash", currency_id=permit.currency_id, amount=permit.total
        )
        # Its cash is in the box once, as the database holds a receipt to.
        MoneyMovement.objects.create(
            document_type="payments.receipt",
            document_id=receipt.pk,
            account_kind="cash",
            currency_id=permit.currency_id,
            direction="in",
            amount=permit.total,
            business_date=receipt.business_date,
            session=receipt.session,
            created_by=self.preparer,
        )
        Allocation.objects.create(receipt=receipt, charge=line.charge, amount=line.amount)
        # What it allocates is what the charge has paid, as the database holds a charge to.
        Charge.objects.filter(pk=line.charge_id).update(paid=line.amount)
        return receipt

    def expense_request(self) -> ExpenseRequest:
        """A request waiting for the dean's approval on paper."""
        existing = ExpenseRequest.objects.first()
        if existing is not None:
            return existing
        return ExpenseRequest.objects.create(
            number=next_number("expenses.request.submit"),
            type=self.expense_type(),
            payee="شركة الصيانة",
            purpose="صيانة المكيفات",
            expense_date=timezone.localdate(),
            currency_id="SDG",
            amount=Decimal("150000.00"),
            source=ExpenseRequest.Source.CASH,
            status=ExpenseRequest.Status.AWAITING_APPROVAL,
            created_by=self.preparer,
        )

    def approved_request(self) -> ExpenseRequest:
        """A request approved on paper, small enough for the pounds in the box."""
        existing = ExpenseRequest.objects.filter(status=ExpenseRequest.Status.APPROVED).first()
        if existing is not None:
            return existing
        return ExpenseRequest.objects.create(
            number=next_number("expenses.request.submit"),
            type=self.expense_type(),
            payee="مكتبة الجامعة",
            purpose="أوراق طباعة",
            expense_date=timezone.localdate(),
            currency_id="SDG",
            amount=Decimal("100.00"),
            source=ExpenseRequest.Source.CASH,
            status=ExpenseRequest.Status.APPROVED,
            approval_reference="ع/١",
            approval_date=timezone.localdate(),
            approval_recorded_by=self.preparer,
            approval_recorded_at=timezone.now(),
            created_by=self.preparer,
        )

    def voucher(self) -> ExpenseVoucher:
        """That request paid out of the box, written straight to the tables."""
        existing = ExpenseVoucher.objects.first()
        if existing is not None:
            return existing
        request, session = self.approved_request(), self.cash_in_box()
        voucher = ExpenseVoucher.objects.create(
            number=next_number("expenses.request.pay"),
            request=request,
            version=request.version,
            payee=request.payee,
            currency_id=request.currency_id,
            amount=request.amount,
            approval_reference=request.approval_reference,
            session=session,
            business_date=session.business_date,
            paid_by=self.preparer,
        )
        # Its cash is out of the box once, as the database holds a voucher to.
        MoneyMovement.objects.create(
            document_type="expenses.expensevoucher",
            document_id=voucher.pk,
            account_kind="cash",
            currency_id=voucher.currency_id,
            direction="out",
            amount=voucher.amount,
            business_date=voucher.business_date,
            session=session,
            created_by=self.preparer,
        )
        ExpenseRequest.objects.filter(pk=request.pk).update(status=ExpenseRequest.Status.PAID)
        return voucher

    def certificate_request(self) -> CertificateRequest:
        """A request at the IT registrar's desk, still being prepared."""
        existing = CertificateRequest.objects.first()
        if existing is not None:
            return existing
        request = CertificateRequest.objects.create(
            number=next_number("certificates.request.submit"),
            enrollment=self.enrollment(),
            kind=self.certificate_kind(),
            name_ar="أحمد إبراهيم",
            name_en="Ahmed Ibrahim",
            specialisation="تقانة المعلومات",
            created_by=self.preparer,
        )
        CertificateTransition.objects.create(
            request=request, to_status="submitted", office="registry", actor=self.preparer
        )
        return request

    def referred_request(self) -> CertificateRequest:
        """A request sent to finance to review the student's dues."""
        request = self.certificate_request()
        if request.status == "submitted":
            CertificateTransition.objects.create(
                request=request,
                from_status="submitted",
                to_status="finance_review",
                office="registry",
                actor=self.preparer,
            )
            request.status = "finance_review"
            request.save(update_fields=["status"])
        return request

    def _step(self, request: CertificateRequest, to: str, office: str) -> None:
        CertificateTransition.objects.create(
            request=request,
            from_status=request.status,
            to_status=to,
            office=office,
            actor=self.preparer,
        )
        request.status = to
        request.save(update_fields=["status"])

    def academic_request(self) -> CertificateRequest:
        """A request cleared by finance and referred to academic affairs."""
        request = self.referred_request()
        if request.status == "finance_review":
            self._step(request, "cleared", "finance")
            self._step(request, "academic_review", "registry")
        return request

    def returned_request(self) -> CertificateRequest:
        """A request academic affairs sent back to the registrar to complete."""
        request = self.academic_request()
        if request.status == "academic_review":
            self._step(request, "returned_to_registrar", "academic")
        return request

    def eligible_request(self) -> CertificateRequest:
        """A request academic affairs found eligible, its fee set for the year."""
        request = self.academic_request()
        if request.status == "academic_review":
            self._step(request, "eligible", "academic")
        for currency in ("SDG", "USD"):
            FeeRate.objects.get_or_create(
                fee_type=FeeType.CERTIFICATE,
                certificate_kind=request.kind,
                year=self.year(),
                currency_id=currency,
                effective_from="2026-01-01",
                defaults={"amount": "40.00", "set_by": self.preparer},
            )
        return request

    def paid_fee_request(self) -> CertificateRequest:
        """A request whose fee was asked for and paid, waiting on finance to confirm it."""
        request = self.eligible_request()
        if request.status == "eligible":
            enrollment = request.enrollment
            charge = Charge.objects.create(
                enrollment=enrollment,
                term=self.first_term(),
                fee_type=FeeType.CERTIFICATE,
                currency_id=enrollment.currency_id,
                original="40.00",
                net="40.00",
                created_by=self.preparer,
            )
            # Paid by a receipt, as the database holds what a charge has paid to.
            pay(self.preparer, [charge])
            CertificateTransition.objects.create(
                request=request,
                from_status="eligible",
                to_status="fee_due",
                office="registry",
                actor=self.preparer,
            )
            request.status = "fee_due"
            request.fee_charge = charge
            request.save(update_fields=["status", "fee_charge"])
        return request

    def ready_request(self) -> CertificateRequest:
        """A request whose fee finance confirmed paid, ready to print."""
        request = self.paid_fee_request()
        if request.status == "fee_due":
            self._step(request, "ready_to_print", "finance")
        return request

    def printed_request(self) -> CertificateRequest:
        """A request printed today, waiting to be delivered."""
        request = self.ready_request()
        if request.status == "ready_to_print":
            CertificateTransition.objects.create(
                request=request,
                from_status="ready_to_print",
                to_status="printed",
                office="registry",
                actor=self.preparer,
            )
            request.status = "printed"
            request.printed_on = timezone.localdate()
            request.save(update_fields=["status", "printed_on"])
        return request

    def certificate_kind(self) -> CertificateKind:
        kind = CertificateKind.objects.first()
        if kind is not None:
            return kind
        return CertificateKind.objects.create(name="كشف درجات", created_by=self.preparer)

    def expense_type(self) -> ExpenseType:
        kind = ExpenseType.objects.first()
        if kind is not None:
            return kind
        return ExpenseType.objects.create(name="قرطاسية", created_by=self.preparer)

    def pending_credit(self) -> EmergencyReceipt:
        """A paper receipt whose money is the student's credit, held for review, posted by
        someone else."""
        enrollment, _ = self.owing()
        session = self.session()
        credit = CreditEntry.objects.create(
            enrollment=enrollment,
            currency_id=enrollment.currency_id,
            amount="10.00",
            source=CreditEntry.Source.EMERGENCY,
            created_by=self.preparer,
        )
        posted = EmergencyReceipt.objects.create(
            paper_number=f"MC-{enrollment.pk}",
            business_date=session.business_date,
            session=session,
            currency_id=enrollment.currency_id,
            amount="10.00",
            written_student_no=enrollment.student.system_no,
            enrollment=enrollment,
            outcome=EmergencyReceipt.Outcome.CREDITED,
            reason="NO_PERMIT",
            credit=credit,
            posted_by=self.preparer,
        )
        MoneyMovement.objects.create(
            document_type="payments.emergencyreceipt",
            document_id=posted.pk,
            account_kind="cash",
            session=session,
            currency_id=enrollment.currency_id,
            direction="in",
            amount="10.00",
            business_date=session.business_date,
            created_by=self.preparer,
        )
        return posted

    def paper_book(self, holder: User | None = None) -> PaperBook:
        """A paper book of five leaves, in the caller's hands when the caller is someone."""
        keeper = holder or self.preparer
        book, _ = PaperBook.objects.get_or_create(
            prefix="MB-",
            digits=3,
            first_number=1,
            last_number=5,
            defaults={
                "holder": keeper,
                "handed_by": self.preparer,
                "first_day": timezone.localdate(),
            },
        )
        return book

    def emergency(self, department: Department | None = None) -> EmergencyReceipt:
        """A paper receipt of that enrollment, held: paid in the currency it is not charged in."""
        enrollment, _ = self.owing(department)
        existing = EmergencyReceipt.objects.filter(enrollment=enrollment).first()
        if existing is not None:
            return existing
        session = self.session()
        currency = "SDG" if enrollment.currency_id == "USD" else "USD"
        posted = EmergencyReceipt.objects.create(
            paper_number=f"M-{enrollment.pk}",
            business_date=session.business_date,
            session=session,
            currency_id=currency,
            amount="10.00",
            written_name="للاختبار",
            enrollment=enrollment,
            outcome=EmergencyReceipt.Outcome.HELD,
            reason="CURRENCY_DIFFERS",
            posted_by=self.preparer,
        )
        MoneyMovement.objects.create(
            document_type="payments.emergencyreceipt",
            document_id=posted.pk,
            account_kind="cash",
            session=session,
            currency_id=currency,
            direction="in",
            amount="10.00",
            business_date=session.business_date,
            created_by=self.preparer,
        )
        return posted

    def pending(self, role: str) -> RoleGrantRequest:
        return RoleGrantRequest.objects.create(
            target_user=self.staff,
            role=role,
            department=self.department_for(role),
            reason="للاختبار",
            requested_by=self.preparer,
        )


@pytest.fixture
def world(
    make_user: MakeUser,
    assign: Assign,
    client_for: ClientFor,
    it_department: Department,
    business_department: Department,
) -> World:
    preparer = make_user("مدير نظام آخر")
    assign(preparer, Role.SYSTEM_ADMIN)
    return World(
        it=it_department,
        business=business_department,
        preparer=preparer,
        staff=make_user("موظف"),
        make_user=make_user,
        assign=assign,
        client_for=client_for,
    )


# One valid request per route. A permitted caller must get a 2xx from it, so
# every refusal seen by the tests is about who is asking and nothing else.

Call = Callable[[World, User | None, APIClient, str], Any]


def _url(name: str, **kwargs: int) -> str:
    return reverse(f"v1:{name}", kwargs=kwargs or None)


def _freeze(w: World, c: APIClient) -> Any:
    enrollment, term = w.freezable()
    return c.post(
        _url("enrollment-freeze", pk=enrollment.pk),
        {
            "term_id": term.pk,
            "expires_on": (timezone.localdate() + timedelta(days=7)).isoformat(),
            "reason": "للاختبار",
            "attempt_key": "matrix-attempt-key-0011",
        },
        format="json",
    )


def _without_second_factor(actor: User | None) -> None:
    if actor is not None:
        TOTPDevice.objects.filter(user=actor).delete()


def _confirm_second_factor(world: World, actor: User | None, client: APIClient, _: str) -> Any:
    code = ""
    if actor is not None:
        _without_second_factor(actor)
        mfa.begin_setup(actor)
        code = code_for(actor, confirmed=False)
    return client.post(_url("auth-mfa-confirm"), {"code": code}, format="json")


def _start_second_factor(world: World, actor: User | None, client: APIClient, _: str) -> Any:
    _without_second_factor(actor)
    return client.post(_url("auth-mfa-setup"))


def _request_grant(world: World, actor: User | None, client: APIClient, role: str) -> Any:
    department = world.department_for(role)
    payload = {
        "target_user_id": world.staff.pk,
        "role": role,
        "reason": "للاختبار",
        "department_id": department.pk if department else None,
    }
    return client.post(_url("grant-requests"), payload, format="json")


def _revoke(world: World, actor: User | None, client: APIClient, role: str) -> Any:
    own = (
        RoleAssignment.objects.filter(user=actor, role=role).first() if actor is not None else None
    )
    if own is not None and role in SINGLE_HOLDER_ROLES:
        # A second open holder cannot exist, so the only assignment to aim at is the caller's.
        assignment = own
    else:
        assignment = world.holder_of(role)
        if role == Role.ROLE_APPROVER:
            # The last holder of an essential role is protected; leave another one.
            world.holder_of(role)
    return client.post(
        _url("assignment-revoke", pk=assignment.pk), {"reason": "للاختبار"}, format="json"
    )


def _reactivate(world: World, actor: User | None, client: APIClient, _: str) -> Any:
    User.objects.filter(pk=world.staff.pk).update(is_active=False)
    return client.post(_url("account-activate", pk=world.staff.pk))


def _reset_second_factor(world: World, actor: User | None, client: APIClient, _: str) -> Any:
    enable_second_factor(world.staff)
    return client.post(
        _url("account-reset-second-factor", pk=world.staff.pk),
        {"reason": "للاختبار"},
        format="json",
    )


def _admit(world: World, actor: User | None, client: APIClient, _: str) -> Any:
    payload = {
        "program_id": world.priced_program().pk,
        "admission_year_id": world.year().pk,
        "name_ar": "أحمد إبراهيم مصطفى",
        "name_en": "Ahmed Ibrahim Mustafa",
        "birth_date": "2006-03-14",
        "nationality": "سوداني",
        "id_document_kind": "passport",
        "id_document_no": "P7654321",
        "phone": "0912345678",
        "guardian_name": "إبراهيم مصطفى",
        "guardian_phone": "0123456789",
        "prior_certificate_type_id": PriorCertificateType.objects.get(code="sudanese").pk,
        "prior_certificate_date": "2025-06-30",
    }
    return client.post(_url("students"), payload, format="json")


def _open_old(world: World, actor: User | None, client: APIClient, _: str) -> Any:
    past, _made = AcademicYear.objects.get_or_create(
        start_year=2024,
        defaults={
            "opened_by": world.preparer,
            "status": AcademicYear.Status.CLOSED,
            "close_reference": "محضر إقفال 2024",
            "closed_by": world.preparer,
            "closed_at": timezone.now(),
        },
    )
    term, _made = Term.objects.get_or_create(year=past, half=Term.Half.FIRST)
    payload = {
        "program_id": world.priced_program().pk,
        "admission_year_id": past.pk,
        "name_ar": "خالد عمر الأمين",
        "name_en": "Khalid Omar Alamin",
        "birth_date": "2005-01-20",
        "nationality": "سوداني",
        "id_document_kind": "passport",
        "id_document_no": "P1122334",
        "phone": "0912345678",
        "guardian_name": "عمر الأمين",
        "guardian_phone": "0123456789",
        "prior_certificate_type_id": PriorCertificateType.objects.get(code="sudanese").pk,
        "prior_certificate_date": "2024-06-30",
        "tuition_annual": "500000.00",
        "registrations": [{"term_id": term.pk, "semester_no": 1}],
    }
    return client.post(_url("student-old"), payload, format="json")


def _correct(world: World, actor: User | None, client: APIClient, _: str) -> Any:
    student = world.enrollment().student
    payload = {
        "reason": "للاختبار",
        "name_ar": "سارة عثمان الطيب أحمد",
        "name_en": student.name_en,
        "birth_date": "2006-03-14",
        "nationality": student.nationality,
        "id_document_kind": student.id_document_kind,
        "id_document_no": student.id_document_no,
    }
    return client.post(_url("student-correction", pk=student.pk), payload, format="json")


def _complete(world: World, actor: User | None, client: APIClient, _: str) -> Any:
    """A file opened from a list, with a name and a university number and no more."""
    listed = Student.objects.filter(incomplete=True).first()
    if listed is None:
        listed = Student.objects.create(
            system_no=f"{world.it.code}-00777",
            name_ar="منى الطيب إدريس",
            name_search="منى الطيب ادريس",
            university_no="U-2026-0777",
            incomplete=True,
            prior_certificate_type=PriorCertificateType.objects.get(code="sudanese"),
            created_by=world.preparer,
        )
        Enrollment.objects.create(
            student=listed,
            program=world.program(),
            admission_year=world.year(),
            study_start_year=world.year(),
            admission_path="regular",
            currency_id="SDG",
            tuition_annual_base="600000.00",
            tuition_annual_net="600000.00",
            created_by=world.preparer,
        )
    payload = {
        "name_ar": listed.name_ar,
        "name_en": "Mona Eltayeb Idris",
        "birth_date": "2007-02-11",
        "nationality": "سودانية",
        "id_document_kind": "national_id",
        "id_document_no": "77700000777",
        "university_no": listed.university_no,
        "phone": "0912000777",
        "guardian_name": "الطيب إدريس",
        "guardian_phone": "0123000777",
        "prior_certificate_date": "2025-06-30",
    }
    return client.post(_url("student-completion", pk=listed.pk), payload, format="json")


def _semesters_file(world: World, actor: User | None, client: APIClient, _: str) -> Any:
    content = roster_book([("5", "U-2026-0888")], headers=("الفصل الحالي", "الرقم الجامعي"))
    return client.post(
        _url("roster-semester-corrections"),
        {
            "file": SimpleUploadedFile("semesters.xlsx", content),
            "reason": "توقف عن الدراسة",
            "reference": "كشف 1",
        },
        format="multipart",
    )


def _upload_roster(world: World, actor: User | None, client: APIClient, _: str) -> Any:
    """A list of one new student for the IT program, in a year ready to register into."""
    content = roster_book([("منى الطيب إدريس", "U-2026-0888")])
    return client.post(
        _url("rosters"),
        {
            "file": SimpleUploadedFile("قائمة.xlsx", content),
            "program_id": world.program().pk,
            "admission_year_id": world.first_term().year_id,
            "prior_certificate_type_id": PriorCertificateType.objects.get(code="sudanese").pk,
            "tuition_annual": "600000.00",
        },
        format="multipart",
    )


def _discount(world: World, actor: User | None, client: APIClient, _: str) -> Any:
    """A tuition share of the open year, and a delegation for whoever asks."""
    enrollment, _registration = world.owing()
    charge, _created = Charge.objects.get_or_create(
        enrollment=enrollment,
        term=world.first_term(),
        fee_type=FeeType.TUITION,
        defaults={
            "currency_id": enrollment.currency_id,
            "original": "300.00",
            "net": "300.00",
            "created_by": world.preparer,
        },
    )
    if actor is not None:
        world.delegate(actor)
    return client.post(
        _url("charge-discount", pk=charge.pk),
        {"percent": "10", "reason": "للاختبار", "attempt_key": "matrix-attempt-key-0005"},
        format="json",
    )


def _delegate(world: World, actor: User | None, client: APIClient, _: str) -> Any:
    registrar = world.make_user("مسجل يُفوَّض")
    world.assign(registrar, Role.REGISTRAR, world.it)
    return client.post(
        _url("discount-delegations"),
        {
            "registrar_id": registrar.pk,
            "max_percent": "25",
            "valid_from": timezone.localdate().isoformat(),
            "valid_to": timezone.localdate().isoformat(),
            "reference": "قرار للاختبار",
        },
        format="json",
    )


def _collect(world: World, actor: User | None, client: APIClient, _: str) -> Any:
    permit = world.permit()
    world.session()
    return client.post(
        _url("receipts"),
        {
            "permit_id": permit.pk,
            "parts": [{"method": "cash", "currency": permit.currency_id, "amount": "50.00"}],
            "attempt_key": "matrix-attempt-key-0003",
        },
        format="json",
    )


def _approve_import(world: World, actor: User | None, client: APIClient, _: str) -> Any:
    """The finance manager approves the balances; anyone else asks for the counts."""
    finance = actor is not None and policy.has_role(actor, Role.FINANCE_MANAGER)
    return client.post(
        _url("import-batch-approve", pk=world.tried_import_batch().pk),
        {
            "part": import_services.FINANCE if finance else import_services.REGISTRY,
            "attempt_key": "matrix-import-approve",
        },
        format="json",
    )


def _revoke_own_device(world: World, actor: User | None, client: APIClient, _: str) -> Any:
    owner = actor if actor is not None else world.actor(Role.REGISTRAR)[0]
    assert owner is not None
    device = TrustedDevice.objects.create(user=owner, label="Chrome على Android")
    return client.post(reverse("v1:auth-device-revoke", kwargs={"pk": device.pk}))


CALLS: dict[tuple[str, str], Call] = {
    ("auth-pin", "GET"): lambda w, a, c, _: c.get(_url("auth-pin")),
    ("auth-pin", "PUT"): lambda w, a, c, _: c.put(
        _url("auth-pin"), {"password": PASSWORD, "pin": "480317"}, format="json"
    ),
    ("auth-pin-remove", "POST"): lambda w, a, c, _: c.post(
        _url("auth-pin-remove"), {"password": PASSWORD}, format="json"
    ),
    ("auth-devices", "GET"): lambda w, a, c, _: c.get(_url("auth-devices")),
    ("auth-device-revoke", "POST"): _revoke_own_device,
    ("session-policy", "GET"): lambda w, a, c, _: c.get(_url("session-policy")),
    ("session-policy", "PUT"): lambda w, a, c, _: c.put(
        _url("session-policy"), {"idle_lock_minutes": 15, "session_hours": 8}, format="json"
    ),
    ("auth-me", "GET"): lambda w, a, c, _: c.get(_url("auth-me")),
    ("auth-theme", "PUT"): lambda w, a, c, _: c.put(
        _url("auth-theme"), {"ui_theme": "dark"}, format="json"
    ),
    ("auth-change-password", "POST"): lambda w, a, c, _: c.post(
        _url("auth-change-password"),
        {"current_password": PASSWORD, "new_password": "another-passphrase-82"},
        format="json",
    ),
    ("auth-mfa-setup", "POST"): _start_second_factor,
    ("auth-mfa-confirm", "POST"): _confirm_second_factor,
    ("departments", "GET"): lambda w, a, c, _: c.get(_url("departments")),
    ("department", "GET"): lambda w, a, c, _: c.get(_url("department", pk=w.it.pk)),
    ("departments", "POST"): lambda w, a, c, _: c.post(
        _url("departments"), {"code": "MED", "name": "قسم للاختبار"}, format="json"
    ),
    ("department", "PATCH"): lambda w, a, c, _: c.patch(
        _url("department", pk=w.it.pk), {"name": "تقانة المعلومات والاتصالات"}, format="json"
    ),
    ("department-directory", "GET"): lambda w, a, c, _: c.get(_url("department-directory")),
    ("programs", "GET"): lambda w, a, c, _: c.get(_url("programs")),
    ("programs", "POST"): lambda w, a, c, _: c.post(
        _url("programs"),
        {
            "department_id": w.it.pk,
            "name": "هندسة البرمجيات",
            "degree_level": "bachelor",
            "last_semester_no": 8,
        },
        format="json",
    ),
    ("program", "GET"): lambda w, a, c, _: c.get(_url("program", pk=w.program().pk)),
    ("program-tariffs", "GET"): lambda w, a, c, _: c.get(
        _url("program-tariffs", pk=w.program().pk)
    ),
    ("program-tariffs", "POST"): lambda w, a, c, _: c.post(
        _url("program-tariffs", pk=w.program().pk),
        {"cohort_year_id": w.year().pk, "amounts": BOTH_CURRENCIES},
        format="json",
    ),
    ("years", "GET"): lambda w, a, c, _: c.get(_url("years")),
    ("years", "POST"): lambda w, a, c, _: c.post(
        _url("years"), {"start_year": 2027, "registration_fee": BOTH_CURRENCIES}, format="json"
    ),
    ("years-not-studied", "POST"): lambda w, a, c, _: c.post(
        _url("years-not-studied"),
        {"start_year": 2015, "reason": "توقف الدراسة", "reference": "قرار 1"},
        format="json",
    ),
    ("year-registration-fee", "POST"): lambda w, a, c, _: c.post(
        _url("year-registration-fee", pk=w.year().pk), {"amounts": BOTH_CURRENCIES}, format="json"
    ),
    ("year-withdrawal-fee", "POST"): lambda w, a, c, _: c.post(
        _url("year-withdrawal-fee", pk=w.year().pk),
        {"before": BOTH_CURRENCIES, "after": BOTH_CURRENCIES},
        format="json",
    ),
    ("year-exam-fee", "POST"): lambda w, a, c, _: c.post(
        _url("year-exam-fee", pk=w.year().pk), {"amounts": BOTH_CURRENCIES}, format="json"
    ),
    ("term-dates", "POST"): lambda w, a, c, _: c.post(
        _url("term-dates", pk=w.year().terms.get(half=1).pk),
        {"actual_start": "2026-09-01", "cutoff_date": None},
        format="json",
    ),
    ("year-certificate-fee", "POST"): lambda w, a, c, _: c.post(
        _url("year-certificate-fee", pk=w.year().pk),
        {"certificate_kind": w.certificate_kind().pk, "amounts": BOTH_CURRENCIES},
        format="json",
    ),
    ("certificate-kinds", "GET"): lambda w, a, c, _: c.get(_url("certificate-kinds")),
    ("certificate-kinds", "POST"): lambda w, a, c, _: c.post(
        _url("certificate-kinds"), {"name": "شهادة تخرج"}, format="json"
    ),
    ("certificate-kind", "PATCH"): lambda w, a, c, _: c.patch(
        _url("certificate-kind", pk=w.certificate_kind().pk), {"is_active": False}, format="json"
    ),
    ("currencies", "GET"): lambda w, a, c, _: c.get(_url("currencies")),
    ("certificate-types", "GET"): lambda w, a, c, _: c.get(_url("certificate-types")),
    ("students", "GET"): lambda w, a, c, _: c.get(_url("students")),
    ("students", "POST"): _admit,
    ("student-old", "POST"): _open_old,
    ("student", "GET"): lambda w, a, c, _: c.get(_url("student", pk=w.enrollment().student_id)),
    ("student-contact", "POST"): lambda w, a, c, _: c.post(
        _url("student-contact", pk=w.enrollment().student_id),
        {"phone": "0999111222", "guardian_name": "عثمان الطيب", "guardian_phone": "0123456789"},
        format="json",
    ),
    ("student-correction", "POST"): _correct,
    ("student-completion", "POST"): _complete,
    ("enrollment-docs-status", "POST"): lambda w, a, c, _: c.post(
        _url("enrollment-docs-status", pk=w.enrollment().pk),
        {"complete": False, "note": "أصل الشهادة"},
        format="json",
    ),
    ("enrollment-registrations", "POST"): lambda w, a, c, _: c.post(
        _url("enrollment-registrations", pk=w.enrollment().pk),
        {"term_id": w.first_term().pk, "semester_no": 1},
        format="json",
    ),
    ("enrollment-decisions", "GET"): lambda w, a, c, _: c.get(
        _url("enrollment-decisions", pk=w.enrollment().pk)
    ),
    ("enrollment-withdrawal", "POST"): lambda w, a, c, _: c.post(
        _url("enrollment-withdrawal", pk=w.enrollment().pk),
        {
            "cause": "death",
            "reason": "للاختبار",
            "reference": "قرار للاختبار",
            "attempt_key": "matrix-attempt-key-0010",
        },
        format="json",
    ),
    ("enrollment-return", "POST"): lambda w, a, c, _: c.post(
        _url("enrollment-return", pk=w.withdrawn().pk),
        {"reason": "للاختبار", "reference": "قرار للاختبار"},
        format="json",
    ),
    ("enrollment-freeze", "POST"): lambda w, a, c, _: _freeze(w, c),
    ("enrollment-unfreeze", "POST"): lambda w, a, c, _: c.post(
        _url("enrollment-unfreeze", pk=w.frozen().pk),
        {"reason": "للاختبار", "reference": "قرار للاختبار"},
        format="json",
    ),
    ("enrollment-unsuspend", "POST"): lambda w, a, c, _: c.post(
        _url("enrollment-unsuspend", pk=w.suspended().pk),
        {"reason": "للاختبار", "reference": "قرار للاختبار"},
        format="json",
    ),
    ("enrollment-graduate", "POST"): lambda w, a, c, _: c.post(
        _url("enrollment-graduate", pk=w.finishing().pk),
        {"reason": "للاختبار", "reference": "قرار للاختبار"},
        format="json",
    ),
    ("enrollment-external-examinee", "POST"): lambda w, a, c, _: c.post(
        _url("enrollment-external-examinee", pk=w.enrollment().pk),
        {"year_id": w.year().pk, "reason": "للاختبار", "reference": "قرار للاختبار"},
        format="json",
    ),
    ("external-examinee-end", "POST"): lambda w, a, c, _: c.post(
        _url("external-examinee-end", pk=w.examinee().pk),
        {"reason": "للاختبار"},
        format="json",
    ),
    ("enrollment-tuition-correct", "POST"): lambda w, a, c, _: c.post(
        _url("enrollment-tuition-correct", pk=w.enrollment().pk),
        {"tuition_annual": "700000.00", "reason": "للاختبار"},
        format="json",
    ),
    ("enrollment-past-terms-correct", "POST"): lambda w, a, c, _: c.post(
        _url("enrollment-past-terms-correct", pk=w.with_past_terms().pk),
        {"current_semester": 1, "reason": "للاختبار", "reference": "مرجع للاختبار"},
        format="json",
    ),
    ("registration-correct", "POST"): lambda w, a, c, _: c.post(
        _url("registration-correct", pk=w.promoted().pk),
        {"outcome": "repeat", "reason": "للاختبار", "reference": "كشف للاختبار"},
        format="json",
    ),
    ("decision-cancel", "POST"): lambda w, a, c, _: c.post(
        _url("decision-cancel", pk=w.decision().pk), {"reason": "للاختبار"}, format="json"
    ),
    ("enrollments-owed", "GET"): lambda w, a, c, _: c.get(
        _url("enrollments-owed"), {"enrollment": w.enrollment().pk}
    ),
    ("students-by-owed", "GET"): lambda w, a, c, _: c.get(
        _url("students-by-owed"), {"owes": "yes", "order": "owed"}
    ),
    ("students-owed-total", "GET"): lambda w, a, c, _: c.get(_url("students-owed-total")),
    ("students-export", "GET"): lambda w, a, c, _: c.get(
        _url("students-export"), {"status": "active", "owes": "yes"}
    ),
    ("students-print", "GET"): lambda w, a, c, _: c.get(
        _url("students-print"), {"status": "active", "owes": "yes"}
    ),
    ("enrollment-statement", "GET"): lambda w, a, c, _: c.get(
        _url("enrollment-statement", pk=w.enrollment().pk)
    ),
    ("year-promotion", "GET"): lambda w, a, c, _: c.get(_url("year-promotion", pk=w.year().pk)),
    ("year-promotion", "POST"): lambda w, a, c, _: c.post(_url("year-promotion", pk=w.year().pk)),
    ("year-promotion-between", "GET"): lambda w, a, c, _: c.get(
        _url("year-promotion-between", pk=w.next_year().pk)
    ),
    ("year-promotion-between", "POST"): lambda w, a, c, _: c.post(
        _url("year-promotion-between", pk=w.next_year().pk), {"mode": "direct"}, format="json"
    ),
    ("year-close", "GET"): lambda w, a, c, _: c.get(_url("year-close", pk=w.year().pk)),
    ("year-close", "POST"): lambda w, a, c, _: c.post(
        _url("year-close", pk=w.year().pk), {"reference": "محضر للاختبار"}, format="json"
    ),
    ("charge-discount", "POST"): _discount,
    ("discount-delegations", "GET"): lambda w, a, c, _: c.get(_url("discount-delegations")),
    ("discount-delegations", "POST"): _delegate,
    ("discount-delegation-registrars", "GET"): lambda w, a, c, _: c.get(
        _url("discount-delegation-registrars")
    ),
    ("discount-delegation-revoke", "POST"): lambda w, a, c, _: c.post(
        _url("discount-delegation-revoke", pk=w.delegate(w.staff).pk),
        {"reason": "للاختبار"},
        format="json",
    ),
    ("permits", "GET"): lambda w, a, c, _: c.get(_url("permits")),
    ("permit", "GET"): lambda w, a, c, _: c.get(_url("permit", pk=w.permit().pk)),
    ("permits", "POST"): lambda w, a, c, _: c.post(
        _url("permits"),
        {
            "enrollment_id": w.owing()[0].pk,
            "term_id": w.first_term().pk,
            "expires_on": "2099-12-31",
            "attempt_key": "matrix-attempt-key-0001",
        },
        format="json",
    ),
    ("permit-exam", "POST"): lambda w, a, c, _: c.post(
        _url("permit-exam"),
        {
            "enrollment_id": w.examining().pk,
            "term_id": w.first_term().pk,
            "expires_on": "2099-12-31",
            "attempt_key": "matrix-attempt-key-0020",
        },
        format="json",
    ),
    ("permit-settlement", "POST"): lambda w, a, c, _: c.post(
        _url("permit-settlement"),
        {
            "enrollment_id": w.owing()[0].pk,
            "expires_on": "2099-12-31",
            "attempt_key": "matrix-attempt-key-0099",
        },
        format="json",
    ),
    ("permit-credit", "POST"): lambda w, a, c, _: c.post(
        _url("permit-credit"),
        {
            "enrollment_id": w.credited().pk,
            "term_id": w.first_term().pk,
            "attempt_key": "matrix-attempt-key-0021",
        },
        format="json",
    ),
    ("permit-cancel", "POST"): lambda w, a, c, _: c.post(
        _url("permit-cancel", pk=w.permit().pk), {"reason": "للاختبار"}, format="json"
    ),
    ("permit-replace", "POST"): lambda w, a, c, _: c.post(
        _url("permit-replace", pk=w.permit().pk),
        {
            "reason": "للاختبار",
            "expires_on": "2099-12-31",
            "attempt_key": "matrix-attempt-key-0006",
        },
        format="json",
    ),
    ("permit-batches", "GET"): lambda w, a, c, _: c.get(_url("permit-batches")),
    ("permit-batches", "POST"): lambda w, a, c, _: c.post(
        _url("permit-batches"),
        {
            "year_id": w.owing()[1].term.year_id,
            "semester_no": 1,
            "expires_on": "2099-12-31",
            "attempt_key": "matrix-attempt-key-0007",
        },
        format="json",
    ),
    ("permit-batch-preview", "GET"): lambda w, a, c, _: c.get(
        _url("permit-batch-preview"), {"year": w.owing()[1].term.year_id, "semester_no": 1}
    ),
    ("permit-batch", "GET"): lambda w, a, c, _: c.get(_url("permit-batch", pk=w.batch().pk)),
    ("permit-batch-resume", "POST"): lambda w, a, c, _: c.post(
        _url("permit-batch-resume", pk=w.batch().pk)
    ),
    ("permit-quote", "GET"): lambda w, a, c, _: c.get(
        _url("permit-quote", pk=w.permit().pk), {"currency": w.permit().currency_id}
    ),
    ("receipts", "GET"): lambda w, a, c, _: c.get(_url("receipts")),
    ("receipt", "GET"): lambda w, a, c, _: c.get(_url("receipt", pk=w.receipt().pk)),
    ("receipts", "POST"): _collect,
    ("emergency-receipts", "GET"): lambda w, a, c, _: c.get(_url("emergency-receipts")),
    ("prior-payments", "GET"): lambda w, a, c, _: c.get(_url("prior-payments")),
    ("prior-payments", "POST"): lambda w, a, c, _: c.post(
        _url("prior-payments"),
        {
            "enrollment_id": w.owing()[0].pk,
            "amount": "20.00",
            "reference": "إيصال ورقي اصطناعي 7",
            "attempt_key": "matrix-prior-record-0001",
        },
        format="json",
    ),
    ("prior-payment-approval", "POST"): lambda w, a, c, _: c.post(
        _url("prior-payment-approval", pk=w.prior_payment().pk),
        {"attempt_key": "matrix-prior-approve-0001"},
        format="json",
    ),
    ("prior-payment-rejection", "POST"): lambda w, a, c, _: c.post(
        _url("prior-payment-rejection", pk=w.prior_payment().pk),
        {"reason": "لا أصل للإيصال"},
        format="json",
    ),
    ("emergency-receipt-decision", "POST"): lambda w, a, c, _: c.post(
        _url("emergency-receipt-decision", pk=w.pending_credit().pk),
        {"outcome": "released", "note": "طابقت الكعب", "attempt_key": "matrix-paper-decide-0001"},
        format="json",
    ),
    ("paper-books", "GET"): lambda w, a, c, _: (
        w.paper_book(),
        c.get(_url("paper-books")),
    )[-1],
    ("paper-books", "POST"): lambda w, a, c, _: c.post(
        _url("paper-books"),
        {
            "holder_id": w.holder_of(Role.ACCOUNTANT).user_id,
            "first_paper": "MH-001",
            "last_paper": "MH-020",
            "attempt_key": "matrix-paper-book-0001",
        },
        format="json",
    ),
    ("paper-book-holders", "GET"): lambda w, a, c, _: c.get(_url("paper-book-holders")),
    ("paper-book-voids", "POST"): lambda w, a, c, _: (
        w.paper_book(a),
        c.post(
            _url("paper-book-voids"),
            {
                "paper_number": "MB-002",
                "reason": "تمزقت الورقة",
                "attempt_key": "matrix-paper-void-0001",
            },
            format="json",
        ),
    )[-1],
    ("paper-book-match", "POST"): lambda w, a, c, _: (
        w.session(),
        c.post(
            _url("paper-book-match", pk=w.paper_book(a).pk),
            {"last_used": "", "attempt_key": "matrix-paper-match-0001"},
            format="json",
        ),
    )[-1],
    ("emergency-receipt", "GET"): lambda w, a, c, _: c.get(
        _url("emergency-receipt", pk=w.emergency().pk)
    ),
    ("emergency-receipts", "POST"): lambda w, a, c, _: (
        w.session(),
        c.post(
            _url("emergency-receipts"),
            {
                "paper_number": "M-0001",
                "business_date": timezone.localdate().isoformat(),
                "currency": "USD",
                "amount": "10.00",
                "written_name": "للاختبار",
                "attempt_key": "matrix-attempt-key-0040",
            },
            format="json",
        ),
    )[1],
    ("registration-suspend", "POST"): lambda w, a, c, _: c.post(
        _url("registration-suspend", pk=w.moved_on().pk),
        {
            "reason": "للاختبار",
            "reference": "كشف للاختبار",
            "attempt_key": "matrix-attempt-key-0031",
        },
        format="json",
    ),
    ("transfers", "POST"): lambda w, a, c, _: c.post(
        _url("transfers"),
        {
            "enrollment_id": w.transferable()[0].pk,
            "program_id": w.transferable()[1].pk,
            "term_id": w.first_term().pk,
            "reason": "للاختبار",
            "reference": "مرجع للاختبار",
            "attempt_key": "matrix-attempt-key-0030",
        },
        format="json",
    ),
    ("cash-sessions", "GET"): lambda w, a, c, _: c.get(_url("cash-sessions")),
    ("cash-session", "GET"): lambda w, a, c, _: c.get(_url("cash-session", pk=w.session().pk)),
    ("cash-sessions", "POST"): lambda w, a, c, _: c.post(
        _url("cash-sessions"), {"counts": NOTHING_COUNTED}, format="json"
    ),
    ("cash-session-close", "POST"): lambda w, a, c, _: c.post(
        _url("cash-session-close", pk=w.session().pk), {"counts": NOTHING_COUNTED}, format="json"
    ),
    ("money-movements", "GET"): lambda w, a, c, _: c.get(_url("money-movements")),
    ("exchange-rates", "GET"): lambda w, a, c, _: c.get(_url("exchange-rates")),
    ("certificate-requests", "GET"): lambda w, a, c, _: c.get(_url("certificate-requests")),
    ("report-certificates", "GET"): lambda w, a, c, _: c.get(_url("report-certificates")),
    ("report-certificate-decisions", "GET"): lambda w, a, c, _: c.get(
        _url("report-certificate-decisions")
    ),
    ("report-students", "GET"): lambda w, a, c, _: c.get(_url("report-students")),
    ("report-student-registrations", "GET"): lambda w, a, c, _: c.get(
        _url("report-student-registrations")
    ),
    ("report-moves", "GET"): lambda w, a, c, _: c.get(_url("report-moves")),
    ("report-status-changes", "GET"): lambda w, a, c, _: c.get(_url("report-status-changes")),
    ("report-status-change-decisions", "GET"): lambda w, a, c, _: c.get(
        _url("report-status-change-decisions")
    ),
    ("report-awaiting-payment", "GET"): lambda w, a, c, _: c.get(_url("report-awaiting-payment")),
    ("report-permits", "GET"): lambda w, a, c, _: c.get(_url("report-permits")),
    ("report-pending-documents", "GET"): lambda w, a, c, _: c.get(_url("report-pending-documents")),
    ("report-graduates", "GET"): lambda w, a, c, _: c.get(_url("report-graduates")),
    ("report-graduates-list", "GET"): lambda w, a, c, _: c.get(_url("report-graduates-list")),
    ("report-collection", "GET"): lambda w, a, c, _: c.get(_url("report-collection")),
    ("report-collection-comparison", "GET"): lambda w, a, c, _: c.get(
        _url("report-collection-comparison")
    ),
    ("report-collection-receipts", "GET"): lambda w, a, c, _: c.get(
        _url("report-collection-receipts")
    ),
    ("report-receipts", "GET"): lambda w, a, c, _: c.get(_url("report-receipts")),
    ("report-receipts-list", "GET"): lambda w, a, c, _: c.get(_url("report-receipts-list")),
    ("report-cash-counts", "GET"): lambda w, a, c, _: c.get(_url("report-cash-counts")),
    ("report-unsettled-receipts", "GET"): lambda w, a, c, _: c.get(
        _url("report-unsettled-receipts")
    ),
    ("report-budget", "GET"): lambda w, a, c, _: c.get(_url("report-budget")),
    ("report-budget-vouchers", "GET"): lambda w, a, c, _: c.get(_url("report-budget-vouchers")),
    ("report-transfers", "GET"): lambda w, a, c, _: c.get(_url("report-transfers")),
    ("report-transfers-list", "GET"): lambda w, a, c, _: c.get(_url("report-transfers-list")),
    ("report-clearance", "GET"): lambda w, a, c, _: c.get(_url("report-clearance")),
    ("report-clearance-reviews", "GET"): lambda w, a, c, _: c.get(_url("report-clearance-reviews")),
    ("report-clearance-fees", "GET"): lambda w, a, c, _: c.get(
        _url("report-clearance-fees"), {"stage": "unpaid"}
    ),
    ("report-instalments", "GET"): lambda w, a, c, _: c.get(_url("report-instalments")),
    ("report-instalments-permits", "GET"): lambda w, a, c, _: c.get(
        _url("report-instalments-permits")
    ),
    ("report-instalments-advance", "GET"): lambda w, a, c, _: c.get(
        _url("report-instalments-advance")
    ),
    ("report-arrears", "GET"): lambda w, a, c, _: c.get(_url("report-arrears")),
    ("report-arrears-students", "GET"): lambda w, a, c, _: c.get(_url("report-arrears-students")),
    ("report-credits", "GET"): lambda w, a, c, _: c.get(_url("report-credits")),
    ("report-credits-students", "GET"): lambda w, a, c, _: c.get(_url("report-credits-students")),
    ("report-permits-list", "GET"): lambda w, a, c, _: c.get(_url("report-permits-list")),
    ("report-permits-excluded", "GET"): lambda w, a, c, _: c.get(_url("report-permits-excluded")),
    ("report-discount-delegations", "GET"): lambda w, a, c, _: c.get(
        _url("report-discount-delegations")
    ),
    # The caller's own delegation, which everyone signed in may read.
    ("report-discount-delegation-discounts", "GET"): lambda w, a, c, _: c.get(
        _url("report-discount-delegation-discounts", pk=w.delegate(a or w.staff).pk)
    ),
    ("certificate-requests", "POST"): lambda w, a, c, _: c.post(
        _url("certificate-requests"),
        {
            "enrollment": w.enrollment().pk,
            "kind": w.certificate_kind().pk,
            "name_ar": "أحمد إبراهيم",
            "name_en": "Ahmed Ibrahim",
            "specialisation": "تقانة المعلومات",
            "attempt_key": "matrix-certificate-submit-0001",
        },
        format="json",
    ),
    ("certificate-request", "GET"): lambda w, a, c, _: c.get(
        _url("certificate-request", pk=w.academic_request().pk)
    ),
    ("certificate-request", "PATCH"): lambda w, a, c, _: c.patch(
        _url("certificate-request", pk=w.certificate_request().pk),
        {
            "version": 1,
            "name_ar": "أحمد إبراهيم مصطفى",
            "name_en": "Ahmed Ibrahim",
            "specialisation": "تقانة المعلومات",
            "attempt_key": "matrix-certificate-change-0001",
        },
        format="json",
    ),
    ("certificate-request-refer-to-finance", "POST"): lambda w, a, c, _: c.post(
        _url("certificate-request-refer-to-finance", pk=w.certificate_request().pk),
        {"version": 1, "attempt_key": "matrix-certificate-refer-0001"},
        format="json",
    ),
    ("certificate-request-review-dues", "POST"): lambda w, a, c, _: c.post(
        _url("certificate-request-review-dues", pk=w.referred_request().pk),
        {"attempt_key": "matrix-certificate-dues-0001"},
        format="json",
    ),
    ("certificate-request-refer-to-academic", "POST"): lambda w, a, c, _: c.post(
        _url("certificate-request-refer-to-academic", pk=w.returned_request().pk),
        {"version": 1, "attempt_key": "matrix-certificate-academic-0001"},
        format="json",
    ),
    ("certificate-request-decide", "POST"): lambda w, a, c, _: c.post(
        _url("certificate-request-decide", pk=w.academic_request().pk),
        {"outcome": "eligible", "attempt_key": "matrix-certificate-decide-0001"},
        format="json",
    ),
    ("certificate-request-fee-permit", "POST"): lambda w, a, c, _: c.post(
        _url("certificate-request-fee-permit", pk=w.eligible_request().pk),
        {
            "term_id": w.first_term().pk,
            "expires_on": str(timezone.localdate() + timedelta(days=7)),
            "attempt_key": "matrix-certificate-fee-0001",
        },
        format="json",
    ),
    ("certificate-request-confirm-fee", "POST"): lambda w, a, c, _: c.post(
        _url("certificate-request-confirm-fee", pk=w.paid_fee_request().pk),
        {"attempt_key": "matrix-certificate-confirm-0001"},
        format="json",
    ),
    ("certificate-request-record-print", "POST"): lambda w, a, c, _: c.post(
        _url("certificate-request-record-print", pk=w.ready_request().pk),
        {"printed_on": str(timezone.localdate()), "attempt_key": "matrix-certificate-print-0001"},
        format="json",
    ),
    ("certificate-request-deliver", "POST"): lambda w, a, c, _: c.post(
        _url("certificate-request-deliver", pk=w.printed_request().pk),
        {
            "delivered_on": str(timezone.localdate()),
            "received_by": "أحمد إبراهيم",
            "attempt_key": "matrix-certificate-deliver-0001",
        },
        format="json",
    ),
    ("certificate-request-cancel", "POST"): lambda w, a, c, _: c.post(
        _url("certificate-request-cancel", pk=w.certificate_request().pk),
        {"reason": "طلب الطالب", "attempt_key": "matrix-certificate-cancel-0001"},
        format="json",
    ),
    ("expense-types", "GET"): lambda w, a, c, _: c.get(_url("expense-types")),
    ("expense-types", "POST"): lambda w, a, c, _: c.post(
        _url("expense-types"), {"name": "إيجار المبنى"}, format="json"
    ),
    ("expense-type", "PATCH"): lambda w, a, c, _: c.patch(
        _url("expense-type", pk=w.expense_type().pk), {"is_active": False}, format="json"
    ),
    ("expense-requests", "GET"): lambda w, a, c, _: c.get(_url("expense-requests")),
    ("expense-requests", "POST"): lambda w, a, c, _: c.post(
        _url("expense-requests"),
        {
            "type": w.expense_type().pk,
            "payee": "مكتبة الجامعة",
            "purpose": "أوراق امتحانات",
            "expense_date": timezone.localdate().isoformat(),
            "currency": "SDG",
            "amount": "25000.00",
            "attempt_key": "matrix-expense-request-0001",
        },
        format="json",
    ),
    ("expense-request", "GET"): lambda w, a, c, _: c.get(
        _url("expense-request", pk=w.expense_request().pk)
    ),
    ("expense-request", "PATCH"): lambda w, a, c, _: c.patch(
        _url("expense-request", pk=w.expense_request().pk),
        {
            "version": 1,
            "type": w.expense_type().pk,
            "payee": "شركة الصيانة",
            "purpose": "صيانة المكيفات والمولد",
            "expense_date": timezone.localdate().isoformat(),
            "currency": "SDG",
            "amount": "150000.00",
            "attempt_key": "matrix-expense-change-0001",
        },
        format="json",
    ),
    ("expense-request-approval", "POST"): lambda w, a, c, _: c.post(
        _url("expense-request-approval", pk=w.expense_request().pk),
        {
            "version": 1,
            "reference": "ع/٢٠٢٦/١٤",
            "approved_on": timezone.localdate().isoformat(),
            "attempt_key": "matrix-expense-approval-0001",
        },
        format="json",
    ),
    ("expense-request-decision", "POST"): lambda w, a, c, _: c.post(
        _url("expense-request-decision", pk=w.expense_request().pk),
        {"version": 1, "decision": "approved", "attempt_key": "matrix-expense-decision-0001"},
        format="json",
    ),
    ("expense-request-cancel", "POST"): lambda w, a, c, _: c.post(
        _url("expense-request-cancel", pk=w.expense_request().pk),
        {"reason": "أُلغيت الصيانة", "attempt_key": "matrix-expense-cancel-0001"},
        format="json",
    ),
    ("expense-request-pay", "POST"): lambda w, a, c, _: c.post(
        _url("expense-request-pay", pk=w.approved_request().pk),
        {"version": 1, "attempt_key": f"matrix-expense-pay-{w.cash_in_box().pk:04d}"},
        format="json",
    ),
    ("expense-vouchers", "GET"): lambda w, a, c, _: c.get(_url("expense-vouchers")),
    ("expense-voucher", "GET"): lambda w, a, c, _: c.get(
        _url("expense-voucher", pk=w.voucher().pk)
    ),
    ("bank-accounts", "GET"): lambda w, a, c, _: c.get(_url("bank-accounts")),
    ("bank-accounts", "POST"): lambda w, a, c, _: c.post(
        _url("bank-accounts"),
        {
            "bank_name": "بنك الخرطوم",
            "account_name": "حساب الرسوم",
            "account_no": "0011223344",
            "currency": "SDG",
            "opening_balance": "0.00",
            "opening_date": "2026-01-01",
            "attempt_key": "matrix-bank-account-0001",
        },
        format="json",
    ),
    ("deposits", "POST"): lambda w, a, c, _: c.post(
        _url("deposits"),
        {
            "bank_account_id": w.bank_account().pk,
            "currency": "SDG",
            "amount": "100.00",
            "reference": f"إشعار {w.cash_in_box().pk}",
            "attempt_key": "matrix-deposit-key-0001",
        },
        format="json",
    ),
    ("bank-statement", "GET"): lambda w, a, c, _: c.get(
        _url("bank-statement", pk=w.deposit().to_account_id)
    ),
    ("bank-reconciliations", "GET"): lambda w, a, c, _: c.get(
        _url("bank-reconciliations", pk=w.older_account().pk)
    ),
    ("bank-reconciliations", "POST"): lambda w, a, c, _: c.post(
        _url("bank-reconciliations", pk=w.older_account().pk),
        {
            "statement_date": (timezone.localdate() - timedelta(days=1)).isoformat(),
            "bank_balance": "0.00",
            "reference": "كشف للاختبار",
            "attempt_key": "matrix-reconcile-key-0001",
        },
        format="json",
    ),
    ("treasury-withdrawals", "GET"): lambda w, a, c, _: c.get(_url("treasury-withdrawals")),
    ("treasury-withdrawals", "POST"): lambda w, a, c, _: c.post(
        _url("treasury-withdrawals"),
        {
            # The deposit leaves 400 in the account to draw from.
            "bank_account_id": w.deposit().to_account_id,
            "amount": "100.00",
            "reference": "شيك 5501",
            "approval_reference": "ع/٢٠٢٦/٤٠",
            "attempt_key": "matrix-withdraw-key-0001",
        },
        format="json",
    ),
    ("treasury-withdrawal", "GET"): lambda w, a, c, _: c.get(
        _url("treasury-withdrawal", pk=w.withdrawal().pk)
    ),
    ("treasury-transfers", "GET"): lambda w, a, c, _: c.get(_url("treasury-transfers")),
    ("treasury-transfers", "POST"): lambda w, a, c, _: c.post(
        _url("treasury-transfers"),
        {
            # The deposit leaves 400 in the first account to move.
            "from_account_id": w.deposit().to_account_id,
            "to_account_id": w.second_account().pk,
            "amount": "100.00",
            "reference": "تحويل للاختبار",
            "attempt_key": "matrix-between-key-0001",
        },
        format="json",
    ),
    ("treasury-transfer", "GET"): lambda w, a, c, _: c.get(
        _url("treasury-transfer", pk=w.deposit().pk)
    ),
    ("exchange-rates", "POST"): lambda w, a, c, _: c.post(
        _url("exchange-rates"), {"currency": "USD", "rate": "2500"}, format="json"
    ),
    ("roles", "GET"): lambda w, a, c, _: c.get(_url("roles")),
    ("assignments", "GET"): lambda w, a, c, _: c.get(_url("assignments")),
    ("grant-requests", "GET"): lambda w, a, c, _: c.get(_url("grant-requests")),
    ("grant-requests", "POST"): _request_grant,
    ("direct-grants", "POST"): lambda w, a, c, _: c.post(
        _url("direct-grants"),
        {"target_user_id": w.staff.pk, "role": Role.REVIEWER.value, "reason": "للاختبار"},
        format="json",
    ),
    ("grant-request-approve", "POST"): lambda w, a, c, role: c.post(
        _url("grant-request-approve", pk=w.pending(role).pk)
    ),
    ("grant-request-reject", "POST"): lambda w, a, c, role: c.post(
        _url("grant-request-reject", pk=w.pending(role).pk), {"note": "للاختبار"}, format="json"
    ),
    ("grant-request-cancel", "POST"): lambda w, a, c, _: c.post(
        _url("grant-request-cancel", pk=w.pending(Role.REGISTRAR).pk)
    ),
    ("assignment-revoke", "POST"): _revoke,
    ("audit-registry", "GET"): lambda w, a, c, _: c.get(_url("audit-registry")),
    ("audit-finance", "GET"): lambda w, a, c, _: c.get(_url("audit-finance")),
    ("audit-access", "GET"): lambda w, a, c, _: c.get(_url("audit-access")),
    ("accounts", "GET"): lambda w, a, c, _: c.get(_url("accounts")),
    ("account", "GET"): lambda w, a, c, _: c.get(_url("account", pk=w.staff.pk)),
    ("accounts", "POST"): lambda w, a, c, _: c.post(
        _url("accounts"), {"email": "new@example.com", "full_name": "موظف جديد"}, format="json"
    ),
    ("account-password-setup", "POST"): lambda w, a, c, _: c.post(
        _url("account-password-setup", pk=w.staff.pk)
    ),
    ("account-deactivate", "POST"): lambda w, a, c, _: c.post(
        _url("account-deactivate", pk=w.staff.pk), {"reason": "للاختبار"}, format="json"
    ),
    ("account-activate", "POST"): _reactivate,
    ("account-reset-second-factor", "POST"): _reset_second_factor,
    ("import-template", "GET"): lambda w, a, c, _: c.get(_url("import-template")),
    ("import-batches", "GET"): lambda w, a, c, _: c.get(_url("import-batches")),
    ("import-batches", "POST"): lambda w, a, c, _: c.post(
        _url("import-batches"),
        {
            "file": SimpleUploadedFile("قالب.xlsx", import_template.build()),
            "reference": "سجلات للاختبار",
        },
        format="multipart",
    ),
    ("import-batch", "GET"): lambda w, a, c, _: c.get(_url("import-batch", pk=w.import_batch().pk)),
    ("import-batch-try", "POST"): lambda w, a, c, _: c.post(
        _url("import-batch-try", pk=w.import_batch().pk)
    ),
    ("import-batch-approve", "POST"): _approve_import,
    ("import-batch-post", "POST"): lambda w, a, c, _: c.post(
        _url("import-batch-post", pk=w.approved_import_batch().pk)
    ),
    ("roster-template", "GET"): lambda w, a, c, _: c.get(_url("roster-template")),
    ("rosters", "GET"): lambda w, a, c, _: c.get(_url("rosters")),
    ("rosters", "POST"): _upload_roster,
    ("roster-semester-corrections", "POST"): _semesters_file,
    ("roster", "GET"): lambda w, a, c, _: c.get(_url("roster", pk=w.roster().pk)),
    ("roster-post", "POST"): lambda w, a, c, _: c.post(_url("roster-post", pk=w.roster().pk)),
    ("import-batch-differences", "GET"): lambda w, a, c, _: c.get(
        _url("import-batch-differences", pk=w.import_batch().pk)
    ),
}

PROTECTED: tuple[Rule, ...] = tuple(rule for rule in RULES if rule.access != PUBLIC)


def _cases(*, actors: tuple[str, ...] = ()) -> list[Any]:
    """Each protected row, once per role it is about (or once when it is about none).

    With actors, each of those once more per kind of caller.
    """
    cases = []
    for rule in PROTECTED:
        for about in sorted(rule.about) or [""]:
            label = f"{rule.method} {rule.route}" + (f" [{about}]" if about else "")
            if not actors:
                cases.append(pytest.param(rule, about, id=label))
            for actor in actors:
                if (rule.route, rule.method) in REACH_TESTED_SEPARATELY and actor != ANONYMOUS:
                    continue
                cases.append(pytest.param(rule, about, actor, id=f"{label} as {actor}"))
    return cases


def _served_operations() -> set[tuple[str, str]]:
    served = set()
    for pattern in api_v1:
        view = pattern.callback.cls  # type: ignore[attr-defined]
        for method in ("get", "post", "put", "patch", "delete"):
            if hasattr(view, method):
                served.add((str(pattern.name), method.upper()))
    return served


def _view(route: str) -> Any:
    return next(p.callback.cls for p in api_v1 if p.name == route)  # type: ignore[attr-defined]


def _rows(response: Any) -> list[dict[str, Any]]:
    body = response.json()
    rows: list[dict[str, Any]] = body["results"] if isinstance(body, dict) else body
    return rows


# Nothing undeclared, nothing untested.


def test_every_served_operation_has_a_row_and_every_row_is_served() -> None:
    declared = {(rule.route, rule.method) for rule in RULES}

    assert declared == _served_operations()


def test_every_protected_row_has_a_request_to_try_it_with() -> None:
    assert {(rule.route, rule.method) for rule in PROTECTED} == set(CALLS)
    assert {(rule.route, rule.method) for rule in PROTECTED} >= REACH_TESTED_SEPARATELY


def test_a_row_about_roles_covers_every_role_exactly_once() -> None:
    by_operation: dict[tuple[str, str], list[str]] = {}
    for rule in RULES:
        if rule.about:
            by_operation.setdefault((rule.route, rule.method), []).extend(rule.about)

    assert by_operation
    for operation, covered in by_operation.items():
        assert sorted(covered) == sorted(Role.values), operation


def test_the_declaration_names_the_same_role_groups_as_the_models() -> None:
    assert set(PRIVILEGED_ROLES) == matrix.NEEDS_SECOND_FACTOR
    assert set(DEPARTMENT_SCOPED_ROLES) == matrix.WORKS_IN_OWN_DEPARTMENTS


# The gates set on the view classes.


@pytest.mark.parametrize("rule", RULES, ids=lambda rule: f"{rule.method} {rule.route}")
def test_only_rows_declared_public_skip_sign_in(rule: Rule) -> None:
    view = _view(rule.route)
    open_to_all = any(permission is AllowAny for permission in view.permission_classes)

    assert open_to_all == (rule.access == PUBLIC)


@pytest.mark.parametrize("rule", RULES, ids=lambda rule: f"{rule.method} {rule.route}")
def test_only_declared_rows_open_before_the_second_factor(rule: Rule) -> None:
    assert bool(getattr(_view(rule.route), "mfa_exempt", False)) == rule.before_second_factor


# Every row against every kind of user.


@pytest.mark.django_db
@pytest.mark.parametrize(("rule", "about", "actor_kind"), _cases(actors=ACTORS))
def test_each_endpoint_answers_each_role_as_declared(
    world: World, rule: Rule, about: str, actor_kind: str
) -> None:
    actor, client = world.actor(actor_kind)

    response = CALLS[(rule.route, rule.method)](world, actor, client, about)

    if actor_kind == ANONYMOUS:
        assert response.status_code == 401, response.content
        assert response.json()["code"] == "NOT_AUTHENTICATED"
    elif matrix.allowed(rule, None if actor_kind == NO_ROLE else actor_kind):
        assert 200 <= response.status_code < 300, response.content
    else:
        assert response.status_code == 403, response.content
        assert response.json()["code"] in PERMISSION_CODES


@pytest.mark.django_db
@pytest.mark.parametrize(("rule", "about"), _cases())
def test_an_administrator_without_a_second_factor_reaches_only_what_is_declared(
    world: World, rule: Rule, about: str
) -> None:
    actor, client = world.actor(Role.SYSTEM_ADMIN, second_factor=False)

    response = CALLS[(rule.route, rule.method)](world, actor, client, about)

    if rule.before_second_factor:
        assert 200 <= response.status_code < 300, response.content
    else:
        assert response.status_code == 403, response.content
        assert response.json()["code"] == "MFA_SETUP_REQUIRED"


# What each role sees and reaches.


@pytest.mark.django_db
@pytest.mark.parametrize("actor_kind", SIGNED_IN_ACTORS)
def test_departments_are_listed_and_reached_within_the_callers_own(
    world: World, actor_kind: str
) -> None:
    _, client = world.actor(actor_kind)
    if actor_kind == NO_ROLE:
        expected: list[str] = []
    elif actor_kind in matrix.WORKS_IN_OWN_DEPARTMENTS:
        expected = ["IT"]
    else:
        expected = ["BA", "IT"]

    listed = sorted(row["code"] for row in _rows(client.get(_url("departments"))))
    reached = {
        department.code: client.get(_url("department", pk=department.pk)).status_code
        for department in (world.it, world.business)
    }

    assert listed == expected
    assert reached == {
        "IT": 200 if "IT" in expected else 404,
        "BA": 200 if "BA" in expected else 404,
    }


def _others_roles(actor_kind: str) -> frozenset[str]:
    return matrix.SEES_RECORDS_OF.get(actor_kind, frozenset())


@pytest.mark.django_db
@pytest.mark.parametrize("actor_kind", SIGNED_IN_ACTORS)
def test_assignments_listed_are_the_callers_own_and_those_they_oversee(
    world: World, actor_kind: str
) -> None:
    actor, client = world.actor(actor_kind)
    for role in (Role.REGISTRAR, Role.ACCOUNTANT, Role.TREASURY_OPERATOR, Role.DEAN):
        world.holder_of(role)
    assert actor is not None
    expected = {
        assignment.pk
        for assignment in RoleAssignment.objects.all()
        if assignment.user_id == actor.pk or assignment.role in _others_roles(actor_kind)
    }

    listed = {row["id"] for row in _rows(client.get(_url("assignments")))}

    assert listed == expected


@pytest.mark.django_db
@pytest.mark.parametrize("actor_kind", SIGNED_IN_ACTORS)
def test_grant_requests_listed_are_the_callers_own_and_those_they_oversee(
    world: World, actor_kind: str
) -> None:
    actor, client = world.actor(actor_kind)
    assert actor is not None
    for role in (Role.REGISTRAR, Role.ACCOUNTANT, Role.TREASURY_OPERATOR, Role.DEAN):
        world.pending(role)
    about_the_caller = RoleGrantRequest.objects.create(
        target_user=actor, role=Role.REVIEWER, reason="للاختبار", requested_by=world.preparer
    )
    expected = {
        request.pk
        for request in RoleGrantRequest.objects.all()
        if request.pk == about_the_caller.pk or request.role in _others_roles(actor_kind)
    }

    listed = {row["id"] for row in _rows(client.get(_url("grant-requests")))}

    assert listed == expected


@pytest.mark.django_db
@pytest.mark.parametrize("actor_kind", SIGNED_IN_ACTORS)
def test_programs_and_their_tariffs_are_reached_within_the_callers_departments(
    world: World, actor_kind: str
) -> None:
    _, client = world.actor(actor_kind)
    inside, outside = world.program(world.it), world.program(world.business)
    if actor_kind == NO_ROLE:
        expected: list[int] = []
    elif actor_kind in matrix.WORKS_IN_OWN_DEPARTMENTS:
        expected = [inside.pk]
    else:
        expected = sorted([inside.pk, outside.pk])

    listed = sorted(row["id"] for row in _rows(client.get(_url("programs"))))
    reached = {
        (route, program.pk): client.get(_url(route, pk=program.pk)).status_code
        for route in ("program", "program-tariffs")
        for program in (inside, outside)
    }

    assert listed == expected
    assert reached == {
        (route, program.pk): 200 if program.pk in expected else 404
        for route in ("program", "program-tariffs")
        for program in (inside, outside)
    }


@pytest.mark.django_db
@pytest.mark.parametrize("actor_kind", sorted(matrix.READS_STUDENT_FILES))
def test_student_files_are_listed_and_reached_within_the_callers_departments(
    world: World, actor_kind: str
) -> None:
    _, client = world.actor(actor_kind)
    inside, outside = world.enrollment(world.it), world.enrollment(world.business)
    permits = {inside.pk: world.permit(world.it), outside.pk: world.permit(world.business)}
    own_only = actor_kind in matrix.WORKS_IN_OWN_DEPARTMENTS
    within = [inside] if own_only else [inside, outside]

    listed = sorted(row["id"] for row in _rows(client.get(_url("students"))))
    permits_listed = sorted(row["id"] for row in _rows(client.get(_url("permits"))))
    reached = {
        (route, enrollment.pk): client.get(_url(route, pk=pk)).status_code
        for enrollment in (inside, outside)
        for route, pk in (
            ("student", enrollment.student_id),
            ("enrollment-statement", enrollment.pk),
            ("permit", permits[enrollment.pk].pk),
        )
    }

    assert listed == sorted(enrollment.student_id for enrollment in within)
    assert permits_listed == sorted(permits[enrollment.pk].pk for enrollment in within)
    assert reached == {
        (route, enrollment.pk): 404 if own_only and enrollment is outside else 200
        for enrollment in (inside, outside)
        for route in ("student", "enrollment-statement", "permit")
    }


@pytest.mark.django_db
def test_a_registrar_cannot_change_a_file_outside_own_departments(world: World) -> None:
    _, client = world.actor(Role.REGISTRAR)
    outside = world.enrollment(world.business)

    contact = client.post(
        _url("student-contact", pk=outside.student_id),
        {"phone": "0999111222", "guardian_name": "عثمان الطيب", "guardian_phone": "0123456789"},
        format="json",
    )
    documents = client.post(
        _url("enrollment-docs-status", pk=outside.pk),
        {"complete": False, "note": "أصل الشهادة"},
        format="json",
    )

    registration = client.post(
        _url("enrollment-registrations", pk=outside.pk),
        {"term_id": world.first_term().pk, "semester_no": 1},
        format="json",
    )

    outside.refresh_from_db()
    assert (contact.status_code, contact.json()["code"]) == (409, "STUDENT_NOT_FOUND")
    assert (documents.status_code, documents.json()["code"]) == (409, "ENROLLMENT_NOT_FOUND")
    assert (registration.status_code, registration.json()["code"]) == (409, "ENROLLMENT_NOT_FOUND")
    assert (outside.student.phone, outside.docs_status) == ("0912345678", "complete")
    assert not outside.registrations.exists()


@pytest.mark.django_db
def test_a_registrar_cannot_issue_or_cancel_a_permit_outside_own_departments(
    world: World,
) -> None:
    _, client = world.actor(Role.REGISTRAR)
    outside, _ = world.owing(world.business)

    issued = client.post(
        _url("permits"),
        {
            "enrollment_id": outside.pk,
            "term_id": world.first_term().pk,
            "expires_on": "2099-12-31",
            "attempt_key": "matrix-attempt-key-0002",
        },
        format="json",
    )
    held = world.permit(world.business)
    cancelled = client.post(
        _url("permit-cancel", pk=held.pk), {"reason": "للاختبار"}, format="json"
    )

    held.refresh_from_db()
    assert (issued.status_code, issued.json()["code"]) == (409, "ENROLLMENT_NOT_FOUND")
    assert (cancelled.status_code, cancelled.json()["code"]) == (409, "PERMIT_NOT_FOUND")
    assert (Permit.objects.count(), held.status) == (1, "issued")


@pytest.mark.django_db
@pytest.mark.parametrize("actor_kind", sorted(matrix.COLLECTS))
def test_receipts_are_listed_and_reached_within_the_callers_departments(
    world: World, actor_kind: str
) -> None:
    _, client = world.actor(actor_kind)
    inside, outside = world.receipt(world.it), world.receipt(world.business)
    own_only = actor_kind in matrix.WORKS_IN_OWN_DEPARTMENTS

    listed = sorted(row["id"] for row in _rows(client.get(_url("receipts"))))
    reached = {
        receipt.pk: client.get(_url("receipt", pk=receipt.pk)).status_code
        for receipt in (inside, outside)
    }

    assert listed == sorted([inside.pk] if own_only else [inside.pk, outside.pk])
    assert reached == {inside.pk: 200, outside.pk: 404 if own_only else 200}


@pytest.mark.django_db
def test_an_accountant_cannot_collect_a_permit_outside_own_departments(world: World) -> None:
    _, client = world.actor(Role.ACCOUNTANT)
    held = world.permit(world.business)
    world.session()

    response = client.post(
        _url("receipts"),
        {
            "permit_id": held.pk,
            "parts": [{"method": "cash", "currency": held.currency_id, "amount": "50.00"}],
            "attempt_key": "matrix-attempt-key-0004",
        },
        format="json",
    )

    held.refresh_from_db()
    assert (response.status_code, response.json()["code"]) == (409, "PERMIT_NOT_FOUND")
    assert (held.status, Receipt.objects.count()) == ("issued", 0)
