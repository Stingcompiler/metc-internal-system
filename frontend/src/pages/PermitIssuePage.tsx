import { useMutation, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import type { FormEvent } from "react";
import { Link, useNavigate, useParams } from "react-router";

import { api, ApiError } from "../api/client";
import { isGeneral } from "../api/college";
import { permitKey, useAttemptKey } from "../api/permits";
import type { Permit } from "../api/permits";
import { useStatement } from "../api/students";
import type { Enrollment, Statement } from "../api/students";
import { dayAfter, parseAmount } from "../design/format";
import { t } from "../i18n";
import { Alert } from "../ui/Alert";
import { Button } from "../ui/Button";
import { CheckField } from "../ui/CheckField";
import { Field } from "../ui/Field";
import { Money } from "../ui/Money";
import { MoneyField } from "../ui/MoneyField";
import { SelectField } from "../ui/SelectField";
import { StudentFormPage } from "./StudentFormPage";

/** A permit is given a week to be collected unless the registrar says otherwise. */
const DAYS_TO_COLLECT = 7;

interface Problems {
  term?: string;
  amount?: string;
  expires?: string;
}

function IssueForm({ enrollment, statement }: { enrollment: Enrollment; statement: Statement }) {
  const navigate = useNavigate();
  const queryClient = useQueryClient();
  const attemptKey = useAttemptKey();
  // A term the student is registered in and still owes something for.
  const terms = statement.terms.filter(
    (entry) => entry.registration !== null && entry.remaining !== "0.00",
  );
  const [termId, setTermId] = useState(terms.length === 1 ? String(terms[0]?.term.id) : "");
  const [amount, setAmount] = useState("");
  const [expiresOn, setExpiresOn] = useState(dayAfter(DAYS_TO_COLLECT));
  const [problems, setProblems] = useState<Problems>({});
  const [advance, setAdvance] = useState(false);
  const chosen = terms.find((entry) => String(entry.term.id) === termId);
  // From a year's first term, the second can be paid with it in one go.
  const ahead =
    chosen?.term.half === 1
      ? statement.terms.find(
          (entry) =>
            entry.term.year_id === chosen.term.year_id &&
            entry.term.half === 2 &&
            entry.remaining !== "0.00",
        )
      : undefined;
  const advancing = advance && ahead !== undefined;

  const issue = useMutation({
    mutationFn: (body: Record<string, unknown>) =>
      api<Permit>("/permits/", { method: "POST", body }),
    onSuccess: async (permit) => {
      queryClient.setQueryData(permitKey(permit.id), permit);
      await queryClient.invalidateQueries({ queryKey: ["permits", "list"] });
      await navigate(`/permits/${permit.id}`, { state: { issued: true } });
    },
  });
  const failure = issue.error instanceof ApiError ? issue.error : null;
  const held = failure?.code === "PERMIT_OPEN" ? Number(failure.currentState.permit_id) : null;

  function submit(event: FormEvent) {
    event.preventDefault();
    const found: Problems = {};
    const typed = amount.trim();
    const parsed = typed ? parseAmount(typed) : null;
    if (!termId) found.term = t("field.required");
    if (typed && parsed === null) found.amount = t("money.invalid");
    if (!expiresOn) found.expires = t("field.required");
    setProblems(found);
    if (Object.keys(found).length === 0) {
      issue.mutate({
        enrollment_id: enrollment.id,
        term_id: Number(termId),
        expires_on: expiresOn,
        amount: parsed,
        advance: advancing,
        attempt_key: attemptKey,
      });
    }
  }

  if (terms.length === 0) {
    return <Alert tone="warning">{t("issue.noTerm")}</Alert>;
  }

  return (
    <>
      {isGeneral(failure) && (
        <Alert tone="danger">
          {failure.message}{" "}
          {held !== null && (
            <Link to={`/permits/${held}`} className="text-link">
              {t("issue.openHeld")}
            </Link>
          )}
        </Alert>
      )}
      <form
        onSubmit={submit}
        noValidate
        className="grid gap-4 rounded-control border border-line bg-surface p-4"
      >
        <p className="m-0 font-semibold">{enrollment.program.name}</p>
        <SelectField
          id="issue-term"
          label={t("issue.term")}
          value={termId}
          onChange={(event) => setTermId(event.target.value)}
          error={problems.term || failure?.fieldErrors.term_id?.[0]}
        >
          <option value="">{t("issue.chooseTerm")}</option>
          {terms.map((entry) => (
            <option key={entry.term.id} value={entry.term.id}>
              {entry.term.half_label} {entry.term.year_name}
            </option>
          ))}
        </SelectField>
        {chosen && (
          <p className="m-0 text-base">
            {t("issue.remaining")}: <Money amount={chosen.remaining} currency={statement.currency} />
          </p>
        )}
        {ahead && (
          <CheckField
            id="issue-advance"
            label={t("issue.advance")}
            checked={advance}
            onChange={(event) => setAdvance(event.target.checked)}
          />
        )}
        {advancing && (
          <p className="m-0 text-base">
            {t("issue.remainingAhead")}:{" "}
            <Money amount={ahead.remaining} currency={statement.currency} />
          </p>
        )}
        <MoneyField
          id="issue-amount"
          label={`${t("issue.amount")} (${t("common.optional")})`}
          currency={statement.currency}
          hint={t("issue.amountHint")}
          value={amount}
          onChange={(event) => setAmount(event.target.value)}
          error={problems.amount || failure?.fieldErrors.amount?.[0]}
        />
        <Field
          id="issue-expires"
          type="date"
          label={t("issue.expiresOn")}
          hint={t("issue.expiresHint")}
          min={dayAfter(0)}
          value={expiresOn}
          onChange={(event) => setExpiresOn(event.target.value)}
          error={problems.expires || failure?.fieldErrors.expires_on?.[0]}
        />
        <Button type="submit" busy={issue.isPending}>
          {t("issue.submit")}
        </Button>
      </form>
    </>
  );
}

function Loaded({ enrollment }: { enrollment: Enrollment }) {
  const statement = useStatement(enrollment.id);
  if (statement.isPending) {
    return <p className="m-0 text-muted">{t("common.loading")}</p>;
  }
  if (statement.error) {
    return <Alert tone="danger">{statement.error.message}</Alert>;
  }
  return <IssueForm enrollment={enrollment} statement={statement.data} />;
}

export function PermitIssuePage() {
  const enrollmentId = Number(useParams().enrollmentId);
  return (
    <StudentFormPage title={t("issue.title")} intro={t("issue.intro")}>
      {(student) => {
        const enrollment = student.enrollments.find((entry) => entry.id === enrollmentId);
        return enrollment ? (
          <Loaded key={enrollment.id} enrollment={enrollment} />
        ) : (
          <Alert tone="danger">{t("enrollment.notFound")}</Alert>
        );
      }}
    </StudentFormPage>
  );
}
