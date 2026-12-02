import { useMutation, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import type { FormEvent } from "react";
import { Link, useNavigate } from "react-router";

import { api, ApiError } from "../api/client";
import { amountError, amountProblems, amountRows, CHARGING, isGeneral } from "../api/college";
import type { Charging, Year } from "../api/college";
import { parseWhole } from "../design/format";
import { t } from "../i18n";
import { Alert } from "../ui/Alert";
import { Button } from "../ui/Button";
import { Field } from "../ui/Field";
import { MoneyField } from "../ui/MoneyField";

export function YearNewPage() {
  const navigate = useNavigate();
  const queryClient = useQueryClient();
  const [startYear, setStartYear] = useState("");
  const [fee, setFee] = useState<Record<Charging, string>>({ SDG: "", USD: "" });
  const [firstStart, setFirstStart] = useState("");
  const [secondStart, setSecondStart] = useState("");
  const [problems, setProblems] = useState<Record<string, string>>({});

  const open = useMutation({
    mutationFn: () =>
      api<Year>("/college/years/", {
        method: "POST",
        body: {
          start_year: parseWhole(startYear),
          registration_fee: amountRows(fee),
          first_term_start: firstStart || null,
          second_term_start: secondStart || null,
        },
      }),
    onSuccess: async (year) => {
      await queryClient.invalidateQueries({ queryKey: ["years"] });
      await navigate(`/college/years/${year.id}`, { replace: true, state: { created: true } });
    },
  });
  const failure = open.error instanceof ApiError ? open.error : null;
  const existing = failure?.code === "YEAR_EXISTS" ? failure.currentState.year_id : undefined;

  function submit(event: FormEvent) {
    event.preventDefault();
    const found: Record<string, string> = {};
    const year = parseWhole(startYear);
    if (!startYear.trim()) found.start_year = t("field.required");
    else if (year === null || year < 1000 || year > 9999) {
      found.start_year = t("yearNew.startYearInvalid");
    }
    Object.assign(found, amountProblems(fee));
    setProblems(found);
    if (Object.keys(found).length === 0) {
      open.mutate();
    }
  }

  return (
    <>
      <h1 className="m-0 text-xl font-bold text-heading">{t("yearNew.title")}</h1>
      <p className="m-0 text-base text-muted">{t("yearNew.intro")}</p>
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
      <form
        onSubmit={submit}
        noValidate
        className="grid gap-4 rounded-control border border-line bg-surface p-4"
      >
        <Field
          id="year-start"
          label={t("yearNew.startYear")}
          hint={t("yearNew.startYearHint")}
          inputMode="numeric"
          autoComplete="off"
          value={startYear}
          onChange={(event) => setStartYear(event.target.value)}
          error={problems.start_year || failure?.fieldErrors.start_year?.[0]}
        />
        {CHARGING.map((currency) => (
          <MoneyField
            key={currency}
            id={`year-fee-${currency}`}
            label={t("yearNew.fee")}
            hint={t("yearNew.feeHint")}
            currency={currency}
            value={fee[currency]}
            onChange={(event) => setFee({ ...fee, [currency]: event.target.value })}
            error={problems[currency] || amountError(failure, "registration_fee", currency)}
          />
        ))}
        <Field
          id="year-first-start"
          label={t("yearNew.firstStart")}
          hint={t("yearNew.startHint")}
          type="date"
          value={firstStart}
          onChange={(event) => setFirstStart(event.target.value)}
          error={failure?.fieldErrors.first_term_start?.[0]}
        />
        <Field
          id="year-second-start"
          label={t("yearNew.secondStart")}
          hint={t("yearNew.startHint")}
          type="date"
          value={secondStart}
          onChange={(event) => setSecondStart(event.target.value)}
          error={failure?.fieldErrors.second_term_start?.[0]}
        />
        <Button type="submit" busy={open.isPending}>
          {t("yearNew.submit")}
        </Button>
      </form>
      <Link to="/college" className="text-base text-link">
        {t("common.back")}
      </Link>
    </>
  );
}
