import { useMutation, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import type { FormEvent } from "react";
import { useNavigate, useParams } from "react-router";

import { api, ApiError } from "../api/client";
import { isGeneral } from "../api/college";
import { useAttemptKey } from "../api/permits";
import { ACADEMIC_STATUS, statementKey, useStatement } from "../api/students";
import type { Enrollment, Statement, Student, TermStatement } from "../api/students";
import { formatCount, sumAmounts } from "../design/format";
import { t } from "../i18n";
import { Alert } from "../ui/Alert";
import { Button } from "../ui/Button";
import { Fact, Facts, Latin } from "../ui/Facts";
import { Field } from "../ui/Field";
import { StatusBadge } from "../ui/StatusBadge";
import { Money } from "../ui/Money";
import { TextAreaField } from "../ui/TextAreaField";
import { StudentFormPage } from "./StudentFormPage";

type Registered = TermStatement & { registration: NonNullable<TermStatement["registration"]> };
type Outcome = "approved" | "repeat" | "suspended";

function registeredIn(statement: Statement): Registered[] {
  return statement.terms.filter((entry): entry is Registered => entry.registration !== null);
}

/** Whether a suspension took the enrollment's latest registration back: nothing corrects it. */
export function latestCancelled(statement: Statement): boolean {
  return registeredIn(statement).at(-1)?.registration.academic_decision === "cancelled";
}

/**
 * The registration a review corrects and the one it is measured on: the latest two of
 * the enrollment, or null when the latest has none before it or was cancelled. The
 * server sends the terms in the order they are taught.
 */
export function correctable(statement: Statement): { latest: Registered; before: Registered } | null {
  const registered = registeredIn(statement);
  const latest = registered.at(-1);
  const before = registered.at(-2);
  if (!latest || !before || latest.registration.academic_decision === "cancelled") {
    return null;
  }
  return { latest, before };
}

const YEAR_SHARES = new Set(["registration", "tuition"]);

/**
 * What a suspension does to the year's money, as the statement shows it now: what was paid
 * of the registration and tuition shares from the registration's term onward goes to
 * credit, and what is left of them is relieved. The server works it out again when sent.
 */
export function suspensionMoney(
  statement: Statement,
  latest: Registered,
): { toCredit: string; relieved: string } {
  const charges = statement.terms
    .filter(
      (entry) => entry.term.year_id === latest.term.year_id && entry.term.half >= latest.term.half,
    )
    .flatMap((entry) => entry.charges)
    .filter((charge) => YEAR_SHARES.has(charge.fee_type));
  return {
    toCredit: sumAmounts(charges.map((charge) => charge.paid)),
    relieved: sumAmounts(charges.map((charge) => charge.remaining)),
  };
}

/** One registration as the clerk reads it: the term, then where it stands in the program. */
function RegistrationFacts({ heading, entry }: { heading: string; entry: Registered }) {
  const { term, registration } = entry;
  const headingId = `registration-${registration.id}`;
  return (
    <section aria-labelledby={headingId} className="grid gap-1 rounded-control bg-canvas p-3">
      <h2 id={headingId} className="m-0 text-sm font-semibold text-muted">
        {heading}
      </h2>
      <p className="m-0 font-semibold">
        {term.half_label} <Latin>{term.year_name}</Latin>
      </p>
      <p className="m-0 flex flex-wrap items-center gap-2 text-sm">
        <span>
          {t("statement.semester")} {formatCount(registration.semester_no)} ·{" "}
          {t("enrollment.level")} {formatCount(registration.level_no)} · {registration.kind_label}
        </span>
        <StatusBadge status={ACADEMIC_STATUS[registration.academic_decision ?? "approved"]} />
      </p>
    </section>
  );
}

interface CorrectionFormProps {
  student: Student;
  enrollment: Enrollment;
  statement: Statement;
  latest: Registered;
  before: Registered;
}

type Problems = Partial<Record<"outcome" | "reference" | "reason", string>>;

function CorrectionForm({ student, enrollment, statement, latest, before }: CorrectionFormProps) {
  const navigate = useNavigate();
  const queryClient = useQueryClient();
  const attemptKey = useAttemptKey();
  const [outcome, setOutcome] = useState<Outcome | "">("");
  const [reference, setReference] = useState("");
  const [reason, setReason] = useState("");
  const [problems, setProblems] = useState<Problems>({});

  // A repeat starts the level of the registration before from its first semester,
  // which is taught in the first term of a year.
  const repeatSemester = before.registration.level_no * 2 - 1;
  const repeatable = latest.term.half === 1;
  // A suspension takes back a move between years: from the second term of one year to
  // the first of the next. The server also checks that a move opened the registration.
  const suspendable =
    latest.term.half === 1 && before.term.half === 2 && latest.term.year_id !== before.term.year_id;
  const money = suspensionMoney(statement, latest);

  const correct = useMutation({
    mutationFn: () =>
      outcome === "suspended"
        ? api<Student>(`/payments/registrations/${latest.registration.id}/suspend/`, {
            method: "POST",
            body: { reference: reference.trim(), reason: reason.trim(), attempt_key: attemptKey },
          })
        : api<Student>(`/students/registrations/${latest.registration.id}/correct/`, {
            method: "POST",
            body: { outcome, reference: reference.trim(), reason: reason.trim() },
          }),
    onSuccess: async () => {
      // The answer is the file, which holds no registration. The term as it now stands is
      // read with the statement before the file opens, so it never shows the old one. The
      // file and its permits are read again as it opens.
      await queryClient.invalidateQueries({ queryKey: statementKey(enrollment.id) });
      await navigate(`/students/${student.id}`, {
        replace: true,
        state: outcome === "suspended" ? { suspended: true } : { corrected: true },
      });
    },
  });
  const failure = correct.error instanceof ApiError ? correct.error : null;

  function submit(event: FormEvent) {
    event.preventDefault();
    const found: Problems = {};
    if (!outcome) found.outcome = t("field.required");
    if (!reference.trim()) found.reference = t("field.required");
    if (!reason.trim()) found.reason = t("field.required");
    setProblems(found);
    if (Object.keys(found).length === 0) {
      correct.mutate();
    }
  }

  const outcomeError = problems.outcome || failure?.fieldErrors.outcome?.[0];
  const choices: { value: Outcome; label: string; hint: string; detail?: string; off: boolean }[] =
    [
      {
        value: "approved",
        label: t("registrationCorrection.approved"),
        hint: t("registrationCorrection.approvedHint"),
        off: false,
      },
      {
        value: "repeat",
        label: t("registrationCorrection.repeat"),
        hint: repeatable
          ? t("registrationCorrection.repeatHint")
          : t("registrationCorrection.repeatSecondHalf"),
        detail: repeatable
          ? `${t("statement.semester")} ${formatCount(repeatSemester)} · ${t("enrollment.level")} ${formatCount(before.registration.level_no)}`
          : undefined,
        off: !repeatable,
      },
      {
        value: "suspended",
        label: t("registrationCorrection.suspended"),
        hint: suspendable
          ? t("registrationCorrection.suspendedHint")
          : t("registrationCorrection.suspendedNotMove"),
        off: !suspendable,
      },
    ];

  return (
    <>
      {isGeneral(failure) && <Alert tone="danger">{failure.message}</Alert>}
      <form
        onSubmit={submit}
        noValidate
        className="grid gap-4 card"
      >
        <p className="m-0 font-semibold">{enrollment.program.name}</p>
        <div className="grid gap-3 sm:grid-cols-2">
          <RegistrationFacts heading={t("registrationCorrection.current")} entry={latest} />
          <RegistrationFacts heading={t("registrationCorrection.before")} entry={before} />
        </div>
        <fieldset
          className="m-0 grid gap-2 border-0 p-0"
          aria-describedby={outcomeError ? "correction-outcome-error" : undefined}
        >
          <legend className="mb-1 p-0 text-sm font-semibold text-ink">
            {t("registrationCorrection.outcome")}
          </legend>
          {choices.map((choice) => (
            <label
              key={choice.value}
              className="flex min-h-11 cursor-pointer items-start gap-3 rounded-control border border-field-border bg-surface p-3 has-checked:border-primary has-disabled:cursor-not-allowed has-disabled:text-muted"
            >
              <input
                type="radio"
                name="correction-outcome"
                value={choice.value}
                checked={outcome === choice.value}
                disabled={choice.off}
                onChange={() => setOutcome(choice.value)}
                className="mt-1 accent-primary"
              />
              <span className="grid gap-1">
                <span className="font-semibold">{choice.label}</span>
                <span className="text-sm text-muted">
                  {choice.hint}
                  {choice.detail && <> {choice.detail}</>}
                </span>
              </span>
            </label>
          ))}
          {outcomeError && (
            <p id="correction-outcome-error" className="m-0 text-sm text-danger-text">
              {outcomeError}
            </p>
          )}
        </fieldset>
        <Field
          id="correction-reference"
          label={t("registrationCorrection.reference")}
          hint={t("registrationCorrection.referenceHint")}
          value={reference}
          onChange={(event) => setReference(event.target.value)}
          error={problems.reference || failure?.fieldErrors.reference?.[0]}
        />
        <TextAreaField
          id="correction-reason"
          label={t("registrationCorrection.reason")}
          hint={t("registrationCorrection.reasonHint")}
          value={reason}
          onChange={(event) => setReason(event.target.value)}
          error={problems.reason || failure?.fieldErrors.reason?.[0]}
        />
        {outcome === "suspended" && (
          <>
            <Facts>
              <Fact label={t("registrationCorrection.toCredit")}>
                <Money amount={money.toCredit} currency={statement.currency} />
              </Fact>
              <Fact label={t("registrationCorrection.relieved")}>
                <Money amount={money.relieved} currency={statement.currency} />
              </Fact>
            </Facts>
            <Alert tone="warning">{t("registrationCorrection.suspendedMoney")}</Alert>
          </>
        )}
        <Button type="submit" busy={correct.isPending}>
          {outcome === "suspended"
            ? t("registrationCorrection.suspendSubmit")
            : t("registrationCorrection.submit")}
        </Button>
      </form>
    </>
  );
}

function Loaded({ student, enrollment }: { student: Student; enrollment: Enrollment }) {
  const statement = useStatement(enrollment.id);
  if (statement.isPending) {
    return <p className="m-0 text-muted" role="status">{t("common.loading")}</p>;
  }
  if (statement.error) {
    return <Alert tone="danger">{statement.error.message}</Alert>;
  }
  if (latestCancelled(statement.data)) {
    return <Alert tone="warning">{t("registrationCorrection.cancelled")}</Alert>;
  }
  const pair = correctable(statement.data);
  if (!pair) {
    return <Alert tone="warning">{t("registrationCorrection.nothingBefore")}</Alert>;
  }
  return (
    <CorrectionForm
      // Another registration would be another form, not this one with its choices kept.
      key={pair.latest.registration.id}
      student={student}
      enrollment={enrollment}
      statement={statement.data}
      latest={pair.latest}
      before={pair.before}
    />
  );
}

export function RegistrationCorrectionPage() {
  const enrollmentId = Number(useParams().enrollmentId);
  return (
    <StudentFormPage
      title={t("registrationCorrection.title")}
      intro={t("registrationCorrection.intro")}
    >
      {(student) => {
        const enrollment = student.enrollments.find((entry) => entry.id === enrollmentId);
        return enrollment ? (
          <Loaded key={enrollment.id} student={student} enrollment={enrollment} />
        ) : (
          <Alert tone="danger">{t("enrollment.notFound")}</Alert>
        );
      }}
    </StudentFormPage>
  );
}
