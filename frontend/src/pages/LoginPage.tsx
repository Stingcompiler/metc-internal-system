import { useState } from "react";
import type { FormEvent } from "react";
import { Link } from "react-router";

import { ApiError } from "../api/client";
import { t } from "../i18n";
import { useSession } from "../session/SessionProvider";
import { Alert } from "../ui/Alert";
import { Button } from "../ui/Button";
import { Field } from "../ui/Field";
import { CheckField } from "../ui/CheckField";
import { PageFrame } from "../ui/PageFrame";
import { PasswordField } from "../ui/PasswordField";
import { ServerStatus } from "../ui/ServerStatus";
import { useArrival } from "../ui/useArrival";

export function LoginPage() {
  const { signIn } = useSession();
  const { passwordSaved } = useArrival<"passwordSaved">();

  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [otp, setOtp] = useState("");
  const [needsOtp, setNeedsOtp] = useState(false);
  const [trustDevice, setTrustDevice] = useState(false);
  const [busy, setBusy] = useState(false);
  const [failure, setFailure] = useState<ApiError | null>(null);
  const [missing, setMissing] = useState<{ email?: boolean; password?: boolean; otp?: boolean }>(
    {},
  );

  async function submit(event: FormEvent) {
    event.preventDefault();
    const blanks = { email: !email.trim(), password: !password, otp: needsOtp && !otp.trim() };
    setMissing(blanks);
    if (blanks.email || blanks.password || blanks.otp) {
      return;
    }
    setBusy(true);
    setFailure(null);
    try {
      await signIn(email.trim(), password, needsOtp ? otp.trim() : undefined, trustDevice);
    } catch (error) {
      const refusal = error instanceof ApiError ? error : new ApiError(0, {});
      if (refusal.code === "MFA_CODE_REQUIRED") {
        // The password was right. This is the second step, not an error.
        setNeedsOtp(true);
      } else {
        setFailure(refusal);
      }
      setBusy(false);
    }
  }

  const fieldError = (name: "email" | "password") =>
    missing[name] ? t("field.required") : failure?.fieldErrors[name]?.[0];
  const wrongCode = failure?.code === "INVALID_MFA_CODE";

  return (
    <PageFrame title={t("login.title")} lead={t("login.lead")}>
      <ServerStatus />
      {passwordSaved && !failure && <Alert tone="success">{t("login.passwordSaved")}</Alert>}
      {failure && !wrongCode && Object.keys(failure.fieldErrors).length === 0 && (
        <Alert tone="danger">{failure.message}</Alert>
      )}
      <div className="grid gap-4 card wide:[--card-p:1.5rem]">
        <form onSubmit={(event) => void submit(event)} noValidate className="grid gap-4">
          <Field
            id="login-email"
            label={t("login.email")}
            type="email"
            dir="ltr"
            autoComplete="username"
            inputMode="email"
            value={email}
            onChange={(event) => setEmail(event.target.value)}
            error={fieldError("email")}
          />
          <PasswordField
            id="login-password"
            label={t("login.password")}
            autoComplete="current-password"
            value={password}
            onChange={(event) => setPassword(event.target.value)}
            error={fieldError("password")}
          />
          {needsOtp && (
            <Field
              id="login-otp"
              label={t("login.otp")}
              hint={t("login.otpHint")}
              dir="ltr"
              autoComplete="one-time-code"
              inputMode="text"
              autoFocus
              value={otp}
              onChange={(event) => setOtp(event.target.value)}
              error={missing.otp ? t("field.required") : wrongCode ? failure?.message : undefined}
            />
          )}
          <div className="grid gap-1">
            <CheckField
              id="login-trust"
              label={t("login.trustDevice")}
              aria-describedby="login-trust-hint"
              checked={trustDevice}
              onChange={(event) => setTrustDevice(event.target.checked)}
            />
            <p id="login-trust-hint" className="m-0 ps-8 text-sm text-muted">
              {t("login.trustDeviceHint")}
            </p>
          </div>
          <Button type="submit" busy={busy}>
            {t("login.submit")}
          </Button>
        </form>
        {/* The other way in, for an employee given a code instead of a password. */}
        <p className="m-0 border-t border-line pt-4 text-center">
          <Link to="/set-password" className="text-base text-link">
            {t("login.setPasswordLink")}
          </Link>
        </p>
      </div>
    </PageFrame>
  );
}
