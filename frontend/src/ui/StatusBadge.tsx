import { STATUS, type StatusKey, type Tone } from "../design/status";
import { t } from "../i18n";

const TONE_CLASSES: Record<Tone, string> = {
  success: "bg-success-bg text-success-text",
  info: "bg-info-bg text-info-text",
  warning: "bg-warning-bg text-warning-text",
  danger: "bg-danger-bg text-danger-text",
  neutral: "bg-neutral-bg text-neutral-text",
};

/** A state is always shown as text; colour only supports it. */
export function StatusBadge({ status }: { status: StatusKey }) {
  const { label, tone } = STATUS[status];
  return (
    <span
      className={`inline-flex items-center whitespace-nowrap rounded-pill px-3 py-0.5 text-xs ${TONE_CLASSES[tone]}`}
      data-tone={tone}
    >
      {t(label)}
    </span>
  );
}
