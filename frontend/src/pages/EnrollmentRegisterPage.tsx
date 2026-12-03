import { useMutation, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import type { FormEvent } from "react";
import { useNavigate, useParams } from "react-router";

import { api, ApiError } from "../api/client";
import { isGeneral, useYears } from "../api/college";
import { examineeYears, statementKey, useStatement } from "../api/students";
import type { Enrollment, Statement, Student } from "../api/students";
import { formatCount } from "../design/format";
import { t } from "../i18n";
import { Alert } from "../ui/Alert";
import { Button } from "../ui/Button";
import { SelectField } from "../ui/SelectField";
import { StudentFormPage } from "./StudentFormPage";

interface RegisterFormProps {
  student: Student;
  enrollment: Enrollment;
  statement: Statement;
}

function RegisterForm({ student, enrollment, statement }: RegisterFormProps) {
  const navigate = useNavigate();
  const queryClient = useQueryClient();
  const years = useYears();
  const [termId, setTermId] = useState("");
  const [chosenSemester, setChosenSemester] = useState("");
  const [problems, setProblems] = useState<{ term?: string; semester?: string }>({});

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
  const term = terms.find((candidate) => String(candidate.id) === termId);

  // Odd semesters are taught in the first term of the year, even ones in the second.
  const last = enrollment.program.last_semester_no;
  const semesters = term
    ? Array.from({ length: last }, (_, index) => index + 1).filter(
        (semester) => semester % 2 === term.half % 2,
      )
    : [];
  // Where the student stands: the semester after the latest, or the entry level's own.
  const latest = Math.max(0, ...registered.map((entry) => entry.registration?.semester_no ?? 0));
  const entry = enrollment.entry_level_no ?? 1;
  const expected = term ? (latest > 0 ? latest + 1 : entry * 2 - (term.half === 1 ? 1 : 0)) : 0;
  const semester = chosenSemester || (semesters.includes(expected) ? String(expected) : "");

  const register = useMutation({
    mutationFn: () =>
      api<Statement>(`/students/enrollments/${enrollment.id}/registrations/`, {
        method: "POST",
        body: { term_id: Number(termId), semester_no: Number(semester) },
      }),
    onSuccess: async (after) => {
      queryClient.setQueryData(statementKey(enrollment.id), after);
      await navigate(`/students/${student.id}`, { replace: true, state: { registered: true } });
    },
  });
  const failure = register.error instanceof ApiError ? register.error : null;

  function submit(event: FormEvent) {
    event.preventDefault();
    const found: { term?: string; semester?: string } = {};
    if (!termId) found.term = t("field.required");
    if (!semester) found.semester = t("field.required");
    setProblems(found);
    if (Object.keys(found).length === 0) {
      register.mutate();
    }
  }

  if (years.isPending) {
    return <p className="m-0 text-muted">{t("common.loading")}</p>;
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
      <form
        onSubmit={submit}
        noValidate
        className="grid gap-4 rounded-control border border-line bg-surface p-4"
      >
        <p className="m-0 font-semibold">{enrollment.program.name}</p>
        <SelectField
          id="register-term"
          label={t("register.term")}
          value={termId}
          onChange={(event) => {
            setTermId(event.target.value);
            setChosenSemester("");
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
          onChange={(event) => setChosenSemester(event.target.value)}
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
          {t("register.submit")}
        </Button>
      </form>
    </>
  );
}

function Loaded({ student, enrollment }: { student: Student; enrollment: Enrollment }) {
  const statement = useStatement(enrollment.id);
  if (statement.isPending) {
    return <p className="m-0 text-muted">{t("common.loading")}</p>;
  }
  if (statement.error) {
    return <Alert tone="danger">{statement.error.message}</Alert>;
  }
  return <RegisterForm student={student} enrollment={enrollment} statement={statement.data} />;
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
