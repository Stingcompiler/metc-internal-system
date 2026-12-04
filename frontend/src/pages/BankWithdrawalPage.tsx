import { useMutation, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import type { FormEvent } from "react";
import { Link, useNavigate } from "react-router";

import { api, ApiError } from "../api/client";
import { useAttemptKey } from "../api/permits";
import { answerLost } from "../api/receipts";
import { cashSessionKey, useBankAccounts, useLatestSession } from "../api/treasury";
import type { BankAccount, BankWithdrawal, CashSession } from "../api/treasury";
import { dayAfter, parseAmount, subtractAmounts } from "../design/format";
import { t } from "../i18n";
import { Alert } from "../ui/Alert";
import { Button } from "../ui/Button";
import { Field } from "../ui/Field";
import { currencyName, Money } from "../ui/Money";
import { MoneyField } from "../ui/MoneyField";
import { PendingAttempt } from "../ui/PendingAttempt";
import { SelectField } from "../ui/SelectField";
import { tidy } from "./ExpenseRequestForm";

const CARD = "grid gap-3 rounded-control border border-line bg-surface p-4";

/** The longest each reference and the note may be, as the server keeps them. */
const REFERENCE_LENGTH = 60;
const APPROVAL_LENGTH = 120;
const NOTE_LENGTH = 500;

interface Typed {
  account: string;
  amount: string;
  reference: string;
  approval_reference: string;
  note: string;
}

type Problems = Partial<Record<keyof Typed, string>>;

function label(account: BankAccount): string {
  const name = `${account.bank_name} · ${account.account_name} · ${currencyName(account.currency)}`;
  return account.is_active ? name : `${name} · ${t("withdraw.retired")}`;
}

/**
 * An account cash may be drawn from: an active one, or a stopped one that still holds
 * money, so finance can empty it into the box.
 */
function drawable(account: BankAccount): boolean {
  return account.is_active || account.available !== "0.00";
}

function WithdrawalForm({ session, accounts }: { session: CashSession; accounts: BankAccount[] }) {
  const navigate = useNavigate();
  const queryClient = useQueryClient();
  const attemptKey = useAttemptKey();
  const [typed, setTyped] = useState<Typed>({
    account: String(accounts[0]?.id ?? ""),
    amount: "",
    reference: "",
    approval_reference: "",
    note: "",
  });
  const [problems, setProblems] = useState<Problems>({});
  const [sent, setSent] = useState<Record<string, string | number> | null>(null);
  const withdraw = useMutation({
    mutationFn: (body: Record<string, string | number>) =>
      api<BankWithdrawal>("/treasury/withdrawals/", { method: "POST", body }),
    onSuccess: async () => {
      // The account, the box and the ledger have all moved. The day's session is read
      // again before arriving, so it never shows what the box held before the cash came in.
      await Promise.all([
        queryClient.invalidateQueries({ queryKey: ["treasury"] }),
        queryClient.invalidateQueries({ queryKey: cashSessionKey(session.id), refetchType: "all" }),
      ]);
      await navigate(`/treasury/sessions/${session.id}`, { state: { withdrawn: true } });
    },
  });
  const failure = withdraw.error instanceof ApiError ? withdraw.error : null;
  const lost = answerLost(failure);
  const account = accounts.find((one) => String(one.id) === typed.account) ?? accounts[0];

  function set(field: keyof Typed) {
    return (event: { target: { value: string } }) =>
      setTyped((now) => ({ ...now, [field]: event.target.value }));
  }

  function send(event: FormEvent) {
    event.preventDefault();
    const amount = parseAmount(typed.amount);
    const reference = tidy(typed.reference);
    const approval = tidy(typed.approval_reference);
    const found: Problems = {};
    if (amount === null || amount === "0.00" || amount.startsWith("-")) {
      found.amount = t("withdraw.amountInvalid");
    } else if (account && subtractAmounts(account.available, amount).startsWith("-")) {
      found.amount = t("withdraw.amountOver");
    }
    if (!reference) {
      found.reference = t("withdraw.referenceRequired");
    }
    if (!approval) {
      found.approval_reference = t("withdraw.approvalRequired");
    }
    setProblems(found);
    if (Object.keys(found).length > 0 || amount === null || account === undefined) {
      return;
    }
    const body = {
      bank_account_id: account.id,
      amount,
      reference,
      approval_reference: approval,
      note: tidy(typed.note),
      attempt_key: attemptKey,
    };
    setSent(body);
    withdraw.mutate(body);
  }

  const error = (field: keyof Typed) => problems[field] ?? failure?.fieldErrors[field]?.[0];
  const refused = failure !== null && !lost && Object.keys(failure.fieldErrors).length === 0;

  return (
    <form noValidate onSubmit={send} className={CARD} aria-label={t("withdraw.title")}>
      <fieldset
        disabled={sent !== null && (lost || withdraw.isPending)}
        className="m-0 grid gap-3 border-0 p-0"
      >
        <SelectField
          id="withdraw-account"
          label={t("withdraw.account")}
          value={typed.account}
          onChange={set("account")}
        >
          {accounts.map((option) => (
            <option key={option.id} value={String(option.id)}>
              {label(option)}
            </option>
          ))}
        </SelectField>
        {account && (
          <p role="note" aria-label={t("withdraw.available")} className="m-0 text-sm">
            {t("withdraw.available")}: <Money amount={account.available} currency={account.currency} />
          </p>
        )}
        <MoneyField
          id="withdraw-amount"
          label={t("withdraw.amount")}
          currency={account?.currency ?? ""}
          value={typed.amount}
          onChange={set("amount")}
          error={error("amount")}
        />
        <Field
          id="withdraw-reference"
          label={t("withdraw.reference")}
          hint={t("withdraw.referenceHint")}
          value={typed.reference}
          maxLength={REFERENCE_LENGTH}
          autoComplete="off"
          onChange={set("reference")}
          error={error("reference")}
        />
        <Field
          id="withdraw-approval"
          label={t("withdraw.approval")}
          hint={t("withdraw.approvalHint")}
          value={typed.approval_reference}
          maxLength={APPROVAL_LENGTH}
          autoComplete="off"
          onChange={set("approval_reference")}
          error={error("approval_reference")}
        />
        <Field
          id="withdraw-note"
          label={t("withdraw.note")}
          value={typed.note}
          maxLength={NOTE_LENGTH}
          onChange={set("note")}
          error={error("note")}
        />
      </fieldset>
      {refused && <Alert tone="danger">{failure.message}</Alert>}
      {lost && sent !== null ? (
        <PendingAttempt
          lost="withdraw.lost"
          checking={withdraw.isPending}
          onCheck={() => withdraw.mutate(sent)}
        />
      ) : (
        <Button type="submit" busy={withdraw.isPending} className="justify-self-start">
          {t("withdraw.send")}
        </Button>
      )}
    </form>
  );
}

export function BankWithdrawalPage() {
  const open = useLatestSession("open");
  const accounts = useBankAccounts();
  const usable = accounts.data?.filter(drawable) ?? [];

  let body;
  if (open.isPending || accounts.isPending) {
    body = <p className="m-0 text-muted">{t("common.loading")}</p>;
  } else if (open.error ?? accounts.error) {
    body = <Alert tone="danger">{(open.error ?? accounts.error)?.message}</Alert>;
  } else if (!open.data || open.data.business_date !== dayAfter(0)) {
    body = <Alert tone="warning">{t("withdraw.noSession")}</Alert>;
  } else if (usable.length === 0) {
    body = <Alert tone="warning">{t("withdraw.noAccount")}</Alert>;
  } else {
    body = <WithdrawalForm session={open.data} accounts={usable} />;
  }

  return (
    <>
      <h1 className="m-0 text-xl font-bold text-heading">{t("withdraw.title")}</h1>
      <p className="m-0 text-muted">{t("withdraw.intro")}</p>
      {body}
      <Link to="/treasury" className="text-base text-link">
        {t("common.back")}
      </Link>
    </>
  );
}
