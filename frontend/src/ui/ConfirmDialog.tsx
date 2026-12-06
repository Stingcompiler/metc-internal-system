import * as Dialog from "@radix-ui/react-dialog";
import type { ReactNode } from "react";

import { t } from "../i18n";
import { Alert } from "./Alert";
import { Button } from "./Button";

interface ConfirmDialogProps {
  open: boolean;
  onOpenChange: (open: boolean) => void;
  title: string;
  description: string;
  children?: ReactNode;
  /** Omit for a dialog that only shows something and closes. */
  confirmLabel?: string;
  danger?: boolean;
  busy?: boolean;
  error?: string | null;
  onConfirm?: () => void;
}

/** A modal that traps focus and closes on Escape. Full screen on a phone. */
export function ConfirmDialog({
  open,
  onOpenChange,
  title,
  description,
  children,
  confirmLabel,
  danger = false,
  busy = false,
  error,
  onConfirm,
}: ConfirmDialogProps) {
  return (
    <Dialog.Root open={open} onOpenChange={onOpenChange}>
      <Dialog.Portal>
        <Dialog.Overlay className="fixed inset-0 z-20 bg-scrim/60" />
        <Dialog.Content
          dir="rtl"
          className="fixed inset-0 z-30 grid content-start gap-4 overflow-auto bg-surface-raised p-4 text-ink tablet:inset-auto tablet:start-1/2 tablet:top-24 tablet:w-[32rem] tablet:translate-x-1/2 tablet:rounded-card tablet:border tablet:border-line tablet:card-raised"
        >
          <Dialog.Title className="m-0 text-lg font-bold text-heading">{title}</Dialog.Title>
          <Dialog.Description className="m-0 text-base text-muted">{description}</Dialog.Description>
          {children}
          {error && <Alert tone="danger">{error}</Alert>}
          <div className="flex flex-wrap gap-2">
            {confirmLabel && onConfirm && (
              <Button variant={danger ? "danger" : "primary"} busy={busy} onClick={onConfirm}>
                {confirmLabel}
              </Button>
            )}
            <Dialog.Close asChild>
              <Button variant="secondary">
                {confirmLabel ? t("common.cancel") : t("common.close")}
              </Button>
            </Dialog.Close>
          </div>
        </Dialog.Content>
      </Dialog.Portal>
    </Dialog.Root>
  );
}
