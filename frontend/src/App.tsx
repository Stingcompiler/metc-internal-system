import { Navigate, Outlet, Route, Routes } from "react-router";

import { t } from "./i18n";
import { ConnectionNotice } from "./ui/ConnectionNotice";
import { UpdateNotice } from "./ui/UpdateNotice";
import { AccountDetailPage } from "./pages/AccountDetailPage";
import { AccountNewPage } from "./pages/AccountNewPage";
import { AccountsPage } from "./pages/AccountsPage";
import { CashClosePage } from "./pages/CashClosePage";
import { CashOpenPage } from "./pages/CashOpenPage";
import { CashSessionPage } from "./pages/CashSessionPage";
import { CertificateKindsPage } from "./pages/CertificateKindsPage";
import { BankStatementPage } from "./pages/BankStatementPage";
import { BankReconciliationPage } from "./pages/BankReconciliationPage";
import { BankWithdrawalPage } from "./pages/BankWithdrawalPage";
import { BankTransferPage } from "./pages/BankTransferPage";
import { DepositPage } from "./pages/DepositPage";
import { CollectPage } from "./pages/CollectPage";
import {
  CertificateRequestEditPage,
  CertificateRequestNewPage,
  CertificateRequestPage,
  CertificateRequestsPage,
} from "./pages/CertificateRequestPages";
import { ExpensesPage } from "./pages/ExpensesPage";
import {
  ExpenseRequestEditPage,
  ExpenseRequestNewPage,
  ExpenseRequestPage,
  ExpenseRequestsPage,
} from "./pages/ExpenseRequestPages";
import { ExpenseTypesPage } from "./pages/ExpenseTypesPage";
import { ExpenseVoucherPage, ExpenseVouchersPage } from "./pages/ExpenseVoucherPages";
import {
  FreezePage,
  GraduationPage,
  ReturnPage,
  TransferPage,
  UnfreezePage,
  UnsuspendPage,
  WithdrawalPage,
} from "./pages/DecisionPages";
import { EnrollmentDocsPage } from "./pages/EnrollmentDocsPage";
import { ExamineeMarkPage, ExamPermitPage } from "./pages/EnrollmentExaminee";
import { EnrollmentRegisterPage } from "./pages/EnrollmentRegisterPage";
import { GrantNewPage } from "./pages/GrantNewPage";
import { GrantsPage } from "./pages/GrantsPage";
import { HomePage } from "./pages/HomePage";
import { LoginPage } from "./pages/LoginPage";
import { PermitIssuePage } from "./pages/PermitIssuePage";
import { PermitPage } from "./pages/PermitPage";
import { PermitsPage } from "./pages/PermitsPage";
import { ProgramDetailPage } from "./pages/ProgramDetailPage";
import { ProgramNewPage } from "./pages/ProgramNewPage";
import { ProgramsPage } from "./pages/ProgramsPage";
import { DepartmentsPage } from "./pages/DepartmentsPage";
import { OfflinePage } from "./pages/OfflinePage";
import { PaperBooksPage } from "./pages/PaperBooksPage";
import { PaperReceiptNewPage } from "./pages/PaperReceiptNewPage";
import { PaperReceiptPage, PaperReceiptsPage } from "./pages/PaperReceiptPages";
import { ReceiptPage } from "./pages/ReceiptPage";
import { ReceiptsPage } from "./pages/ReceiptsPage";
import { ReceiptsReportPage } from "./pages/ReceiptsReport";
import { PastTermsCorrectionPage } from "./pages/PastTermsCorrectionPage";
import { RegistrationCorrectionPage } from "./pages/RegistrationCorrectionPage";
import { DelegationsPage } from "./pages/DelegationsPage";
import { DelegationDiscountsPage, ReportsPage } from "./pages/ReportsPage";
import { RosterPage, RostersPage } from "./pages/RosterPages";
import { ChangesBehindPage } from "./pages/StatusChangesReport";
import { CollectedBehindPage } from "./pages/CollectionReport";
import { CreditsBehindPage } from "./pages/CreditsReport";
import { BudgetVouchersPage } from "./pages/BudgetReport";
import { ArrearsBehindPage } from "./pages/ArrearsReport";
import { ClearanceFeesPage, ClearanceReviewsPage } from "./pages/ClearanceReport";
import { AdvancePaidPage, InstalmentPermitsPage } from "./pages/InstalmentsReport";
import { TransfersBehindPage } from "./pages/TransfersReport";
import { GraduatesBehindPage } from "./pages/GraduatesReport";
import { ExcludedBehindPage, PermitsBehindPage } from "./pages/PermitsReport";
import { StudentRegistrationsPage } from "./pages/StudentCountsReport";
import { SecurityPage } from "./pages/SecurityPage";
import { SetPasswordPage } from "./pages/SetPasswordPage";
import { StudentContactPage } from "./pages/StudentContactPage";
import { StudentCompletionPage } from "./pages/StudentCompletionPage";
import { StudentCorrectionPage } from "./pages/StudentCorrectionPage";
import { PriorPaymentNewPage, PriorPaymentsPage } from "./pages/PriorPaymentPages";
import { TuitionCorrectionPage } from "./pages/TuitionCorrectionPage";
import { OldStudentPage, StudentNewPage } from "./pages/StudentNewPage";
import { SemesterCorrectionsPage } from "./pages/SemesterCorrectionsPage";
import { StudentPage } from "./pages/StudentPage";
import { SpecialCasesPage } from "./pages/SpecialCasesPage";
import { StudentsPage } from "./pages/StudentsPage";
import { StudentsPrintPage } from "./pages/StudentsPrintPage";
import { TermDatesPage } from "./pages/TermDatesPage";
import { BankNewPage, BanksPage } from "./pages/BankPages";
import { RatesPage } from "./pages/RatesPage";
import { TreasuryPage } from "./pages/TreasuryPage";
import { YearClosePage } from "./pages/YearClosePage";
import { YearDetailPage } from "./pages/YearDetailPage";
import { YearCertificateFeePage, YearExamFeePage, YearFeePage } from "./pages/YearFeePage";
import { YearNewPage } from "./pages/YearNewPage";
import { YearNotStudiedPage } from "./pages/YearNotStudiedPage";
import { ImportBatchPage, ImportsPage } from "./pages/ImportPages";
import { PermitBatchesPage, PermitBatchPage } from "./pages/PermitBatchPages";
import { AUDIT_PERMISSIONS, AuditPage } from "./pages/AuditPage";
import { YearBetweenPage } from "./pages/YearBetweenPage";
import { YearPromotionPage } from "./pages/YearPromotionPage";
import { YearWithdrawalFeePage } from "./pages/YearWithdrawalFeePage";
import { YearsPage } from "./pages/YearsPage";
import { useSession } from "./session/SessionProvider";
import { AppShell } from "./ui/AppShell";
import { IdleLock } from "./ui/IdleLock";
import { LockScreen } from "./ui/LockScreen";
import { Require } from "./ui/Require";

