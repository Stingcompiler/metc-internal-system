import * as Dialog from "@radix-ui/react-dialog";
import { ChevronDown, Download, Lock, LockKeyhole } from "lucide-react";
import { useState } from "react";
import { Link } from "react-router";

import { api } from "../api/client";
import type { ThemePreference } from "../design/theme";
import { t } from "../i18n";
import { useAccount, useSession } from "../session/SessionProvider";
import { Button } from "./Button";
import { useInstall } from "./install";
import { ThemeSwitch } from "./ThemeSwitch";

/**
 * The signed-in employee's name in the header, which opens what belongs to them and not to
 * the work: how the interface looks, and the security of the account. A sheet from the foot
 * of a phone; a panel under the name on a wider screen.
 */
export function AccountMenu() {
  const account = useAccount();
  const [open, setOpen] = useState(false);
  const install = useInstall();
  const { lockNow } = useSession();

  function saveTheme(preference: ThemePreference) {
    // The device already switched; the account remembers it for other devices.
    void api("/auth/me/theme/", { method: "PUT", body: { ui_theme: preference } }).catch(() => {});
  }

  return (
    <Dialog.Root open={open} onOpenChange={setOpen}>
      <Dialog.Trigger className="flex min-h-11 min-w-0 cursor-pointer items-center gap-2 rounded-control border-0 bg-transparent px-1 text-start text-sm text-inherit transition-colors hover:bg-sidebar-active/60 motion-reduce:transition-none tablet:gap-3 tablet:px-2 tablet:text-base tablet:hover:bg-neutral-bg">
        <span
          aria-hidden
          className="hidden size-9 shrink-0 place-items-center rounded-pill bg-info-bg text-base font-bold text-info-text tablet:grid"
        >
          {account.full_name.trim().charAt(0)}
        </span>
        <span className="min-w-0 truncate tablet:font-semibold tablet:text-heading">
          {account.full_name}
        </span>
        <ChevronDown aria-hidden className="size-4 shrink-0" strokeWidth={2} />
      </Dialog.Trigger>
      <Dialog.Portal>
        <Dialog.Overlay className="fixed inset-0 z-20 bg-scrim/60 tablet:bg-transparent" />
        {/* From a tablet up it opens at top-16, under the header, which is h-16 for that. */}
        <Dialog.Content
          dir="rtl"
          aria-describedby={undefined}
          className="fixed inset-x-0 bottom-0 z-30 grid gap-4 rounded-t-card border-t border-line bg-surface-raised p-4 text-ink card-raised tablet:inset-x-auto tablet:bottom-auto tablet:start-[8rem] tablet:top-16 tablet:w-80 tablet:rounded-card tablet:border wide:start-[16rem]"
        >
          <div className="grid gap-1">
            <Dialog.Title className="m-0 text-lg font-bold text-heading">
              {t("accountMenu.title")}
            </Dialog.Title>
            <p className="m-0 font-semibold">{account.full_name}</p>
            <p className="m-0 text-sm text-muted">
              <bdi dir="ltr">{account.email}</bdi>
            </p>
          </div>
          <ThemeSwitch onChoose={saveTheme} />
          <Link
            to="/security"
            onClick={() => setOpen(false)}
            className="flex min-h-11 items-center gap-3 border-t border-line pt-3 text-base text-ink no-underline hover:text-link"
          >
            <LockKeyhole aria-hidden className="size-5 shrink-0" strokeWidth={1.75} />
            {t("nav.security")}
          </Link>
          <button
            type="button"
            onClick={() => {
              setOpen(false);
              void lockNow();
            }}
            className="flex min-h-11 cursor-pointer items-center gap-3 border-0 border-t border-solid border-line bg-transparent px-0 pt-3 text-start text-base text-ink hover:text-link"
          >
            <Lock aria-hidden className="size-5 shrink-0" strokeWidth={1.75} />
            {t("lock.now")}
          </button>
          {install.kind === "offer" && (
            <div className="grid gap-1 border-t border-line pt-3">
              <Button variant="secondary" onClick={() => void install.install()}>
                <Download aria-hidden className="size-5 shrink-0" strokeWidth={1.75} />
                {t("install.action")}
              </Button>
              <p className="m-0 text-sm text-muted">{t("install.hint")}</p>
            </div>
          )}
          {install.kind === "ios" && (
            <p className="m-0 border-t border-line pt-3 text-sm text-muted">{t("install.ios")}</p>
          )}
          <Dialog.Close asChild>
            <Button variant="secondary">{t("common.close")}</Button>
          </Dialog.Close>
        </Dialog.Content>
      </Dialog.Portal>
    </Dialog.Root>
  );
}
