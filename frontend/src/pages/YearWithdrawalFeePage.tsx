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
import type { MessageKey } from "../i18n";
import { Alert } from "../ui/Alert";
import { Button } from "../ui/Button";
import { Field } from "../ui/Field";
import { MoneyField } from "../ui/MoneyField";
import { WithdrawalFeeFacts } from "./YearDetailPage";

type Timing = "before" | "after";
type Typed = Record<Charging, string>;

const TIMINGS: { timing: Timing; label: MessageKey }[] = [
  { timing: "before", label: "withdrawalFee.before" },
  { timing: "after", label: "withdrawalFee.after" },
];

const EMPTY: Typed = { SDG: "", USD: "" };

export function YearWithdrawalFeePage() {
  const id = Number(useParams().id);
  const navigate = useNavigate();
  const queryClient = useQueryClient();
  const year = useYears().data?.find((candidate) => candidate.id === id);
  const [fee, setFee] = useState<Record<Timing, Typed>>({ before: EMPTY, after: EMPTY });
  const [from, setFrom] = useState("");
  const [problems, setProblems] = useState<Record<Timing, Partial<Typed>>>({
    before: {},
    after: {},
  });

  const save = useMutation({
    mutationFn: () =>
      api<Year>(`/college/years/${id}/withdrawal-fee/`, {
        method: "POST",
        body: {
          before: amountRows(fee.before),
          after: amountRows(fee.after),
          effective_from: from || null,
        },
      }),
    onSuccess: async () => {
      await queryClient.invalidateQueries({ queryKey: ["years"] });
      await navigate(`/college/years/${id}`, { replace: true, state: { feeSaved: true } });
    },
  });
  const failure = save.error instanceof ApiError ? save.error : null;

  function submit(event: FormEvent) {
    event.preventDefault();
    const found = { before: amountProblems(fee.before), after: amountProblems(fee.after) };
    setProblems(found);
    if (Object.keys(found.before).length + Object.keys(found.after).length === 0) {
      save.mutate();
    }
  }

  return (
    <>
      <h1 className="m-0 text-xl font-bold text-heading">
        {t("withdrawalFee.title")}{" "}
        {year && (
          <bdi dir="ltr" className="font-latin">
            {year.name}
          </bdi>
        )}
      </h1>
      <p className="m-0 text-base text-muted">{t("withdrawalFee.intro")}</p>
      {year && (
        <div className="grid gap-1">
          <span className="text-muted">{t("yearFee.current")}:</span>
          <WithdrawalFeeFacts year={year} />
        </div>
      )}
      {isGeneral(failure) && <Alert tone="danger">{failure.message}</Alert>}
      <form
        onSubmit={submit}
        noValidate
        className="grid gap-4 rounded-control border border-line bg-surface p-4"
      >
        {TIMINGS.map(({ timing, label }) =>
          CHARGING.map((currency) => (
            <MoneyField
              key={`${timing}-${currency}`}
              id={`withdrawal-${timing}-${currency}`}
              label={t(label)}
              currency={currency}
              value={fee[timing][currency]}
              onChange={(event) =>
                setFee({ ...fee, [timing]: { ...fee[timing], [currency]: event.target.value } })
              }
              error={problems[timing][currency] || amountError(failure, timing, currency)}
            />
          )),
        )}
        <Field
          id="withdrawal-from"
          label={t("yearFee.from")}
          hint={t("yearFee.fromHint")}
          type="date"
          value={from}
          onChange={(event) => setFrom(event.target.value)}
          error={failure?.fieldErrors.effective_from?.[0]}
        />
        <Button type="submit" busy={save.isPending}>
          {t("withdrawalFee.submit")}
        </Button>
      </form>
      <Link to={`/college/years/${id}`} className="text-base text-link">
        {t("common.back")}
      </Link>
    </>
  );
}
