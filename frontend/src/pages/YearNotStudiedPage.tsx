import { useMutation, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import type { FormEvent } from "react";
import { Link, useNavigate } from "react-router";

import { api, ApiError } from "../api/client";
import { isGeneral } from "../api/college";
import type { Year } from "../api/college";
import { parseWhole } from "../design/format";
import { t } from "../i18n";
import { Alert } from "../ui/Alert";
import { Button } from "../ui/Button";
import { Field } from "../ui/Field";

/**
 * A year the whole college did not study in, recorded closed from the start with why
 * and on what reference. It cannot be changed after, so the form says so before it is sent.
 */
export function YearNotStudiedPage() {
  const navigate = useNavigate();
  const queryClient = useQueryClient();
  const [startYear, setStartYear] = useState("");
  const [reason, setReason] = useState("");
  const [reference, setReference] = useState("");
  const [problems, setProblems] = useState<Record<string, string>>({});

  const record = useMutation({
    mutationFn: () =>
      api<Year>("/college/years/not-studied/", {
        method: "POST",
        body: { start_year: parseWhole(startYear), reason, reference },
      }),
    onSuccess: async (year) => {
      await queryClient.invalidateQueries({ queryKey: ["years"] });
      await navigate(`/college/years/${year.id}`, { replace: true, state: { created: true } });
    },
  });
  const failure = record.error instanceof ApiError ? record.error : null;
  const existing = failure?.code === "YEAR_EXISTS" ? failure.currentState.year_id : undefined;

  function submit(event: FormEvent) {
    event.preventDefault();
    const found: Record<string, string> = {};
    const year = parseWhole(startYear);
    if (!startYear.trim()) found.start_year = t("field.required");
    else if (year === null || year < 1000 || year > 9999) {
      found.start_year = t("yearNew.startYearInvalid");
    }
    if (!reason.trim()) found.reason = t("field.required");
    if (!reference.trim()) found.reference = t("field.required");
    setProblems(found);
    if (Object.keys(found).length === 0) {
      record.mutate();
    }
  }

  return (
    <>
      <h1 className="m-0 text-xl font-bold text-heading wide:text-2xl">{t("yearNotStudied.title")}</h1>
      <p className="m-0 text-base text-muted">{t("yearNotStudied.intro")}</p>
      {isGeneral(failure) && (
        <Alert tone="danger">
          {failure.message}
          {typeof existing === "number" && (
            <>
              {" "}
              <Link to={`/college/years/${existing}`} className="font-semibold text-danger-text">
                {t("yearNew.openExisting")}
              </Link>
            </>
          )}
        </Alert>
      )}
      <form onSubmit={submit} noValidate className="grid gap-4 card">
        <Field
          id="not-studied-start"
          label={t("yearNew.startYear")}
          hint={t("yearNotStudied.startYearHint")}
          inputMode="numeric"
          autoComplete="off"
          value={startYear}
          onChange={(event) => setStartYear(event.target.value)}
          error={problems.start_year || failure?.fieldErrors.start_year?.[0]}
        />
        <Field
          id="not-studied-reason"
          label={t("yearNotStudied.reason")}
          hint={t("yearNotStudied.reasonHint")}
          autoComplete="off"
          maxLength={300}
          value={reason}
          onChange={(event) => setReason(event.target.value)}
          error={problems.reason || failure?.fieldErrors.reason?.[0]}
        />
        <Field
          id="not-studied-reference"
          label={t("yearNotStudied.reference")}
          hint={t("yearNotStudied.referenceHint")}
          autoComplete="off"
          maxLength={120}
          value={reference}
          onChange={(event) => setReference(event.target.value)}
          error={problems.reference || failure?.fieldErrors.reference?.[0]}
        />
        <Alert tone="warning">{t("yearNotStudied.confirm")}</Alert>
        <Button type="submit" busy={record.isPending}>
          {t("yearNotStudied.submit")}
        </Button>
      </form>
      <Link to="/college" className="text-base text-link">
        {t("common.back")}
      </Link>
    </>
  );
}
