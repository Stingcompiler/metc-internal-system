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
