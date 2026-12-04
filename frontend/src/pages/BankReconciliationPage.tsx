import { useMutation, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import type { FormEvent } from "react";
import { Link, useParams } from "react-router";

import { api, ApiError } from "../api/client";
import { useAttemptKey } from "../api/permits";
import { usePagedList } from "../api/paging";
import { useBankAccounts } from "../api/treasury";
import type { BankAccount, BankReconciliation } from "../api/treasury";
import { dayAfter, formatDate, parseAmount } from "../design/format";
import { t } from "../i18n";
import { usePermissions } from "../session/useMe";
import { Alert } from "../ui/Alert";
import { Button } from "../ui/Button";
import { Fact, Facts } from "../ui/Facts";
import { Field } from "../ui/Field";
import { Money } from "../ui/Money";
import { MoneyField } from "../ui/MoneyField";
import { Pager } from "../ui/Pager";
import { TextAreaField } from "../ui/TextAreaField";

const CARD = "grid gap-3 rounded-control border border-line bg-surface p-4";

/** The day after a date, as the API writes days. */
function nextDay(day: string): string {
  return dayAfter(1, new Date(`${day}T00:00:00`));
}

/** The bank's balance less the ledger's, with its sign written out so it is not lost in RTL. */
function Difference({ amount, currency }: { amount: string; currency: string }) {
  if (amount === "0.00") {
    return <>{t("reconcile.matches")}</>;
  }
  const less = amount.startsWith("-");
  return (
    <span aria-label={t(less ? "reconcile.bankLess" : "reconcile.bankMore")}>
      {less ? "−" : "+"}
      <Money amount={less ? amount.slice(1) : amount} currency={currency} />
    </span>
  );
}

interface Typed {
  statement_date: string;
  bank_balance: string;
  reference: string;
  explanation: string;
}

type Problems = Partial<Record<keyof Typed, string>>;

interface Unexplained {
  ledger_balance?: string;
  difference?: string;
}

function ReconcileForm({
  account,
  earliest,
  latest,
  onDone,
}: {
  account: BankAccount;
  earliest: string;
  latest: string;
  onDone: () => void;
}) {
  const queryClient = useQueryClient();
  const attemptKey = useAttemptKey();
  const [typed, setTyped] = useState<Typed>({
    statement_date: latest,
    bank_balance: "",
    reference: "",
    explanation: "",
  });
  const [problems, setProblems] = useState<Problems>({});
  const reconcile = useMutation({
    mutationFn: (body: Record<string, string>) =>
      api<BankReconciliation>(`/treasury/banks/${account.id}/reconciliations/`, {
        method: "POST",
        body,
      }),
    onSuccess: async () => {
      // The account, its transfers and its statement all read the reconciled day.
      await queryClient.invalidateQueries({ queryKey: ["treasury"], refetchType: "all" });
      onDone();
    },
  });
  const failure = reconcile.error instanceof ApiError ? reconcile.error : null;
  const unexplained: Unexplained | null =
    failure?.code === "EXPLANATION_REQUIRED" ? (failure.currentState as Unexplained) : null;

  function set(field: keyof Typed) {
    return (event: { target: { value: string } }) =>
      setTyped((now) => ({ ...now, [field]: event.target.value }));
  }

  function send(event: FormEvent) {
    event.preventDefault();
    const balance = parseAmount(typed.bank_balance);
    const found: Problems = {};
    if (!typed.statement_date || typed.statement_date < earliest || typed.statement_date > latest) {
      found.statement_date = t("reconcile.dateInvalid");
    }
    if (balance === null) {
      found.bank_balance = t("reconcile.balanceInvalid");
    }
    if (!typed.reference.trim()) {
      found.reference = t("reconcile.referenceRequired");
    }
    setProblems(found);
    if (Object.keys(found).length > 0 || balance === null) {
      return;
    }
    reconcile.mutate({
      statement_date: typed.statement_date,
      bank_balance: balance,
      reference: typed.reference.trim(),
      explanation: typed.explanation.trim(),
      attempt_key: attemptKey,
    });
  }

  const error = (field: keyof Typed) => problems[field] ?? failure?.fieldErrors[field]?.[0];

  return (
    <form noValidate onSubmit={send} className={CARD} aria-label={t("reconcile.formTitle")}>
      <h2 className="m-0 text-lg font-semibold text-heading">{t("reconcile.formTitle")}</h2>
      <Field
        id="reconcile-date"
        type="date"
        label={t("reconcile.date")}
        hint={t("reconcile.dateHint")}
        min={earliest}
        max={latest}
        value={typed.statement_date}
        onChange={set("statement_date")}
        error={error("statement_date")}
      />
      <MoneyField
        id="reconcile-balance"
        label={t("reconcile.bankBalance")}
        hint={t("reconcile.bankBalanceHint")}
        currency={account.currency}
        value={typed.bank_balance}
        onChange={set("bank_balance")}
        error={error("bank_balance")}
      />
      <Field
        id="reconcile-reference"
        label={t("reconcile.reference")}
        hint={t("reconcile.referenceHint")}
        value={typed.reference}
        maxLength={60}
        autoComplete="off"
        onChange={set("reference")}
        error={error("reference")}
      />
      {unexplained?.ledger_balance !== undefined && unexplained.difference !== undefined && (
        <Alert tone="warning">
          {t("reconcile.differenceFound")}{" "}
          <Money amount={unexplained.ledger_balance} currency={account.currency} />
          {t("reconcile.differenceIs")}{" "}
          <Difference amount={unexplained.difference} currency={account.currency} />
        </Alert>
      )}
      <TextAreaField
        id="reconcile-explanation"
        label={t("reconcile.explanation")}
        hint={t("reconcile.explanationHint")}
        value={typed.explanation}
        onChange={set("explanation")}
        error={unexplained ? t("reconcile.explanationRequired") : undefined}
      />
      {failure && !unexplained && Object.keys(failure.fieldErrors).length === 0 && (
        <Alert tone="danger">{failure.message}</Alert>
      )}
      <Button type="submit" busy={reconcile.isPending} className="justify-self-start">
        {t("reconcile.send")}
      </Button>
    </form>
  );
}

function History({ account }: { account: BankAccount }) {
  const done = usePagedList<BankReconciliation>(
    ["treasury", "reconciliations", account.id],
    `/treasury/banks/${account.id}/reconciliations/`,
  );
  return (
    <section aria-labelledby="reconciliations" className={CARD}>
      <h2 id="reconciliations" className="m-0 text-lg font-semibold text-heading">
        {t("reconcile.history")}
      </h2>
      {done.error && <Alert tone="danger">{done.error.message}</Alert>}
      {done.isPending && <p className="m-0 text-muted">{t("common.loading")}</p>}
      {done.data?.count === 0 && <p className="m-0 text-muted">{t("reconcile.none")}</p>}
      {done.data && done.data.results.length > 0 && (
        <ul className="m-0 grid list-none gap-2 p-0" aria-label={t("reconcile.history")}>
          {done.data.results.map((row) => (
            <li key={row.id} className="grid gap-1 border-t border-line pt-2">
              <span className="font-semibold">
                {formatDate(row.statement_date)} · {row.reference}
              </span>
              <Facts>
                <Fact label={t("reconcile.bankBalance")}>
                  <Money amount={row.bank_balance} currency={row.currency} />
                </Fact>
                <Fact label={t("reconcile.ledgerBalance")}>
                  <Money amount={row.ledger_balance} currency={row.currency} />
                </Fact>
                <Fact label={t("reconcile.difference")}>
                  <Difference amount={row.difference} currency={row.currency} />
                </Fact>
              </Facts>
              {row.explanation && <span>{row.explanation}</span>}
              <span className="text-sm text-muted">
                {t("reconcile.by")} {row.created_by}
              </span>
            </li>
          ))}
        </ul>
      )}
      <Pager page={done.page} pages={done.pages} onPage={done.goTo} />
    </section>
  );
}

function Reconciliation({ account }: { account: BankAccount }) {
  const { can } = usePermissions();
  const [done, setDone] = useState(0);
  const latest = dayAfter(-1);
  const earliest = account.reconciled_through
    ? nextDay(account.reconciled_through)
    : account.opening_date;
  return (
    <>
      <Facts>
        <Fact label={t("reconcile.through")}>
          {account.reconciled_through ? formatDate(account.reconciled_through) : t("reconcile.never")}
        </Fact>
        <Fact label={t("banks.balance")}>
          <Money amount={account.balance} currency={account.currency} />
        </Fact>
      </Facts>
      {done > 0 && <Alert tone="success">{t("reconcile.done")}</Alert>}
      {can("banks.reconcile") &&
        (earliest > latest ? (
          <p className="m-0 text-muted">{t("reconcile.nothingYet")}</p>
        ) : (
          <ReconcileForm
            key={done}
            account={account}
            earliest={earliest}
            latest={latest}
            onDone={() => setDone((now) => now + 1)}
          />
        ))}
      <History account={account} />
    </>
  );
}

export function BankReconciliationPage() {
  const { id } = useParams();
  const accounts = useBankAccounts();
  const account = accounts.data?.find((one) => String(one.id) === id);

  return (
    <>
      <h1 className="m-0 text-xl font-bold text-heading">
        {t("reconcile.title")}
        {account && ` · ${account.bank_name} · ${account.account_name}`}
      </h1>
      <p className="m-0 text-muted">{t("reconcile.intro")}</p>
      {accounts.isPending && <p className="m-0 text-muted">{t("common.loading")}</p>}
      {accounts.error && <Alert tone="danger">{accounts.error.message}</Alert>}
      {accounts.data && !account && <Alert tone="danger">{t("reconcile.unknown")}</Alert>}
      {account && <Reconciliation account={account} />}
      <Link to="/treasury/banks" className="text-base text-link">
        {t("common.back")}
      </Link>
    </>
  );
}
