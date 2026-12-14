import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import type { FormEvent } from "react";
import { useNavigate, useParams } from "react-router";

import { api, ApiError, outOfReach } from "../api/client";
import { isGeneral, useYears } from "../api/college";
import { draftKey, draftsKey, dropDraft, keepDraft, readDraft, registrationDraft } from "../api/drafts";
import type { Draft, RegistrationValues } from "../api/drafts";
import { examineeYears, statementKey, useStatement } from "../api/students";
import type { Enrollment, Statement, Student } from "../api/students";
import { formatCount, formatDateTime } from "../design/format";
import { t } from "../i18n";
import { useAccount } from "../session/SessionProvider";
import { Alert } from "../ui/Alert";
import { Button } from "../ui/Button";
import { useOnline } from "../ui/ConnectionNotice";
import { SelectField } from "../ui/SelectField";
import { StudentFormPage } from "./StudentFormPage";

interface RegisterFormProps {
  student: Student;
  enrollment: Enrollment;
  statement: Statement;
  /** What this account prepared for the enrollment on this device, if anything. */
  restored: Draft<RegistrationValues> | null;
}

function RegisterForm({ student, enrollment, statement, restored }: RegisterFormProps) {
  const me = useAccount();
  const online = useOnline();
  const navigate = useNavigate();
  const queryClient = useQueryClient();
  const years = useYears();
  const scope = registrationDraft(enrollment.id);
  const [chosenTerm, setChosenTerm] = useState(restored?.values.termId ?? "");
  const [chosenSemester, setChosenSemester] = useState(restored?.values.semester ?? "");
  const [problems, setProblems] = useState<{ term?: string; semester?: string }>({});
  // The draft on the device, "lost" where the device keeps none, and whether it was kept now.
  const [kept, setKept] = useState<Draft<RegistrationValues> | null | "lost">(restored);
  const [keptNow, setKeptNow] = useState(false);

  const registered = statement.terms.filter((entry) => entry.registration !== null);
  const taken = new Set(registered.map((entry) => entry.term.id));
  // A term of an open year, from the year the student started, not registered in yet,
  // and not of a year the student sits as an external examinee. The earliest comes
  // first: it is the one due next.
  const examined = examineeYears(enrollment);
  const terms = (years.data ?? [])
    .filter(
      (year) =>
        year.status === "open" &&
        year.start_year >= enrollment.study_start_year.start_year &&
        !examined.has(year.id),
    )
    .flatMap((year) =>
      year.terms.map((term) => ({ ...term, yearName: year.name, startYear: year.start_year })),
    )
    .filter((term) => !taken.has(term.id))
    .sort((one, other) => one.startYear - other.startYear || one.half - other.half);
  // A term chosen in a draft may be gone by the time the server is back: registered in from
  // another device, or its year closed. It is then not chosen here either.
  const term = terms.find((candidate) => String(candidate.id) === chosenTerm);
  const termId = term ? chosenTerm : "";
  const draft = kept === "lost" ? null : kept;
  const outdated =
    draft !== null &&
    years.data !== undefined &&
    !terms.some((candidate) => String(candidate.id) === draft.values.termId);

  // Odd semesters are taught in the first term of the year, even ones in the second.
  const last = enrollment.program.last_semester_no;
  const semesters = term
    ? Array.from({ length: last }, (_, index) => index + 1).filter(
        (semester) => semester % 2 === term.half % 2,
      )
    : [];
  // Where the student stands: the semester after the latest, or the entry level's own.
  // A cancelled registration was not studied, so it does not move the student on.
  const latest = Math.max(
    0,
    ...registered
      .filter((entry) => entry.registration?.academic_decision !== "cancelled")
      .map((entry) => entry.registration?.semester_no ?? 0),
  );
  const entry = enrollment.entry_level_no ?? 1;
  const expected = term ? (latest > 0 ? latest + 1 : entry * 2 - (term.half === 1 ? 1 : 0)) : 0;
  const semester = chosenSemester || (semesters.includes(expected) ? String(expected) : "");

  function forgetDraft() {
    queryClient.setQueryData(draftKey(scope, me.id), null);
    void queryClient.invalidateQueries({ queryKey: draftsKey(me.id) });
    setKept(null);
    setKeptNow(false);
  }

  // The choices as they stand, kept on this device for the employee to send later. Nothing
  // is registered and nothing is charged by keeping them.
  async function keep() {
    if (!term) {
      return;
    }
    const saved = await keepDraft<RegistrationValues>(scope, me.id, {
      student: { id: student.id, name: student.name_ar, number: student.system_no },
      enrollmentId: enrollment.id,
      termId,
      termLabel: `${term.half_label} ${term.yearName}`,
      semester,
    });
    queryClient.setQueryData(draftKey(scope, me.id), saved);
    void queryClient.invalidateQueries({ queryKey: draftsKey(me.id) });
    setKept(saved ?? "lost");
    setKeptNow(saved !== null);
  }

  const register = useMutation({
    mutationFn: () =>
      api<Statement>(`/students/enrollments/${enrollment.id}/registrations/`, {
        method: "POST",
        body: { term_id: Number(termId), semester_no: Number(semester) },
      }),
    onSuccess: async (after) => {
      // Registered, the draft has done its work. A refusal keeps it, to be corrected and sent.
      await dropDraft(scope);
      forgetDraft();
      queryClient.setQueryData(statementKey(enrollment.id), after);
      await navigate(`/students/${student.id}`, { replace: true, state: { registered: true } });
    },
    // The server did not answer: the choices are kept rather than lost. Whether it took the
    // registration is not known, and the statement read on its return says.
    onError: (error) => {
      if (outOfReach(error)) {
        void keep();
      }
    },
  });
  const unanswered = outOfReach(register.error);
  const failure =
    register.error instanceof ApiError && !unanswered ? register.error : null;

  function submit(event: FormEvent) {
    event.preventDefault();
    const found: { term?: string; semester?: string } = {};
    if (!termId) found.term = t("field.required");
    if (!semester) found.semester = t("field.required");
    setProblems(found);
    if (Object.keys(found).length > 0) {
      return;
    }
    if (online) {
      register.mutate();
    } else {
      void keep();
    }
  }

  async function discard() {
    await dropDraft(scope);
    forgetDraft();
    setChosenTerm("");
    setChosenSemester("");
  }

  if (years.isPending) {
    return <p className="m-0 text-muted" role="status">{t("common.loading")}</p>;
  }
  if (years.error) {
    return <Alert tone="danger">{years.error.message}</Alert>;
  }
  if (terms.length === 0) {
    return <Alert tone="warning">{t("register.noTerm")}</Alert>;
  }

  return (
    <>
      {isGeneral(failure) && <Alert tone="danger">{failure.message}</Alert>}
      {kept === "lost" && <Alert tone="warning">{t("register.draftNotKept")}</Alert>}
      {!online && kept !== "lost" && !keptNow && (
        <Alert tone="warning">{t("register.offline")}</Alert>
      )}
      {draft && (
        <div className="grid justify-items-start gap-2">
          <Alert tone={outdated ? "warning" : keptNow ? "success" : "info"}>
            {outdated
              ? t("register.draftOutdated")
              : `${t(keptNow ? "register.draftKept" : "register.draftRestored")} ${t(
                  online ? "register.draftSendNow" : "register.draftSendLater",
                )}`}{" "}
            {t("draft.number")} {draft.number} · {draft.values.termLabel} ·{" "}
            {t("draft.savedAt")} {formatDateTime(draft.savedAt)} · {t("draft.until")}{" "}
            {formatDateTime(draft.expiresAt)}.
          </Alert>
          <Button variant="secondary" onClick={() => void discard()}>
            {t("draft.discard")}
          </Button>
        </div>
      )}
      <form
        onSubmit={submit}
        noValidate
        className="grid gap-4 card"
      >
        <p className="m-0 font-semibold">{enrollment.program.name}</p>
        <SelectField
          id="register-term"
          label={t("register.term")}
          value={termId}
          onChange={(event) => {
            setChosenTerm(event.target.value);
            setChosenSemester("");
            setKeptNow(false);
          }}
          error={problems.term || failure?.fieldErrors.term_id?.[0]}
        >
          <option value="">{t("register.chooseTerm")}</option>
          {terms.map((candidate) => (
            <option key={candidate.id} value={candidate.id}>
              {candidate.half_label} {candidate.yearName}
            </option>
          ))}
        </SelectField>
        <SelectField
          id="register-semester"
          label={t("register.semester")}
          hint={t("register.semesterHint")}
          value={semester}
          onChange={(event) => {
            setChosenSemester(event.target.value);
            setKeptNow(false);
          }}
          error={problems.semester || failure?.fieldErrors.semester_no?.[0]}
        >
          <option value="">{t(term ? "register.chooseSemester" : "register.chooseTermFirst")}</option>
          {semesters.map((candidate) => (
            <option key={candidate} value={candidate}>
              {t("statement.semester")} {formatCount(candidate)} · {t("enrollment.level")}{" "}
              {formatCount(Math.ceil(candidate / 2))}
            </option>
          ))}
        </SelectField>
        <Button type="submit" busy={register.isPending}>
          {t(online ? "register.submit" : "register.keepDraft")}
        </Button>
      </form>
    </>
  );
}

function Loaded({ student, enrollment }: { student: Student; enrollment: Enrollment }) {
  const me = useAccount();
  const statement = useStatement(enrollment.id);
  const scope = registrationDraft(enrollment.id);
  const draft = useQuery({
    queryKey: draftKey(scope, me.id),
    queryFn: () => readDraft<RegistrationValues>(scope, me.id),
    staleTime: Infinity,
    gcTime: 0,
  });
  if (statement.isPending || draft.isPending) {
    return <p className="m-0 text-muted" role="status">{t("common.loading")}</p>;
  }
  if (statement.error) {
    return <Alert tone="danger">{statement.error.message}</Alert>;
  }
  return (
    <RegisterForm
      student={student}
      enrollment={enrollment}
      statement={statement.data}
      restored={draft.data ?? null}
    />
  );
}

export function EnrollmentRegisterPage() {
  const enrollmentId = Number(useParams().enrollmentId);
  return (
    <StudentFormPage title={t("register.title")} intro={t("register.intro")}>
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
