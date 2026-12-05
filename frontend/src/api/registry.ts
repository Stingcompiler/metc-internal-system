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
