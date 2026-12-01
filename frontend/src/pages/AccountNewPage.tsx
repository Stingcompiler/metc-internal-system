import { useMutation, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import type { FormEvent } from "react";
import { Link, useNavigate } from "react-router";

import { api, ApiError } from "../api/client";
import type { Schemas } from "../api/client";
import { t } from "../i18n";
import { Alert } from "../ui/Alert";
import { Button } from "../ui/Button";
import { Field } from "../ui/Field";

export function AccountNewPage() {
  const navigate = useNavigate();
  const queryClient = useQueryClient();
  const [fullName, setFullName] = useState("");
  const [email, setEmail] = useState("");
  const [missing, setMissing] = useState<{ full_name?: boolean; email?: boolean }>({});

  const create = useMutation({
    mutationFn: () =>
      api<Schemas["StaffAccount"]>("/identity/users/", {
        method: "POST",
        body: { full_name: fullName.trim(), email: email.trim() },
      }),
    onSuccess: async (account) => {
      await queryClient.invalidateQueries({ queryKey: ["accounts"] });
      await navigate(`/accounts/${account.id}`, { replace: true, state: { created: true } });
    },
  });
  const failure = create.error instanceof ApiError ? create.error : null;

  function submit(event: FormEvent) {
    event.preventDefault();
    const blanks = { full_name: !fullName.trim(), email: !email.trim() };
    setMissing(blanks);
    if (!blanks.full_name && !blanks.email) {
      create.mutate();
    }
  }

  const fieldError = (name: "full_name" | "email") =>
    missing[name] ? t("field.required") : failure?.fieldErrors[name]?.[0];

  return (
    <>
      <h1 className="m-0 text-xl font-bold text-heading">{t("accountNew.title")}</h1>
      <p className="m-0 text-base text-muted">{t("accountNew.intro")}</p>
      {failure && Object.keys(failure.fieldErrors).length === 0 && (
        <Alert tone="danger">{failure.message}</Alert>
      )}
      <form
        onSubmit={submit}
        noValidate
        className="grid gap-4 rounded-control border border-line bg-surface p-4"
      >
        <Field
          id="account-full-name"
          label={t("accountNew.fullName")}
          hint={t("accountNew.fullNameHint")}
          autoComplete="off"
          value={fullName}
          onChange={(event) => setFullName(event.target.value)}
          error={fieldError("full_name")}
        />
        <Field
          id="account-email"
          label={t("login.email")}
          type="email"
          dir="ltr"
          autoComplete="off"
          inputMode="email"
          value={email}
          onChange={(event) => setEmail(event.target.value)}
          error={fieldError("email")}
        />
        <Button type="submit" busy={create.isPending}>
          {t("accountNew.submit")}
        </Button>
      </form>
      <Link to="/accounts" className="text-base text-link">
        {t("common.back")}
      </Link>
    </>
  );
}
