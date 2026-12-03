import { useMutation, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import type { FormEvent, ReactNode } from "react";
import { Link, useNavigate, useParams } from "react-router";

import { api, ApiError } from "../api/client";
import { isGeneral, useYears } from "../api/college";
import { permitKey, useAttemptKey } from "../api/permits";
import type { Permit } from "../api/permits";
import { examineeYears, fileKey, statementKey, useStatement } from "../api/students";
import type { Enrollment, Examinee, Statement, Student } from "../api/students";
import { dayAfter, formatDate, formatDateTime } from "../design/format";
import { t } from "../i18n";
import { Alert } from "../ui/Alert";
import { Button } from "../ui/Button";
import { ConfirmDialog } from "../ui/ConfirmDialog";
import { Fact, Facts, Latin } from "../ui/Facts";
import { Field } from "../ui/Field";
import { Money } from "../ui/Money";
import { SelectField } from "../ui/SelectField";
import { StatusBadge } from "../ui/StatusBadge";
import { TextAreaField } from "../ui/TextAreaField";
import { creditCovers } from "./SpendCredit";
import { StudentFormPage } from "./StudentFormPage";

const ACTION =
  "inline-flex min-h-11 items-center rounded-control border border-field-border bg-surface px-4 text-base font-semibold text-ink no-underline";
const FORM = "grid gap-4 rounded-control border border-line bg-surface p-4";

/** An exam permit is given a week to be collected unless the registrar says otherwise. */
const DAYS_TO_COLLECT = 7;

/** Ends a standing status before the close, on a written reason. The row stays. */
function EndExaminee({ studentId, examinee }: { studentId: number; examinee: Examinee }) {
  const queryClient = useQueryClient();
  const [open, setOpen] = useState(false);
  const [reason, setReason] = useState("");
  const [missing, setMissing] = useState(false);
  const end = useMutation({
    mutationFn: () =>
      api<Student>(`/students/external-examinees/${examinee.id}/end/`, {
        method: "POST",
        body: { reason },
      }),
    onSuccess: async (file) => {
      setOpen(false);
      queryClient.setQueryData(fileKey(studentId), file);
      await queryClient.invalidateQueries({ queryKey: ["students"] });
    },
  });
  const failure = end.error instanceof ApiError ? end.error : null;

  function confirm() {
    const empty = reason.trim() === "";
    setMissing(empty);
    if (!empty) {
      end.mutate();
    }
  }

  return (
    <>
      <Button variant="secondary" onClick={() => setOpen(true)}>
        {t("examinee.end")}
      </Button>
      <ConfirmDialog
        open={open}
        onOpenChange={setOpen}
        title={`${t("examinee.end")}: ${examinee.year.name}`}
        description={t("examinee.endDescription")}
        confirmLabel={t("examinee.end")}
        danger
        busy={end.isPending}
        error={failure && !failure.fieldErrors.reason ? failure.message : null}
        onConfirm={confirm}
      >
        <TextAreaField
          id={`examinee-${examinee.id}-end-reason`}
          label={t("examinee.endReason")}
          value={reason}
          onChange={(event) => setReason(event.target.value)}
          error={missing ? t("field.required") : failure?.fieldErrors.reason?.[0]}
        />
      </ConfirmDialog>
    </>
  );
}

interface ExamineeSectionProps {
  studentId: number;
  enrollment: Enrollment;
  forms: string;
  writes: boolean;
  /** A status request waits for its permit: nothing else is asked meanwhile. */
  waiting: boolean;
}

/** The years the enrollment sat, or sits, as an external examinee, and what may be done now. */
export function ExamineeSection({
  studentId,
  enrollment,
  forms,
  writes,
  waiting,
}: ExamineeSectionProps) {
  const active = enrollment.admin_status === "active";
  const rows = enrollment.examinee_years;
  const canMark = writes && active && !waiting;
  if (rows.length === 0 && !canMark) {
    return null;
  }

  return (
    <>
      <div className="flex flex-wrap items-center justify-between gap-2">
        <h3 className="m-0 text-base font-semibold text-heading">{t("examinee.heading")}</h3>
        {canMark && (
          <Link to={`${forms}/examinee`} className={ACTION}>
            {t("examinee.mark")}
          </Link>
        )}
      </div>
      {rows.length === 0 && <p className="m-0 text-muted">{t("examinee.none")}</p>}
      {rows.map((row) => {
        const standing = !row.ends_on && row.year.status === "open";
        const headingId = `examinee-${row.id}`;
        return (
          <article
            key={row.id}
            aria-labelledby={headingId}
            className="grid gap-2 border-t border-line pt-3"
          >
            <h4 id={headingId} className="m-0 text-base font-semibold text-heading">
              {t("examinee.inYear")} <Latin>{row.year.name}</Latin>
            </h4>
            <Facts>
              <Fact label={t("decisions.reason")}>{row.reason}</Fact>
              <Fact label={t("decisions.reference")}>{row.reference}</Fact>
              <Fact label={t("examinee.recordedBy")}>
                {row.created_by.full_name}
                {row.created_at && <> · {formatDateTime(row.created_at)}</>}
              </Fact>
              {row.ends_on && (
                <>
                  <Fact label={t("examinee.endedOn")}>{formatDate(row.ends_on)}</Fact>
                  <Fact label={t("examinee.endReason")}>{row.end_reason}</Fact>
                  <Fact label={t("examinee.endedBy")}>{row.ended_by?.full_name}</Fact>
                </>
              )}
            </Facts>
            {standing && writes && (
              <div className="flex flex-wrap gap-2">
                {/* The permit wants an active student whose admission papers are complete. */}
                {active && enrollment.docs_status !== "pending" && (
                  <Link to={`${forms}/exam-permit`} className={ACTION}>
                    {t("examinee.issuePermit")}
                  </Link>
                )}
                <EndExaminee studentId={studentId} examinee={row} />
              </div>
            )}
          </article>
        );
      })}
    </>
  );
}

/** The years the student is registered in a term of. */
function registeredYears(statement: Statement): Set<number> {
  return new Set(
    statement.terms.filter((entry) => entry.registration !== null).map((entry) => entry.term.year_id),
  );
}

function WithStatement({
  enrollment,
  children,
}: {
  enrollment: Enrollment;
  children: (statement: Statement) => ReactNode;
}) {
  const statement = useStatement(enrollment.id);
  if (statement.isPending) {
    return <p className="m-0 text-muted">{t("common.loading")}</p>;
  }
  if (statement.error) {
    return <Alert tone="danger">{statement.error.message}</Alert>;
  }
  return <>{children(statement.data)}</>;
}

/** The enrollment named in the address, or a word that it is not in the file. */
function OfEnrollment({
  student,
  children,
}: {
  student: Student;
  children: (enrollment: Enrollment) => ReactNode;
}) {
  const enrollmentId = Number(useParams().enrollmentId);
  const enrollment = student.enrollments.find((entry) => entry.id === enrollmentId);
  return enrollment ? (
    <>{children(enrollment)}</>
  ) : (
    <Alert tone="danger">{t("enrollment.notFound")}</Alert>
  );
}

interface MarkProblems {
  year?: string;
  reason?: string;
  reference?: string;
}

function MarkForm({
  student,
  enrollment,
  statement,
}: {
  student: Student;
  enrollment: Enrollment;
  statement: Statement;
}) {
  const navigate = useNavigate();
  const queryClient = useQueryClient();
  const years = useYears();
  const [yearId, setYearId] = useState("");
  const [reason, setReason] = useState("");
  const [reference, setReference] = useState("");
  const [problems, setProblems] = useState<MarkProblems>({});

  // An open year from the one the student started, not studied in, and not marked before.
  const marked = new Set(enrollment.examinee_years.map((row) => row.year.id));
  const studied = registeredYears(statement);
  const choices = (years.data ?? []).filter(
    (year) =>
      year.status === "open" &&
      year.start_year >= enrollment.study_start_year.start_year &&
      !marked.has(year.id) &&
      !studied.has(year.id),
  );

  const mark = useMutation({
    mutationFn: () =>
      api<Student>(`/students/enrollments/${enrollment.id}/external-examinee/`, {
        method: "POST",
        body: { year_id: Number(yearId), reason, reference },
      }),
    onSuccess: async (file) => {
      queryClient.setQueryData(fileKey(student.id), file);
      void queryClient.invalidateQueries({ queryKey: ["students"] });
      await navigate(`/students/${student.id}`, { replace: true, state: { marked: true } });
    },
  });
  const failure = mark.error instanceof ApiError ? mark.error : null;

  if (years.isPending) {
    return <p className="m-0 text-muted">{t("common.loading")}</p>;
  }
  if (choices.length === 0) {
    return <Alert tone="warning">{t("examineeMark.noYear")}</Alert>;
  }

  function submit(event: FormEvent) {
    event.preventDefault();
    const found: MarkProblems = {};
    if (!yearId) found.year = t("field.required");
    if (!reason.trim()) found.reason = t("field.required");
    if (!reference.trim()) found.reference = t("field.required");
    setProblems(found);
    if (Object.keys(found).length === 0) {
      mark.mutate();
    }
  }

  return (
    <>
      {isGeneral(failure) && <Alert tone="danger">{failure.message}</Alert>}
      <form onSubmit={submit} noValidate className={FORM}>
        <p className="m-0 font-semibold">{enrollment.program.name}</p>
        <SelectField
          id="examinee-year"
          label={t("examineeMark.year")}
          value={yearId}
          onChange={(event) => setYearId(event.target.value)}
          error={problems.year || failure?.fieldErrors.year_id?.[0]}
        >
          <option value="">{t("examineeMark.chooseYear")}</option>
          {choices.map((year) => (
            <option key={year.id} value={year.id}>
              {year.name}
            </option>
          ))}
        </SelectField>
        <TextAreaField
          id="examinee-reason"
          label={t("decisions.reason")}
          value={reason}
          onChange={(event) => setReason(event.target.value)}
          error={problems.reason || failure?.fieldErrors.reason?.[0]}
        />
        <Field
          id="examinee-reference"
          label={t("decisions.reference")}
          hint={t("examineeMark.referenceHint")}
          value={reference}
          onChange={(event) => setReference(event.target.value)}
          error={problems.reference || failure?.fieldErrors.reference?.[0]}
        />
        <Button type="submit" busy={mark.isPending}>
          {t("examineeMark.submit")}
        </Button>
      </form>
    </>
  );
}

export function ExamineeMarkPage() {
  return (
    <StudentFormPage title={t("examineeMark.title")} intro={t("examineeMark.intro")}>
      {(student) => (
        <OfEnrollment student={student}>
          {(enrollment) => (
            <WithStatement key={enrollment.id} enrollment={enrollment}>
              {(statement) => (
                <MarkForm student={student} enrollment={enrollment} statement={statement} />
              )}
            </WithStatement>
          )}
        </OfEnrollment>
      )}
    </StudentFormPage>
  );
}

interface PermitProblems {
  term?: string;
  expires?: string;
}

interface ExamDue {
  /** The term's charge is raised already, so what is left of it is owed, not today's fee. */
  raised: boolean;
  amount: string | undefined;
}

/** What the chosen term's exam fee comes to: the charge already raised, or the fee in force. */
function examDue(
  enrollment: Enrollment,
  statement: Statement,
  termId: number,
  fee: { currency: string; amount: string }[],
): ExamDue {
  const raised = statement.terms
    .find((entry) => entry.term.id === termId)
    ?.charges.find((charge) => charge.fee_type === "exam");
  return raised
    ? { raised: true, amount: raised.remaining }
    : { raised: false, amount: fee.find((row) => row.currency === enrollment.currency)?.amount };
}

function FeeOfTerm({
  statement,
  due,
  covered,
}: {
  statement: Statement;
  due: ExamDue;
  covered: boolean;
}) {
  if (due.amount === undefined) {
    return <Alert tone="warning">{t("examPermit.noFee")}</Alert>;
  }
  return (
    <>
      <p className="m-0 text-base">
        {due.raised ? t("examPermit.owed") : t("examPermit.fee")}:{" "}
        <Money amount={due.amount} currency={statement.currency} />
      </p>
      {statement.credit !== "0.00" && (
        <p className="m-0 text-base">
          {t("examPermit.credit")}: <Money amount={statement.credit} currency={statement.currency} />
        </p>
      )}
      {covered && <Alert tone="info">{t("examPermit.covers")}</Alert>}
    </>
  );
}

function ExamPermitForm({
  student,
  enrollment,
  statement,
}: {
  student: Student;
  enrollment: Enrollment;
  statement: Statement;
}) {
  const navigate = useNavigate();
  const queryClient = useQueryClient();
  const attemptKey = useAttemptKey();
  const spendKey = useAttemptKey();
  const years = useYears();
  const standing = examineeYears(enrollment);
  const terms = (years.data ?? [])
    .filter((year) => year.status === "open" && standing.has(year.id))
    .flatMap((year) => year.terms.map((term) => ({ ...term, year })));
  const [termId, setTermId] = useState("");
  const [expiresOn, setExpiresOn] = useState(dayAfter(DAYS_TO_COLLECT));
  const [problems, setProblems] = useState<PermitProblems>({});
  const chosen = terms.find((term) => String(term.id) === termId);
  const due = chosen && examDue(enrollment, statement, chosen.id, chosen.year.exam_fee);
  // Credit that covers the whole fee pays it with no permit: the permit would be refused.
  const covered = due?.amount !== undefined && creditCovers(statement.credit, due.amount);

  const spend = useMutation({
    mutationFn: () =>
      api<Statement>("/permits/credit/", {
        method: "POST",
        body: { enrollment_id: enrollment.id, term_id: Number(termId), attempt_key: spendKey },
      }),
    onSuccess: async (after) => {
      queryClient.setQueryData(statementKey(enrollment.id), after);
      void queryClient.invalidateQueries({ queryKey: ["permits", "list"] });
      void queryClient.invalidateQueries({ queryKey: ["students"] });
      await navigate(`/students/${student.id}`, { replace: true, state: { spent: true } });
    },
  });

  const issue = useMutation({
    mutationFn: () =>
      api<Permit>("/permits/exam/", {
        method: "POST",
        body: {
          enrollment_id: enrollment.id,
          term_id: Number(termId),
          expires_on: expiresOn,
          attempt_key: attemptKey,
        },
      }),
    onSuccess: async (permit) => {
      queryClient.setQueryData(permitKey(permit.id), permit);
      void queryClient.invalidateQueries({ queryKey: ["permits", "list"] });
      void queryClient.invalidateQueries({ queryKey: ["students"] });
      await navigate(`/permits/${permit.id}`, { state: { issued: true } });
    },
  });
  const sent = covered ? spend : issue;
  const failure = sent.error instanceof ApiError ? sent.error : null;
  const held = failure?.code === "PERMIT_OPEN" ? Number(failure.currentState.permit_id) : null;

  if (years.isPending) {
    return <p className="m-0 text-muted">{t("common.loading")}</p>;
  }
  if (terms.length === 0) {
    return <Alert tone="warning">{t("examPermit.noTerm")}</Alert>;
  }

  function submit(event: FormEvent) {
    event.preventDefault();
    const found: PermitProblems = {};
    if (!termId) found.term = t("field.required");
    if (!covered && !expiresOn) found.expires = t("field.required");
    setProblems(found);
    if (Object.keys(found).length === 0) {
      sent.mutate();
    }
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
      <form onSubmit={submit} noValidate className={FORM}>
        <p className="m-0 font-semibold">{enrollment.program.name}</p>
        <SelectField
          id="exam-term"
          label={t("issue.term")}
          value={termId}
          onChange={(event) => setTermId(event.target.value)}
          error={problems.term || failure?.fieldErrors.term_id?.[0]}
        >
          <option value="">{t("issue.chooseTerm")}</option>
          {terms.map((term) => (
            <option key={term.id} value={term.id}>
              {term.half_label} {term.year.name}
            </option>
          ))}
        </SelectField>
        {due && <FeeOfTerm statement={statement} due={due} covered={covered} />}
        {!covered && (
          <Field
            id="exam-expires"
            type="date"
            label={t("issue.expiresOn")}
            hint={t("issue.expiresHint")}
            min={dayAfter(0)}
            value={expiresOn}
            onChange={(event) => setExpiresOn(event.target.value)}
            error={problems.expires || failure?.fieldErrors.expires_on?.[0]}
          />
        )}
        <Button type="submit" busy={sent.isPending}>
          {covered ? t("examPermit.spend") : t("issue.submit")}
        </Button>
      </form>
    </>
  );
}

export function ExamPermitPage() {
  return (
    <StudentFormPage title={t("examPermit.title")} intro={t("examPermit.intro")}>
      {(student) => (
        <OfEnrollment student={student}>
          {(enrollment) => (
            <WithStatement key={enrollment.id} enrollment={enrollment}>
              {(statement) => (
                <ExamPermitForm student={student} enrollment={enrollment} statement={statement} />
              )}
            </WithStatement>
          )}
        </OfEnrollment>
      )}
    </StudentFormPage>
  );
}

/** The badge an enrollment carries while it sits a year's exams from outside. */
export function ExamineeBadge({ enrollment }: { enrollment: Enrollment }) {
  return examineeYears(enrollment).size > 0 ? (
    <StatusBadge status="enrollment.externalExaminee" />
  ) : null;
}
