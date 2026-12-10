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
import { Field } from "../ui/Field";
import {
  CONTACT_FIELDS,
  CONTACT_REQUIRED,
  ContactFields,
  IDENTITY_FIELDS,
  IdentityFields,
  missing,
} from "./studentFields";
import type { ContactName, IdentityName } from "./studentFields";
import { StudentFormPage } from "./StudentFormPage";

type Name = IdentityName | ContactName | "prior_certificate_date";

/** Everything is asked, the university number too: a listed file is found by it. */
const REQUIRED: Name[] = [...IDENTITY_FIELDS, ...CONTACT_REQUIRED, "prior_certificate_date"];

function CompletionForm({ student }: { student: Student }) {
  const navigate = useNavigate();
  const queryClient = useQueryClient();
  const [typed, setTyped] = useState<Record<Name, string>>(() => ({
    ...(Object.fromEntries(
      [...IDENTITY_FIELDS, ...CONTACT_FIELDS].map((name) => [name, student[name] ?? ""]),
    ) as Record<IdentityName | ContactName, string>),
    prior_certificate_date: student.prior_certificate_date ?? "",
  }));
  const [problems, setProblems] = useState<Partial<Record<Name, string>>>({});

  const save = useMutation({
    mutationFn: () =>
      api<Student>(`/students/${student.id}/completion/`, { method: "POST", body: typed }),
    onSuccess: async (file) => {
      queryClient.setQueryData(fileKey(student.id), file);
      await queryClient.invalidateQueries({ queryKey: ["students", "list"] });
      await navigate(`/students/${student.id}`, { replace: true, state: { saved: true } });
    },
  });
  const failure = save.error instanceof ApiError ? save.error : null;
  const twin = failure?.currentState.student_id;

  function bind(name: Name) {
    return {
      value: typed[name],
      onChange: (event: { target: { value: string } }) =>
        setTyped((before) => ({ ...before, [name]: event.target.value })),
      error: problems[name] || failure?.fieldErrors[name]?.[0],
    };
  }

  function submit(event: FormEvent) {
    event.preventDefault();
    const found = missing(typed, REQUIRED);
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
          {typeof twin === "number" && twin !== student.id && (
            <>
              {" "}
              <Link to={`/students/${twin}`} className="font-semibold text-danger-text">
                {t("admit.openExisting")}
              </Link>
            </>
          )}
        </Alert>
      )}
      <form onSubmit={submit} noValidate className="grid gap-4 card">
        <IdentityFields bind={bind} />
        <Field
          id="completion-certificate-date"
          label={t("student.certificateDate")}
          type="date"
          {...bind("prior_certificate_date")}
        />
        <ContactFields bind={bind} />
        <Button type="submit" busy={save.isPending}>
          {t("completion.submit")}
        </Button>
      </form>
    </>
  );
}

export function StudentCompletionPage() {
  return (
    <StudentFormPage title={t("completion.title")} intro={t("completion.intro")}>
      {(student) =>
        student.incomplete ? (
          <CompletionForm key={student.id} student={student} />
        ) : (
          <Alert tone="info">{t("completion.already")}</Alert>
        )
      }
    </StudentFormPage>
  );
}
