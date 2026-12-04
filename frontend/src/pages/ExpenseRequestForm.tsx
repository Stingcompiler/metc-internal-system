import { useMutation, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import type { FormEvent } from "react";
import { Link, useNavigate } from "react-router";

import { api, ApiError } from "../api/client";
import { expenseRequestKey, expenseRequestsKey } from "../api/expenses";
import type { ExpenseRequest, ExpenseType } from "../api/expenses";
import { useAttemptKey } from "../api/permits";
import { answerLost } from "../api/receipts";
import { dayAfter, parseAmount } from "../design/format";
import { t } from "../i18n";
import { Alert } from "../ui/Alert";
import { Button } from "../ui/Button";
import { Field } from "../ui/Field";
import { currencyName } from "../ui/Money";
import { MoneyField } from "../ui/MoneyField";
import { PendingAttempt } from "../ui/PendingAttempt";
import { SelectField } from "../ui/SelectField";
import { TextAreaField } from "../ui/TextAreaField";

const CARD = "grid gap-3 rounded-control border border-line bg-surface p-4";

/** The limits the server keeps, checked here first so a long text is not sent to be refused. */
export const PAYEE_LENGTH = 160;
export const PURPOSE_LENGTH = 500;

/** Spaces trimmed and runs of them made one, as the server keeps a line. */
export function tidy(text: string): string {
  return text.trim().split(/\s+/).filter(Boolean).join(" ");
}

interface Typed {
  type: string;
  payee: string;
  purpose: string;
  expense_date: string;
  currency: string;
  amount: string;
}

type Problems = Partial<Record<keyof Typed, string>>;
type Sent = Record<string, string | number>;

interface Props {
  /** Kinds a request may be written under: those in use, and a stopped one it already has. */
  kinds: ExpenseType[];
  currencies: string[];
  /** The request being changed; a new one when absent. */
  start?: ExpenseRequest;
}

export function ExpenseRequestForm({ kinds, currencies, start }: Props) {
  const navigate = useNavigate();
  const queryClient = useQueryClient();
  const attemptKey = useAttemptKey();
  const today = dayAfter(0);
  const [typed, setTyped] = useState<Typed>({
    type: start ? String(start.type) : "",
    payee: start?.payee ?? "",
    purpose: start?.purpose ?? "",
    expense_date: start?.expense_date ?? today,
    currency: start?.currency ?? currencies[0] ?? "",
    amount: start?.amount ?? "",
  });
  const [problems, setProblems] = useState<Problems>({});
  // What was sent: once an answer is lost, the same request is sent again as it was.
  const [sent, setSent] = useState<Sent | null>(null);
  const write = useMutation({
    mutationFn: (body: Sent) =>
      start
        ? api<ExpenseRequest>(`/expenses/requests/${start.id}/`, { method: "PATCH", body })
        : api<ExpenseRequest>("/expenses/requests/", { method: "POST", body }),
    onSuccess: async (request) => {
      queryClient.setQueryData(expenseRequestKey(request.id), request);
      await queryClient.invalidateQueries({ queryKey: [...expenseRequestsKey, "list"] });
      await navigate(`/expenses/requests/${request.id}`, {
        state: start ? { changed: true } : { written: true },
      });
    },
  });
  const failure = write.error instanceof ApiError ? write.error : null;
  const lost = answerLost(failure);
  const changedMeanwhile = failure?.code === "EXPENSE_REQUEST_CHANGED";
  const frozen = sent !== null && (lost || write.isPending);

  function set(field: keyof Typed) {
    return (event: { target: { value: string } }) =>
      setTyped((now) => ({ ...now, [field]: event.target.value }));
  }

  function send(event: FormEvent) {
    event.preventDefault();
    const payee = tidy(typed.payee);
    const purpose = tidy(typed.purpose);
    const amount = parseAmount(typed.amount);
    const found: Problems = {};
    if (!typed.type) {
      found.type = t("expenseRequests.typeRequired");
    }
    if (!payee) {
      found.payee = t("expenseRequests.payeeRequired");
    } else if (payee.length > PAYEE_LENGTH) {
      found.payee = t("expenseRequests.payeeTooLong");
    }
    if (!purpose) {
      found.purpose = t("expenseRequests.purposeRequired");
    } else if (purpose.length > PURPOSE_LENGTH) {
      found.purpose = t("expenseRequests.purposeTooLong");
    }
    if (!typed.expense_date || typed.expense_date > today) {
      found.expense_date = t("expenseRequests.dateInvalid");
    }
    if (amount === null || amount === "0.00" || amount.startsWith("-")) {
      found.amount = t("expenseRequests.amountInvalid");
    }
    setProblems(found);
    if (Object.keys(found).length > 0 || amount === null) {
      return;
    }
    const body: Sent = {
      type: Number(typed.type),
      payee,
      purpose,
      expense_date: typed.expense_date,
      currency: typed.currency,
      amount,
      source: "cash",
      attempt_key: attemptKey,
      ...(start ? { version: start.version } : {}),
    };
    setSent(body);
    write.mutate(body);
  }

  const error = (field: keyof Typed) => problems[field] ?? failure?.fieldErrors[field]?.[0];
  const label = t(start ? "expenseRequests.changeSubmit" : "expenseRequests.submit");

  return (
    <form noValidate onSubmit={send} className={CARD} aria-label={label}>
      {start?.status === "approved" && (
        <Alert tone="warning">{t("expenseRequests.changeVoidsApproval")}</Alert>
      )}
      <fieldset disabled={frozen} className="m-0 grid gap-3 border-0 p-0">
        <SelectField
          id="request-type"
          label={t("expenseRequests.type")}
          value={typed.type}
          onChange={set("type")}
          error={error("type")}
        >
          <option value="">{t("expenseRequests.typeChoose")}</option>
          {kinds.map((kind) => (
            <option key={kind.id} value={kind.id}>
              {kind.name}
            </option>
          ))}
        </SelectField>
        <Field
          id="request-payee"
          label={t("expenseRequests.payee")}
          hint={t("expenseRequests.payeeHint")}
          autoComplete="off"
          value={typed.payee}
          onChange={set("payee")}
          error={error("payee")}
        />
        <TextAreaField
          id="request-purpose"
          label={t("expenseRequests.purpose")}
          hint={t("expenseRequests.purposeHint")}
          rows={3}
          value={typed.purpose}
          onChange={set("purpose")}
          error={error("purpose")}
        />
        <Field
          id="request-date"
          type="date"
          label={t("expenseRequests.expenseDate")}
          max={today}
          value={typed.expense_date}
          onChange={set("expense_date")}
          error={error("expense_date")}
        />
        <SelectField
          id="request-currency"
          label={t("expenseRequests.currency")}
          hint={t("expenseRequests.cashOnly")}
          value={typed.currency}
          onChange={set("currency")}
        >
          {currencies.map((code) => (
            <option key={code} value={code}>
              {currencyName(code)}
            </option>
          ))}
        </SelectField>
        <MoneyField
          id="request-amount"
          label={t("expenseRequests.amount")}
          currency={typed.currency}
          value={typed.amount}
          onChange={set("amount")}
          error={error("amount")}
        />
      </fieldset>
      {changedMeanwhile && start && (
        <Alert tone="warning">
          {failure.message}{" "}
          <Link
            to={`/expenses/requests/${start.id}`}
            className="text-link"
            onClick={() => void queryClient.invalidateQueries({ queryKey: expenseRequestsKey })}
          >
            {t("expenseRequests.seeNow")}
          </Link>
        </Alert>
      )}
      {failure &&
        !lost &&
        !changedMeanwhile &&
        Object.keys(failure.fieldErrors).length === 0 && (
          <Alert tone="danger">{failure.message}</Alert>
        )}
      {lost && sent !== null ? (
        <PendingAttempt checking={write.isPending} onCheck={() => write.mutate(sent)} />
      ) : (
        <Button type="submit" busy={write.isPending} className="justify-self-start">
          {label}
        </Button>
      )}
    </form>
  );
}
