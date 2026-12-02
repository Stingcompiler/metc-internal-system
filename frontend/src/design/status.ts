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
} as const satisfies Record<string, { label: MessageKey; tone: Tone }>;

export type StatusKey = keyof typeof STATUS;
