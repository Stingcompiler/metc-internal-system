import { useEffect, useState } from "react";
import type { FormEvent } from "react";

import { ApiError } from "../api/client";
import type { LockState } from "../api/client";
import { t } from "../i18n";
import { useSession } from "../session/SessionProvider";
import { Alert } from "./Alert";
import { Button } from "./Button";
import { useOnline } from "./ConnectionNotice";
import { Field } from "./Field";
import { PageFrame } from "./PageFrame";
import { PasswordField } from "./PasswordField";

/**
 * Covers everything while the session is locked: the page underneath is hidden and
 * unreachable, and the server refuses its token until the PIN or the password opens it.
 */
export function LockScreen({ lock }: { lock: LockState }) {
  const { unlock, signOut } = useSession();
  const [usePin, setUsePin] = useState(lock.pin_available);
  const [secret, setSecret] = useState("");
  const [missing, setMissing] = useState(false);
  const [busy, setBusy] = useState(false);
  const [failure, setFailure] = useState<ApiError | null>(null);
  const online = useOnline();

  // The screen follows the server: a PIN refused too often leaves the password only, and a
  // screen locked while the server was out of reach offers the PIN once it says there is one.
  useEffect(() => {
    setUsePin(lock.pin_available);
  }, [lock.pin_available]);

  async function submit(event: FormEvent) {
    event.preventDefault();
    if (!secret) {
      setMissing(true);
      return;
    }
    setMissing(false);
    setBusy(true);
    setFailure(null);
    try {
      await unlock(usePin ? { pin: secret.trim() } : { password: secret });
    } catch (error) {
      const refusal = error instanceof ApiError ? error : new ApiError(0, {});
      setFailure(refusal);
      setSecret("");
      if (refusal.code === "PIN_EXHAUSTED" || refusal.code === "PIN_NOT_AVAILABLE") {
        setUsePin(false);
      }
      setBusy(false);
    }
  }

  function switchTo(pin: boolean) {
    setUsePin(pin);
    setSecret("");
    setMissing(false);
    setFailure(null);
  }

  const error = missing ? t("field.required") : failure?.message;
  return (
    <div
      role="dialog"
      aria-modal="true"
      aria-label={t("lock.title")}
      className="fixed inset-0 z-50 overflow-y-auto bg-canvas"
    >
      <PageFrame title={t("lock.title")} lead={t("lock.lead")}>
        <div className="grid gap-4 card wide:[--card-p:1.5rem]">
          <div className="grid gap-1">
            <p className="m-0 font-semibold text-heading">{lock.full_name}</p>
            <p className="m-0 text-sm text-muted">
              <bdi dir="ltr">{lock.email}</bdi>
            </p>
          </div>
          {!online && <Alert tone="warning">{t("lock.offline")}</Alert>}
          <form onSubmit={(event) => void submit(event)} noValidate className="grid gap-4">
            {usePin ? (
              <Field
                autoFocus
                id="lock-pin"
                label={t("lock.pin")}
                hint={t("lock.pinHint").replace("{length}", String(lock.pin_length ?? 6))}
                dir="ltr"
                type="password"
                inputMode="numeric"
                autoComplete="off"
                maxLength={lock.pin_length ?? 8}
                value={secret}
                onChange={(event) => setSecret(event.target.value.replace(/\D/g, ""))}
                error={error}
              />
            ) : (
              <PasswordField
                autoFocus
                id="lock-password"
                label={t("lock.password")}
                autoComplete="current-password"
                value={secret}
                onChange={(event) => setSecret(event.target.value)}
                error={error}
              />
            )}
            <Button type="submit" busy={busy}>
              {t("lock.open")}
            </Button>
          </form>
          {lock.pin_available && (
            <Button variant="secondary" onClick={() => switchTo(!usePin)}>
              {usePin ? t("lock.usePassword") : t("lock.usePin")}
            </Button>
          )}
          <div className="grid gap-1 border-t border-line pt-4">
            <Button variant="secondary" onClick={() => void signOut()}>
              {t("lock.signOut")}
            </Button>
            <p className="m-0 text-sm text-muted">{t("lock.signOutHint")}</p>
          </div>
        </div>
        {failure && failure.code === "PIN_EXHAUSTED" && (
          <Alert tone="warning">{failure.message}</Alert>
        )}
      </PageFrame>
    </div>
  );
}
