import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useEffect, useState } from "react";
import type { FormEvent, ReactNode } from "react";
import { useNavigate, useParams } from "react-router";

import { api, ApiError } from "../api/client";
import { isGeneral } from "../api/college";
import type { Program, Tariff } from "../api/college";
import type { StatusDecision, WithdrawalCause } from "../api/decisions";
import { pagePath } from "../api/paging";
import type { Listing } from "../api/paging";
import { useAttemptKey } from "../api/permits";
import { useStatement } from "../api/students";
import type { Enrollment, Statement, Student } from "../api/students";
import { dayAfter, formatCount, parseAmount } from "../design/format";
import { t } from "../i18n";
import type { MessageKey } from "../i18n";
import { Alert } from "../ui/Alert";
import { Button } from "../ui/Button";
import { Fact, Facts, Latin } from "../ui/Facts";
import { Field } from "../ui/Field";
import { Money } from "../ui/Money";
import { MoneyField } from "../ui/MoneyField";
import { SelectField } from "../ui/SelectField";
import { TextAreaField } from "../ui/TextAreaField";
import { StudentFormPage } from "./StudentFormPage";

/** What a request owes is given a week to be collected unless the registrar says otherwise. */
const DAYS_TO_COLLECT = 7;

const FORM = "grid gap-4 card";

type Body = Record<string, unknown>;

/**
 * Sends one status request for an enrollment and goes back to the file, saying whether
 * it was decided at once or waits for its permit to be collected.
 */
function useRequest(student: Student, path: string) {
  const navigate = useNavigate();
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: (body: Body) => api<StatusDecision>(path, { method: "POST", body }),
    onSuccess: async (decision) => {
      // The file's state, its statement and its permits may all have changed.
      void queryClient.invalidateQueries({ queryKey: ["students"] });
      void queryClient.invalidateQueries({ queryKey: ["permits", "list"] });
      const word = decision.state === "approved" ? "decided" : "requested";
      await navigate(`/students/${student.id}`, { replace: true, state: { [word]: true } });
    },
  });
}

/** The terms the student is registered in, as the statement lists them, oldest first. */
function registeredTerms(statement: Statement) {
  return statement.terms.filter((entry) => entry.registration !== null);
}

function termName(entry: Statement["terms"][number]) {
  return (
    <>
      {entry.term.half_label} <Latin>{entry.term.year_name}</Latin>
    </>
  );
}

/** The reason and reference every status decision is written with. */
function Grounds({
  prefix,
  reason,
  reference,
  setReason,
  setReference,
  reasonError,
  referenceError,
  referenceHint,
  referenceOptional,
}: {
  prefix: string;
  reason: string;
  reference: string;
  setReason: (value: string) => void;
  setReference: (value: string) => void;
  reasonError?: string;
  referenceError?: string;
  referenceHint?: string;
  referenceOptional: boolean;
}) {
  return (
    <>
      <TextAreaField
        id={`${prefix}-reason`}
        label={t("decisions.reason")}
        value={reason}
        onChange={(event) => setReason(event.target.value)}
        error={reasonError}
      />
      <Field
        id={`${prefix}-reference`}
        label={
          referenceOptional
            ? `${t("decisions.reference")} (${t("common.optional")})`
            : t("decisions.reference")
        }
        hint={referenceHint}
        value={reference}
        onChange={(event) => setReference(event.target.value)}
        error={referenceError}
      />
    </>
  );
}

function ExpiresField({
  id,
  value,
  onChange,
  error,
}: {
  id: string;
  value: string;
  onChange: (value: string) => void;
  error?: string;
}) {
  return (
    <Field
      id={id}
      type="date"
      label={t("issue.expiresOn")}
      hint={t("issue.expiresHint")}
      min={dayAfter(0)}
      value={value}
      onChange={(event) => onChange(event.target.value)}
      error={error}
    />
  );
}

/** Loads the enrollment's statement before drawing a form that needs its terms. */
function WithStatement({
  enrollment,
  children,
}: {
  enrollment: Enrollment;
  children: (statement: Statement) => ReactNode;
}) {
  const statement = useStatement(enrollment.id);
  if (statement.isPending) {
    return <p className="m-0 text-muted" role="status">{t("common.loading")}</p>;
  }
  if (statement.error) {
    return <Alert tone="danger">{statement.error.message}</Alert>;
  }
  return <>{children(statement.data)}</>;
}

