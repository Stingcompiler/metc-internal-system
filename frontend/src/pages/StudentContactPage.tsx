import { useMutation, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import type { FormEvent } from "react";
import { useNavigate } from "react-router";

import { api, ApiError } from "../api/client";
import { isGeneral } from "../api/college";
import { fileKey } from "../api/students";
import type { Student } from "../api/students";
import { t } from "../i18n";
import { Alert } from "../ui/Alert";
import { Button } from "../ui/Button";
import { CONTACT_FIELDS, CONTACT_REQUIRED, ContactFields, missing } from "./studentFields";
import type { ContactName } from "./studentFields";
import { StudentFormPage } from "./StudentFormPage";

function ContactForm({ student }: { student: Student }) {
  const navigate = useNavigate();
  const queryClient = useQueryClient();
  const [typed, setTyped] = useState(
    () =>
      Object.fromEntries(CONTACT_FIELDS.map((name) => [name, student[name] ?? ""])) as Record<
        ContactName,
        string
      >,
  );
  const [problems, setProblems] = useState<Partial<Record<ContactName, string>>>({});

  const save = useMutation({
    mutationFn: () =>
      api<Student>(`/students/${student.id}/contact/`, { method: "POST", body: typed }),
    onSuccess: async (file) => {
      queryClient.setQueryData(fileKey(student.id), file);
      await queryClient.invalidateQueries({ queryKey: ["students", "list"] });
      await navigate(`/students/${student.id}`, { replace: true, state: { saved: true } });
    },
  });
  const failure = save.error instanceof ApiError ? save.error : null;

  function submit(event: FormEvent) {
    event.preventDefault();
    const found = missing(typed, CONTACT_REQUIRED);
    setProblems(found);
    if (Object.keys(found).length === 0) {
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
        <ContactFields
          bind={(name) => ({
            value: typed[name],
            onChange: (event) => setTyped((before) => ({ ...before, [name]: event.target.value })),
            error: problems[name] || failure?.fieldErrors[name]?.[0],
          })}
        />
        <Button type="submit" busy={save.isPending}>
          {t("contact.submit")}
        </Button>
      </form>
    </>
  );
}

export function StudentContactPage() {
  return (
    <StudentFormPage title={t("contact.title")}>
      {(student) => <ContactForm key={student.id} student={student} />}
    </StudentFormPage>
  );
}
