import { useMutation, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import type { FormEvent } from "react";
import { Link, useNavigate } from "react-router";

import { api, ApiError } from "../api/client";
import { paperKey } from "../api/paper";
import type { PaperReceipt } from "../api/paper";
import { useAttemptKey } from "../api/permits";
import { answerLost } from "../api/receipts";
import { useCurrencies } from "../api/treasury";
import { dayAfter, parseAmount } from "../design/format";
import { t } from "../i18n";
import { Alert } from "../ui/Alert";
import { Button } from "../ui/Button";
import { Field } from "../ui/Field";
import { currencyName } from "../ui/Money";
import { MoneyField } from "../ui/MoneyField";
import { PendingAttempt } from "../ui/PendingAttempt";
import { SelectField } from "../ui/SelectField";

const CARD = "grid gap-3 rounded-control border border-line bg-surface p-4";

interface Typed {
  paper_number: string;
  business_date: string;
  currency: string;
  amount: string;
  written_permit: string;
  written_student_no: string;
  written_name: string;
  note: string;
}

type Problems = Partial<Record<keyof Typed | "who", string>>;
type Sent = Record<string, string | number | null>;

function PaperForm({ currencies }: { currencies: string[] }) {
  const navigate = useNavigate();
  const queryClient = useQueryClient();
  const attemptKey = useAttemptKey();
  const today = dayAfter(0);
  const [typed, setTyped] = useState<Typed>({
    paper_number: "",
    business_date: today,
    currency: currencies[0] ?? "",
    amount: "",
    written_permit: "",
    written_student_no: "",
    written_name: "",
    note: "",
  });
  const [problems, setProblems] = useState<Problems>({});
  // What was sent: once an answer is lost, the same paper is sent again as it was.
  const [sent, setSent] = useState<Sent | null>(null);
  const post = useMutation({
    mutationFn: (body: Sent) =>
      api<PaperReceipt>("/payments/emergency-receipts/", { method: "POST", body }),
    onSuccess: async (paper) => {
      queryClient.setQueryData(paperKey(paper.id), paper);
      // The box, the permit, the student's balance and the receipts may all have moved.
      await Promise.all(
        [["receipts"], ["treasury"], ["permits"], ["students"]].map((queryKey) =>
          queryClient.invalidateQueries({ queryKey }),
        ),
      );
      await navigate(`/receipts/paper/${paper.id}`, { state: { posted: true } });
    },
  });
  const failure = post.error instanceof ApiError ? post.error : null;
  const lost = answerLost(failure);
  const postedBefore =
    failure?.code === "PAPER_RECEIPT_POSTED" ? Number(failure.currentState.emergency_id) : null;
  const frozen = sent !== null && (lost || post.isPending);

  function set(field: keyof Typed) {
    return (event: { target: { value: string } }) =>
      setTyped((now) => ({ ...now, [field]: event.target.value }));
  }

  function send(event: FormEvent) {
    event.preventDefault();
    const amount = parseAmount(typed.amount);
    const permit = typed.written_permit.trim();
    const studentNo = typed.written_student_no.trim();
    const name = typed.written_name.trim();
    const found: Problems = {};
    if (!typed.paper_number.trim()) {
      found.paper_number = t("paper.numberRequired");
    }
    if (!typed.business_date || typed.business_date > today) {
      found.business_date = t("paper.dayInvalid");
    }
    if (amount === null || amount === "0.00" || amount.startsWith("-")) {
      found.amount = t("paper.amountInvalid");
    }
    if (permit && !/^[0-9]+$/.test(permit)) {
      found.written_permit = t("paper.permitInvalid");
    }
    if (!permit && !studentNo && !name) {
      found.who = t("paper.whoRequired");
    }
    setProblems(found);
    if (Object.keys(found).length > 0 || amount === null) {
      return;
    }
    const body: Sent = {
      paper_number: typed.paper_number.trim(),
      business_date: typed.business_date,
      currency: typed.currency,
      amount,
      written_permit: permit ? Number(permit) : null,
      written_student_no: studentNo,
      written_name: name,
      note: typed.note.trim(),
      attempt_key: attemptKey,
    };
    setSent(body);
    post.mutate(body);
  }

  const error = (field: keyof Typed) => problems[field] ?? failure?.fieldErrors[field]?.[0];

  return (
    <form noValidate onSubmit={send} className={CARD} aria-label={t("paper.post")}>
      <fieldset disabled={frozen} className="m-0 grid gap-3 border-0 p-0">
        <Field
          id="paper-number"
          label={t("paper.number")}
          hint={t("paper.numberHint")}
          value={typed.paper_number}
          maxLength={30}
          autoComplete="off"
          onChange={set("paper_number")}
          error={error("paper_number")}
        />
        <Field
          id="paper-day"
          type="date"
          label={t("paper.businessDate")}
          hint={t("paper.dayHint")}
          max={today}
          value={typed.business_date}
          onChange={set("business_date")}
          error={error("business_date")}
        />
        <SelectField
          id="paper-currency"
          label={t("paper.currency")}
          hint={t("paper.cashOnly")}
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
          id="paper-amount"
          label={t("paper.amount")}
          currency={typed.currency}
          value={typed.amount}
          onChange={set("amount")}
          error={error("amount")}
        />
        <fieldset
          className="m-0 grid gap-3 border-0 p-0"
          aria-describedby={problems.who ? "paper-who-error" : "paper-who-hint"}
        >
          <legend className="mb-1 text-base font-semibold text-heading">{t("paper.who")}</legend>
          <p id="paper-who-hint" className="m-0 text-sm text-muted">
            {t("paper.whoHint")}
          </p>
          {problems.who && (
            <p id="paper-who-error" className="m-0 text-sm text-danger-text">
              {problems.who}
            </p>
          )}
          <Field
            id="paper-permit"
            label={t("paper.writtenPermit")}
            inputMode="numeric"
            autoComplete="off"
            value={typed.written_permit}
            onChange={set("written_permit")}
            error={error("written_permit")}
          />
          <Field
            id="paper-student-no"
            label={t("paper.writtenStudentNo")}
            autoComplete="off"
            value={typed.written_student_no}
            onChange={set("written_student_no")}
            error={error("written_student_no")}
          />
          <Field
            id="paper-name"
            label={t("paper.writtenName")}
            autoComplete="off"
            value={typed.written_name}
            onChange={set("written_name")}
            error={error("written_name")}
          />
        </fieldset>
        <Field
          id="paper-note"
          label={t("paper.note")}
          value={typed.note}
          onChange={set("note")}
          error={error("note")}
        />
      </fieldset>
      {postedBefore !== null && (
        <Alert tone="warning">
          {failure?.message}{" "}
          <Link to={`/receipts/paper/${postedBefore}`} className="text-link">
            {t("paper.openPosted")}
          </Link>
        </Alert>
      )}
      {failure && !lost && postedBefore === null && Object.keys(failure.fieldErrors).length === 0 && (
        <Alert tone="danger">{failure.message}</Alert>
      )}
      {lost && sent !== null ? (
        <PendingAttempt checking={post.isPending} onCheck={() => post.mutate(sent)} />
      ) : (
        <Button type="submit" busy={post.isPending} className="justify-self-start">
          {t("paper.send")}
        </Button>
      )}
    </form>
  );
}

export function PaperReceiptNewPage() {
  const currencies = useCurrencies();

  let body;
  if (currencies.isPending) {
    body = <p className="m-0 text-muted">{t("common.loading")}</p>;
  } else if (currencies.error) {
    body = <Alert tone="danger">{currencies.error.message}</Alert>;
  } else {
    body = <PaperForm currencies={currencies.data.map((currency) => currency.code)} />;
  }

  return (
    <>
      <h1 className="m-0 text-xl font-bold text-heading">{t("paper.post")}</h1>
      <p className="m-0 text-muted">{t("paper.postIntro")}</p>
      {body}
      <Link to="/receipts/paper" className="text-base text-link">
        {t("common.back")}
      </Link>
    </>
  );
}
