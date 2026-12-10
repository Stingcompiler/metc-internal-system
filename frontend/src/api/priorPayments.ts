import { useQuery } from "@tanstack/react-query";

import type { StatusKey } from "../design/status";
import { api } from "./client";
import type { Schemas } from "./client";
import type { Listing } from "./paging";

/** What a student paid on paper before the system, recorded for the finance manager to decide. */
export type PriorPayment = Schemas["PriorPayment"];

export const PRIOR_STATE: Record<PriorPayment["status"], StatusKey> = {
  awaiting: "priorPayment.awaiting",
  approved: "priorPayment.approved",
  rejected: "priorPayment.rejected",
};

export const PRIOR_LIST = ["prior-payments"] as const;
export const priorOfKey = (enrollmentId: number) =>
  [...PRIOR_LIST, "enrollment", enrollmentId] as const;

/** The prior payments recorded for one enrollment, the latest first. */
export function usePriorPayments(enrollmentId: number) {
  return useQuery({
    queryKey: priorOfKey(enrollmentId),
    queryFn: () =>
      api<Listing<PriorPayment>>(`/payments/prior-payments/?enrollment=${enrollmentId}`),
  });
}
