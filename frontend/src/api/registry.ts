import { useQuery } from "@tanstack/react-query";

import type { Schemas } from "./client";
import { api } from "./client";

export type StudentCounts = Schemas["StudentCounts"];
export type RegistrationCount = Schemas["RegistrationCount"];
export type RegistrationBehind = Schemas["RegistrationBehind"];
export type RegistrationPayment = RegistrationBehind["payment_status"];

/** How far a term is paid, in the order the registry reads it. */
export const REGISTRATION_PAYMENTS: RegistrationPayment[] = [
  "unregistered",
  "registered",
  "fully_registered",
];

/** Who studies a term, by department, program and semester, and how far each has paid. */
export function useStudentCounts(filters: Record<string, string>) {
  const query = new URLSearchParams(filters).toString();
  return useQuery({
    queryKey: ["reports", "students", query],
    queryFn: () => api<StudentCounts>(`/reports/students/${query ? `?${query}` : ""}`),
  });
}

/** Where one number of the counts opens: the registrations it is made of. */
export function registrationsBehind(filters: Record<string, string>): string {
  return `/reports/students/registrations?${new URLSearchParams(filters).toString()}`;
}

export type Moves = Schemas["Moves"];
export type MoveCount = Schemas["MoveCount"];
export type MoveColumn = "moved_within" | "moved_in" | "repeating" | "pending_review" | "suspended";
type MoveLabel =
  | "reports.moves.within"
  | "reports.moves.in"
  | "reports.moves.repeating"
  | "reports.moves.pending"
  | "reports.moves.suspended";

/**
 * The moves report's columns in order, each with the filter that opens its registrations:
 * the move that opened them, or the academic decision on them.
 */
export const MOVE_COLUMNS: { key: MoveColumn; label: MoveLabel; opens: Record<string, string> }[] = [
  { key: "moved_within", label: "reports.moves.within", opens: { moved: "within_year" } },
  { key: "moved_in", label: "reports.moves.in", opens: { moved: "between_years" } },
  { key: "repeating", label: "reports.moves.repeating", opens: { decision: "repeat" } },
  { key: "pending_review", label: "reports.moves.pending", opens: { decision: "pending_review" } },
  { key: "suspended", label: "reports.moves.suspended", opens: { decision: "suspended_academic" } },
];

/** Who moved on in a year, who repeats, who waits on the review, and who was suspended. */
export function useMoves(filters: Record<string, string>) {
  const query = new URLSearchParams(filters).toString();
  return useQuery({
    queryKey: ["reports", "moves", query],
    queryFn: () => api<Moves>(`/reports/moves/${query ? `?${query}` : ""}`),
  });
}

export type StatusChanges = Schemas["StatusChanges"];
export type StatusChangeCount = Schemas["StatusChangeCount"];
export type ChangeBehind = Schemas["ChangeBehind"];
export type StatusChange = "frozen" | "unfrozen" | "voluntary" | "death" | "dropout" | "returned";
type ChangeLabel =
  | "reports.changes.frozen"
  | "reports.changes.unfrozen"
  | "reports.changes.voluntary"
  | "reports.changes.death"
  | "reports.changes.dropout"
  | "reports.changes.returned";

/** The freezes and withdrawals report's columns in order; each opens with `change` set to it. */
export const STATUS_CHANGES: { key: StatusChange; label: ChangeLabel }[] = [
  { key: "frozen", label: "reports.changes.frozen" },
  { key: "unfrozen", label: "reports.changes.unfrozen" },
  { key: "voluntary", label: "reports.changes.voluntary" },
  { key: "death", label: "reports.changes.death" },
  { key: "dropout", label: "reports.changes.dropout" },
  { key: "returned", label: "reports.changes.returned" },
];

/** Freezes and withdrawals approved within the days, by program, and the way back. */
export function useStatusChanges(filters: Record<string, string>) {
  const query = new URLSearchParams(filters).toString();
  return useQuery({
    queryKey: ["reports", "status-changes", query],
    queryFn: () => api<StatusChanges>(`/reports/status-changes/${query ? `?${query}` : ""}`),
  });
}

/** Where one number of the freezes and withdrawals opens: the decisions it is made of. */
export function changesBehind(filters: Record<string, string>): string {
  return `/reports/status-changes/decisions?${new URLSearchParams(filters).toString()}`;
}

export type AwaitingPayment = Schemas["AwaitingPayment"];

export type PermitCounts = Schemas["PermitCounts"];
export type PermitCount = Schemas["PermitCount"];
export type PermitBehind = Schemas["PermitBehind"];
export type ExcludedBehind = Schemas["ExcludedBehind"];
export type PermitState = "issued" | "expired" | "collected" | "cancelled" | "replaced";
type PermitStateLabel =
  | "permit.issued"
  | "permit.expired"
  | "permit.collected"
  | "permit.cancelled"
  | "permit.replaced";

