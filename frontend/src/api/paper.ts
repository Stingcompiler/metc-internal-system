import { useQuery } from "@tanstack/react-query";

import type { StatusKey } from "../design/status";
import type { MessageKey } from "../i18n";
import { api } from "./client";
import type { Schemas } from "./client";

/** A receipt written on paper while the system was out of reach, and what posting made of it. */
export type PaperReceipt = Schemas["EmergencyReceipt"];
export type PaperOutcome = Schemas["EmergencyReceiptOutcomeEnum"];

export const PAPER_STATE: Record<PaperOutcome, StatusKey> = {
  allocated: "paper.allocated",
  credited: "paper.credited",
  held: "paper.held",
};

/** Where a paper stands: its outcome, and for credit what finance decided on it. */
export function paperState(paper: PaperReceipt): StatusKey {
  if (paper.review === "released") {
    return "paper.released";
  }
  if (paper.review === "rejected") {
    return "paper.rejected";
  }
  return PAPER_STATE[paper.outcome];
}

/** Why a paper did not collect the permit it names, as the server gives it. */
export const PAPER_REASON: Record<string, MessageKey> = {
  PERMIT_COLLECTED: "paper.reasonPermitCollected",
  PERMIT_CANCELLED: "paper.reasonPermitCancelled",
  PERMIT_REPLACED: "paper.reasonPermitReplaced",
  PERMIT_EXPIRED: "paper.reasonPermitExpired",
  PERMIT_NOT_ISSUED_YET: "paper.reasonPermitNotIssuedYet",
  YEAR_CLOSED: "paper.reasonYearClosed",
  AMOUNT_DIFFERS: "paper.reasonAmountDiffers",
  CHARGE_CHANGED: "paper.reasonChargeChanged",
  AFTER_COUNT: "paper.reasonAfterCount",
  CURRENCY_DIFFERS: "paper.reasonCurrencyDiffers",
  PERMIT_NOT_FOUND: "paper.reasonPermitNotFound",
  NO_PERMIT: "paper.reasonNoPermit",
  STUDENT_MISMATCH: "paper.reasonStudentMismatch",
  STUDENT_UNKNOWN: "paper.reasonStudentUnknown",
};

export const PAPER_LIST = ["receipts", "paper", "list"] as const;
export const paperKey = (id: number) => ["receipts", "paper", id] as const;

export function usePaperReceipt(id: number) {
  return useQuery({
    queryKey: paperKey(id),
    queryFn: () => api<PaperReceipt>(`/payments/emergency-receipts/${id}/`),
  });
}
