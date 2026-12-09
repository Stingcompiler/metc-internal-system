import { useEffect, useState } from "react";

import { t } from "../i18n";
import { useSession } from "../session/SessionProvider";
import { Button } from "./Button";

/**
 * When anything was last done in any tab of this browser. A time alone: tabs share it so
 * that working in one keeps the others open, and the lock comes to all of them at once.
 */
const LAST_ACTIVITY = "metc.lastActivity";
const WARN_SECONDS = 60;
/** Writing on every key would be wasted: a few seconds early or late changes nothing. */
const WRITE_EVERY_MS = 5_000;
const ACTIVITY = ["pointerdown", "keydown", "wheel", "touchstart"] as const;

function lastActivity(): number {
  return Number(localStorage.getItem(LAST_ACTIVITY)) || 0;
}

function touch(): void {
  localStorage.setItem(LAST_ACTIVITY, String(Date.now()));
}

/**
 * Locks the screen after the college's idle minutes, with a minute's warning first. Any
 * key, tap or scroll in any tab counts as work.
 */
export function IdleLock({ minutes }: { minutes: number }) {
  const { lockNow } = useSession();
  const [left, setLeft] = useState<number | null>(null);

  useEffect(() => {
    touch();
    let written = Date.now();
    const active = () => {
      if (Date.now() - written >= WRITE_EVERY_MS) {
        written = Date.now();
        touch();
      }
    };
    for (const kind of ACTIVITY) {
      window.addEventListener(kind, active, { passive: true, capture: true });
    }
    const tick = window.setInterval(() => {
      const remaining = Math.ceil((lastActivity() + minutes * 60_000 - Date.now()) / 1000);
      if (remaining <= 0) {
        window.clearInterval(tick);
        void lockNow();
      } else {
        setLeft(remaining <= WARN_SECONDS ? remaining : null);
      }
    }, 1_000);
    return () => {
      window.clearInterval(tick);
      for (const kind of ACTIVITY) {
        window.removeEventListener(kind, active, { capture: true });
      }
    };
  }, [minutes, lockNow]);

  if (left === null) {
    return null;
  }
  return (
    <div
      role="alertdialog"
      aria-labelledby="idle-title"
      aria-describedby="idle-body"
      className="fixed inset-x-4 bottom-4 z-40 grid gap-3 rounded-card border border-line bg-surface-raised p-4 text-ink card-raised tablet:inset-x-auto tablet:end-4 tablet:w-96"
    >
      <p id="idle-title" className="m-0 font-bold text-heading">
        {t("lock.warningTitle")}
      </p>
      <p id="idle-body" className="m-0 text-base">
        {t("lock.warning").replace("{seconds}", String(left))}
      </p>
      <Button
        autoFocus
        onClick={() => {
          touch();
          setLeft(null);
        }}
      >
        {t("lock.stay")}
      </Button>
    </div>
  );
}