export function App() {
  const { session } = useSession();

  if (session.status === "loading") {
    return (
      <div className="grid min-h-screen place-items-center bg-canvas text-muted" role="status">
        {t("session.loading")}
      </div>
    );
  }

  if (session.status === "offline") {
    return (
      <>
        <UpdateNotice />
        <OfflinePage lastSync={session.lastSync} locked={session.locked} />
      </>
    );
  }

  if (session.status === "locked") {
    return (
      <>
        <UpdateNotice />
        <LockScreen lock={session.lock} />
      </>
    );
  }

  const signedIn = session.status === "signed-in";
  const locked = signedIn ? session.locked : null;
  return (
    <>
      {locked && <LockScreen lock={locked} />}
      {signedIn && !locked && <IdleLock minutes={session.idleLockMinutes} />}
      {/* Locked, the page stays as it was, unseen and out of reach, until it opens again. */}
      <div hidden={Boolean(locked)} inert={Boolean(locked)}>
      <UpdateNotice />
      <ConnectionNotice />
      <Routes>
      <Route path="/login" element={signedIn ? <Navigate to="/" replace /> : <LoginPage />} />
      <Route path="/set-password" element={<SetPasswordPage />} />
      <Route element={signedIn ? <AppShell /> : <Navigate to="/login" replace />}>
        <Route path="/" element={<HomePage />} />
        <Route path="/security" element={<SecurityPage />} />
        <Route
          path="/reports"
          element={
            <Require anyOf={["students.read", "certificates.decide", "treasury.read"]}>
              <ReportsPage />
            </Require>
          }
        />
        <Route
          path="/delegations"
          element={
            <Require anyOf={["discounts.delegate"]}>
              <DelegationsPage />
            </Require>
          }
        />
        <Route
          path="/reports/students/registrations"
          element={
            <Require anyOf={["reports.registry"]}>
              <StudentRegistrationsPage />
            </Require>
          }
        />
        <Route
          path="/reports/status-changes/decisions"
          element={
            <Require anyOf={["reports.registry"]}>
              <ChangesBehindPage />
            </Require>
          }
        />
        <Route
          path="/reports/permits/list"
          element={
            <Require anyOf={["reports.registry"]}>
              <PermitsBehindPage />
            </Require>
          }
        />
        <Route
          path="/reports/permits/excluded"
          element={
            <Require anyOf={["reports.registry"]}>
              <ExcludedBehindPage />
            </Require>
          }
        />
        <Route
          path="/reports/graduates/list"
          element={
            <Require anyOf={["reports.registry"]}>
              <GraduatesBehindPage />
            </Require>
          }
        />
        <Route
          path="/reports/receipts"
          element={
            <Require anyOf={["payments.collect"]}>
              <ReceiptsReportPage />
            </Require>
          }
        />
        <Route
          path="/reports/collection/receipts"
          element={
            <Require anyOf={["payments.collect"]}>
              <CollectedBehindPage />
            </Require>
          }
        />
        <Route
          path="/reports/budget/vouchers"
          element={
            <Require anyOf={["reports.budget"]}>
              <BudgetVouchersPage />
            </Require>
          }
        />
        <Route
          path="/reports/clearance/reviews"
          element={
            <Require anyOf={["payments.collect"]}>
              <ClearanceReviewsPage />
            </Require>
          }
        />
        <Route
          path="/reports/clearance/fees"
          element={
            <Require anyOf={["payments.collect"]}>
              <ClearanceFeesPage />
            </Require>
          }
        />
        <Route
          path="/reports/transfers/list"
          element={
            <Require anyOf={["treasury.read"]}>
              <TransfersBehindPage />
            </Require>
          }
        />
        <Route
          path="/reports/instalments/permits"
          element={
            <Require anyOf={["payments.collect"]}>
              <InstalmentPermitsPage />
            </Require>
          }
        />
        <Route
          path="/reports/instalments/advance"
          element={
            <Require anyOf={["payments.collect"]}>
              <AdvancePaidPage />
            </Require>
          }
        />
        <Route
          path="/reports/arrears/students"
          element={
            <Require anyOf={["payments.collect"]}>
              <ArrearsBehindPage />
            </Require>
          }
        />
        <Route
          path="/reports/credits/students"
          element={
            <Require anyOf={["payments.collect"]}>
              <CreditsBehindPage />
            </Require>
          }
        />
        <Route
          path="/reports/delegations/:id"
          element={
            <Require anyOf={["discounts.delegate", "students.write"]}>
              <DelegationDiscountsPage />
            </Require>
          }
        />
        <Route
          path="/certificates"
          element={
            <Require anyOf={["students.read", "certificates.decide"]}>
              <CertificateRequestsPage />
            </Require>
          }
        />
        <Route
          path="/certificates/new"
          element={
            <Require anyOf={["students.write"]}>
              <CertificateRequestNewPage />
            </Require>
          }
        />
        <Route
          path="/certificates/:id"
          element={
            <Require anyOf={["students.read", "certificates.decide"]}>
              <CertificateRequestPage />
            </Require>
          }
        />
        <Route
          path="/certificates/:id/edit"
          element={
            <Require anyOf={["students.write"]}>
              <CertificateRequestEditPage />
            </Require>
          }
        />
        <Route
          path="/audit"
          element={
            <Require anyOf={AUDIT_PERMISSIONS}>
              <AuditPage />
            </Require>
          }
        />
        <Route
          path="/accounts"
          element={
            <Require anyOf={["accounts.browse"]}>
              <AccountsPage />
            </Require>
          }
        />
        <Route
          path="/accounts/new"
          element={
            <Require anyOf={["accounts.manage"]}>
              <AccountNewPage />
            </Require>
          }
        />
        <Route
          path="/accounts/:id"
          element={
            <Require anyOf={["accounts.browse"]}>
              <AccountDetailPage />
            </Require>
          }
        />
        <Route
          path="/grants"
          element={
            <Require anyOf={["grants.request", "grants.decide"]}>
              <GrantsPage />
            </Require>
          }
        />
        <Route
          path="/grants/new"
          element={
            <Require anyOf={["grants.request"]}>
              <GrantNewPage />
            </Require>
          }
        />
        <Route
          path="/special-cases"
          element={
            <Require anyOf={["students.write"]}>
              <SpecialCasesPage />
            </Require>
          }
        />
        <Route
          path="/students"
          element={
            <Require anyOf={["students.read"]}>
              <StudentsPage />
            </Require>
          }
        />
        <Route
          path="/students/print"
          element={
            <Require anyOf={["students.read"]}>
              <StudentsPrintPage />
            </Require>
          }
        />
        <Route
          element={
            <Require anyOf={["students.write"]}>
              <Outlet />
            </Require>
          }
        >
          <Route path="/students/new" element={<StudentNewPage />} />
          <Route path="/students/old/new" element={<OldStudentPage />} />
          <Route path="/students/:id/contact" element={<StudentContactPage />} />
          <Route path="/students/:id/correction" element={<StudentCorrectionPage />} />
          <Route path="/students/:id/completion" element={<StudentCompletionPage />} />
          <Route
            path="/students/:id/enrollments/:enrollmentId/docs"
            element={<EnrollmentDocsPage />}
          />
          <Route
            path="/students/:id/enrollments/:enrollmentId/register"
            element={<EnrollmentRegisterPage />}
          />
          <Route
            path="/students/:id/enrollments/:enrollmentId/prior-payment"
            element={<PriorPaymentNewPage />}
          />
          <Route
            path="/students/:id/enrollments/:enrollmentId/tuition"
            element={<TuitionCorrectionPage />}
          />
          <Route
            path="/students/:id/enrollments/:enrollmentId/past-terms"
            element={<PastTermsCorrectionPage />}
          />
          <Route
            path="/students/:id/enrollments/:enrollmentId/registration-correction"
            element={<RegistrationCorrectionPage />}
          />
          <Route
            path="/students/:id/enrollments/:enrollmentId/permit"
            element={<PermitIssuePage />}
          />
          <Route
            path="/students/:id/enrollments/:enrollmentId/withdrawal"
            element={<WithdrawalPage />}
          />
          <Route
            path="/students/:id/enrollments/:enrollmentId/freeze"
            element={<FreezePage />}
          />
          <Route
            path="/students/:id/enrollments/:enrollmentId/unfreeze"
            element={<UnfreezePage />}
          />
          <Route
            path="/students/:id/enrollments/:enrollmentId/return"
            element={<ReturnPage />}
          />
          <Route
            path="/students/:id/enrollments/:enrollmentId/graduate"
            element={<GraduationPage />}
          />
          <Route
            path="/students/:id/enrollments/:enrollmentId/transfer"
            element={<TransferPage />}
          />
          <Route
            path="/students/:id/enrollments/:enrollmentId/unsuspend"
            element={<UnsuspendPage />}
          />
          <Route
            path="/students/:id/enrollments/:enrollmentId/examinee"
            element={<ExamineeMarkPage />}
          />
          <Route
            path="/students/:id/enrollments/:enrollmentId/exam-permit"
            element={<ExamPermitPage />}
          />
        </Route>
        <Route
          path="/students/:id"
          element={
            <Require anyOf={["students.read"]}>
              <StudentPage />
            </Require>
          }
        />
        <Route
          element={
            <Require anyOf={["students.read"]}>
              <Outlet />
            </Require>
          }
        >
          <Route path="/permits" element={<PermitsPage />} />
          <Route path="/permits/:id" element={<PermitPage />} />
        </Route>
        <Route
          element={
            <Require anyOf={["treasury.read"]}>
              <Outlet />
            </Require>
          }
        >
          <Route path="/treasury" element={<TreasuryPage />} />
          <Route path="/treasury/sessions/:id" element={<CashSessionPage />} />
          <Route path="/treasury/paper-books" element={<PaperBooksPage />} />
          <Route path="/treasury/rates" element={<RatesPage />} />
          <Route path="/treasury/banks" element={<BanksPage />} />
          <Route path="/treasury/banks/:id/statement" element={<BankStatementPage />} />
          <Route path="/treasury/banks/:id/reconciliations" element={<BankReconciliationPage />} />
        </Route>
        <Route
          element={
            <Require anyOf={["treasury.keep"]}>
              <Outlet />
            </Require>
          }
        >
          <Route path="/treasury/open" element={<CashOpenPage />} />
          <Route path="/treasury/sessions/:id/close" element={<CashClosePage />} />
          <Route path="/treasury/deposits/new" element={<DepositPage />} />
          <Route path="/treasury/withdrawals/new" element={<BankWithdrawalPage />} />
          <Route path="/treasury/transfers/new" element={<BankTransferPage />} />
        </Route>
        <Route
          element={
            <Require anyOf={["banks.open"]}>
              <Outlet />
            </Require>
          }
        >
          <Route path="/treasury/banks/new" element={<BankNewPage />} />
        </Route>
        <Route
          element={
            <Require anyOf={["payments.collect"]}>
              <Outlet />
            </Require>
          }
        >
          <Route path="/permits/:id/collect" element={<CollectPage />} />
          <Route path="/receipts" element={<ReceiptsPage />} />
          <Route path="/receipts/:id" element={<ReceiptPage />} />
          <Route path="/receipts/paper" element={<PaperReceiptsPage />} />
          <Route path="/receipts/paper/new" element={<PaperReceiptNewPage />} />
          <Route path="/receipts/paper/:id" element={<PaperReceiptPage />} />
        </Route>
        <Route
          element={
            <Require anyOf={["payments.prior"]}>
              <Outlet />
            </Require>
          }
        >
          <Route path="/receipts/prior" element={<PriorPaymentsPage />} />
        </Route>
        <Route
          element={
            <Require anyOf={["expenses.spend", "expenses.decide"]}>
              <Outlet />
            </Require>
          }
        >
          <Route path="/expenses" element={<ExpensesPage />} />
          <Route path="/expenses/requests" element={<ExpenseRequestsPage />} />
          <Route path="/expenses/requests/:id" element={<ExpenseRequestPage />} />
          <Route path="/expenses/vouchers" element={<ExpenseVouchersPage />} />
          <Route path="/expenses/vouchers/:id" element={<ExpenseVoucherPage />} />
        </Route>
        <Route
          element={
            <Require anyOf={["expenses.spend"]}>
              <Outlet />
            </Require>
          }
        >
          <Route path="/expenses/types" element={<ExpenseTypesPage />} />
          <Route path="/expenses/requests/new" element={<ExpenseRequestNewPage />} />
          <Route path="/expenses/requests/:id/edit" element={<ExpenseRequestEditPage />} />
        </Route>
        <Route
          element={
            <Require anyOf={["college.manage"]}>
              <Outlet />
            </Require>
          }
        >
          <Route path="/college" element={<YearsPage />} />
          <Route path="/college/years/new" element={<YearNewPage />} />
          <Route path="/college/years/not-studied" element={<YearNotStudiedPage />} />
          <Route path="/college/years/:id" element={<YearDetailPage />} />
          <Route path="/college/years/:id/fee" element={<YearFeePage />} />
          <Route path="/college/years/:id/exam-fee" element={<YearExamFeePage />} />
          <Route
            path="/college/years/:id/certificate-fee/:kind"
            element={<YearCertificateFeePage />}
          />
          <Route
            path="/college/years/:id/withdrawal-fee"
            element={<YearWithdrawalFeePage />}
          />
          <Route path="/college/years/:id/terms/:half" element={<TermDatesPage />} />
          <Route path="/college/years/:id/promotion" element={<YearPromotionPage />} />
          <Route path="/college/years/:id/promotion-between" element={<YearBetweenPage />} />
          <Route path="/college/years/:id/close" element={<YearClosePage />} />
          <Route path="/college/years/:id/permit-batches" element={<PermitBatchesPage />} />
          <Route
            path="/college/years/:id/permit-batches/:batchId"
            element={<PermitBatchPage />}
          />
          <Route path="/college/certificate-kinds" element={<CertificateKindsPage />} />
          <Route path="/college/departments" element={<DepartmentsPage />} />
          <Route path="/college/programs" element={<ProgramsPage />} />
          <Route path="/college/programs/new" element={<ProgramNewPage />} />
          <Route path="/college/programs/:id" element={<ProgramDetailPage />} />
        </Route>
        <Route
          element={
            <Require anyOf={["students.write"]}>
              <Outlet />
            </Require>
          }
        >
          <Route path="/rosters" element={<RostersPage />} />
          <Route path="/rosters/semester-corrections" element={<SemesterCorrectionsPage />} />
          <Route path="/rosters/:id" element={<RosterPage />} />
        </Route>
        <Route
          element={
            <Require anyOf={["imports.read"]}>
              <Outlet />
            </Require>
          }
        >
          <Route path="/imports" element={<ImportsPage />} />
          <Route path="/imports/:id" element={<ImportBatchPage />} />
        </Route>
      </Route>
      <Route path="*" element={<Navigate to="/" replace />} />
      </Routes>
      </div>
    </>
  );
}