/** The permits report's columns in order, each a permit's state today and its badge. */
export const PERMIT_STATES: { key: PermitState; label: PermitStateLabel }[] = [
  { key: "issued", label: "permit.issued" },
  { key: "expired", label: "permit.expired" },
  { key: "collected", label: "permit.collected" },
  { key: "cancelled", label: "permit.cancelled" },
  { key: "replaced", label: "permit.replaced" },
];

/** The kinds a permit is issued as, the batch's first. */
export const PERMIT_KINDS = [
  { value: "batch", label: "reports.permitKinds.batch" },
  { value: "individual", label: "reports.permitKinds.individual" },
  { value: "advance", label: "reports.permitKinds.advance" },
  { value: "freeze", label: "reports.permitKinds.freeze" },
  { value: "withdrawal", label: "reports.permitKinds.withdrawal" },
  { value: "exam", label: "reports.permitKinds.exam" },
  { value: "settlement", label: "reports.permitKinds.settlement" },
  { value: "certificate", label: "reports.permitKinds.certificate" },
] as const;

/** A year's permits by program and state, and who its batches left out and why. */
export function usePermitCounts(filters: Record<string, string>) {
  const query = new URLSearchParams(filters).toString();
  return useQuery({
    queryKey: ["reports", "permits", query],
    queryFn: () => api<PermitCounts>(`/reports/permits/${query ? `?${query}` : ""}`),
  });
}

/** Where one number of the permits report opens: the permits it is made of. */
export function permitsBehind(filters: Record<string, string>): string {
  return `/reports/permits/list?${new URLSearchParams(filters).toString()}`;
}

/** Where one reason of the batches' exclusions opens: the registrations left out for it. */
export function excludedBehind(filters: Record<string, string>): string {
  return `/reports/permits/excluded?${new URLSearchParams(filters).toString()}`;
}

export type PendingDocuments = Schemas["PendingDocuments"];

export type Graduates = Schemas["Graduates"];
export type GraduateCount = Schemas["GraduateCount"];
export type GraduateBehind = Schemas["GraduateBehind"];

/** A year's graduates by program, and how many of them still owe. */
export function useGraduates(filters: Record<string, string>) {
  const query = new URLSearchParams(filters).toString();
  return useQuery({
    queryKey: ["reports", "graduates", query],
    queryFn: () => api<Graduates>(`/reports/graduates/${query ? `?${query}` : ""}`),
  });
}

/** Where one number of the graduates report opens: the graduates it is made of. */
export function graduatesBehind(filters: Record<string, string>): string {
  return `/reports/graduates/list?${new URLSearchParams(filters).toString()}`;
}

export type Collection = Schemas["Collection"];
export type CollectedBehind = Schemas["CollectedBehind"];

/** What the receipts of the business days took in: by employee, by fee, and cash or bank. */
export function useCollection(filters: Record<string, string>) {
  const query = new URLSearchParams(filters).toString();
  return useQuery({
    queryKey: ["reports", "collection", query],
    queryFn: () => api<Collection>(`/reports/collection/${query ? `?${query}` : ""}`),
  });
}

export type CollectedReceipts = Schemas["CollectedReceipts"];
export type CollectedReceipt = Schemas["CollectedReceipt"];

/** What a period's receipts came to, over all of it and day by day or month by month. */
export function useCollectedReceipts(filters: Record<string, string>) {
  const query = new URLSearchParams(filters).toString();
  return useQuery({
    queryKey: ["reports", "receipts", "summary", query],
    queryFn: () => api<CollectedReceipts>(`/reports/receipts/?${query}`),
  });
}

/** Where one number of the collection report opens: the receipts it is made of. */
export function collectedBehind(filters: Record<string, string>): string {
  return `/reports/collection/receipts?${new URLSearchParams(filters).toString()}`;
}

export type CollectionComparison = Schemas["CollectionComparison"];

/** Collection compared by year and department, each currency apart and each year in pounds. */
export function useCollectionComparison(filters: Record<string, string>) {
  const query = new URLSearchParams(filters).toString();
  return useQuery({
    queryKey: ["reports", "collection", "comparison", query],
    queryFn: () =>
      api<CollectionComparison>(`/reports/collection/comparison/${query ? `?${query}` : ""}`),
  });
}

export type Credits = Schemas["Credits"];
export type CreditBehind = Schemas["CreditBehind"];

/** The credit students hold today, by their standing, in each currency apart. */
export function useCredits(filters: Record<string, string>) {
  const query = new URLSearchParams(filters).toString();
  return useQuery({
    queryKey: ["reports", "credits", query],
    queryFn: () => api<Credits>(`/reports/credits/${query ? `?${query}` : ""}`),
  });
}

/** Where one number of the credit report opens: the students it is made of. */
export function creditsBehind(filters: Record<string, string>): string {
  return `/reports/credits/students?${new URLSearchParams(filters).toString()}`;
}

