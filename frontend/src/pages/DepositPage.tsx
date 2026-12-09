import { useMutation, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import type { FormEvent } from "react";
import { Link, useNavigate } from "react-router";

import { api, ApiError } from "../api/client";
import { useAttemptKey } from "../api/permits";
import { cashSessionKey, useBankAccounts, useLatestSession } from "../api/treasury";
import type { AccountTransfer, BankAccount, CashSession } from "../api/treasury";
import { dayAfter, parseAmount, subtractAmounts } from "../design/format";
import { t } from "../i18n";
import { Alert } from "../ui/Alert";
import { Button } from "../ui/Button";
import { Field } from "../ui/Field";
import { currencyName, Money } from "../ui/Money";
import { MoneyField } from "../ui/MoneyField";
import { SelectField } from "../ui/SelectField";

const CARD = "grid gap-3 card";

/** How many days after the deposit the bank may enter it, as the server allows. */
const BANK_DATE_LAG_DAYS = 14;

interface Typed {
  account: string;
  amount: string;
  reference: string;
  bank_date: string;
  note: string;
}

type Problems = Partial<Record<keyof Typed, string>>;

function available(session: CashSession, currency: string): string {
  return session.figures.find((row) => row.currency === currency)?.expected ?? "0.00";
}

function DepositForm({ session, accounts }: { session: CashSession; accounts: BankAccount[] }) {
  const navigate = useNavigate();
  const queryClient = useQueryClient();
  const attemptKey = useAttemptKey();
  const today = dayAfter(0);
  const latest = dayAfter(BANK_DATE_LAG_DAYS);
  const [typed, setTyped] = useState<Typed>({
    account: String(accounts[0]?.id ?? ""),
    amount: "",
    reference: "",
    bank_date: today,
    note: "",
  });
  const [problems, setProblems] = useState<Problems>({});
  const deposit = useMutation({
    mutationFn: (body: Record<string, string | number>) =>
      api<AccountTransfer>("/treasury/deposits/", { method: "POST", body }),
    onSuccess: async () => {
      // The box, the account and the ledger have all moved. The day's session is read
      // again before arriving, so it never shows what the box held before the deposit.
      await Promise.all([
        queryClient.invalidateQueries({ queryKey: ["treasury"] }),
        queryClient.invalidateQueries({
          queryKey: cashSessionKey(session.id),
          refetchType: "all",
        }),
      ]);
      await navigate(`/treasury/sessions/${session.id}`, { state: { deposited: true } });
    },
  });
  const failure = deposit.error instanceof ApiError ? deposit.error : null;
  const account = accounts.find((one) => String(one.id) === typed.account) ?? accounts[0];
  const currency = account?.currency ?? "";
  const onHand = available(session, currency);

  function set(field: keyof Typed) {
    return (event: { target: { value: string } }) =>
      setTyped((now) => ({ ...now, [field]: event.target.value }));
  }

  function send(event: FormEvent) {
    event.preventDefault();
    const amount = parseAmount(typed.amount);
    const found: Problems = {};
    if (amount === null || amount === "0.00" || amount.startsWith("-")) {
      found.amount = t("deposit.amountInvalid");
    } else if (subtractAmounts(onHand, amount).startsWith("-")) {
      found.amount = t("deposit.amountOver");
    }
    if (!typed.reference.trim()) {
      found.reference = t("deposit.referenceRequired");
    }
    if (typed.bank_date < today || typed.bank_date > latest) {
      found.bank_date = t("deposit.bankDateInvalid");
    }
    setProblems(found);
    if (Object.keys(found).length > 0 || amount === null || account === undefined) {
      return;
    }
    deposit.mutate({
      bank_account_id: account.id,
      currency,
      amount,
      reference: typed.reference.trim(),
      bank_date: typed.bank_date,
      note: typed.note.trim(),
      attempt_key: attemptKey,
    });
  }

  const error = (field: keyof Typed) => problems[field] ?? failure?.fieldErrors[field]?.[0];

  return (
    <form noValidate onSubmit={send} className={CARD} aria-label={t("deposit.title")}>
      <SelectField
        id="deposit-account"
        label={t("deposit.account")}
        value={typed.account}
        onChange={set("account")}
      >
        {accounts.map((option) => (
          <option key={option.id} value={String(option.id)}>
            {option.bank_name} · {option.account_name} · {currencyName(option.currency)}
          </option>
        ))}
      </SelectField>
      <p role="note" aria-label={t("deposit.available")} className="m-0 text-sm">
        {t("deposit.available")}: <Money amount={onHand} currency={currency} />
      </p>
      <MoneyField
        id="deposit-amount"
        label={t("deposit.amount")}
        currency={currency}
        value={typed.amount}
        onChange={set("amount")}
        error={error("amount")}
      />
      <Field
        id="deposit-reference"
        label={t("deposit.reference")}
        hint={t("deposit.referenceHint")}
        value={typed.reference}
        maxLength={60}
        autoComplete="off"
        onChange={set("reference")}
        error={error("reference")}
      />
      <Field
        id="deposit-bank-date"
        type="date"
        label={t("deposit.bankDate")}
        hint={t("deposit.bankDateHint")}
        min={today}
        max={latest}
        value={typed.bank_date}
        onChange={set("bank_date")}
        error={error("bank_date")}
      />
      <Field
        id="deposit-note"
        label={t("deposit.note")}
        value={typed.note}
        onChange={set("note")}
        error={error("note")}
      />
      {failure && Object.keys(failure.fieldErrors).length === 0 && (
        <Alert tone="danger">{failure.message}</Alert>
      )}
      <Button type="submit" busy={deposit.isPending} className="justify-self-start">
        {t("deposit.send")}
      </Button>
    </form>
  );
}

export function DepositPage() {
  const open = useLatestSession("open");
  const accounts = useBankAccounts();
  const usable = accounts.data?.filter((account) => account.is_active) ?? [];

  let body;
  if (open.isPending || accounts.isPending) {
    body = <p className="m-0 text-muted" role="status">{t("common.loading")}</p>;
  } else if (open.error ?? accounts.error) {
    body = <Alert tone="danger">{(open.error ?? accounts.error)?.message}</Alert>;
  } else if (!open.data || open.data.business_date !== dayAfter(0)) {
    body = (
      <Alert tone="warning">
        {t("deposit.noSession")}{" "}
        <Link to="/treasury" className="text-link">
          {t("cash.title")}
        </Link>
      </Alert>
    );
  } else if (usable.length === 0) {
    body = <Alert tone="warning">{t("deposit.noAccount")}</Alert>;
  } else {
    body = <DepositForm session={open.data} accounts={usable} />;
  }

  return (
    <>
      <h1 className="m-0 text-xl font-bold text-heading wide:text-2xl">{t("deposit.title")}</h1>
      <p className="m-0 text-muted">{t("deposit.intro")}</p>
      {body}
      <Link to="/treasury" className="text-base text-link">
        {t("common.back")}
      </Link>
    </>
  );
}
