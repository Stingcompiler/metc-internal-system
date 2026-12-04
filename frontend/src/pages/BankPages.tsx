import { useMutation, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import type { FormEvent } from "react";
import { Link, useNavigate } from "react-router";

import { api, ApiError } from "../api/client";
import { useAttemptKey } from "../api/permits";
import { usePagedList } from "../api/paging";
import { bankAccountsKey, useBankAccounts, useCurrencies } from "../api/treasury";
import type { AccountTransfer, BankAccount } from "../api/treasury";
import { dayAfter, formatDate, parseAmount } from "../design/format";
import { t } from "../i18n";
import { usePermissions } from "../session/useMe";
import { Alert } from "../ui/Alert";
import { Button } from "../ui/Button";
import { Fact, Facts, Latin } from "../ui/Facts";
import { Field } from "../ui/Field";
import { Money } from "../ui/Money";
import { MoneyField } from "../ui/MoneyField";
import { Pager } from "../ui/Pager";
import { SelectField } from "../ui/SelectField";
import { StatusBadge } from "../ui/StatusBadge";
import { useArrival } from "../ui/useArrival";

const CARD = "grid gap-3 rounded-control border border-line bg-surface p-4";
const ACTION =
  "inline-flex min-h-11 items-center justify-self-start rounded-control bg-primary px-4 text-base font-semibold text-on-primary no-underline";

function Account({ account }: { account: BankAccount }) {
  const headingId = `bank-${account.id}`;
  return (
    <section aria-labelledby={headingId} className={CARD}>
      <h2 id={headingId} className="m-0 text-lg font-semibold text-heading">
        {account.bank_name} · {account.account_name}
      </h2>
      <Facts>
        <Fact label={t("banks.balance")}>
          <Money amount={account.balance} currency={account.currency} />
        </Fact>
        {account.available !== account.balance && (
          <Fact label={t("banks.available")}>
            <Money amount={account.available} currency={account.currency} />
          </Fact>
        )}
        <Fact label={t("banks.number")}>
          <Latin>{account.account_no}</Latin>
        </Fact>
        <Fact label={t("banks.opening")}>
          {formatDate(account.opening_date)}
          {account.opening_reference && ` · ${account.opening_reference}`}
        </Fact>
        <Fact label={t("reconcile.through")}>
          {account.reconciled_through ? formatDate(account.reconciled_through) : t("reconcile.never")}
        </Fact>
        {!account.is_active && <Fact label={t("banks.state")}>{t("banks.inactive")}</Fact>}
      </Facts>
      <div className="flex flex-wrap gap-x-6 gap-y-2">
        <Link to={`/treasury/banks/${account.id}/statement`} className="text-base text-link">
          {t("banks.statement")}
        </Link>
        <Link to={`/treasury/banks/${account.id}/reconciliations`} className="text-base text-link">
          {t("banks.reconcile")}
        </Link>
      </div>
    </section>
  );
}

/** Money moved between the college's own accounts, the latest first, with its fees. */
function Transfers() {
  const transfers = usePagedList<AccountTransfer>(
    ["treasury", "transfers"],
    "/treasury/transfers/",
    {},
  );
  return (
    <section aria-labelledby="bank-transfers" className={CARD}>
      <h2 id="bank-transfers" className="m-0 text-lg font-semibold text-heading">
        {t("banks.transfers")}
      </h2>
      {transfers.error && <Alert tone="danger">{transfers.error.message}</Alert>}
      {transfers.isPending && <p className="m-0 text-muted">{t("common.loading")}</p>}
      {transfers.data?.count === 0 && <p className="m-0 text-muted">{t("banks.noTransfers")}</p>}
      <ul className="m-0 grid list-none gap-2 p-0" aria-label={t("banks.transfers")}>
        {transfers.data?.results.map((transfer) => (
          <li
            key={transfer.id}
            className="flex flex-wrap items-baseline justify-between gap-x-4 gap-y-1 border-t border-line pt-2"
          >
            <span>
              {transfer.kind_label} · {transfer.from_account ?? t("banks.fromBox")} ←{" "}
              {transfer.bank_account}
              <span className="block text-sm text-muted">
                {transfer.reference} · {t("cash.bankDate")} {formatDate(transfer.bank_date)}
                {transfer.fees.map((fee) => (
                  <span key={fee.id}>
                    {" "}
                    · {t("banks.fee")} <Money amount={fee.amount} currency={fee.currency} />
                  </span>
                ))}
              </span>
            </span>
            <span className="flex flex-wrap items-center gap-2">
              {transfer.pending_reconciliation && <StatusBadge status="transfer.pending" />}
              <Money amount={transfer.amount} currency={transfer.currency} />
              {transfer.received_currency !== transfer.currency && (
                <>
                  ←{" "}
                  <Money amount={transfer.received_amount} currency={transfer.received_currency} />
                </>
              )}
            </span>
          </li>
        ))}
      </ul>
      <Pager page={transfers.page} pages={transfers.pages} onPage={transfers.goTo} />
    </section>
  );
}

export function BanksPage() {
  const { can } = usePermissions();
  const accounts = useBankAccounts();
  const arrived = useArrival<"added" | "transferred">();

  return (
    <>
      <h1 className="m-0 text-xl font-bold text-heading">{t("banks.title")}</h1>
      <p className="m-0 text-muted">{t("banks.intro")}</p>
      {arrived.added && <Alert tone="success">{t("banks.added")}</Alert>}
      {arrived.transferred && <Alert tone="success">{t("banks.transferred")}</Alert>}
      {(can("banks.open") || can("treasury.keep")) && (
        <div className="flex flex-wrap gap-3">
          {can("banks.open") && (
            <Link to="/treasury/banks/new" className={ACTION}>
              {t("banks.addTitle")}
            </Link>
          )}
          {can("treasury.keep") && (
            <Link to="/treasury/transfers/new" className={ACTION}>
              {t("banks.transfer")}
            </Link>
          )}
        </div>
      )}
      {accounts.isPending && <p className="m-0 text-muted">{t("common.loading")}</p>}
      {accounts.error && <Alert tone="danger">{accounts.error.message}</Alert>}
      {accounts.data?.length === 0 && <p className="m-0 text-muted">{t("banks.none")}</p>}
      {accounts.data?.map((account) => <Account key={account.id} account={account} />)}
      {accounts.data && accounts.data.length > 0 && <Transfers />}
      <Link to="/treasury" className="text-base text-link">
        {t("common.back")}
      </Link>
    </>
  );
}

interface Typed {
  bank_name: string;
  account_name: string;
  account_no: string;
  currency: string;
  opening_balance: string;
  opening_date: string;
  opening_reference: string;
}

export function BankNewPage() {
  const navigate = useNavigate();
  const queryClient = useQueryClient();
  const currencies = useCurrencies();
  const attemptKey = useAttemptKey();
  const [typed, setTyped] = useState<Typed>({
    bank_name: "",
    account_name: "",
    account_no: "",
    currency: "",
    opening_balance: "",
    opening_date: dayAfter(0),
    opening_reference: "",
  });
  const [problems, setProblems] = useState<Partial<Record<keyof Typed, string>>>({});
  const open = useMutation({
    mutationFn: (body: Record<string, string>) =>
      api<BankAccount>("/treasury/banks/", { method: "POST", body }),
    onSuccess: async (account) => {
      // The list's page is closed, so it is not read again before arriving: the answer goes in now.
      queryClient.setQueryData<BankAccount[]>(bankAccountsKey, (held = []) => [
        ...held.filter((other) => other.id !== account.id),
        account,
      ]);
      await queryClient.invalidateQueries({ queryKey: bankAccountsKey });
      await navigate("/treasury/banks", { state: { added: true } });
    },
  });
  const failure = open.error instanceof ApiError ? open.error : null;
  const currency = typed.currency || currencies.data?.[0]?.code || "";

  function set(field: keyof Typed) {
    return (event: { target: { value: string } }) =>
      setTyped((now) => ({ ...now, [field]: event.target.value }));
  }

  function send(event: FormEvent) {
    event.preventDefault();
    const balance = parseAmount(typed.opening_balance);
    const found: Partial<Record<keyof Typed, string>> = {};
    for (const field of ["bank_name", "account_name", "account_no"] as const) {
      if (!typed[field].trim()) {
        found[field] = t("banks.required");
      }
    }
    if (balance === null) {
      found.opening_balance = t("banks.balanceInvalid");
    } else if (balance !== "0.00" && !typed.opening_reference.trim()) {
      found.opening_reference = t("banks.referenceRequired");
    }
    setProblems(found);
    if (Object.keys(found).length > 0 || balance === null) {
      return;
    }
    open.mutate({
      bank_name: typed.bank_name.trim(),
      account_name: typed.account_name.trim(),
      account_no: typed.account_no.trim(),
      currency,
      opening_balance: balance,
      opening_date: typed.opening_date,
      opening_reference: typed.opening_reference.trim(),
      attempt_key: attemptKey,
    });
  }

  const error = (field: keyof Typed) => problems[field] ?? failure?.fieldErrors[field]?.[0];

  return (
    <>
      <h1 className="m-0 text-xl font-bold text-heading">{t("banks.addTitle")}</h1>
      <p className="m-0 text-muted">{t("banks.addIntro")}</p>
      {currencies.error && <Alert tone="danger">{currencies.error.message}</Alert>}
      <form noValidate onSubmit={send} className={CARD} aria-label={t("banks.addTitle")}>
        <Field
          id="bank-name"
          label={t("banks.bankName")}
          value={typed.bank_name}
          maxLength={120}
          onChange={set("bank_name")}
          error={error("bank_name")}
        />
        <Field
          id="bank-account-name"
          label={t("banks.accountName")}
          value={typed.account_name}
          maxLength={160}
          onChange={set("account_name")}
          error={error("account_name")}
        />
        <Field
          id="bank-account-no"
          label={t("banks.number")}
          dir="ltr"
          inputMode="numeric"
          autoComplete="off"
          value={typed.account_no}
          maxLength={40}
          onChange={set("account_no")}
          error={error("account_no")}
        />
        <SelectField
          id="bank-currency"
          label={t("banks.currency")}
          hint={t("banks.currencyHint")}
          value={currency}
          onChange={set("currency")}
        >
          {currencies.data?.map((option) => (
            <option key={option.code} value={option.code}>
              {option.name}
            </option>
          ))}
        </SelectField>
        <MoneyField
          id="bank-opening-balance"
          label={t("banks.openingBalance")}
          currency={currency}
          value={typed.opening_balance}
          onChange={set("opening_balance")}
          error={error("opening_balance")}
        />
        <Field
          id="bank-opening-date"
          type="date"
          label={t("banks.openingDate")}
          max={dayAfter(0)}
          value={typed.opening_date}
          onChange={set("opening_date")}
          error={error("opening_date")}
        />
        <Field
          id="bank-opening-reference"
          label={t("banks.reference")}
          hint={t("banks.referenceHint")}
          value={typed.opening_reference}
          maxLength={120}
          onChange={set("opening_reference")}
          error={error("opening_reference")}
        />
        {failure && Object.keys(failure.fieldErrors).length === 0 && (
          <Alert tone="danger">{failure.message}</Alert>
        )}
        <Button type="submit" busy={open.isPending} className="justify-self-start">
          {t("banks.add")}
        </Button>
      </form>
      <Link to="/treasury/banks" className="text-base text-link">
        {t("common.back")}
      </Link>
    </>
  );
}