/** The frame shared by the decision forms: the file, then the enrollment it names. */
function DecisionFormPage({
  title,
  intro,
  children,
}: {
  title: string;
  intro: string;
  children: (student: Student, enrollment: Enrollment) => ReactNode;
}) {
  const enrollmentId = Number(useParams().enrollmentId);
  return (
    <StudentFormPage title={title} intro={intro}>
      {(student) => {
        const enrollment = student.enrollments.find((entry) => entry.id === enrollmentId);
        return enrollment ? (
          children(student, enrollment)
        ) : (
          <Alert tone="danger">{t("enrollment.notFound")}</Alert>
        );
      }}
    </StudentFormPage>
  );
}

const CAUSES: { value: WithdrawalCause; label: MessageKey }[] = [
  { value: "voluntary", label: "withdraw.cause.voluntary" },
  { value: "death", label: "withdraw.cause.death" },
  { value: "dropout", label: "withdraw.cause.dropout" },
];

interface WithdrawalProblems {
  cause?: string;
  term?: string;
  expires?: string;
  reason?: string;
  reference?: string;
}

function WithdrawalForm({
  student,
  enrollment,
  statement,
}: {
  student: Student;
  enrollment: Enrollment;
  statement: Statement;
}) {
  const attemptKey = useAttemptKey();
  const request = useRequest(student, `/students/enrollments/${enrollment.id}/withdrawal/`);
  // Only an active student withdraws by choice and pays for it; any other is recorded.
  const causes = enrollment.admin_status === "active" ? CAUSES : CAUSES.slice(1);
  const terms = registeredTerms(statement);
  const latest = terms.at(-1);
  const [cause, setCause] = useState<WithdrawalCause | "">("");
  const [termId, setTermId] = useState(latest ? String(latest.term.id) : "");
  const [expiresOn, setExpiresOn] = useState(dayAfter(DAYS_TO_COLLECT));
  const [reason, setReason] = useState("");
  const [reference, setReference] = useState("");
  const [problems, setProblems] = useState<WithdrawalProblems>({});
  const failure = request.error instanceof ApiError ? request.error : null;
  const voluntary = cause === "voluntary";

  function submit(event: FormEvent) {
    event.preventDefault();
    const found: WithdrawalProblems = {};
    if (!cause) found.cause = t("field.required");
    if (voluntary && !termId) found.term = t("field.required");
    if (voluntary && !expiresOn) found.expires = t("field.required");
    if (!reason.trim()) found.reason = t("field.required");
    if (cause && !voluntary && !reference.trim()) found.reference = t("field.required");
    setProblems(found);
    if (Object.keys(found).length === 0) {
      request.mutate({
        cause,
        reason,
        reference,
        term_id: voluntary ? Number(termId) : null,
        expires_on: voluntary ? expiresOn : null,
        attempt_key: attemptKey,
      });
    }
  }

  return (
    <>
      {isGeneral(failure) && <Alert tone="danger">{failure.message}</Alert>}
      <form onSubmit={submit} noValidate className={FORM}>
        <p className="m-0 font-semibold">{enrollment.program.name}</p>
        <SelectField
          id="withdraw-cause"
          label={t("withdraw.cause")}
          value={cause}
          onChange={(event) => setCause(event.target.value as WithdrawalCause | "")}
          error={problems.cause || failure?.fieldErrors.cause?.[0]}
        >
          <option value="">{t("withdraw.chooseCause")}</option>
          {causes.map((entry) => (
            <option key={entry.value} value={entry.value}>
              {t(entry.label)}
            </option>
          ))}
        </SelectField>
        {voluntary && terms.length === 0 && <Alert tone="warning">{t("withdraw.noTerm")}</Alert>}
        {voluntary && terms.length > 0 && (
          <>
            <SelectField
              id="withdraw-term"
              label={t("withdraw.term")}
              hint={t("withdraw.termHint")}
              value={termId}
              onChange={(event) => setTermId(event.target.value)}
              error={problems.term || failure?.fieldErrors.term_id?.[0]}
            >
              {terms.map((entry) => (
                <option key={entry.term.id} value={entry.term.id}>
                  {entry.term.half_label} {entry.term.year_name}
                </option>
              ))}
            </SelectField>
            <ExpiresField
              id="withdraw-expires"
              value={expiresOn}
              onChange={setExpiresOn}
              error={problems.expires || failure?.fieldErrors.expires_on?.[0]}
            />
            {statement.credit_available !== "0.00" && (
              <Alert tone="info">
                {t("withdraw.credit")}{" "}
                <Money amount={statement.credit_available} currency={statement.currency} />.{" "}
                {t("withdraw.creditRule")}
              </Alert>
            )}
          </>
        )}
        <Grounds
          prefix="withdraw"
          reason={reason}
          reference={reference}
          setReason={setReason}
          setReference={setReference}
          reasonError={problems.reason || failure?.fieldErrors.reason?.[0]}
          referenceError={problems.reference || failure?.fieldErrors.reference?.[0]}
          referenceHint={t("withdraw.referenceHint")}
          referenceOptional={voluntary}
        />
        <Button type="submit" busy={request.isPending}>
          {t("decisions.submit")}
        </Button>
      </form>
    </>
  );
}

