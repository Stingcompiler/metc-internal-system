import { useMutation, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import type { FormEvent } from "react";
import { Link, useNavigate } from "react-router";

import { api, ApiError } from "../api/client";
import { useAttemptKey } from "../api/permits";
import { useBankAccounts } from "../api/treasury";
import type { AccountTransfer, BankAccount } from "../api/treasury";
import { dayAfter, parseAmount, subtractAmounts, sumAmounts } from "../design/format";
import { t } from "../i18n";
import { Alert } from "../ui/Alert";
import { Button } from "../ui/Button";
import { Field } from "../ui/Field";
import { currencyName, Money } from "../ui/Money";
import { MoneyField } from "../ui/MoneyField";
import { SelectField } from "../ui/SelectField";

const CARD = "grid gap-3 rounded-control border border-line bg-surface p-4";

/** How many days after the transfer the receiving bank may enter it, as the server allows. */
const BANK_DATE_LAG_DAYS = 14;

type FeeSide = "" | "from" | "to";

interface Typed {
  from: string;
  to: string;
  amount: string;
  received: string;
  reference: string;
  bank_date: string;
  fee_side: FeeSide;
  fee: string;
  note: string;
}

type Problems = Partial<Record<keyof Typed, string>>;

function label(account: BankAccount): string {
  return `${account.bank_name} · ${account.account_name} · ${currencyName(account.currency)}`;
}

function TransferForm({ accounts }: { accounts: BankAccount[] }) {
  const navigate = useNavigate();
  const queryClient = useQueryClient();
  const attemptKey = useAttemptKey();
  const today = dayAfter(0);
  const latest = dayAfter(BANK_DATE_LAG_DAYS);
  const [typed, setTyped] = useState<Typed>({
    from: String(accounts[0]?.id ?? ""),
    to: "",
    amount: "",
    received: "",
    reference: "",
    bank_date: today,
    fee_side: "",
    fee: "",
    note: "",
  });
  const [problems, setProblems] = useState<Problems>({});
  const transfer = useMutation({
    mutationFn: (body: Record<string, string | number | null>) =>
      api<AccountTransfer>("/treasury/transfers/", { method: "POST", body }),
    onSuccess: async () => {
      // Both accounts have moved: their balances are read again before arriving.
      await queryClient.invalidateQueries({ queryKey: ["treasury"], refetchType: "all" });
      await navigate("/treasury/banks", { state: { transferred: true } });
    },
  });
  const failure = transfer.error instanceof ApiError ? transfer.error : null;

  const sending = accounts.find((one) => String(one.id) === typed.from);
  // Money enters only an active account, and never the one it leaves.
  const receivers = accounts.filter((one) => one.is_active && one.id !== sending?.id);
  const receiving = receivers.find((one) => String(one.id) === typed.to);
  const across = sending !== undefined && receiving !== undefined && sending.currency !== receiving.currency;
  const feeAccount = typed.fee_side === "from" ? sending : typed.fee_side === "to" ? receiving : undefined;

  function set(field: keyof Typed) {
    return (event: { target: { value: string } }) =>
      setTyped((now) => {
        const next = { ...now, [field]: event.target.value };
        // A receiver that is now the sending account is no longer a choice.
        if (field === "from" && next.to === next.from) {
          next.to = "";
        }
        return next;
      });
  }

  function send(event: FormEvent) {
    event.preventDefault();
    const amount = parseAmount(typed.amount);
    const received = across ? parseAmount(typed.received) : null;
    const fee = typed.fee_side ? parseAmount(typed.fee) : null;
    const found: Problems = {};
    if (receiving === undefined) {
      found.to = t("bankTransfer.toRequired");
    }
    if (amount === null || amount === "0.00" || amount.startsWith("-")) {
      found.amount = t("bankTransfer.amountInvalid");
    }
    if (across && (received === null || received === "0.00" || received.startsWith("-"))) {
      found.received = t("bankTransfer.receivedInvalid");
    }
    if (typed.fee_side && (fee === null || fee === "0.00" || fee.startsWith("-"))) {
      found.fee = t("bankTransfer.feeInvalid");
    }
    if (sending && amount !== null && !found.amount && !found.fee) {
      const leaving = typed.fee_side === "from" && fee !== null ? sumAmounts([amount, fee]) : amount;
      if (subtractAmounts(sending.available, leaving).startsWith("-")) {
        found.amount = t("bankTransfer.amountOver");
      }
    }
    if (!typed.reference.trim()) {
      found.reference = t("bankTransfer.referenceRequired");
    }
    if (typed.bank_date < today || typed.bank_date > latest) {
      found.bank_date = t("bankTransfer.bankDateInvalid");
    }
    setProblems(found);
    if (Object.keys(found).length > 0 || !sending || !receiving || amount === null) {
      return;
    }
    transfer.mutate({
      from_account_id: sending.id,
      to_account_id: receiving.id,
      amount,
      received_amount: received,
      reference: typed.reference.trim(),
      bank_date: typed.bank_date,
      fee_amount: fee,
      fee_side: typed.fee_side,
      note: typed.note.trim(),
      attempt_key: attemptKey,
    });
  }

  const error = (field: keyof Typed, server: string = field) =>
    problems[field] ?? failure?.fieldErrors[server]?.[0];

  return (
    <form noValidate onSubmit={send} className={CARD} aria-label={t("bankTransfer.title")}>
      <SelectField
        id="transfer-from"
        label={t("bankTransfer.from")}
        value={typed.from}
        onChange={set("from")}
      >
        {accounts.map((option) => (
          <option key={option.id} value={String(option.id)}>
            {label(option)}
          </option>
        ))}
      </SelectField>
      {sending && (
        <p role="note" aria-label={t("bankTransfer.available")} className="m-0 text-sm">
          {t("bankTransfer.available")}:{" "}
          <Money amount={sending.available} currency={sending.currency} />
        </p>
      )}
      <SelectField
        id="transfer-to"
        label={t("bankTransfer.to")}
        hint={t("bankTransfer.toHint")}
        value={receiving ? typed.to : ""}
        onChange={set("to")}
        error={error("to", "to_account_id")}
      >
        <option value="">{t("bankTransfer.chooseTo")}</option>
        {receivers.map((option) => (
          <option key={option.id} value={String(option.id)}>
            {label(option)}
          </option>
        ))}
      </SelectField>
      <MoneyField
        id="transfer-amount"
        label={t("bankTransfer.amount")}
        currency={sending?.currency ?? ""}
        value={typed.amount}
        onChange={set("amount")}
        error={error("amount")}
      />
      {across && (
        <MoneyField
          id="transfer-received"
          label={t("bankTransfer.received")}
          hint={t("bankTransfer.receivedHint")}
          currency={receiving.currency}
          value={typed.received}
          onChange={set("received")}
          error={error("received", "received_amount")}
        />
      )}
      <Field
        id="transfer-reference"
        label={t("bankTransfer.reference")}
        hint={t("bankTransfer.referenceHint")}
        value={typed.reference}
        maxLength={60}
        autoComplete="off"
        onChange={set("reference")}
        error={error("reference")}
      />
      <Field
        id="transfer-bank-date"
        type="date"
        label={t("bankTransfer.bankDate")}
        hint={t("bankTransfer.bankDateHint")}
        min={today}
        max={latest}
        value={typed.bank_date}
        onChange={set("bank_date")}
        error={error("bank_date")}
      />
      <SelectField
        id="transfer-fee-side"
        label={t("bankTransfer.feeSide")}
        value={typed.fee_side}
        onChange={set("fee_side")}
        error={error("fee_side")}
      >
        <option value="">{t("bankTransfer.feeNone")}</option>
        <option value="from">{t("bankTransfer.feeFrom")}</option>
        <option value="to">{t("bankTransfer.feeTo")}</option>
      </SelectField>
      {typed.fee_side && (
        <MoneyField
          id="transfer-fee"
          label={t("bankTransfer.feeAmount")}
          hint={t("bankTransfer.feeHint")}
          currency={feeAccount?.currency ?? ""}
          value={typed.fee}
          onChange={set("fee")}
          error={error("fee", "fee_amount")}
        />
      )}
      <Field
        id="transfer-note"
        label={t("bankTransfer.note")}
        value={typed.note}
        onChange={set("note")}
        error={error("note")}
      />
      {failure && Object.keys(failure.fieldErrors).length === 0 && (
        <Alert tone="danger">{failure.message}</Alert>
      )}
      <Button type="submit" busy={transfer.isPending} className="justify-self-start">
        {t("bankTransfer.send")}
      </Button>
    </form>
  );
}

export function BankTransferPage() {
  const accounts = useBankAccounts();
  const all = accounts.data ?? [];
  const enough = all.length >= 2 && all.some((account) => account.is_active);

  let body;
  if (accounts.isPending) {
    body = <p className="m-0 text-muted">{t("common.loading")}</p>;
  } else if (accounts.error) {
    body = <Alert tone="danger">{accounts.error.message}</Alert>;
  } else if (!enough) {
    body = <Alert tone="warning">{t("bankTransfer.tooFew")}</Alert>;
  } else {
    body = <TransferForm accounts={all} />;
  }

  return (
    <>
      <h1 className="m-0 text-xl font-bold text-heading">{t("bankTransfer.title")}</h1>
      <p className="m-0 text-muted">{t("bankTransfer.intro")}</p>
      {body}
      <Link to="/treasury/banks" className="text-base text-link">
        {t("common.back")}
      </Link>
    </>
  );
}
