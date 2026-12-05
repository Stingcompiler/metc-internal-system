import { useQuery } from "@tanstack/react-query";

import type { StatusKey } from "../design/status";
import { api } from "./client";
import type { Schemas } from "./client";

/** A kind of certificate the college issues: a row, put out of use but never deleted. */
export type CertificateKind = Schemas["CertificateKind"];

export const certificateKindsKey = ["college", "certificate-kinds"] as const;

export function useCertificateKinds() {
  return useQuery({
    queryKey: certificateKindsKey,
    queryFn: () => api<CertificateKind[]>("/college/certificate-kinds/"),
  });
}

/** One request number from the registrar's desk to delivery, with every step it took. */
export type CertificateRequest = Schemas["CertificateRequest"];
export type CertificateRequestDetail = Schemas["CertificateRequestDetail"];
export type CertificateStatus = CertificateRequest["status"];

export const CERTIFICATE_STATE: Record<CertificateStatus, StatusKey> = {
  submitted: "certificate.submitted",
  finance_review: "certificate.finance_review",
  settlement: "certificate.settlement",
  cleared: "certificate.cleared",
  academic_review: "certificate.academic_review",
  returned_to_registrar: "certificate.returned_to_registrar",
  eligible: "certificate.eligible",
  fee_due: "certificate.fee_due",
  ready_to_print: "certificate.ready_to_print",
  printed: "certificate.printed",
  delivered: "certificate.delivered",
  closed_ineligible: "certificate.closed_ineligible",
  cancelled: "certificate.cancelled",
};

/** Every status, in the order a request passes through them, for filtering the list. */
export const CERTIFICATE_STATUSES = Object.keys(CERTIFICATE_STATE) as CertificateStatus[];

/** Where the registrar may still correct what will be printed. */
export function isEditable(request: CertificateRequest): boolean {
  return request.status === "submitted" || request.status === "returned_to_registrar";
}

/** What may still be cancelled: anything running, before a permit asks for its fee. */
export function isCancellable(request: CertificateRequest): boolean {
  return [
    "submitted",
    "finance_review",
    "settlement",
    "cleared",
    "academic_review",
    "returned_to_registrar",
    "eligible",
  ].includes(request.status);
}

export const certificateRequestsKey = ["certificates", "requests"] as const;
export const certificateRequestKey = (id: number) => [...certificateRequestsKey, id] as const;

export function useCertificateRequest(id: number) {
  return useQuery({
    queryKey: certificateRequestKey(id),
    queryFn: () => api<CertificateRequestDetail>(`/certificates/requests/${id}/`),
  });
}

/** An enrollment's requests, the latest first: few enough to read at once. */
export function useEnrollmentCertificates(enrollmentId: number) {
  return useQuery({
    queryKey: [...certificateRequestsKey, "enrollment", enrollmentId],
    queryFn: () =>
      api<{ results: CertificateRequest[] }>(
        `/certificates/requests/?enrollment=${enrollmentId}`,
      ),
  });
}

/** Where the requests stand: how many in each status, who each waits on, since when the oldest. */
export type CertificateTracking = Schemas["CertificateTracking"];

export function useCertificateTracking(filters: Record<string, string>) {
  const query = new URLSearchParams(filters).toString();
  return useQuery({
    queryKey: ["reports", "certificates", query],
    queryFn: () =>
      api<CertificateTracking>(`/reports/certificates/${query ? `?${query}` : ""}`),
  });
}

/** The list a report's number opens: the requests in that status, the longest waiting first. */
export function trackedList(status: string, filters: Record<string, string>): string {
  const query = new URLSearchParams({ status, ...filters, order: "waiting" });
  return `/certificates?${query.toString()}`;
}

export type AcademicDecisions = Schemas["AcademicDecisions"];
export type DecisionOutcome = "eligible" | "incomplete" | "ineligible";
export const DECISION_OUTCOMES: DecisionOutcome[] = ["eligible", "incomplete", "ineligible"];

export function useAcademicDecisions(filters: Record<string, string>) {
  const query = new URLSearchParams(filters).toString();
  return useQuery({
    queryKey: ["reports", "certificate-decisions", query],
    queryFn: () =>
      api<AcademicDecisions>(`/reports/certificate-decisions/${query ? `?${query}` : ""}`),
  });
}

/**
 * The list a decision count opens: the requests academic affairs decided that way, of that
 * kind and department, on the report's days, whatever their status is now.
 */
export function decidedList(
  outcome: DecisionOutcome,
  filters: { kind?: string; department?: string; from?: string; to?: string },
): string {
  const query = new URLSearchParams({ decision: outcome });
  if (filters.kind) query.set("kind", filters.kind);
  if (filters.department) query.set("department", filters.department);
  if (filters.from) query.set("decided_from", filters.from);
  if (filters.to) query.set("decided_to", filters.to);
  return `/certificates?${query.toString()}`;
}
