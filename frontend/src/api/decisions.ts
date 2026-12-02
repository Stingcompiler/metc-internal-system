import { useQuery } from "@tanstack/react-query";

import type { StatusKey } from "../design/status";
import { api } from "./client";
import type { Schemas } from "./client";

export type StatusDecision = Schemas["StatusDecision"];
export type DecisionState = Schemas["DecisionStateEnum"];
export type WithdrawalCause = Schemas["CauseEnum"];

export const decisionsKey = (enrollmentId: number) =>
  ["students", "decisions", enrollmentId] as const;

/** The status decisions of one enrollment, the latest first. */
export function useDecisions(enrollmentId: number) {
  return useQuery({
    queryKey: decisionsKey(enrollmentId),
    queryFn: () => api<StatusDecision[]>(`/students/enrollments/${enrollmentId}/decisions/`),
  });
}

export const DECISION_STATE: Record<DecisionState, StatusKey> = {
  awaiting_payment: "decision.awaiting_payment",
  approved: "decision.approved",
  cancelled: "decision.cancelled",
};

/** The permit a request still waits on, when there is one to collect. */
export function openPermit(decision: StatusDecision) {
  return decision.permits.find((permit) => permit.state === "issued") ?? null;
}
