import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import type { FormEvent } from "react";
import { Link, useNavigate } from "react-router";

import { api, ApiError } from "../api/client";
import type { Schemas } from "../api/client";
import { isGeneral } from "../api/college";
import type { Program } from "../api/college";
import { parseWhole } from "../design/format";
import { t } from "../i18n";
import type { MessageKey } from "../i18n";
import { useAccount } from "../session/SessionProvider";
import { Alert } from "../ui/Alert";
import { Button } from "../ui/Button";
import { Field } from "../ui/Field";
import { SelectField } from "../ui/SelectField";

const DEGREES: { value: Program["degree_level"]; label: MessageKey }[] = [
  { value: "diploma", label: "degree.diploma" },
  { value: "bachelor", label: "degree.bachelor" },
  { value: "higher_diploma", label: "degree.higher_diploma" },
  { value: "master", label: "degree.master" },
];

export function ProgramNewPage() {
  const me = useAccount();
  const navigate = useNavigate();
  const queryClient = useQueryClient();
  const [departmentId, setDepartmentId] = useState("");
  const [name, setName] = useState("");
  const [degree, setDegree] = useState("");
  const [lastSemester, setLastSemester] = useState("");
  const [problems, setProblems] = useState<Record<string, string>>({});

  const departments = useQuery({
    queryKey: ["departments", me.id],
    queryFn: () => api<Schemas["Department"][]>("/college/departments/"),
  });

  const add = useMutation({
    mutationFn: () =>
      api<Program>("/college/programs/", {
        method: "POST",
        body: {
          department_id: Number(departmentId),
          name: name.trim(),
          degree_level: degree,
          last_semester_no: parseWhole(lastSemester),
        },
      }),
    onSuccess: async (program) => {
      await queryClient.invalidateQueries({ queryKey: ["programs"] });
      await navigate(`/college/programs/${program.id}`, {
        replace: true,
        state: { created: true },
      });
    },
  });
  const failure = add.error instanceof ApiError ? add.error : null;
  const existing =
    failure?.code === "PROGRAM_EXISTS" ? failure.currentState.program_id : undefined;

  function submit(event: FormEvent) {
    event.preventDefault();
    const found: Record<string, string> = {};
    const last = parseWhole(lastSemester);
    if (!departmentId) found.department_id = t("field.required");
    if (!name.trim()) found.name = t("field.required");
    if (!degree) found.degree_level = t("field.required");
    if (!lastSemester.trim()) found.last_semester_no = t("field.required");
    else if (last === null || last < 1 || last > 10) {
      found.last_semester_no = t("programNew.lastSemesterInvalid");
    }
    setProblems(found);
    if (Object.keys(found).length === 0) {
      add.mutate();
    }
  }

  const fieldError = (field: string) => problems[field] || failure?.fieldErrors[field]?.[0];

  return (
    <>
      <h1 className="m-0 text-xl font-bold text-heading wide:text-2xl">{t("programNew.title")}</h1>
      <p className="m-0 text-base text-muted">{t("programNew.intro")}</p>
      {departments.data?.length === 0 && (
        <Alert tone="info">
          {t("programNew.noDepartments")}{" "}
          <Link to="/college/departments" className="font-semibold">
            {t("programNew.addDepartment")}
          </Link>
        </Alert>
      )}
      {isGeneral(failure) && (
        <Alert tone="danger">
          {failure.message}
          {typeof existing === "number" && (
            <>
              {" "}
              <Link to={`/college/programs/${existing}`} className="font-semibold text-danger-text">
                {t("programNew.openExisting")}
              </Link>
            </>
          )}
        </Alert>
      )}
      <form
        onSubmit={submit}
        noValidate
        className="grid gap-4 card"
      >
        <SelectField
          id="program-department"
          label={t("programs.department")}
          value={departmentId}
          onChange={(event) => setDepartmentId(event.target.value)}
          error={fieldError("department_id")}
        >
          <option value="">{t("programNew.chooseDepartment")}</option>
          {departments.data?.map((entry) => (
            <option key={entry.id} value={entry.id}>
              {entry.name}
            </option>
          ))}
        </SelectField>
        <Link to="/college/departments" className="-mt-2 text-sm text-link">
          {t("programNew.manageDepartments")}
        </Link>
        <Field
          id="program-name"
          label={t("programNew.name")}
          autoComplete="off"
          value={name}
          onChange={(event) => setName(event.target.value)}
          error={fieldError("name")}
        />
        <SelectField
          id="program-degree"
          label={t("programNew.degree")}
          value={degree}
          onChange={(event) => setDegree(event.target.value)}
          error={fieldError("degree_level")}
        >
          <option value="">{t("programNew.chooseDegree")}</option>
          {DEGREES.map((entry) => (
            <option key={entry.value} value={entry.value}>
              {t(entry.label)}
            </option>
          ))}
        </SelectField>
        <Field
          id="program-last-semester"
          label={t("programNew.lastSemester")}
          hint={t("programNew.lastSemesterHint")}
          inputMode="numeric"
          autoComplete="off"
          value={lastSemester}
          onChange={(event) => setLastSemester(event.target.value)}
          error={fieldError("last_semester_no")}
        />
        <Button type="submit" busy={add.isPending}>
          {t("programNew.submit")}
        </Button>
      </form>
      <Link to="/college/programs" className="text-base text-link">
        {t("common.back")}
      </Link>
    </>
  );
}
