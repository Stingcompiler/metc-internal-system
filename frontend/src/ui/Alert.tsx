import type { ReactNode } from "react";

import type { Tone } from "../design/status";

const TONE: Record<Tone, string> = {
  success: "bg-success-bg text-success-text",
  info: "bg-info-bg text-info-text",
  warning: "bg-warning-bg text-warning-text",
  danger: "bg-danger-bg text-danger-text",
  neutral: "bg-neutral-bg text-neutral-text",
};

/** An error stays where it happened until it is dealt with; it is announced at once. */
export function Alert({ tone, children }: { tone: Tone; children: ReactNode }) {
  return (
    <div
      role={tone === "danger" ? "alert" : "status"}
      className={`rounded-control px-3 py-2 text-base ${TONE[tone]}`}
    >
      {children}
    </div>
  );
}
