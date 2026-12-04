import { useQuery } from "@tanstack/react-query";
import { useState } from "react";
import type { FormEvent } from "react";
import { Link, useParams } from "react-router";

import { api } from "../api/client";
import type { BankStatement, BankStatementLine } from "../api/treasury";
import { dayAfter, formatDate } from "../design/format";
import { t } from "../i18n";
import { Alert } from "../ui/Alert";
import { Button } from "../ui/Button";
import { Fact, Facts, Latin } from "../ui/Facts";
import { Field } from "../ui/Field";
import { Money } from "../ui/Money";
import { StatusBadge } from "../ui/StatusBadge";

const CARD = "grid gap-3 rounded-control border border-line bg-surface p-4";

interface Period {
  start: string;
  end: string;
}

/** The first of this month to today, as the server reads a statement asked for without days. */
function thisMonth(): Period {
  const today = dayAfter(0);
  return { start: `${today.slice(0, 8)}01`, end: today };
}

/** What a row is, as a clerk reading the bank's own statement beside it would name it. */
function LineName({ line }: { line: BankStatementLine }) {
  switch (line.document_type) {
    case "payments.receipt":
      return (
        <>
          {t("receipt.title")} {line.number !== null && <Latin>{line.number}</Latin>}
        </>
      );
    case "treasury.transfer":
      if (line.direction === "out") {
        return <>{`${t("bankStatement.sentTo")} ${line.counterpart}`}</>;
      }
      return line.counterpart_id === null ? (
        <>{t("bankStatement.fromBox")}</>
      ) : (
        <>{`${t("bankStatement.receivedFrom")} ${line.counterpart}`}</>
      );
    case "treasury.bankwithdrawal":
      return <>{t("bankStatement.toBox")}</>;
    case "treasury.bankfee":
      return <>{t("bankStatement.fee")}</>;
    case "treasury.bankaccount":
      return <>{t("bankStatement.opening")}</>;
    default:
      return <>{line.document_type}</>;
  }
}

function Lines({ statement }: { statement: BankStatement }) {
  const currency = statement.account.currency;
  if (statement.lines.length === 0) {
    return <p className="m-0 text-muted">{t("bankStatement.none")}</p>;
  }
  return (
    <ol className="m-0 grid list-none gap-2 p-0" aria-label={t("bankStatement.lines")}>
      {statement.lines.map((line) => (
        <li
          key={line.id}
          className="flex flex-wrap items-baseline justify-between gap-x-4 gap-y-1 border-t border-line pt-2"
        >
          <span>
            {formatDate(line.business_date)} · <LineName line={line} />
            {line.reference && (
              <span className="block text-sm text-muted">
                {t("bankStatement.reference")} {line.reference}
              </span>
            )}
          </span>
          <span className="flex flex-wrap items-center gap-2">
            {line.pending_reconciliation && <StatusBadge status="transfer.pending" />}
            <span aria-label={t(line.direction === "in" ? "bankStatement.in" : "bankStatement.out")}>
              {line.direction === "in" ? "+" : "−"}
              <Money amount={line.amount} currency={currency} />
            </span>
            <span className="text-sm text-muted">
              {t("bankStatement.after")} <Money amount={line.balance} currency={currency} />
            </span>
          </span>
        </li>
      ))}
    </ol>
  );
}

export function BankStatementPage() {
  const { id } = useParams();
  const [typed, setTyped] = useState<Period>(thisMonth);
  const [shown, setShown] = useState<Period>(thisMonth);
  const [problem, setProblem] = useState<string>();
  const statement = useQuery({
    queryKey: ["treasury", "statement", id, shown.start, shown.end],
    queryFn: () =>
      api<BankStatement>(
        `/treasury/banks/${id}/statement/?start=${shown.start}&end=${shown.end}`,
      ),
  });

  function show(event: FormEvent) {
    event.preventDefault();
    if (!typed.start || !typed.end || typed.start > typed.end) {
      setProblem(t("bankStatement.periodInvalid"));
      return;
    }
    setProblem(undefined);
    setShown(typed);
  }

  const found = statement.data;
  const currency = found?.account.currency ?? "";
  return (
    <>
      <h1 className="m-0 text-xl font-bold text-heading">
        {t("bankStatement.title")}
        {found && ` · ${found.account.bank_name} · ${found.account.account_name}`}
      </h1>
      <p className="m-0 text-muted">{t("bankStatement.intro")}</p>
      <form noValidate onSubmit={show} className={CARD} aria-label={t("bankStatement.period")}>
        <div className="grid gap-3 wide:grid-cols-2">
          <Field
            id="statement-start"
            type="date"
            label={t("bankStatement.start")}
            value={typed.start}
            onChange={(event) => setTyped((now) => ({ ...now, start: event.target.value }))}
            error={problem}
          />
          <Field
            id="statement-end"
            type="date"
            label={t("bankStatement.end")}
            value={typed.end}
            onChange={(event) => setTyped((now) => ({ ...now, end: event.target.value }))}
          />
        </div>
        <Button type="submit" className="justify-self-start">
          {t("bankStatement.show")}
        </Button>
      </form>
      {statement.isPending && <p className="m-0 text-muted">{t("common.loading")}</p>}
      {statement.error && <Alert tone="danger">{statement.error.message}</Alert>}
      {found && (
        <section aria-labelledby="statement-figures" className={CARD}>
          <h2 id="statement-figures" className="m-0 text-lg font-semibold text-heading">
            {t("bankStatement.from")} {formatDate(found.start)} {t("bankStatement.to")} {formatDate(found.end)}
          </h2>
          <Facts>
            <Fact label={t("bankStatement.openingBalance")}>
              <Money amount={found.opening} currency={currency} />
            </Fact>
            <Fact label={t("bankStatement.closingBalance")}>
              <Money amount={found.closing} currency={currency} />
            </Fact>
            <Fact label={t("bankStatement.totalIn")}>
              <Money amount={found.total_in} currency={currency} />
            </Fact>
            <Fact label={t("bankStatement.totalOut")}>
              <Money amount={found.total_out} currency={currency} />
            </Fact>
          </Facts>
          <Lines statement={found} />
        </section>
      )}
      <Link to="/treasury/banks" className="text-base text-link">
        {t("common.back")}
      </Link>
    </>
  );
}
