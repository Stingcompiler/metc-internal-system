import { useState } from "react";
import type { FormEvent, ReactNode } from "react";

import type { ApiError, Schemas } from "../api/client";
import { isGeneral } from "../api/college";
import { parseAmount, subtractAmounts } from "../design/format";
import { t } from "../i18n";
import { Alert } from "./Alert";
import { Button } from "./Button";
import { currencyName, Money } from "./Money";
import { MoneyField } from "./MoneyField";
import { TextAreaField } from "./TextAreaField";

export type CashCount = Schemas["CashCount"];

export interface ExpectedRow {
  currency: string;
  /** What the box should hold in this currency, as the API writes amounts. */
  expected: string;
}

interface Props {
  rows: ExpectedRow[];
  submitLabel: string;
  busy: boolean;
  failure: ApiError | null;
  onSubmit: (counts: CashCount[]) => void;
  /** Shown with a refusal about the request as a whole, such as a link to the box held open. */
  failureAction?: ReactNode;
}

interface Problem {
  counted?: string;
  explanation?: string;
}

/**
 * The cash box counted in each currency against what it should hold. A difference is
 * shown as it is typed and must be explained before the count is sent; the box is not
 * refused for it, since the cash is what it is.
 */
export function CountGrid({ rows, submitLabel, busy, failure, onSubmit, failureAction }: Props) {
  const [typed, setTyped] = useState<Record<string, string>>({});
  const [explained, setExplained] = useState<Record<string, string>>({});
  const [problems, setProblems] = useState<Record<string, Problem>>({});
  // The server names the one currency whose difference it found unexplained.
  const unexplained =
    failure?.code === "DIFFERENCE_UNEXPLAINED" ? String(failure.currentState.currency) : null;

  function difference(row: ExpectedRow): string | null {
    const counted = parseAmount(typed[row.currency] ?? "");
    return counted === null ? null : subtractAmounts(counted, row.expected);
  }

  function submit(event: FormEvent) {
    event.preventDefault();
    const found: Record<string, Problem> = {};
    const counts: CashCount[] = [];
    for (const row of rows) {
      const text = (typed[row.currency] ?? "").trim();
      const counted = parseAmount(text);
      const explanation = (explained[row.currency] ?? "").trim();
      if (!text) {
        found[row.currency] = { counted: t("field.required") };
      } else if (counted === null) {
        found[row.currency] = { counted: t("money.invalid") };
      } else if (subtractAmounts(counted, row.expected) !== "0.00" && !explanation) {
        found[row.currency] = { explanation: t("cash.explainRequired") };
      }
      counts.push({ currency: row.currency, counted: counted ?? "", explanation });
    }
    setProblems(found);
    if (Object.keys(found).length === 0) {
      onSubmit(counts);
    }
  }

  return (
    <>
      {isGeneral(failure) && unexplained === null && (
        <Alert tone="danger">
          {failure.message} {failureAction}
        </Alert>
      )}
      <form
        onSubmit={submit}
        noValidate
        className="grid gap-4 rounded-control border border-line bg-surface p-4"
      >
        {rows.map((row) => {
          const id = `count-${row.currency}`;
          const left = difference(row);
          const differs = left !== null && left !== "0.00";
          const problem = problems[row.currency] ?? {};
          return (
            <fieldset key={row.currency} className="m-0 grid gap-2 border-0 border-t border-line p-0 pt-3">
              <legend className="mb-1 font-semibold text-heading">
                {currencyName(row.currency)}
              </legend>
              <p className="m-0 text-base">
                {t("cash.expected")}: <Money amount={row.expected} currency={row.currency} />
              </p>
              <MoneyField
                id={id}
                label={t("cash.counted")}
                currency={row.currency}
                value={typed[row.currency] ?? ""}
                onChange={(event) =>
                  setTyped((before) => ({ ...before, [row.currency]: event.target.value }))
                }
                error={problem.counted}
              />
              {left !== null && (
                <p className="m-0 text-sm" role="status">
                  {t("cash.difference")}: <Money amount={left} currency={row.currency} />
                </p>
              )}
              {(differs || unexplained === row.currency) && (
                <TextAreaField
                  id={`${id}-explanation`}
                  label={t("cash.explanation")}
                  hint={t("cash.explanationHint")}
                  value={explained[row.currency] ?? ""}
                  onChange={(event) =>
                    setExplained((before) => ({ ...before, [row.currency]: event.target.value }))
                  }
                  error={
                    problem.explanation ??
                    (unexplained === row.currency ? failure?.message : undefined)
                  }
                />
              )}
            </fieldset>
          );
        })}
        <Button type="submit" busy={busy}>
          {submitLabel}
        </Button>
      </form>
    </>
  );
}
