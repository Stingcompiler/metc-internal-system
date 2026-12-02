import { useQuery } from "@tanstack/react-query";
import { useState } from "react";

import type { StatusKey } from "../design/status";
import { api } from "./client";
import type { Schemas } from "./client";

export type Permit = Schemas["Permit"];
export type PermitState = Schemas["StateEnum"];

export const permitKey = (id: number) => ["permits", "one", id] as const;

/** One permit, with its lines and its state today. */
export function usePermit(id: number) {
  return useQuery({
    queryKey: permitKey(id),
    queryFn: () => api<Permit>(`/permits/${id}/`),
  });
}

export const PERMIT_STATE: Record<PermitState, StatusKey> = {
  issued: "permit.issued",
  collected: "permit.collected",
  cancelled: "permit.cancelled",
  replaced: "permit.replaced",
  expired: "permit.expired",
};

/**
 * The key of one command the employee is about to send. It is made once, when the form
 * opens, and kept however many times the form is sent, so a request repeated after a lost
 * answer gets the document the first one produced instead of a second one.
 */
export function useAttemptKey(): string {
  const [key] = useState(() => crypto.randomUUID());
  return key;
}
