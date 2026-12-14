import { useMutation, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import type { FormEvent } from "react";
import { useNavigate, useParams } from "react-router";

import { api, ApiError } from "../api/client";
import { isGeneral } from "../api/college";
import { fileKey, statementKey, useStatement } from "../api/students";
import type { Enrollment, Statement, Student } from "../api/students";
import { formatCount } from "../design/format";
import { t } from "../i18n";
import { Alert } from "../ui/Alert";
import { Button } from "../ui/Button";
import { Fact, Facts } from "../ui/Facts";
import { Field } from "../ui/Field";
import { SelectField } from "../ui/SelectField";
import { TextAreaField } from "../ui/TextAreaField";
import { StudentFormPage } from "./StudentFormPage";

/**
 * The past terms still standing of an enrollment that has past terms alone, or null when
 * it was registered in a term since or has none standing: then there is nothing to take
 * back here. The server holds the same rule.
 */
export function pastTermsStanding(statement: Statement): number[] | null {
  const registered = statement.terms.flatMap((entry) =>
    entry.registration ? [entry.registration] : [],
  );
  if (registered.some((registration) => registration.kind !== "historical")) return null;
  const standing = registered
    .filter((registration) => registration.academic_decision !== "cancelled")
    .map((registration) => registration.semester_no);
  return standing.length > 0 ? standing : null;
}

type Problems = Partial<Record<"semester" | "reason" | "reference", string>>;

interface FormProps {
  student: Student;
  enrollment: Enrollment;
  standing: number[];
}

function PastTermsForm({ student, enrollment, standing }: FormProps) {
  const navigate = useNavigate();
  const queryClient = useQueryClient();
  const [semester, setSemester] = useState("");
  const [reason, setReason] = useState("");
  const [reference, setReference] = useState("");
  const [problems, setProblems] = useState<Problems>({});
  const latest = Math.max(...standing);
  // The correction takes terms back and adds none: the current semester is one of those
  // written, and the terms from it on are the ones cancelled.
  const choices = Array.from({ length: latest }, (_, index) => index + 1).filter(
    (candidate) => candidate <= enrollment.program.last_semester_no,
  );
  const chosen = semester ? Number(semester) : null;
  const cancelled = chosen === null ? 0 : standing.filter((no) => no >= chosen).length;

  const correct = useMutation({
    mutationFn: () =>
      api<Student>(`/students/enrollments/${enrollment.id}/past-terms/correct/`, {
        method: "POST",
        body: {
          current_semester: Number(semester),
          reason: reason.trim(),
          reference: reference.trim(),
        },
      }),
    onSuccess: async (file) => {
      queryClient.setQueryData(fileKey(student.id), file);
      void queryClient.invalidateQueries({ queryKey: statementKey(enrollment.id) });
      await navigate(`/students/${student.id}`, {
        replace: true,
        state: { pastTermsCorrected: true },
      });
    },
  });
  const failure = correct.error instanceof ApiError ? correct.error : null;

  function submit(event: FormEvent) {
    event.preventDefault();
    const found: Problems = {};
    if (!semester) found.semester = t("field.required");
    if (!reason.trim()) found.reason = t("field.required");
    if (!reference.trim()) found.reference = t("field.required");
    setProblems(found);
    if (Object.keys(found).length === 0) {
      correct.mutate();
    }
  }

  return (
    <>
      {isGeneral(failure) && <Alert tone="danger">{failure.message}</Alert>}
      <form onSubmit={submit} noValidate className="grid gap-4 card">
        <p className="m-0 font-semibold">{enrollment.program.name}</p>
        <Facts>
          <Fact label={t("pastTerms.written")}>{formatCount(standing.length)}</Fact>
          <Fact label={t("pastTerms.nextNow")}>
            {latest + 1 > enrollment.program.last_semester_no
              ? t("pastTerms.none")
              : `${t("statement.semester")} ${formatCount(latest + 1)}`}
          </Fact>
        </Facts>
        <SelectField
          id="past-terms-semester"
          label={t("pastTerms.semester")}
          hint={t("pastTerms.semesterHint")}
          value={semester}
          onChange={(event) => setSemester(event.target.value)}
          error={problems.semester || failure?.fieldErrors.current_semester?.[0]}
        >
          <option value="">{t("pastTerms.choose")}</option>
          {choices.map((candidate) => (
            <option key={candidate} value={candidate}>
              {t("statement.semester")} {formatCount(candidate)}
            </option>
          ))}
        </SelectField>
        <TextAreaField
          id="past-terms-reason"
          label={t("pastTerms.reason")}
          hint={t("pastTerms.reasonHint")}
          value={reason}
          maxLength={300}
          onChange={(event) => setReason(event.target.value)}
          error={problems.reason || failure?.fieldErrors.reason?.[0]}
        />
        <Field
          id="past-terms-reference"
          label={t("pastTerms.reference")}
          hint={t("pastTerms.referenceHint")}
          value={reference}
          maxLength={200}
          onChange={(event) => setReference(event.target.value)}
          error={problems.reference || failure?.fieldErrors.reference?.[0]}
        />
        {chosen !== null && (
          <Alert tone="warning">
            {t("pastTerms.willCancel")} {formatCount(cancelled)}. {t("pastTerms.kept")}
          </Alert>
        )}
        <Button type="submit" busy={correct.isPending}>
          {t("pastTerms.submit")}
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
  if (statement.error) return <Alert tone="danger">{statement.error.message}</Alert>;
  const standing = pastTermsStanding(statement.data);
  if (standing === null) return <Alert tone="warning">{t("pastTerms.notHere")}</Alert>;
  return <PastTermsForm student={student} enrollment={enrollment} standing={standing} />;
}

export function PastTermsCorrectionPage() {
  const enrollmentId = Number(useParams().enrollmentId);
  return (
    <StudentFormPage title={t("pastTerms.title")} intro={t("pastTerms.intro")}>
      {(student) => {
        const enrollment = student.enrollments.find((entry) => entry.id === enrollmentId);
        if (!enrollment) return <Alert tone="danger">{t("enrollment.notFound")}</Alert>;
        if ((enrollment.admin_status ?? "active") !== "active") {
          return <Alert tone="warning">{t("pastTerms.notActive")}</Alert>;
        }
        return <Loaded key={enrollment.id} student={student} enrollment={enrollment} />;
      }}
    </StudentFormPage>
  );
}