export function WithdrawalPage() {
  return (
    <DecisionFormPage title={t("withdraw.title")} intro={t("withdraw.intro")}>
      {(student, enrollment) => (
        <WithStatement key={enrollment.id} enrollment={enrollment}>
          {(statement) => (
            <WithdrawalForm student={student} enrollment={enrollment} statement={statement} />
          )}
        </WithStatement>
      )}
    </DecisionFormPage>
  );
}

interface FreezeProblems {
  expires?: string;
  reason?: string;
}

function FreezeForm({
  student,
  enrollment,
  statement,
}: {
  student: Student;
  enrollment: Enrollment;
  statement: Statement;
}) {
  const attemptKey = useAttemptKey();
  const request = useRequest(student, `/students/enrollments/${enrollment.id}/freeze/`);
  // A student is frozen in the last term registered, never an earlier one.
  const latest = registeredTerms(statement).at(-1);
  const [expiresOn, setExpiresOn] = useState(dayAfter(DAYS_TO_COLLECT));
  const [reason, setReason] = useState("");
  const [reference, setReference] = useState("");
  const [problems, setProblems] = useState<FreezeProblems>({});
  const failure = request.error instanceof ApiError ? request.error : null;

  if (!latest) {
    return <Alert tone="warning">{t("freeze.noTerm")}</Alert>;
  }
  const term = latest;

  function submit(event: FormEvent) {
    event.preventDefault();
    const found: FreezeProblems = {};
    if (!expiresOn) found.expires = t("field.required");
    if (!reason.trim()) found.reason = t("field.required");
    setProblems(found);
    if (Object.keys(found).length === 0) {
      request.mutate({
        term_id: term.term.id,
        expires_on: expiresOn,
        reason,
        reference,
        attempt_key: attemptKey,
      });
    }
  }

  return (
    <>
      {isGeneral(failure) && <Alert tone="danger">{failure.message}</Alert>}
      <form onSubmit={submit} noValidate className={FORM}>
        <p className="m-0 font-semibold">{enrollment.program.name}</p>
        <Facts>
          <Fact label={t("freeze.term")}>{termName(term)}</Fact>
        </Facts>
        <ExpiresField
          id="freeze-expires"
          value={expiresOn}
          onChange={setExpiresOn}
          error={problems.expires || failure?.fieldErrors.expires_on?.[0]}
        />
        <Grounds
          prefix="freeze"
          reason={reason}
          reference={reference}
          setReason={setReason}
          setReference={setReference}
          reasonError={problems.reason || failure?.fieldErrors.reason?.[0]}
          referenceError={failure?.fieldErrors.reference?.[0]}
          referenceOptional
        />
        <Button type="submit" busy={request.isPending}>
          {t("decisions.submit")}
        </Button>
      </form>
    </>
  );
}

export function FreezePage() {
  return (
    <DecisionFormPage title={t("freeze.title")} intro={t("freeze.intro")}>
      {(student, enrollment) => (
        <WithStatement key={enrollment.id} enrollment={enrollment}>
          {(statement) => (
            <FreezeForm student={student} enrollment={enrollment} statement={statement} />
          )}
        </WithStatement>
      )}
    </DecisionFormPage>
  );
}

