import { useMutation, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import type { FormEvent } from "react";
import { Link } from "react-router";

import { departmentsKey, useDepartmentDirectory } from "../api/college";
import type { DepartmentEntry } from "../api/college";
import { api, ApiError } from "../api/client";
import { t } from "../i18n";
import { Alert } from "../ui/Alert";
import { Button } from "../ui/Button";
import { Field } from "../ui/Field";
import { StatusBadge } from "../ui/StatusBadge";

const CARD = "grid gap-3 card";
const NAME_LENGTH = 120;
// As the server checks it: a letter, then letters or digits, two to eight in all.
const CODE_SHAPE = /^[A-Z][A-Z0-9]{1,7}$/;

type Change = { code?: string; name?: string; is_active?: boolean };
type Problems = { code?: string; name?: string };

/** A name as the server keeps it: no spaces at its ends, one between words. */
function tidy(name: string): string {
  return name.split(/\s+/).filter(Boolean).join(" ");
}

function tidyCode(code: string): string {
  return code.trim().toUpperCase();
}

function checked(code: string, name: string): Problems {
  const found: Problems = {};
  const shaped = tidyCode(code);
  if (!shaped) {
    found.code = t("departments.codeRequired");
  } else if (!CODE_SHAPE.test(shaped)) {
    found.code = t("departments.codeShape");
  }
  const tidied = tidy(name);
  if (!tidied) {
    found.name = t("departments.nameRequired");
  } else if (tidied.length > NAME_LENGTH) {
    found.name = t("departments.nameTooLong");
  }
  return found;
}

/** A refusal shown under the field it is about; the rest above the buttons. */
function problemsOf(error: unknown): Problems & { other?: string } {
  if (!(error instanceof ApiError)) {
    return error ? { other: t("error.unexpected") } : {};
  }
  if (error.fieldErrors.code || error.fieldErrors.name) {
    return { code: error.fieldErrors.code?.[0], name: error.fieldErrors.name?.[0] };
  }
  if (["CODE_REQUIRED", "CODE_SHAPE", "DEPARTMENT_CODE_EXISTS", "DEPARTMENT_CODE_IN_USE"].includes(error.code)) {
    return { code: error.message };
  }
  if (["NAME_REQUIRED", "NAME_TOO_LONG", "DEPARTMENT_EXISTS"].includes(error.code)) {
    return { name: error.message };
  }
  return { other: error.message };
}

function AddForm() {
  const queryClient = useQueryClient();
  const [code, setCode] = useState("");
  const [name, setName] = useState("");
  const [problems, setProblems] = useState<Problems>({});
  const [added, setAdded] = useState<string | null>(null);
  const add = useMutation({
    mutationFn: (body: { code: string; name: string }) =>
      api<DepartmentEntry>("/college/departments/", { method: "POST", body }),
    onSuccess: async (department) => {
      setCode("");
      setName("");
      setAdded(`${department.name} (${department.code})`);
      await queryClient.invalidateQueries({ queryKey: departmentsKey });
    },
  });
  const refused = problemsOf(add.error);

  function submit(event: FormEvent) {
    event.preventDefault();
    setAdded(null);
    const found = checked(code, name);
    setProblems(found);
    if (found.code || found.name) {
      return;
    }
    add.mutate({ code: tidyCode(code), name: tidy(name) });
  }

  return (
    <form noValidate onSubmit={submit} className={CARD} aria-labelledby="department-add">
      <h2 id="department-add" className="m-0 text-lg font-semibold text-heading">
        {t("departments.add")}
      </h2>
      <Field
        id="department-code"
        label={t("departments.code")}
        hint={t("departments.codeHint")}
        value={code}
        maxLength={20}
        dir="ltr"
        autoComplete="off"
        onChange={(event) => setCode(event.target.value)}
        error={problems.code ?? refused.code}
      />
      <Field
        id="department-name"
        label={t("departments.name")}
        hint={t("departments.nameHint")}
        value={name}
        maxLength={200}
        autoComplete="off"
        onChange={(event) => setName(event.target.value)}
        error={problems.name ?? refused.name}
      />
      {refused.other && <Alert tone="danger">{refused.other}</Alert>}
      {added && (
        <Alert tone="success">
          {t("departments.added")} «{added}»
        </Alert>
      )}
      <Button type="submit" busy={add.isPending} className="justify-self-start">
        {t("departments.addSubmit")}
      </Button>
    </form>
  );
}

/** One department: renamed, its code corrected while no program uses it, stopped and back. */
function DepartmentRow({ department }: { department: DepartmentEntry }) {
  const queryClient = useQueryClient();
  const [editing, setEditing] = useState(false);
  const [code, setCode] = useState(department.code);
  const [name, setName] = useState(department.name);
  const [problems, setProblems] = useState<Problems>({});
  const change = useMutation({
    mutationFn: (body: Change) =>
      api<DepartmentEntry>(`/college/departments/${department.id}/`, { method: "PATCH", body }),
    onSuccess: async () => {
      setEditing(false);
      await queryClient.invalidateQueries({ queryKey: departmentsKey });
    },
  });
  const refused = problemsOf(change.error);
  const id = `department-${department.id}`;

  function save(event: FormEvent) {
    event.preventDefault();
    const found = checked(code, name);
    setProblems(found);
    if (found.code || found.name) {
      return;
    }
    const body: Change = { name: tidy(name) };
    if (!department.code_fixed) {
      body.code = tidyCode(code);
    }
    change.mutate(body);
  }

  function cancel() {
    setEditing(false);
    setCode(department.code);
    setName(department.name);
    setProblems({});
    change.reset();
  }

  return (
    <li className="grid gap-2 border-t border-line pt-2">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <span id={id} className="text-base">
          {department.name} <bdi className="text-muted">({department.code})</bdi>
        </span>
        {!department.is_active && <StatusBadge status="department.inactive" />}
      </div>
      <span className="text-sm text-muted">
        {t("departments.programCount")}: {department.program_count}
        {department.code_fixed && <> · {t("departments.codeFixed")}</>}
      </span>
      {editing ? (
        <form noValidate onSubmit={save} className="grid gap-2" aria-labelledby={id}>
          {!department.code_fixed && (
            <Field
              id={`${id}-code`}
              label={t("departments.newCode")}
              hint={t("departments.codeHint")}
              value={code}
              maxLength={20}
              dir="ltr"
              autoComplete="off"
              onChange={(event) => setCode(event.target.value)}
              error={problems.code ?? refused.code}
            />
          )}
          <Field
            id={`${id}-name`}
            label={t("departments.newName")}
            value={name}
            maxLength={200}
            autoComplete="off"
            onChange={(event) => setName(event.target.value)}
            error={problems.name ?? refused.name}
          />
          {refused.other && <Alert tone="danger">{refused.other}</Alert>}
          <div className="flex flex-wrap gap-2">
            <Button type="submit" busy={change.isPending}>
              {t("departments.save")}
            </Button>
            <Button variant="secondary" onClick={cancel}>
              {t("common.cancel")}
            </Button>
          </div>
        </form>
      ) : (
        <>
          {change.error && (
            <Alert tone="danger">{refused.other ?? refused.code ?? refused.name}</Alert>
          )}
          <div className="flex flex-wrap gap-2">
            <Button variant="secondary" aria-describedby={id} onClick={() => setEditing(true)}>
              {t("departments.edit")}
            </Button>
            <Button
              variant="secondary"
              aria-describedby={id}
              busy={change.isPending}
              onClick={() => change.mutate({ is_active: !department.is_active })}
            >
              {t(department.is_active ? "departments.stop" : "departments.resume")}
            </Button>
          </div>
        </>
      )}
    </li>
  );
}

/** The college's departments, kept by the chief registrar. Programs are added under them. */
export function DepartmentsPage() {
  const departments = useDepartmentDirectory();

  return (
    <>
      <h1 className="m-0 text-xl font-bold text-heading wide:text-2xl">{t("departments.title")}</h1>
      <p className="m-0 text-muted">{t("departments.intro")}</p>
      <AddForm />
      <section aria-labelledby="departments-list" className={CARD}>
        <h2 id="departments-list" className="m-0 text-lg font-semibold text-heading">
          {t("departments.list")}
        </h2>
        {departments.isPending && (
          <p className="m-0 text-muted" role="status">
            {t("common.loading")}
          </p>
        )}
        {departments.error && <Alert tone="danger">{departments.error.message}</Alert>}
        {departments.data?.length === 0 && <p className="m-0 text-muted">{t("departments.none")}</p>}
        {departments.data && departments.data.length > 0 && (
          <ul className="m-0 grid list-none gap-2 p-0" aria-label={t("departments.list")}>
            {departments.data.map((department) => (
              <DepartmentRow key={department.id} department={department} />
            ))}
          </ul>
        )}
      </section>
      <div className="flex flex-wrap gap-4">
        <Link to="/college/programs/new" className="text-base text-link">
          {t("programNew.title")}
        </Link>
        <Link to="/college" className="text-base text-link">
          {t("years.title")}
        </Link>
      </div>
    </>
  );
}
