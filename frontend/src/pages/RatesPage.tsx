import { useMutation, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import type { FormEvent } from "react";
import { Link } from "react-router";

import { api, ApiError } from "../api/client";
import { rateBoardKey, useRateBoard } from "../api/treasury";
import type { Currency, ExchangeRate, RateBoardRow } from "../api/treasury";
import { formatDateTime, formatRate, parseRate } from "../design/format";
import { t } from "../i18n";
import { usePermissions } from "../session/useMe";
import { Alert } from "../ui/Alert";
import { Button } from "../ui/Button";
import { ConfirmDialog } from "../ui/ConfirmDialog";
import { Fact, Facts } from "../ui/Facts";
import { Field } from "../ui/Field";
import { currencyName } from "../ui/Money";
import { MoneyField } from "../ui/MoneyField";

const CARD = "grid gap-3 rounded-control border border-line bg-surface p-4";

/** One unit of a currency, and what it is worth in the base currency. */
function Worth({ rate, currency, base }: { rate: string; currency: string; base: string }) {
  return (
    <span className="whitespace-nowrap tabular-nums">
      {formatRate("1")} {currencyName(currency)} = {formatRate(rate)} {currencyName(base)}
    </span>
  );
}

/** When a rate began to hold, who approved it, and why. */
function Approval({ rate }: { rate: ExchangeRate }) {
  return (
    <>
      {formatDateTime(rate.effective_at)} · {rate.set_by}
      {rate.note && ` · ${rate.note}`}
    </>
  );
}

function SetRateForm({ row, base }: { row: RateBoardRow; base: Currency }) {
  const queryClient = useQueryClient();
  const code = row.currency.code;
  const [typed, setTyped] = useState("");
  const [note, setNote] = useState("");
  const [problem, setProblem] = useState<string | null>(null);
  const [confirming, setConfirming] = useState(false);
  const [rate, setRate] = useState<string | null>(null);
  const set = useMutation({
    mutationFn: (body: { currency: string; rate: string; note: string }) =>
      api<ExchangeRate>("/treasury/rates/", { method: "POST", body }),
    onSuccess: async () => {
      setConfirming(false);
      setTyped("");
      setNote("");
      await queryClient.invalidateQueries({ queryKey: rateBoardKey });
    },
    onError: (error) => {
      if (error instanceof ApiError && error.fieldErrors.rate) {
        setConfirming(false);
      }
    },
  });
  const failure = set.error instanceof ApiError ? set.error : null;

  function review(event: FormEvent) {
    event.preventDefault();
    const parsed = parseRate(typed);
    if (parsed === null) {
      setProblem(t("rates.invalid"));
      return;
    }
    setProblem(null);
    setRate(parsed);
    set.reset();
    setConfirming(true);
  }

  const id = `rate-${code}`;
  return (
    <form noValidate onSubmit={review} className="grid gap-3" aria-label={t("rates.setTitle")}>
      <MoneyField
        id={id}
        label={`${t("rates.newRateFor")} ${currencyName(code)}`}
        currency={base.code}
        hint={t("rates.hint")}
        value={typed}
        onChange={(event) => setTyped(event.target.value)}
        error={problem ?? failure?.fieldErrors.rate?.[0]}
      />
      <Field
        id={`${id}-note`}
        label={t("rates.note")}
        hint={t("rates.noteHint")}
        value={note}
        maxLength={500}
        onChange={(event) => setNote(event.target.value)}
      />
      {failure && !confirming && !failure.fieldErrors.rate && (
        <Alert tone="danger">{failure.message}</Alert>
      )}
      <Button type="submit" className="justify-self-start">
        {t("rates.set")}
      </Button>
      <ConfirmDialog
        open={confirming}
        onOpenChange={setConfirming}
        title={t("rates.setTitle")}
        description={t("rates.confirm")}
        confirmLabel={t("rates.set")}
        busy={set.isPending}
        error={failure?.message}
        onConfirm={() => rate && set.mutate({ currency: code, rate, note: note.trim() })}
      >
        <Facts>
          <Fact label={t("rates.newRate")}>
            {rate && <Worth rate={rate} currency={code} base={base.code} />}
          </Fact>
          <Fact label={t("rates.current")}>
            {row.current ? (
              <Worth rate={row.current.rate} currency={code} base={base.code} />
            ) : (
              t("rates.none")
            )}
          </Fact>
        </Facts>
      </ConfirmDialog>
    </form>
  );
}

function CurrencyRates({ row, base, canSet }: { row: RateBoardRow; base: Currency; canSet: boolean }) {
  const code = row.currency.code;
  const headingId = `rates-${code}`;
  return (
    <section aria-labelledby={headingId} className={CARD}>
      <h2 id={headingId} className="m-0 text-lg font-semibold text-heading">
        {row.currency.name}
      </h2>
      {row.current ? (
        <div className="grid gap-1">
          <p className="m-0 text-lg font-semibold">
            <Worth rate={row.current.rate} currency={code} base={base.code} />
          </p>
          <p className="m-0 text-sm text-muted">
            {t("rates.since")} <Approval rate={row.current} />
          </p>
        </div>
      ) : (
        <p className="m-0 text-muted">{t("rates.none")}</p>
      )}
      {canSet && <SetRateForm row={row} base={base} />}
      {row.history.length > 0 && (
        <>
          <h3 className="m-0 text-base font-semibold text-heading">{t("rates.history")}</h3>
          <ul className="m-0 grid list-none gap-2 p-0" aria-label={`${t("rates.history")} ${row.currency.name}`}>
            {row.history.map((rate) => (
              <li key={rate.id} className="grid gap-0.5 border-t border-line pt-2">
                <Worth rate={rate.rate} currency={code} base={base.code} />
                <span className="text-sm text-muted">
                  <Approval rate={rate} />
                </span>
              </li>
            ))}
          </ul>
        </>
      )}
    </section>
  );
}

export function RatesPage() {
  const { can } = usePermissions();
  const board = useRateBoard();

  let body;
  if (board.isPending) {
    body = <p className="m-0 text-muted">{t("common.loading")}</p>;
  } else if (board.error) {
    body = <Alert tone="danger">{board.error.message}</Alert>;
  } else {
    const { base, currencies } = board.data;
    body = (
      <>
        <p className="m-0 text-muted">
          {t("rates.intro")} {base.name}.
        </p>
        {currencies.length === 0 && <p className="m-0 text-muted">{t("rates.onlyBase")}</p>}
        {currencies.map((row) => (
          <CurrencyRates key={row.currency.code} row={row} base={base} canSet={can("rates.set")} />
        ))}
      </>
    );
  }

  return (
    <>
      <h1 className="m-0 text-xl font-bold text-heading">{t("rates.title")}</h1>
      {body}
      <Link to="/treasury" className="text-base text-link">
        {t("common.back")}
      </Link>
    </>
  );
}
