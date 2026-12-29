from django.urls import include, path

from apps.access import accounts_api, audit_api
from apps.access import api as access_api
from apps.certificates import api as certificates_api
from apps.college import api as college_api
from apps.expenses import api as expenses_api
from apps.fees import api as fees_api
from apps.identity import api as identity_api
from apps.imports import api as imports_api
from apps.payments import api as payments_api
from apps.permits import api as permits_api
from apps.reports import api as reports_api
from apps.rosters import api as rosters_api
from apps.students import api as students_api
from apps.treasury import api as treasury_api
from config.health import health

api_v1 = [
    path("health/", health, name="health"),
    path("auth/login/", identity_api.LoginView.as_view(), name="auth-login"),
    path("auth/refresh/", identity_api.RefreshView.as_view(), name="auth-refresh"),
    path("auth/logout/", identity_api.LogoutView.as_view(), name="auth-logout"),
    path("auth/lock/", identity_api.LockView.as_view(), name="auth-lock"),
    path("auth/unlock/", identity_api.UnlockView.as_view(), name="auth-unlock"),
    path("auth/pin/", identity_api.PinView.as_view(), name="auth-pin"),
    path("auth/pin/remove/", identity_api.PinRemoveView.as_view(), name="auth-pin-remove"),
    path("auth/devices/", identity_api.TrustedDeviceListView.as_view(), name="auth-devices"),
    path(
        "auth/devices/<uuid:pk>/revoke/",
        identity_api.TrustedDeviceRevokeView.as_view(),
        name="auth-device-revoke",
    ),
    path(
        "identity/session-policy/", accounts_api.SessionPolicyView.as_view(), name="session-policy"
    ),
    path("auth/me/", access_api.MeView.as_view(), name="auth-me"),
    path("auth/me/theme/", identity_api.ThemeView.as_view(), name="auth-theme"),
    path("auth/mfa/setup/", identity_api.MfaSetupView.as_view(), name="auth-mfa-setup"),
    path("auth/mfa/confirm/", identity_api.MfaConfirmView.as_view(), name="auth-mfa-confirm"),
    path("auth/set-password/", accounts_api.SetPasswordView.as_view(), name="auth-set-password"),
    path(
        "auth/change-password/",
        accounts_api.ChangePasswordView.as_view(),
        name="auth-change-password",
    ),
    path("audit/registry/", audit_api.RegistryAuditView.as_view(), name="audit-registry"),
    path("audit/finance/", audit_api.FinanceAuditView.as_view(), name="audit-finance"),
    path("audit/access/", audit_api.AccessAuditView.as_view(), name="audit-access"),
    path("identity/users/", accounts_api.AccountListCreateView.as_view(), name="accounts"),
    path("identity/users/<int:pk>/", accounts_api.AccountDetailView.as_view(), name="account"),
    path(
        "identity/users/<int:pk>/deactivate/",
        accounts_api.AccountDeactivateView.as_view(),
        name="account-deactivate",
    ),
    path(
        "identity/users/<int:pk>/activate/",
        accounts_api.AccountActivateView.as_view(),
        name="account-activate",
    ),
    path(
        "identity/users/<int:pk>/password-setup/",
        accounts_api.AccountPasswordSetupView.as_view(),
        name="account-password-setup",
    ),
    path(
        "identity/users/<int:pk>/reset-second-factor/",
        accounts_api.AccountResetSecondFactorView.as_view(),
        name="account-reset-second-factor",
    ),
    path("college/departments/", college_api.DepartmentListAddView.as_view(), name="departments"),
    path(
        "college/departments/directory/",
        college_api.DepartmentDirectoryView.as_view(),
        name="department-directory",
    ),
    path(
        "college/departments/<int:pk>/",
        college_api.DepartmentDetailChangeView.as_view(),
        name="department",
    ),
    path("college/programs/", college_api.ProgramListCreateView.as_view(), name="programs"),
    path("college/programs/<int:pk>/", college_api.ProgramDetailView.as_view(), name="program"),
    path(
        "college/programs/<int:pk>/tariffs/",
        college_api.ProgramTariffView.as_view(),
        name="program-tariffs",
    ),
    path("college/years/", college_api.YearListCreateView.as_view(), name="years"),
    path(
        "college/years/not-studied/",
        college_api.YearNotStudiedView.as_view(),
        name="years-not-studied",
    ),
    path(
        "college/years/<int:pk>/registration-fee/",
        college_api.YearRegistrationFeeView.as_view(),
        name="year-registration-fee",
    ),
    path(
        "college/years/<int:pk>/withdrawal-fee/",
        college_api.YearWithdrawalFeeView.as_view(),
        name="year-withdrawal-fee",
    ),
    path(
        "college/years/<int:pk>/exam-fee/",
        college_api.YearExamFeeView.as_view(),
        name="year-exam-fee",
    ),
    path(
        "college/years/<int:pk>/promotion/",
        fees_api.YearPromotionView.as_view(),
        name="year-promotion",
    ),
    path(
        "college/years/<int:pk>/promotion-between/",
        fees_api.YearPromotionBetweenView.as_view(),
        name="year-promotion-between",
    ),
    path(
        "college/years/<int:pk>/close/",
        permits_api.YearCloseView.as_view(),
        name="year-close",
    ),
    path(
        "college/years/<int:pk>/certificate-fee/",
        college_api.YearCertificateFeeView.as_view(),
        name="year-certificate-fee",
    ),
    path(
        "college/certificate-kinds/",
        college_api.CertificateKindListCreateView.as_view(),
        name="certificate-kinds",
    ),
    path(
        "college/certificate-kinds/<int:pk>/",
        college_api.CertificateKindDetailView.as_view(),
        name="certificate-kind",
    ),
    path("college/terms/<int:pk>/dates/", college_api.TermDatesView.as_view(), name="term-dates"),
    path("treasury/currencies/", treasury_api.CurrencyListView.as_view(), name="currencies"),
    path("treasury/sessions/", treasury_api.SessionListCreateView.as_view(), name="cash-sessions"),
    path(
        "treasury/sessions/<int:pk>/",
        treasury_api.SessionDetailView.as_view(),
        name="cash-session",
    ),
    path(
        "treasury/sessions/<int:pk>/close/",
        treasury_api.SessionCloseView.as_view(),
        name="cash-session-close",
    ),
    path("treasury/movements/", treasury_api.MovementListView.as_view(), name="money-movements"),
    path("treasury/rates/", treasury_api.RateBoardView.as_view(), name="exchange-rates"),
    path("treasury/banks/", treasury_api.BankAccountListCreateView.as_view(), name="bank-accounts"),
    path(
        "treasury/banks/<int:pk>/statement/",
        treasury_api.BankStatementView.as_view(),
        name="bank-statement",
    ),
    path(
        "treasury/banks/<int:pk>/reconciliations/",
        treasury_api.ReconciliationListCreateView.as_view(),
        name="bank-reconciliations",
    ),
    path("treasury/deposits/", treasury_api.DepositView.as_view(), name="deposits"),
    path("treasury/transfers/", treasury_api.TransferListView.as_view(), name="treasury-transfers"),
    path(
        "treasury/transfers/<int:pk>/",
        treasury_api.TransferDetailView.as_view(),
        name="treasury-transfer",
    ),
    path(
        "treasury/withdrawals/",
        treasury_api.WithdrawalListView.as_view(),
        name="treasury-withdrawals",
    ),
    path(
        "treasury/withdrawals/<int:pk>/",
        treasury_api.WithdrawalDetailView.as_view(),
        name="treasury-withdrawal",
    ),
    path(
        "students/certificate-types/",
        students_api.CertificateTypeListView.as_view(),
        name="certificate-types",
    ),
    path("students/", fees_api.StudentAdmissionView.as_view(), name="students"),
    path("students/old/", fees_api.OldStudentFileView.as_view(), name="student-old"),
    path("students/<int:pk>/", students_api.StudentDetailView.as_view(), name="student"),
    path(
        "students/<int:pk>/contact/",
        students_api.StudentContactView.as_view(),
        name="student-contact",
    ),
    path(
        "students/<int:pk>/correction/",
        students_api.StudentCorrectionView.as_view(),
        name="student-correction",
    ),
    path(
        "students/<int:pk>/completion/",
        students_api.StudentCompletionView.as_view(),
        name="student-completion",
    ),
    path(
        "students/enrollments/<int:pk>/docs-status/",
        students_api.EnrollmentDocsView.as_view(),
        name="enrollment-docs-status",
    ),
    path(
        "students/enrollments/<int:pk>/registrations/",
        fees_api.EnrollmentRegistrationView.as_view(),
        name="enrollment-registrations",
    ),
    path(
        "students/enrollments/<int:pk>/decisions/",
        permits_api.EnrollmentDecisionsView.as_view(),
        name="enrollment-decisions",
    ),
    path(
        "students/enrollments/<int:pk>/withdrawal/",
        permits_api.EnrollmentWithdrawalView.as_view(),
        name="enrollment-withdrawal",
    ),
    path(
        "students/enrollments/<int:pk>/return/",
        permits_api.EnrollmentReturnView.as_view(),
        name="enrollment-return",
    ),
    path(
        "students/enrollments/<int:pk>/freeze/",
        permits_api.EnrollmentFreezeView.as_view(),
        name="enrollment-freeze",
    ),
    path(
        "students/enrollments/<int:pk>/unfreeze/",
        permits_api.EnrollmentUnfreezeView.as_view(),
        name="enrollment-unfreeze",
    ),
    path(
        "students/enrollments/<int:pk>/unsuspend/",
        permits_api.EnrollmentUnsuspendView.as_view(),
        name="enrollment-unsuspend",
    ),
    path(
        "students/enrollments/<int:pk>/graduate/",
        permits_api.EnrollmentGraduateView.as_view(),
        name="enrollment-graduate",
    ),
    path(
        "students/enrollments/<int:pk>/external-examinee/",
        students_api.EnrollmentExamineeView.as_view(),
        name="enrollment-external-examinee",
    ),
    path(
        "students/external-examinees/<int:pk>/end/",
        students_api.ExamineeEndView.as_view(),
        name="external-examinee-end",
    ),
    path(
        "students/enrollments/<int:pk>/tuition/",
        students_api.TuitionCorrectView.as_view(),
        name="enrollment-tuition-correct",
    ),
    path(
        "students/enrollments/<int:pk>/past-terms/correct/",
        students_api.PastTermsCorrectView.as_view(),
        name="enrollment-past-terms-correct",
    ),
    path(
        "students/registrations/<int:pk>/correct/",
        students_api.RegistrationCorrectView.as_view(),
        name="registration-correct",
    ),
    path(
        "students/decisions/<int:pk>/cancel/",
        permits_api.DecisionCancelView.as_view(),
        name="decision-cancel",
    ),
    path("fees/owed/", fees_api.OwedByManyView.as_view(), name="enrollments-owed"),
    path("fees/students/", fees_api.StudentsByOwedView.as_view(), name="students-by-owed"),
    path("fees/students/export/", fees_api.StudentsExportView.as_view(), name="students-export"),
    path("fees/students/print/", fees_api.StudentsPrintView.as_view(), name="students-print"),
    path(
        "fees/students/owed-total/",
        fees_api.StudentsOwedTotalView.as_view(),
        name="students-owed-total",
    ),
    path(
        "fees/enrollments/<int:pk>/statement/",
        fees_api.EnrollmentStatementView.as_view(),
        name="enrollment-statement",
    ),
    path("permits/", permits_api.PermitListCreateView.as_view(), name="permits"),
    path("permits/exam/", permits_api.ExamPermitView.as_view(), name="permit-exam"),
    path(
        "permits/settlement/",
        permits_api.SettlementPermitView.as_view(),
        name="permit-settlement",
    ),
    path("permits/credit/", permits_api.SpendCreditView.as_view(), name="permit-credit"),
    path("permits/batches/", permits_api.PermitBatchListView.as_view(), name="permit-batches"),
    path(
        "permits/batches/preview/",
        permits_api.PermitBatchPreviewView.as_view(),
        name="permit-batch-preview",
    ),
    path(
        "permits/batches/<int:pk>/",
        permits_api.PermitBatchDetailView.as_view(),
        name="permit-batch",
    ),
    path(
        "permits/batches/<int:pk>/resume/",
        permits_api.PermitBatchResumeView.as_view(),
        name="permit-batch-resume",
    ),
    path("permits/<int:pk>/", permits_api.PermitDetailView.as_view(), name="permit"),
    path("permits/<int:pk>/cancel/", permits_api.PermitCancelView.as_view(), name="permit-cancel"),
    path(
        "permits/<int:pk>/replace/", permits_api.PermitReplaceView.as_view(), name="permit-replace"
    ),
    path(
        "payments/permits/<int:pk>/quote/",
        payments_api.PermitQuoteView.as_view(),
        name="permit-quote",
    ),
    path("payments/receipts/", payments_api.ReceiptListCreateView.as_view(), name="receipts"),
    path("payments/receipts/<int:pk>/", payments_api.ReceiptDetailView.as_view(), name="receipt"),
    path(
        "payments/emergency-receipts/",
        payments_api.EmergencyReceiptListCreateView.as_view(),
        name="emergency-receipts",
    ),
    path(
        "payments/emergency-receipts/<int:pk>/",
        payments_api.EmergencyReceiptDetailView.as_view(),
        name="emergency-receipt",
    ),
    path(
        "payments/emergency-receipts/<int:pk>/decision/",
        payments_api.EmergencyReceiptDecisionView.as_view(),
        name="emergency-receipt-decision",
    ),
    path(
        "payments/paper-books/",
        payments_api.PaperBookListCreateView.as_view(),
        name="paper-books",
    ),
    path(
        "payments/paper-books/holders/",
        payments_api.PaperBookHoldersView.as_view(),
        name="paper-book-holders",
    ),
    path(
        "payments/paper-books/voids/",
        payments_api.PaperVoidView.as_view(),
        name="paper-book-voids",
    ),
    path(
        "payments/paper-books/<int:pk>/match/",
        payments_api.PaperBookMatchView.as_view(),
        name="paper-book-match",
    ),
    path(
        "payments/prior-payments/",
        payments_api.PriorPaymentListCreateView.as_view(),
        name="prior-payments",
    ),
    path(
        "payments/prior-payments/<int:pk>/approval/",
        payments_api.PriorPaymentApprovalView.as_view(),
        name="prior-payment-approval",
    ),
    path(
        "payments/prior-payments/<int:pk>/rejection/",
        payments_api.PriorPaymentRejectionView.as_view(),
        name="prior-payment-rejection",
    ),
    path("imports/template/", imports_api.ImportTemplateView.as_view(), name="import-template"),
    path("imports/", imports_api.ImportBatchListView.as_view(), name="import-batches"),
    path("imports/<int:pk>/", imports_api.ImportBatchDetailView.as_view(), name="import-batch"),
    path(
        "imports/<int:pk>/try/", imports_api.ImportBatchTryView.as_view(), name="import-batch-try"
    ),
    path(
        "imports/<int:pk>/approve/",
        imports_api.ImportBatchApproveView.as_view(),
        name="import-batch-approve",
    ),
    path(
        "imports/<int:pk>/post/",
        imports_api.ImportBatchPostView.as_view(),
        name="import-batch-post",
    ),
    path(
        "imports/<int:pk>/differences/",
        imports_api.ImportBatchDifferencesView.as_view(),
        name="import-batch-differences",
    ),
    path(
        "rosters/semester-corrections/",
        rosters_api.SemesterCorrectionsView.as_view(),
        name="roster-semester-corrections",
    ),
    path("rosters/template/", rosters_api.RosterTemplateView.as_view(), name="roster-template"),
    path("rosters/", rosters_api.RosterListView.as_view(), name="rosters"),
    path("rosters/<int:pk>/", rosters_api.RosterDetailView.as_view(), name="roster"),
    path("rosters/<int:pk>/post/", rosters_api.RosterPostView.as_view(), name="roster-post"),
    path(
        "certificates/requests/",
        certificates_api.CertificateRequestListCreateView.as_view(),
        name="certificate-requests",
    ),
    path(
        "certificates/requests/<int:pk>/",
        certificates_api.CertificateRequestDetailView.as_view(),
        name="certificate-request",
    ),
    path(
        "certificates/requests/<int:pk>/refer-to-finance/",
        certificates_api.CertificateRequestReferView.as_view(),
        name="certificate-request-refer-to-finance",
    ),
    path(
        "certificates/requests/<int:pk>/review-dues/",
        certificates_api.CertificateRequestReviewDuesView.as_view(),
        name="certificate-request-review-dues",
    ),
    path(
        "certificates/requests/<int:pk>/refer-to-academic/",
        certificates_api.CertificateRequestReferToAcademicView.as_view(),
        name="certificate-request-refer-to-academic",
    ),
    path(
        "certificates/requests/<int:pk>/decide/",
        certificates_api.CertificateRequestDecideView.as_view(),
        name="certificate-request-decide",
    ),
    path(
        "certificates/requests/<int:pk>/fee-permit/",
        certificates_api.CertificateRequestFeePermitView.as_view(),
        name="certificate-request-fee-permit",
    ),
    path(
        "certificates/requests/<int:pk>/confirm-fee/",
        certificates_api.CertificateRequestConfirmFeeView.as_view(),
        name="certificate-request-confirm-fee",
    ),
    path(
        "certificates/requests/<int:pk>/record-print/",
        certificates_api.CertificateRequestRecordPrintView.as_view(),
        name="certificate-request-record-print",
    ),
    path(
        "certificates/requests/<int:pk>/deliver/",
        certificates_api.CertificateRequestDeliverView.as_view(),
        name="certificate-request-deliver",
    ),
    path(
        "certificates/requests/<int:pk>/cancel/",
        certificates_api.CertificateRequestCancelView.as_view(),
        name="certificate-request-cancel",
    ),
    path(
        "reports/certificates/",
        reports_api.CertificateTrackingView.as_view(),
        name="report-certificates",
    ),
    path(
        "reports/certificate-decisions/",
        reports_api.AcademicDecisionsView.as_view(),
        name="report-certificate-decisions",
    ),
    path("reports/students/", reports_api.StudentCountsView.as_view(), name="report-students"),
    path(
        "reports/students/registrations/",
        reports_api.RegistrationsBehindView.as_view(),
        name="report-student-registrations",
    ),
    path("reports/moves/", reports_api.MovesView.as_view(), name="report-moves"),
    path(
        "reports/status-changes/",
        reports_api.StatusChangesView.as_view(),
        name="report-status-changes",
    ),
    path(
        "reports/status-changes/decisions/",
        reports_api.ChangesBehindView.as_view(),
        name="report-status-change-decisions",
    ),
    path(
        "reports/awaiting-payment/",
        reports_api.AwaitingPaymentView.as_view(),
        name="report-awaiting-payment",
    ),
    path(
        "reports/permits/",
        reports_api.PermitCountsView.as_view(),
        name="report-permits",
    ),
    path(
        "reports/permits/list/",
        reports_api.PermitsBehindView.as_view(),
        name="report-permits-list",
    ),
    path(
        "reports/permits/excluded/",
        reports_api.ExcludedBehindView.as_view(),
        name="report-permits-excluded",
    ),
    path(
        "reports/pending-documents/",
        reports_api.PendingDocumentsView.as_view(),
        name="report-pending-documents",
    ),
    path("reports/graduates/", reports_api.GraduatesView.as_view(), name="report-graduates"),
    path(
        "reports/graduates/list/",
        reports_api.GraduatesBehindView.as_view(),
        name="report-graduates-list",
    ),
    path("reports/collection/", reports_api.CollectionView.as_view(), name="report-collection"),
    path(
        "reports/collection/comparison/",
        reports_api.CollectionComparisonView.as_view(),
        name="report-collection-comparison",
    ),
    path(
        "reports/collection/receipts/",
        reports_api.CollectedBehindView.as_view(),
        name="report-collection-receipts",
    ),
    path("reports/receipts/", reports_api.CollectedReceiptsView.as_view(), name="report-receipts"),
    path(
        "reports/receipts/list/",
        reports_api.CollectedReceiptsListView.as_view(),
        name="report-receipts-list",
    ),
    path("reports/cash-counts/", reports_api.CashCountsView.as_view(), name="report-cash-counts"),
    path(
        "reports/unsettled-receipts/",
        reports_api.UnsettledReceiptsView.as_view(),
        name="report-unsettled-receipts",
    ),
    path("reports/budget/", reports_api.BudgetView.as_view(), name="report-budget"),
    path(
        "reports/budget/vouchers/",
        reports_api.BudgetVouchersView.as_view(),
        name="report-budget-vouchers",
    ),
    path("reports/transfers/", reports_api.TransfersView.as_view(), name="report-transfers"),
    path(
        "reports/transfers/list/",
        reports_api.MovedMoneyView.as_view(),
        name="report-transfers-list",
    ),
    path("reports/instalments/", reports_api.InstalmentsView.as_view(), name="report-instalments"),
    path(
        "reports/instalments/permits/",
        reports_api.InstalmentPermitsView.as_view(),
        name="report-instalments-permits",
    ),
    path(
        "reports/instalments/advance/",
        reports_api.PaidAheadView.as_view(),
        name="report-instalments-advance",
    ),
    path("reports/clearance/", reports_api.ClearanceView.as_view(), name="report-clearance"),
    path(
        "reports/clearance/reviews/",
        reports_api.ClearanceReviewsView.as_view(),
        name="report-clearance-reviews",
    ),
    path(
        "reports/clearance/fees/",
        reports_api.ClearanceFeesView.as_view(),
        name="report-clearance-fees",
    ),
    path("reports/arrears/", reports_api.ArrearsView.as_view(), name="report-arrears"),
    path(
        "reports/arrears/students/",
        reports_api.ArrearsBehindView.as_view(),
        name="report-arrears-students",
    ),
    path("reports/credits/", reports_api.CreditsView.as_view(), name="report-credits"),
    path(
        "reports/credits/students/",
        reports_api.CreditsBehindView.as_view(),
        name="report-credits-students",
    ),
    path(
        "reports/discount-delegations/",
        reports_api.DelegationsReportView.as_view(),
        name="report-discount-delegations",
    ),
    path(
        "reports/discount-delegations/<int:pk>/discounts/",
        reports_api.DelegationDiscountsView.as_view(),
        name="report-discount-delegation-discounts",
    ),
    path("expenses/types/", expenses_api.ExpenseTypeListCreateView.as_view(), name="expense-types"),
    path(
        "expenses/types/<int:pk>/",
        expenses_api.ExpenseTypeDetailView.as_view(),
        name="expense-type",
    ),
    path(
        "expenses/requests/",
        expenses_api.ExpenseRequestListCreateView.as_view(),
        name="expense-requests",
    ),
    path(
        "expenses/requests/<int:pk>/",
        expenses_api.ExpenseRequestDetailView.as_view(),
        name="expense-request",
    ),
    path(
        "expenses/requests/<int:pk>/approval/",
        expenses_api.ExpenseRequestApprovalView.as_view(),
        name="expense-request-approval",
    ),
    path(
        "expenses/requests/<int:pk>/decision/",
        expenses_api.ExpenseRequestDecisionView.as_view(),
        name="expense-request-decision",
    ),
    path(
        "expenses/requests/<int:pk>/cancel/",
        expenses_api.ExpenseRequestCancelView.as_view(),
        name="expense-request-cancel",
    ),
    path(
        "expenses/requests/<int:pk>/pay/",
        expenses_api.ExpenseRequestPayView.as_view(),
        name="expense-request-pay",
    ),
    path(
        "expenses/vouchers/",
        expenses_api.ExpenseVoucherListView.as_view(),
        name="expense-vouchers",
    ),
    path(
        "expenses/vouchers/<int:pk>/",
        expenses_api.ExpenseVoucherDetailView.as_view(),
        name="expense-voucher",
    ),
    path("payments/transfers/", payments_api.TransferView.as_view(), name="transfers"),
    path(
        "payments/registrations/<int:pk>/suspend/",
        payments_api.SuspendAfterMoveView.as_view(),
        name="registration-suspend",
    ),
    path(
        "fees/charges/<int:pk>/discount/",
        fees_api.ChargeDiscountView.as_view(),
        name="charge-discount",
    ),
    path("access/roles/", access_api.RoleCatalogueView.as_view(), name="roles"),
    path("access/assignments/", access_api.AssignmentListView.as_view(), name="assignments"),
    path(
        "access/assignments/<int:pk>/revoke/",
        access_api.AssignmentRevokeView.as_view(),
        name="assignment-revoke",
    ),
    path(
        "access/discount-delegations/",
        access_api.DelegationListCreateView.as_view(),
        name="discount-delegations",
    ),
    path(
        "access/discount-delegations/registrars/",
        access_api.DelegableRegistrarsView.as_view(),
        name="discount-delegation-registrars",
    ),
    path(
        "access/discount-delegations/<int:pk>/revoke/",
        access_api.DelegationRevokeView.as_view(),
        name="discount-delegation-revoke",
    ),
    path(
        "access/grant-requests/",
        access_api.GrantRequestListCreateView.as_view(),
        name="grant-requests",
    ),
    path("access/direct-grants/", access_api.DirectGrantView.as_view(), name="direct-grants"),
    path(
        "access/grant-requests/<int:pk>/approve/",
        access_api.GrantRequestApproveView.as_view(),
        name="grant-request-approve",
    ),
    path(
        "access/grant-requests/<int:pk>/reject/",
        access_api.GrantRequestRejectView.as_view(),
        name="grant-request-reject",
    ),
    path(
        "access/grant-requests/<int:pk>/cancel/",
        access_api.GrantRequestCancelView.as_view(),
        name="grant-request-cancel",
    ),
]

urlpatterns = [
    path("api/v1/", include((api_v1, "api"), namespace="v1")),
]
