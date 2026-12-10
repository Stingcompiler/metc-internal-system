import { useQuery } from "@tanstack/react-query";

import type { StatusKey } from "../design/status";
import { api } from "./client";
import type { Schemas } from "./client";
import type { Listing } from "./paging";

export type Currency = Schemas["Currency"];
export type CashSession = Schemas["CashSession"];
export type CashFigures = Schemas["CashFigures"];
export type CashFlow = Schemas["CashFlow"];
export type Movement = Schemas["Movement"];

export const SESSION_STATE: Record<Schemas["CashSessionStatusEnum"], StatusKey> = {
  open: "cash.open",
  closed: "cash.closed",
};

export const cashSessionKey = (id: number) => ["treasury", "session", id] as const;

/** The currencies in use, the base one first: the box is counted in each of them. */
export function useCurrencies() {
  return useQuery({
    queryKey: ["treasury", "currencies"],
    queryFn: () => api<Currency[]>("/treasury/currencies/"),
    staleTime: Infinity,
  });
}

export function useCashSession(id: number) {
  return useQuery({
    queryKey: cashSessionKey(id),
    queryFn: () => api<CashSession>(`/treasury/sessions/${id}/`),
  });
}

/**
 * The latest session in one state, or null when there is none: the open one is the box
 * as it stands, and the last closed one holds what the next opening should find.
 */
export function useLatestSession(status: "open" | "closed") {
  return useQuery({
    queryKey: ["treasury", "sessions", "latest", status],
    queryFn: async () => {
      const page = await api<Listing<CashSession>>(
        `/treasury/sessions/?status=${status}&limit=1&offset=0`,
      );
      return page.results[0] ?? null;
    },
  });
}

/**
 * What the box should hold in each currency when it opens: what it last closed with, or
 * what its ledger said if it closed on its own with nobody to count it.
 */
export function openingExpected(lastClosed: CashSession | null, currency: string): string {
  const figures = lastClosed?.figures.find((row) => row.currency === currency);
  return figures?.closing_counted ?? figures?.expected ?? "0.00";
}

export type ExchangeRate = Schemas["ExchangeRate"];
export type RateBoard = Schemas["RateBoard"];
export type RateBoardRow = Schemas["RateBoardRow"];

export const rateBoardKey = ["treasury", "rates"] as const;

/** The base currency, and each other currency with the rate that holds now and the ones before. */
export function useRateBoard() {
  return useQuery({
    queryKey: rateBoardKey,
    queryFn: () => api<RateBoard>("/treasury/rates/"),
  });
}

export type BankAccount = Schemas["BankAccount"];

export const bankAccountsKey = ["treasury", "banks"] as const;

/** The college's bank accounts, each with what the ledger says it holds. */
export function useBankAccounts() {
  return useQuery({
    queryKey: bankAccountsKey,
    queryFn: () => api<BankAccount[]>("/treasury/banks/"),
  });
}

export type AccountTransfer = Schemas["AccountTransfer"];
export type BankWithdrawal = Schemas["BankWithdrawal"];
export type BankStatement = Schemas["BankStatement"];
export type BankStatementLine = Schemas["BankStatementLine"];
export type BankReconciliation = Schemas["Reconciliation"];