export type Arrears = Schemas["Arrears"];
export type ArrearsBehind = Schemas["ArrearsBehind"];

/** What students owe today on every charge due, by fee, in each currency apart. */
export function useArrears(filters: Record<string, string>) {
  const query = new URLSearchParams(filters).toString();
  return useQuery({
    queryKey: ["reports", "arrears", query],
    queryFn: () => api<Arrears>(`/reports/arrears/${query ? `?${query}` : ""}`),
  });
}

export type CashCountReport = Schemas["CashCountReport"];

/** Each day of the cash box in each currency, counted at opening and closing. */
export function useCashCounts(filters: Record<string, string>) {
  const query = new URLSearchParams(filters).toString();
  return useQuery({
    queryKey: ["reports", "cash-counts", query],
    queryFn: () => api<CashCountReport>(`/reports/cash-counts/${query ? `?${query}` : ""}`),
  });
}

export type UnsettledReceiptReport = Schemas["UnsettledReceiptReport"];

/** Paper receipts posted but not settled, each with its age and who posted it. */
export function useUnsettledReceipts() {
  return useQuery({
    queryKey: ["reports", "unsettled-receipts"],
    queryFn: () => api<UnsettledReceiptReport>("/reports/unsettled-receipts/"),
  });
}

export type Budget = Schemas["BudgetReport"];
export type BudgetVoucher = Schemas["BudgetVoucher"];

/** The month's revenue by fee and spending by kind, each currency apart, and in the base. */
export function useBudget(month: string) {
  return useQuery({
    queryKey: ["reports", "budget", month],
    queryFn: () => api<Budget>(`/reports/budget/${month ? `?month=${month}` : ""}`),
  });
}

/** Where one spending number of the budget opens: the vouchers it is made of. */
export function budgetVouchers(filters: Record<string, string>): string {
  return `/reports/budget/vouchers?${new URLSearchParams(filters).toString()}`;
}

/** Where one number of the arrears report opens: the students it is made of. */
export function arrearsBehind(filters: Record<string, string>): string {
  return `/reports/arrears/students?${new URLSearchParams(filters).toString()}`;
}

export type Clearance = Schemas["Clearance"];
export type ClearanceReview = Schemas["ClearanceReview"];
export type ClearanceFee = Schemas["ClearanceFee"];

/** Finance's dues reviews of the days by outcome, and the certificate fees at each stage. */
export function useClearance(filters: Record<string, string>) {
  const query = new URLSearchParams(filters).toString();
  return useQuery({
    queryKey: ["reports", "clearance", query],
    queryFn: () => api<Clearance>(`/reports/clearance/${query ? `?${query}` : ""}`),
  });
}

/** Where one review number of the clearance report opens: the reviews it is made of. */
export function clearanceReviews(filters: Record<string, string>): string {
  return `/reports/clearance/reviews?${new URLSearchParams(filters).toString()}`;
}

/** Where one fee number of the clearance report opens: the requests it is made of. */
export function clearanceFees(filters: Record<string, string>): string {
  return `/reports/clearance/fees?${new URLSearchParams(filters).toString()}`;
}

export type TransfersReport = Schemas["Transfers"];
export type MovedMoney = Schemas["MovedMoney"];

/** The money moved between the college's accounts on the days, and each bank account's match. */
export function useTransfers(filters: Record<string, string>) {
  const query = new URLSearchParams(filters).toString();
  return useQuery({
    queryKey: ["reports", "transfers", query],
    queryFn: () => api<TransfersReport>(`/reports/transfers/${query ? `?${query}` : ""}`),
  });
}

/** Where one number of the transfers report opens: the documents it is made of. */
export function transfersBehind(filters: Record<string, string>): string {
  return `/reports/transfers/list?${new URLSearchParams(filters).toString()}`;
}

export type InstalmentsReport = Schemas["Instalments"];
export type InstalmentPermit = Schemas["InstalmentPermit"];
export type AdvancePaid = Schemas["AdvancePaid"];

/** Live permits for a term's shares by how soon they are due, and payments ahead by term. */
export function useInstalments(filters: Record<string, string>) {
  const query = new URLSearchParams(filters).toString();
  return useQuery({
    queryKey: ["reports", "instalments", query],
    queryFn: () => api<InstalmentsReport>(`/reports/instalments/${query ? `?${query}` : ""}`),
  });
}

/** Where one due number of the instalments report opens: the live permits it is made of. */
export function instalmentPermits(filters: Record<string, string>): string {
  return `/reports/instalments/permits?${new URLSearchParams(filters).toString()}`;
}

/** Where one advance number opens: the students who paid ahead. */
export function advancePaid(filters: Record<string, string>): string {
  return `/reports/instalments/advance?${new URLSearchParams(filters).toString()}`;
}
