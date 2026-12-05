import { useQuery } from "@tanstack/react-query";

import type { StatusKey } from "../design/status";
import { api } from "./client";
import type { Schemas } from "./client";

/** Someone academic affairs may delegate to, with the departments they write in. */
export type DelegableRegistrar = Schemas["DelegableRegistrar"];

export const delegationsKey = ["reports", "discount-delegations"] as const;

export function useDelegableRegistrars() {
  return useQuery({
    queryKey: ["access", "discount-delegations", "registrars"],
    queryFn: () => api<DelegableRegistrar[]>("/access/discount-delegations/registrars/"),
  });
}

/** A delegation to reduce tuition, with what its registrar reduced under it. */
export type DelegationUse = Schemas["DelegationUse"];
export type DelegationState = Schemas["DelegationUseStateEnum"];
export type DelegationsReport = Schemas["DelegationsReport"];
/** One reduction made under a delegation. */
export type DiscountUsed = Schemas["DiscountUsed"];

export const DELEGATION_STATE: Record<DelegationState, StatusKey> = {
  in_force: "delegation.in_force",
  upcoming: "delegation.upcoming",
  ended: "delegation.ended",
  revoked: "delegation.revoked",
};

/** The delegations this user sees, the latest first; only those in force today when asked. */
export function useDelegationUse(inForceOnly: boolean) {
  return useQuery({
    queryKey: [...delegationsKey, inForceOnly],
    queryFn: () =>
      api<DelegationsReport>(
        `/reports/discount-delegations/${inForceOnly ? "?in_force=true" : ""}`,
      ),
  });
}

/** Every reduction made under one delegation, the latest first. */
export function useDelegationDiscounts(delegationId: number) {
  return useQuery({
    queryKey: [...delegationsKey, "discounts", delegationId],
    queryFn: () =>
      api<DiscountUsed[]>(`/reports/discount-delegations/${delegationId}/discounts/`),
  });
}

export const delegationDiscountsPath = (delegationId: number) =>
  `/reports/delegations/${delegationId}`;