interface BackProblems {
  reason?: string;
  reference?: string;
}

/** Back from a freeze, a withdrawal or a financial suspension: decided at once, on a reason and a reference. */
function BackForm({
  student,
  enrollment,
  command,
  submitLabel,
}: {
  student: Student;
  enrollment: Enrollment;
  command: "unfreeze" | "return" | "unsuspend";
  submitLabel: string;
}) {
  const request = useRequest(student, `/students/enrollments/${enrollment.id}/${command}/`);
  const [reason, setReason] = useState("");
  const [reference, setReference] = useState("");
  const [problems, setProblems] = useState<BackProblems>({});
  const failure = request.error instanceof ApiError ? request.error : null;

  function submit(event: FormEvent) {
    event.preventDefault();
    const found: BackProblems = {};
    if (!reason.trim()) found.reason = t("field.required");
    if (!reference.trim()) found.reference = t("field.required");
    setProblems(found);
    if (Object.keys(found).length === 0) {
      request.mutate({ reason, reference });
    }
  }

  return (
    <>
      {isGeneral(failure) && <Alert tone="danger">{failure.message}</Alert>}
      <form onSubmit={submit} noValidate className={FORM}>
        <p className="m-0 font-semibold">{enrollment.program.name}</p>
        <Grounds
          prefix={command}
          reason={reason}
          reference={reference}
          setReason={setReason}
          setReference={setReference}
          reasonError={problems.reason || failure?.fieldErrors.reason?.[0]}
          referenceError={problems.reference || failure?.fieldErrors.reference?.[0]}
          referenceOptional={false}
        />
        <Button type="submit" busy={request.isPending}>
          {submitLabel}
        </Button>
      </form>
    </>
  );
}

export function UnfreezePage() {
  return (
    <DecisionFormPage title={t("unfreeze.title")} intro={t("unfreeze.intro")}>
      {(student, enrollment) => (
        <BackForm
          key={enrollment.id}
          student={student}
          enrollment={enrollment}
          command="unfreeze"
          submitLabel={t("unfreeze.submit")}
        />
      )}
    </DecisionFormPage>
  );
}

/**
 * Graduation is documented on its academic reference and decided at once. The server
 * takes the latest term registered: the form says what it will find there first.
 */
function GraduationForm({
  student,
  enrollment,
  statement,
}: {
  student: Student;
  enrollment: Enrollment;
  statement: Statement;
}) {
  const request = useRequest(student, `/students/enrollments/${enrollment.id}/graduate/`);
  const [reason, setReason] = useState("");
  const [reference, setReference] = useState("");
  const [problems, setProblems] = useState<BackProblems>({});
  const failure = request.error instanceof ApiError ? request.error : null;
  const latest = registeredTerms(statement).at(-1);

  if (!latest?.registration) {
    return <Alert tone="warning">{t("graduate.noTerm")}</Alert>;
  }
  const last = enrollment.program.last_semester_no;
  const semester = latest.registration.semester_no;
  // The same two refusals as the server, said before anything is written.
  const blocked =
    semester !== last
      ? t("graduate.notLast")
      : latest.term.half === 1
        ? t("graduate.firstTerm")
        : null;

  function submit(event: FormEvent) {
    event.preventDefault();
    const found: BackProblems = {};
    if (!reason.trim()) found.reason = t("field.required");
    if (!reference.trim()) found.reference = t("field.required");
    setProblems(found);
    if (Object.keys(found).length === 0) {
      request.mutate({ reason, reference });
    }
  }

  return (
    <>
      {isGeneral(failure) && <Alert tone="danger">{failure.message}</Alert>}
      <div className={FORM}>
        <p className="m-0 font-semibold">{enrollment.program.name}</p>
        <Facts>
          <Fact label={t("graduate.term")}>{termName(latest)}</Fact>
          <Fact label={t("graduate.semester")}>{formatCount(semester)}</Fact>
          <Fact label={t("program.lastSemester")}>{formatCount(last)}</Fact>
          <Fact label={t("graduate.remaining")}>
            <Money amount={statement.remaining} currency={statement.currency} />
          </Fact>
        </Facts>
        {blocked ? (
          <Alert tone="warning">{blocked}</Alert>
        ) : (
          <form onSubmit={submit} noValidate className="grid gap-4">
            <p className="m-0 text-muted">{t("graduate.debt")}</p>
            <Grounds
              prefix="graduate"
              reason={reason}
              reference={reference}
              setReason={setReason}
              setReference={setReference}
              reasonError={problems.reason || failure?.fieldErrors.reason?.[0]}
              referenceError={problems.reference || failure?.fieldErrors.reference?.[0]}
              referenceHint={t("graduate.referenceHint")}
              referenceOptional={false}
            />
            <Button type="submit" busy={request.isPending}>
              {t("graduate.submit")}
            </Button>
          </form>
        )}
      </div>
    </>
  );
}

