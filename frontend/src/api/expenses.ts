import { useQuery } from "@tanstack/react-query";

import type { StatusKey } from "../design/status";
import { api } from "./client";
import type { Schemas } from "./client";

/** A kind of expense finance pays: a row it keeps, never deleted, only put out of use. */
export type ExpenseType = Schemas["ExpenseType"];

export const expenseTypesKey = ["expenses", "types"] as const;

export function useExpenseTypes() {
  return useQuery({
    queryKey: expenseTypesKey,
    queryFn: () => api<ExpenseType[]>("/expenses/types/"),
  });
}

/** A request to pay: prepared, approved by the dean on paper, then paid from the box. */
export type ExpenseRequest = Schemas["ExpenseRequest"];
export type ExpenseRequestStatus = Schemas["ExpenseRequestStatusEnum"];

export const EXPENSE_STATE: Record<ExpenseRequestStatus, StatusKey> = {
  awaiting_approval: "expenseRequest.awaiting_approval",
  approved: "expenseRequest.approved",
  paid: "expenseRequest.paid",
  cancelled: "expenseRequest.cancelled",
  returned: "expenseRequest.returned",
  rejected: "expenseRequest.rejected",
};

/** What may still be changed or cancelled: nothing paid, cancelled or rejected. A request
 * the dean returned is changed, and goes back to the dean as a new version. */
export function isOpen(request: ExpenseRequest): boolean {
  return (
    request.status === "awaiting_approval" ||
    request.status === "approved" ||
    request.status === "returned"
  );
}

/** The dean's decision on one version of a request (the dean's account, an add-on). */
export type DeanDecision = Schemas["DeanDecision"];
export type DeanDecisionKind = Schemas["DecisionEnum"];

export const expenseRequestsKey = ["expenses", "requests"] as const;
export const expenseRequestKey = (id: number) => [...expenseRequestsKey, id] as const;

export function useExpenseRequest(id: number) {
  return useQuery({
    queryKey: expenseRequestKey(id),
    queryFn: () => api<ExpenseRequest>(`/expenses/requests/${id}/`),
  });
}

/** What paid an approved request out of the day's box: written once, never changed. */
export type ExpenseVoucher = Schemas["ExpenseVoucher"];

export const expenseVouchersKey = ["expenses", "vouchers"] as const;
export const expenseVoucherKey = (id: number) => [...expenseVouchersKey, id] as const;

export function useExpenseVoucher(id: number) {
  return useQuery({
    queryKey: expenseVoucherKey(id),
    queryFn: () => api<ExpenseVoucher>(`/expenses/vouchers/${id}/`),
  });
}
