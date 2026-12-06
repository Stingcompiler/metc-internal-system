import { useState } from "react";
import type { FormEvent } from "react";
import { Link, useLocation, useNavigate } from "react-router";

import { api, ApiError } from "../api/client";
import { t } from "../i18n";
import { Alert } from "../ui/Alert";
import { Button } from "../ui/Button";
import { Field } from "../ui/Field";
import { PageFrame } from "../ui/PageFrame";

/**
 * The setup link carries the address and code after the "#", which browsers
 * never send to a server, so the code stays out of access logs.
 */
function fromFragment(hash: string): { email: string; code: string } {
  const values = new URLSearchParams(hash.replace(/^#/, ""));
  return { email: values.get("email") ?? "", code: values.get("code") ?? "" };
}

export function SetPasswordPage() {
  const navigate = useNavigate();
  const prefilled = fromFragment(useLocation().hash);

  const [email, setEmail] = useState(prefilled.email);
  const [code, setCode] = useState(prefilled.code);
  const [password, setPassword] = useState("");
  const [confirm, setConfirm] = useState("");
  const [busy, setBusy] = useState(false);
  const [failure, setFailure] = useState<ApiError | null>(null);
  const [problems, setProblems] = useState<Record<string, string>>({});

  async function submit(event: FormEvent) {
    event.preventDefault();
    const found: Record<string, string> = {};
    if (!email.trim()) found.email = t("field.required");
    if (!code.trim()) found.code = t("field.required");
    if (!password) found.password = t("field.required");
    if (password && confirm !== password) found.confirm = t("setPassword.mismatch");
    setProblems(found);
    if (Object.keys(found).length > 0) {
      return;
    }
    setBusy(true);
    setFailure(null);
    try {
      await api<void>("/auth/set-password/", {
        method: "POST",
        body: { email: email.trim(), code: code.trim(), password },
        auth: false,
      });
      await navigate("/login", { replace: true, state: { passwordSaved: true } });
    } catch (error) {
      setFailure(error instanceof ApiError ? error : new ApiError(0, {}));
      setBusy(false);
    }
  }

  const fieldError = (name: string) => problems[name] ?? failure?.fieldErrors[name]?.[0];

  return (
    <PageFrame title={t("setPassword.title")}>
      <p className="m-0 text-base text-muted">{t("setPassword.intro")}</p>
      {failure && Object.keys(failure.fieldErrors).length === 0 && (
        <Alert tone="danger">{failure.message}</Alert>
      )}
      <form
        onSubmit={(event) => void submit(event)}
        noValidate
        className="grid gap-4 rounded-control border border-line bg-surface p-4 wide:p-6"
      >
        <Field
          id="setup-email"
          label={t("login.email")}
          type="email"
          dir="ltr"
          autoComplete="username"
          value={email}
          onChange={(event) => setEmail(event.target.value)}
          error={fieldError("email")}
        />
        <Field
          id="setup-code"
          label={t("setPassword.code")}
          dir="ltr"
          autoComplete="off"
          value={code}
          onChange={(event) => setCode(event.target.value)}
          error={fieldError("code")}
        />
        <Field
          id="setup-password"
          label={t("setPassword.password")}
          hint={t("setPassword.passwordHint")}
          type="password"
          dir="ltr"
          autoComplete="new-password"
          value={password}
          onChange={(event) => setPassword(event.target.value)}
          error={fieldError("password")}
        />
        <Field
          id="setup-confirm"
          label={t("setPassword.confirm")}
          type="password"
          dir="ltr"
          autoComplete="new-password"
          value={confirm}
          onChange={(event) => setConfirm(event.target.value)}
          error={fieldError("confirm")}
        />
        <Button type="submit" busy={busy}>
          {t("setPassword.submit")}
        </Button>
      </form>
      <Link to="/login" className="text-base text-link">
        {t("setPassword.backToLogin")}
      </Link>
    </PageFrame>
  );
}
