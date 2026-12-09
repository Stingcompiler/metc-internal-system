import { useMutation, useQueryClient } from "@tanstack/react-query";
import QRCode from "qrcode";
import { useEffect, useState } from "react";
import type { FormEvent } from "react";

import { api, ApiError } from "../api/client";
import type { Schemas } from "../api/client";
import { t } from "../i18n";
import { useMe, usePermissions } from "../session/useMe";
import { Alert } from "../ui/Alert";
import { Button } from "../ui/Button";
import { CopyField } from "../ui/CopyField";
import { Field } from "../ui/Field";
import { DevicesSection, PinSection, PolicySection } from "./SecurityLockSections";

/** The setup address drawn as an image the authenticator app can scan. */
function useQrImage(uri: string | undefined): string | null {
  const [image, setImage] = useState<string | null>(null);
  useEffect(() => {
    let cancelled = false;
    if (!uri) {
      return;
    }
    void QRCode.toString(uri, { type: "svg", margin: 1 }).then((svg) => {
      if (!cancelled) {
        setImage(`data:image/svg+xml;utf8,${encodeURIComponent(svg)}`);
      }
    });
    return () => {
      cancelled = true;
    };
  }, [uri]);
  return uri ? image : null;
}

function MfaSection() {
  const me = useMe();
  const queryClient = useQueryClient();
  const [code, setCode] = useState("");
  const [codeMissing, setCodeMissing] = useState(false);

  const setup = useMutation({
    mutationFn: () => api<Schemas["MfaSetup"]>("/auth/mfa/setup/", { method: "POST" }),
  });
  const confirm = useMutation({
    mutationFn: () =>
      api<Schemas["RecoveryCodes"]>("/auth/mfa/confirm/", {
        method: "POST",
        body: { code: code.trim() },
      }),
  });
  const qr = useQrImage(setup.data?.otpauth_uri);

  function submit(event: FormEvent) {
    event.preventDefault();
    if (!code.trim()) {
      setCodeMissing(true);
      return;
    }
    setCodeMissing(false);
    confirm.mutate();
  }

  async function finish() {
    // Only now does the rest of the app learn the factor is on, so the codes stay on screen.
    await queryClient.invalidateQueries({ queryKey: ["me"] });
  }

  const failure = confirm.error instanceof ApiError ? confirm.error : null;
  const setupFailure = setup.error instanceof ApiError ? setup.error : null;

  if (confirm.data) {
    const codes = confirm.data.recovery_codes;
    return (
      <>
        <h1 className="m-0 text-xl font-bold text-heading wide:text-2xl">{t("mfa.recoveryTitle")}</h1>
        <Alert tone="warning">{t("mfa.recoveryBody")}</Alert>
        <ul
          className="m-0 grid list-none grid-cols-2 gap-2 card"
          aria-label={t("mfa.recoveryTitle")}
        >
          {codes.map((recovery) => (
            <li key={recovery}>
              <bdi dir="ltr" className="font-semibold tabular-nums">
                {recovery}
              </bdi>
            </li>
          ))}
        </ul>
        <CopyField id="recovery-codes" label={t("mfa.recoveryCopy")} value={codes.join(" ")} />
        <Button onClick={() => void finish()}>{t("mfa.recoveryDone")}</Button>
      </>
    );
  }

  if (me.data?.mfa_enabled) {
    return (
      <>
        <h1 className="m-0 text-xl font-bold text-heading wide:text-2xl">{t("mfa.title")}</h1>
        <Alert tone="success">{t("mfa.enabled")}</Alert>
      </>
    );
  }

  return (
    <>
      <h1 className="m-0 text-xl font-bold text-heading wide:text-2xl">{t("mfa.title")}</h1>
      {me.data?.mfa_required && <Alert tone="warning">{t("mfa.requiredNotice")}</Alert>}
      <p className="m-0 text-base text-muted">{t("mfa.intro")}</p>
      {setupFailure && <Alert tone="danger">{setupFailure.message}</Alert>}

      {!setup.data ? (
        <Button busy={setup.isPending} onClick={() => setup.mutate()}>
          {t("mfa.start")}
        </Button>
      ) : (
        <form
          onSubmit={submit}
          noValidate
          className="grid gap-4 card"
        >
          <div className="grid justify-items-center gap-2">
            <p className="m-0 text-base font-semibold">{t("mfa.scan")}</p>
            {qr && (
              <img
                src={qr}
                alt={t("mfa.qrAlt")}
                width={200}
                height={200}
                className="rounded-field bg-on-primary p-2"
              />
            )}
            <a href={setup.data.otpauth_uri} className="text-base text-link">
              {t("mfa.openApp")}
            </a>
          </div>
          <CopyField id="mfa-secret" label={t("mfa.secret")} value={setup.data.secret} />
          <Field
            id="mfa-code"
            label={t("mfa.code")}
            dir="ltr"
            inputMode="numeric"
            autoComplete="one-time-code"
            value={code}
            onChange={(event) => setCode(event.target.value)}
            error={codeMissing ? t("field.required") : failure?.message}
          />
          <Button type="submit" busy={confirm.isPending}>
            {t("mfa.confirm")}
          </Button>
        </form>
      )}
    </>
  );
}

/**
 * The account's own security: the second factor, then the security PIN, the trusted devices
 * and, for the system admin, the college's idle lock. Until a role's required second factor
 * is on, the server opens nothing else, so neither does the page.
 */
export function SecurityPage() {
  const me = useMe();
  const { can } = usePermissions();
  const settled = me.data !== undefined && (!me.data.mfa_required || me.data.mfa_enabled);
  return (
    <>
      <MfaSection />
      {settled && (
        <>
          <PinSection />
          <DevicesSection />
          {can("accounts.manage") && <PolicySection />}
        </>
      )}
    </>
  );
}