export function GraduationPage() {
  return (
    <DecisionFormPage title={t("graduate.title")} intro={t("graduate.intro")}>
      {(student, enrollment) => (
        <WithStatement key={enrollment.id} enrollment={enrollment}>
          {(statement) => (
            <GraduationForm student={student} enrollment={enrollment} statement={statement} />
          )}
        </WithStatement>
      )}
    </DecisionFormPage>
  );
}

interface TransferProblems {
  tuition?: string;
  program?: string;
  term?: string;
  reason?: string;
  reference?: string;
}

/**
 * Moves an active student to another program from a term they study, decided at once.
 * The server answers with the file, which now holds the new enrollment.
 */
function TransferForm({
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
  const terms = registeredTerms(statement);
  const latest = terms.at(-1);
  const [programId, setProgramId] = useState("");
  const [termId, setTermId] = useState(latest ? String(latest.term.id) : "");
  const [reason, setReason] = useState("");
  const [reference, setReference] = useState("");
  const [problems, setProblems] = useState<TransferProblems>({});
  // The new program's tuition, typed by the registrar (2026-12-10). Until it is typed it
  // follows the new program's tariff for the student's cohort and currency.
  const [tuition, setTuition] = useState("");
  const [tuitionTyped, setTuitionTyped] = useState(false);

  const programs = useQuery({
    queryKey: ["programs", "in-scope"],
    queryFn: () => api<Listing<Program>>(pagePath("/college/programs/")),
  });
  const tariffs = useQuery({
    queryKey: ["programs", "tariffs", Number(programId)],
    queryFn: () => api<Tariff[]>(`/college/programs/${programId}/tariffs/`),
    enabled: programId !== "",
  });
  const transfer = useMutation({
    mutationFn: (body: Body) =>
      api<Student>("/payments/transfers/", { method: "POST", body }),
    onSuccess: async () => {
      // Both enrollments, their statements and the credit between them changed.
      void queryClient.invalidateQueries({ queryKey: ["students"] });
      void queryClient.invalidateQueries({ queryKey: ["permits", "list"] });
      await navigate(`/students/${student.id}`, { replace: true, state: { transferred: true } });
    },
  });
  const failure = transfer.error instanceof ApiError ? transfer.error : null;
  const tariff = tariffs.data?.find(
    (row) =>
      row.cohort_year.id === enrollment.admission_year.id && row.currency === enrollment.currency,
  );
  const tariffAmount = tariff?.annual_amount ?? "";
  useEffect(() => {
    if (!tuitionTyped) {
      setTuition(tariffAmount);
    }
  }, [tariffAmount, tuitionTyped]);

  if (!latest) {
    return <Alert tone="warning">{t("transfer.noTerm")}</Alert>;
  }
  if (programs.isPending) {
    return <p className="m-0 text-muted" role="status">{t("common.loading")}</p>;
  }
  if (programs.error) {
    return <Alert tone="danger">{programs.error.message}</Alert>;
  }
  const choices = programs.data.results.filter(
    (program) => program.is_active && program.id !== enrollment.program.id,
  );
  if (choices.length === 0) {
    return <Alert tone="warning">{t("transfer.noProgram")}</Alert>;
  }
  function submit(event: FormEvent) {
    event.preventDefault();
    const found: TransferProblems = {};
    if (!programId) found.program = t("field.required");
    const typed = parseAmount(tuition);
    // Sent before the new program's tariff answers, an empty tuition is left to the server,
    // which takes the tariff or names the tuition as missing.
    const awaitingTariff = !tuitionTyped && programId !== "" && tariffs.data === undefined;
    if (!tuition.trim()) {
      if (!awaitingTariff) found.tuition = t("field.required");
    }
    else if (typed === null) found.tuition = t("money.invalid");
    else if (Number(typed) <= 0) found.tuition = t("admit.tuitionPositive");
    if (!termId) found.term = t("field.required");
    if (!reason.trim()) found.reason = t("field.required");
    if (!reference.trim()) found.reference = t("field.required");
    setProblems(found);
    if (Object.keys(found).length === 0) {
      transfer.mutate({
        enrollment_id: enrollment.id,
        program_id: Number(programId),
        term_id: Number(termId),
        reason,
        reference,
        tuition_annual: tuition.trim() ? typed : undefined,
        attempt_key: attemptKey,
      });
    }
  }

  return (
    <>
      {isGeneral(failure) && <Alert tone="danger">{failure.message}</Alert>}
      <form onSubmit={submit} noValidate className={FORM}>
        <p className="m-0 font-semibold">{enrollment.program.name}</p>
        <SelectField
          id="transfer-program"
          label={t("transfer.program")}
          value={programId}
          onChange={(event) => setProgramId(event.target.value)}
          error={problems.program || failure?.fieldErrors.program_id?.[0]}
        >
          <option value="">{t("transfer.chooseProgram")}</option>
          {choices.map((program) => (
            <option key={program.id} value={program.id}>
              {program.name} · {program.department.name}
            </option>
          ))}
        </SelectField>
        {programId !== "" && tariffs.data !== undefined && (
          <MoneyField
            id="transfer-tuition"
            label={t("transfer.tuition")}
            hint={t(tariff ? "transfer.tuitionFromTariff" : "transfer.tuitionNoTariff")}
            currency={enrollment.currency}
            value={tuition}
            onChange={(event) => {
              setTuitionTyped(true);
              setTuition(event.target.value);
            }}
            error={problems.tuition || failure?.fieldErrors.tuition_annual?.[0]}
          />
        )}
        <SelectField
          id="transfer-term"
          label={t("transfer.term")}
          hint={t("transfer.termHint")}
          value={termId}
          onChange={(event) => setTermId(event.target.value)}
          error={problems.term || failure?.fieldErrors.term_id?.[0]}
        >
          {terms.map((entry) => (
            <option key={entry.term.id} value={entry.term.id}>
              {entry.term.half_label} {entry.term.year_name}
            </option>
          ))}
        </SelectField>
        <Grounds
          prefix="transfer"
          reason={reason}
          reference={reference}
          setReason={setReason}
          setReference={setReference}
          reasonError={problems.reason || failure?.fieldErrors.reason?.[0]}
          referenceError={problems.reference || failure?.fieldErrors.reference?.[0]}
          referenceHint={t("transfer.referenceHint")}
          referenceOptional={false}
        />
        <Alert tone="warning">{t("transfer.money")}</Alert>
        <Button type="submit" busy={transfer.isPending}>
          {t("transfer.submit")}
        </Button>
      </form>
    </>
  );
}

export function TransferPage() {
  return (
    <DecisionFormPage title={t("transfer.title")} intro={t("transfer.intro")}>
      {(student, enrollment) => (
        <WithStatement key={enrollment.id} enrollment={enrollment}>
          {(statement) => (
            <TransferForm student={student} enrollment={enrollment} statement={statement} />
          )}
        </WithStatement>
      )}
    </DecisionFormPage>
  );
}

export function UnsuspendPage() {
  return (
    <DecisionFormPage title={t("unsuspend.title")} intro={t("unsuspend.intro")}>
      {(student, enrollment) => (
        <BackForm
          key={enrollment.id}
          student={student}
          enrollment={enrollment}
          command="unsuspend"
          submitLabel={t("unsuspend.submit")}
        />
      )}
    </DecisionFormPage>
  );
}

export function ReturnPage() {
  return (
    <DecisionFormPage title={t("return.title")} intro={t("return.intro")}>
      {(student, enrollment) => (
        <BackForm
          key={enrollment.id}
          student={student}
          enrollment={enrollment}
          command="return"
          submitLabel={t("return.submit")}
        />
      )}
    </DecisionFormPage>
  );
}
