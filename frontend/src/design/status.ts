import type { MessageKey } from "../i18n";

export type Tone = "success" | "info" | "warning" | "danger" | "neutral";

/** Single source for how a state is worded and coloured. New states are added here. */
export const STATUS = {
  "server.checking": { label: "server.checking", tone: "info" },
  "server.online": { label: "server.online", tone: "success" },
  "server.offline": { label: "server.offline", tone: "danger" },
  "account.active": { label: "account.active", tone: "success" },
  "account.inactive": { label: "account.inactive", tone: "neutral" },
  "account.noPassword": { label: "account.noPassword", tone: "warning" },
  "account.mfaOn": { label: "account.mfaOn", tone: "info" },
  "grant.pending": { label: "grant.pending", tone: "info" },
  "grant.approved": { label: "grant.approved", tone: "success" },
  "grant.rejected": { label: "grant.rejected", tone: "danger" },
  "grant.cancelled": { label: "grant.cancelled", tone: "neutral" },
  "year.open": { label: "year.open", tone: "success" },
  "year.closed": { label: "year.closed", tone: "neutral" },
  "program.inactive": { label: "program.inactive", tone: "neutral" },
  "expenseType.inactive": { label: "expenseType.inactive", tone: "neutral" },
  "admission.docsPending": { label: "admission.docsPending", tone: "warning" },
  "enrollment.frozen": { label: "enrollment.frozen", tone: "neutral" },
  "enrollment.withdrawn": { label: "enrollment.withdrawn", tone: "neutral" },
  "enrollment.graduated": { label: "enrollment.graduated", tone: "neutral" },
  "enrollment.transferred": { label: "enrollment.transferred", tone: "neutral" },
  "enrollment.financially_suspended": {
    label: "enrollment.financially_suspended",
    tone: "danger",
  },
  "enrollment.requestPending": { label: "enrollment.requestPending", tone: "warning" },
  "enrollment.externalExaminee": { label: "enrollment.externalExaminee", tone: "info" },
  "payment.unregistered": { label: "payment.unregistered", tone: "neutral" },
  "payment.registered": { label: "payment.registered", tone: "info" },
  "payment.fully_registered": { label: "payment.fully_registered", tone: "success" },
  "permit.issued": { label: "permit.issued", tone: "info" },
  "permit.collected": { label: "permit.collected", tone: "success" },
  "permit.cancelled": { label: "permit.cancelled", tone: "neutral" },
  "permit.replaced": { label: "permit.replaced", tone: "neutral" },
  "permit.expired": { label: "permit.expired", tone: "warning" },
  "decision.awaiting_payment": { label: "decision.awaiting_payment", tone: "warning" },
  "decision.approved": { label: "decision.approved", tone: "success" },
  "decision.cancelled": { label: "decision.cancelled", tone: "neutral" },
  "batch.running": { label: "batch.running", tone: "warning" },
  "batch.done": { label: "batch.done", tone: "success" },
  "cash.open": { label: "cash.open", tone: "success" },
  "cash.closed": { label: "cash.closed", tone: "neutral" },
  "transfer.pending": { label: "transfer.pending", tone: "warning" },
  "paper.allocated": { label: "paper.allocated", tone: "success" },
  "paper.credited": { label: "paper.credited", tone: "warning" },
  "paper.held": { label: "paper.held", tone: "warning" },
} as const satisfies Record<string, { label: MessageKey; tone: Tone }>;

export type StatusKey = keyof typeof STATUS;
