import { useQuery } from "@tanstack/react-query";

import { api } from "../api/client";
import type { Schemas } from "../api/client";
import { useAccount } from "./SessionProvider";

export type Permission =
  | "accounts.browse"
  | "audit.registry"
  | "audit.finance"
  | "audit.access"
  | "accounts.manage"
  | "grants.request"
  | "grants.decide"
  | "grants.direct"
  | "grants.suspended"
  | "assignments.revoke"
  | "college.manage"
  | "students.read"
  | "students.write"
  | "treasury.read"
  | "treasury.keep"
  | "rates.set"
  | "banks.open"
  | "banks.reconcile"
  | "payments.collect"
  | "payments.prior"
  | "payments.paper_credit"
  | "payments.paper_books"
  | "expenses.spend"
  | "expenses.types"
  | "expenses.approve"
  | "expenses.decide"
  | "reports.registry"
  | "reports.budget"
  | "certificates.decide"
  | "discounts.delegate"
  | "discounts.grant"
  | "imports.read"
  | "imports.run"
  | "imports.balances";

/** Roles and permissions of the signed-in user. What it allows is still checked by the server. */
export function useMe() {
  const account = useAccount();
  return useQuery({
    queryKey: ["me", account.id],
    queryFn: () => api<Schemas["Me"]>("/auth/me/"),
  });
}

export function usePermissions(): { ready: boolean; can: (permission: Permission) => boolean } {
  const me = useMe();
  const granted = new Set(me.data?.permissions ?? []);
  return { ready: !me.isPending, can: (permission) => granted.has(permission) };
}
