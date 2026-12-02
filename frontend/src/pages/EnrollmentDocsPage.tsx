import { useMutation, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import type { FormEvent } from "react";
import { useNavigate, useParams } from "react-router";

import { api, ApiError } from "../api/client";
import { isGeneral } from "../api/college";
import { fileKey } from "../api/students";
import type { Enrollment, Student } from "../api/students";
import { t } from "../i18n";
import { Alert } from "../ui/Alert";
import { Button } from "../ui/Button";
import { CheckField } from "../ui/CheckField";
import { TextAreaField } from "../ui/TextAreaField";
import { StudentFormPage } from "./StudentFormPage";

function DocsForm({ student, enrollment }: { student: Student; enrollment: Enrollment }) {
  const navigate = useNavigate();
  const queryClient = useQueryClient();
  const [complete, setComplete] = useState(enrollment.docs_status !== "pending");
  const [note, setNote] = useState(enrollment.docs_note ?? "");
  const [problem, setProblem] = useState("");

  const save = useMutation({
    mutationFn: () =>
      api<Student>(`/students/enrollments/${enrollment.id}/docs-status/`, {
        method: "POST",
        // Complete documents lack nothing: what was typed before is not sent with them.
        body: { complete, note: complete ? "" : note.trim() },
      }),
    onSuccess: async (file) => {
      queryClient.setQueryData(fileKey(student.id), file);
      await queryClient.invalidateQueries({ queryKey: ["students", "list"] });
      await navigate(`/students/${student.id}`, { replace: true, state: { saved: true } });
    },
  });
  const failure = save.error instanceof ApiError ? save.error : null;

  function submit(event: FormEvent) {
    event.preventDefault();
    const found = !complete && !note.trim() ? t("field.required") : "";
    setProblem(found);
    if (!found) {
      save.mutate();
    }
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
        <CheckField
          id="docs-complete"
          label={t("enrollment.docsComplete")}
          checked={complete}
          onChange={(event) => setComplete(event.target.checked)}
        />
        {!complete && (
          <TextAreaField
            id="docs-note"
            label={t("admit.docsNote")}
            value={note}
            onChange={(event) => setNote(event.target.value)}
            error={problem || failure?.fieldErrors.note?.[0]}
          />
        )}
        <Button type="submit" busy={save.isPending}>
          {t("docs.submit")}
        </Button>
      </form>
    </>
  );
}

export function EnrollmentDocsPage() {
  const enrollmentId = Number(useParams().enrollmentId);
  return (
    <StudentFormPage title={t("enrollment.docs")}>
      {(student) => {
        const enrollment = student.enrollments.find((entry) => entry.id === enrollmentId);
        return enrollment ? (
          <DocsForm key={enrollment.id} student={student} enrollment={enrollment} />
        ) : (
          <Alert tone="danger">{t("enrollment.notFound")}</Alert>
        );
      }}
    </StudentFormPage>
  );
}
