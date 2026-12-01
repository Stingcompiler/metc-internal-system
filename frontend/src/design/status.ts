import type { MessageKey } from "../i18n";

export type Tone = "success" | "info" | "warning" | "danger" | "neutral";

/** Single source for how a state is worded and coloured. New states are added here. */
export const STATUS = {
  "server.checking": { label: "server.checking", tone: "info" },
  "server.online": { label: "server.online", tone: "success" },
  "server.offline": { label: "server.offline", tone: "danger" },
} as const satisfies Record<string, { label: MessageKey; tone: Tone }>;

export type StatusKey = keyof typeof STATUS;
