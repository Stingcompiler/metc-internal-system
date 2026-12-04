import { useQuery } from "@tanstack/react-query";

import { api } from "./client";
import type { ApiError, Schemas } from "./client";
import type { Listing } from "./paging";

export type Receipt = Schemas["Receipt"];
export type Quote = Schemas["Quote"];

export const receiptKey = (id: number) => ["receipts", "one", id] as const;

export function useReceipt(id: number) {
  return useQuery({
    queryKey: receiptKey(id),
    queryFn: () => api<Receipt>(`/payments/receipts/${id}/`),
  });
}

export const quoteKey = (permitId: number, currency: string) =>
  ["payments", "quote", permitId, currency] as const;

/**
 * What pays a permit whole in another currency at the rate in force, and that rate. The
 * clerk sends the rate back with the money, so one approved meanwhile is refused.
 */
export function usePermitQuote(permitId: number, currency: string, enabled: boolean) {
  return useQuery({
    queryKey: quoteKey(permitId, currency),
    queryFn: () => api<Quote>(`/payments/permits/${permitId}/quote/?currency=${currency}`),
    enabled,
    retry: false,
  });
}

/** The receipt a collected permit was paid by, or null while it has none. */
export function usePermitReceipt(permitId: number, enabled: boolean) {
  return useQuery({
    queryKey: ["receipts", "list", "permit", permitId],
    queryFn: async () => {
      const page = await api<Listing<Receipt>>(
        `/payments/receipts/?permit=${permitId}&limit=1&offset=0`,
      );
      return page.results[0] ?? null;
    },
    enabled,
  });
}

/**
 * True when the request may have reached the server and its answer did not come back:
 * the network dropped, or the server failed before it could say. A collection sent again
 * with the same attempt key then returns the receipt the first one posted, if it did.
 */
export function answerLost(failure: ApiError | null): boolean {
  return failure !== null && (failure.status === 0 || failure.status >= 500);
}
