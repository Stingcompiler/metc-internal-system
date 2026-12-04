import { t } from "../i18n";
import type { MessageKey } from "../i18n";
import { Button } from "./Button";

interface Props {
  /** True while the command is being sent again to learn how it ended. */
  checking: boolean;
  onCheck: () => void;
  /** What the clerk does not know yet, naming the document this command makes. */
  lost?: MessageKey;
}

/**
 * Stands in for the confirm button once a command was sent and its answer was lost.
 * It sends the same command with the same attempt key, so the server answers with what
 * the first one did, or does it now; it never makes a second document.
 */
export function PendingAttempt({ checking, onCheck, lost = "attempt.lost" }: Props) {
  return (
    <div className="grid gap-2 rounded-control bg-warning-bg p-3 text-warning-text">
      <p className="m-0" role="status">
        {t(checking ? "attempt.checking" : lost)}
      </p>
      <Button variant="secondary" busy={checking} onClick={onCheck} className="justify-self-start">
        {t("attempt.check")}
      </Button>
    </div>
  );
}
