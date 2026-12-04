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

export type Batch = Schemas["Batch"];
export type BatchReport = Schemas["BatchReport"];
export type BatchPreview = Schemas["BatchPreview"];
export type BatchCandidate = Schemas["BatchCandidate"];

/** Everything read about a year's batches, refreshed together once one is issued or resumed. */
export const batchesKey = (yearId: number) => ["permits", "batches", yearId] as const;

/** The year's batches, the latest first, with their counts. */
export function useBatches(yearId: number) {
  return useQuery({
    queryKey: [...batchesKey(yearId), "list"],
    queryFn: () => api<Batch[]>(`/permits/batches/?year=${yearId}`),
  });
}

/** Who a semester's batch would issue a permit to and who it would leave out, writing nothing. */
export function useBatchPreview(yearId: number, semesterNo: number | null) {
  return useQuery({
    queryKey: [...batchesKey(yearId), "preview", semesterNo],
    queryFn: () =>
      api<BatchPreview>(`/permits/batches/preview/?year=${yearId}&semester_no=${semesterNo}`),
    enabled: semesterNo !== null,
  });
}

/** What a batch did: a permit or the reason left out, for every registration it met. */
export function useBatchReport(yearId: number, batchId: number) {
  return useQuery({
    queryKey: [...batchesKey(yearId), "report", batchId],
    queryFn: () => api<BatchReport>(`/permits/batches/${batchId}/`),
  });
}

export const BATCH_STATE: Record<Batch["status"], StatusKey> = {
  running: "batch.running",
  done: "batch.done",
};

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
