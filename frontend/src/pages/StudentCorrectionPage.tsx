import { useMutation, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import type { FormEvent } from "react";
import { Link, useNavigate } from "react-router";

import { api, ApiError } from "../api/client";
import { isGeneral } from "../api/college";
import { fileKey } from "../api/students";
import type { Student } from "../api/students";
import { t } from "../i18n";
import { Alert } from "../ui/Alert";
import { Button } from "../ui/Button";
import { TextAreaField } from "../ui/TextAreaField";
import { IDENTITY_FIELDS, IDENTITY_REQUIRED, IdentityFields, missing } from "./studentFields";
import type { IdentityName } from "./studentFields";
import { StudentFormPage } from "./StudentFormPage";

function CorrectionForm({ student }: { student: Student }) {
  const navigate = useNavigate();
  const queryClient = useQueryClient();
  const [typed, setTyped] = useState(
    () =>
      Object.fromEntries(IDENTITY_FIELDS.map((name) => [name, student[name] ?? ""])) as Record<
        IdentityName,
        string
      >,
  );
  const [reason, setReason] = useState("");
  const [problems, setProblems] = useState<Partial<Record<IdentityName | "reason", string>>>({});

  const save = useMutation({
    mutationFn: () =>
      api<Student>(`/students/${student.id}/correction/`, {
        method: "POST",
        body: { ...typed, reason: reason.trim() },
      }),
    onSuccess: async (file) => {
      queryClient.setQueryData(fileKey(student.id), file);
      await queryClient.invalidateQueries({ queryKey: ["students", "list"] });
      await navigate(`/students/${student.id}`, { replace: true, state: { saved: true } });
    },
  });
  const failure = save.error instanceof ApiError ? save.error : null;
  const twin = failure?.currentState.student_id;

  function submit(event: FormEvent) {
    event.preventDefault();
    const found: Partial<Record<IdentityName | "reason", string>> = missing(
      typed,
      IDENTITY_REQUIRED,
    );
    if (!reason.trim()) found.reason = t("field.required");
    setProblems(found);
    if (Object.keys(found).length === 0) {
      save.mutate();
    }
  }

  return (
    <>
      {isGeneral(failure) && (
        <Alert tone="danger">
          {failure.message}
          {typeof twin === "number" && (
            <>
              {" "}
              <Link to={`/students/${twin}`} className="font-semibold text-danger-text">
                {t("admit.openExisting")}
              </Link>
            </>
          )}
        </Alert>
      )}
      <form
        onSubmit={submit}
        noValidate
        className="grid gap-4 rounded-control border border-line bg-surface p-4"
      >
        <IdentityFields
          bind={(name) => ({
            value: typed[name],
            onChange: (event) => setTyped((before) => ({ ...before, [name]: event.target.value })),
            error: problems[name] || failure?.fieldErrors[name]?.[0],
          })}
        />
        <TextAreaField
          id="correction-reason"
          label={t("correction.reason")}
          hint={t("correction.reasonHint")}
          value={reason}
          onChange={(event) => setReason(event.target.value)}
          error={problems.reason || failure?.fieldErrors.reason?.[0]}
        />
        <Button type="submit" busy={save.isPending}>
          {t("correction.submit")}
        </Button>
      </form>
    </>
  );
}

export function StudentCorrectionPage() {
  return (
    <StudentFormPage title={t("correction.title")} intro={t("correction.intro")}>
      {(student) => <CorrectionForm key={student.id} student={student} />}
    </StudentFormPage>
  );
}
