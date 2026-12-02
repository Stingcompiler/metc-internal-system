import { useMutation, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import type { FormEvent } from "react";
import { Link, useNavigate, useParams } from "react-router";

import { api, ApiError } from "../api/client";
import {
  amountError,
  amountProblems,
  amountRows,
  CHARGING,
  isGeneral,
  useYears,
} from "../api/college";
import type { Charging, Year } from "../api/college";
import { t } from "../i18n";
import { Alert } from "../ui/Alert";
import { Button } from "../ui/Button";
import { Field } from "../ui/Field";
import { Money } from "../ui/Money";
import { MoneyField } from "../ui/MoneyField";

export function YearFeePage() {
  const id = Number(useParams().id);
  const navigate = useNavigate();
  const queryClient = useQueryClient();
  const year = useYears().data?.find((candidate) => candidate.id === id);
  const [fee, setFee] = useState<Record<Charging, string>>({ SDG: "", USD: "" });
  const [from, setFrom] = useState("");
  const [problems, setProblems] = useState<Partial<Record<Charging, string>>>({});

  const save = useMutation({
    mutationFn: () =>
      api<Year>(`/college/years/${id}/registration-fee/`, {
        method: "POST",
        body: { amounts: amountRows(fee), effective_from: from || null },
      }),
    onSuccess: async () => {
      await queryClient.invalidateQueries({ queryKey: ["years"] });
      await navigate(`/college/years/${id}`, { replace: true });
    },
  });
  const failure = save.error instanceof ApiError ? save.error : null;

  function submit(event: FormEvent) {
    event.preventDefault();
    const found = amountProblems(fee);
    setProblems(found);
    if (Object.keys(found).length === 0) {
      save.mutate();
    }
  }

  return (
    <>
      <h1 className="m-0 text-xl font-bold text-heading">
        {t("yearFee.title")}{" "}
        {year && (
          <bdi dir="ltr" className="font-latin">
            {year.name}
          </bdi>
        )}
      </h1>
      <p className="m-0 text-base text-muted">{t("yearFee.intro")}</p>
      {year && (
        <p className="m-0 flex flex-wrap gap-x-4 text-base">
          <span className="text-muted">{t("yearFee.current")}:</span>
          {year.registration_fee.map((row) => (
            <Money key={row.currency} amount={row.amount} currency={row.currency} />
          ))}
        </p>
      )}
      {isGeneral(failure) && <Alert tone="danger">{failure.message}</Alert>}
      <form
        onSubmit={submit}
        noValidate
        className="grid gap-4 rounded-control border border-line bg-surface p-4"
      >
        {CHARGING.map((currency) => (
          <MoneyField
            key={currency}
            id={`fee-${currency}`}
            label={t("yearNew.fee")}
            hint={t("yearNew.feeHint")}
            currency={currency}
            value={fee[currency]}
            onChange={(event) => setFee({ ...fee, [currency]: event.target.value })}
            error={problems[currency] || amountError(failure, "amounts", currency)}
          />
        ))}
        <Field
          id="fee-from"
          label={t("yearFee.from")}
          hint={t("yearFee.fromHint")}
          type="date"
          value={from}
          onChange={(event) => setFrom(event.target.value)}
          error={failure?.fieldErrors.effective_from?.[0]}
        />
        <Button type="submit" busy={save.isPending}>
          {t("yearFee.submit")}
        </Button>
      </form>
      <Link to={`/college/years/${id}`} className="text-base text-link">
        {t("common.back")}
      </Link>
    </>
  );
}
