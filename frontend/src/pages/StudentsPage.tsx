import { useQuery } from "@tanstack/react-query";
import { useState } from "react";
import type { FormEvent } from "react";
import { Link } from "react-router";

import { api } from "../api/client";
import type { Schemas } from "../api/client";
import { usePagedList } from "../api/paging";
import { adminStatusKey } from "../api/students";
import type { StudentBrief } from "../api/students";
import { formatCount } from "../design/format";
import { t } from "../i18n";
import { useAccount } from "../session/SessionProvider";
import { usePermissions } from "../session/useMe";
import { Alert } from "../ui/Alert";
import { Button } from "../ui/Button";
import { Latin } from "../ui/Facts";
import { Field } from "../ui/Field";
import { Pager } from "../ui/Pager";
import { SelectField } from "../ui/SelectField";
import { StatusBadge } from "../ui/StatusBadge";

function Row({ student }: { student: StudentBrief }) {
  return (
    <Link
      to={`/students/${student.id}`}
      className="grid gap-1 rounded-control border border-line bg-surface p-3 text-ink no-underline"
    >
      <span className="flex flex-wrap items-baseline justify-between gap-x-3">
        <span className="font-semibold">{student.name_ar}</span>
        <Latin>{student.system_no}</Latin>
      </span>
      {student.enrollments.map((enrollment) => {
        const admin = adminStatusKey(enrollment.admin_status);
        return (
          <span key={enrollment.id} className="flex flex-wrap items-center gap-2 text-sm text-muted">
            <span>
              {enrollment.program_name} · <Latin>{enrollment.admission_year_name}</Latin>
            </span>
            {enrollment.docs_status === "pending" && <StatusBadge status="admission.docsPending" />}
            {admin && <StatusBadge status={admin} />}
          </span>
        );
      })}
    </Link>
  );
}

export function StudentsPage() {
  const me = useAccount();
  const { can } = usePermissions();
  const [typed, setTyped] = useState("");
  const [sought, setSought] = useState("");
  const [department, setDepartment] = useState("");
  const departments = useQuery({
    queryKey: ["departments", me.id],
    queryFn: () => api<Schemas["Department"][]>("/college/departments/"),
  });

  const filters: Record<string, string> = {};
  if (sought) filters.q = sought;
  if (department) filters.department = department;
  const students = usePagedList<StudentBrief>(["students", "list"], "/students/", filters);
  const narrowed = Boolean(sought || department);

  function search(event: FormEvent) {
    event.preventDefault();
    setSought(typed.trim());
  }

  return (
    <>
      <div className="flex flex-wrap items-center justify-between gap-3">
        <h1 ref={students.top} tabIndex={-1} className="m-0 text-xl font-bold text-heading">
          {t("students.title")}
        </h1>
        {can("students.write") && (
          <Link
            to="/students/new"
            className="inline-flex min-h-11 items-center rounded-control bg-primary px-4 text-base font-semibold text-on-primary no-underline"
          >
            {t("students.new")}
          </Link>
        )}
      </div>

      <div className="grid gap-1">
        <form role="search" onSubmit={search} className="flex flex-wrap items-end gap-2">
          <Field
            id="students-search"
            label={t("students.search")}
            type="search"
            autoComplete="off"
            aria-describedby="students-search-hint"
            className="min-w-0 flex-1 basis-56"
            value={typed}
            onChange={(event) => setTyped(event.target.value)}
          />
          <Button type="submit" variant="secondary">
            {t("common.search")}
          </Button>
        </form>
        <p id="students-search-hint" className="m-0 text-sm text-muted">
          {t("students.searchHint")}
        </p>
      </div>
      {(departments.data?.length ?? 0) > 1 && (
        <SelectField
          id="students-department"
          label={t("programs.department")}
          value={department}
          onChange={(event) => setDepartment(event.target.value)}
        >
          <option value="">{t("programs.allDepartments")}</option>
          {departments.data?.map((entry) => (
            <option key={entry.id} value={entry.id}>
              {entry.name}
            </option>
          ))}
        </SelectField>
      )}

      {students.error && <Alert tone="danger">{students.error.message}</Alert>}
      {students.isPending && <p className="m-0 text-muted">{t("common.loading")}</p>}
      {students.data && (
        <p className="m-0 text-sm text-muted" role="status">
          {t("students.count")}: {formatCount(students.data.count)}
        </p>
      )}
      {students.data?.count === 0 && (
        <p className="m-0 text-muted">{t(narrowed ? "students.noMatch" : "students.none")}</p>
      )}

      <ul className="m-0 grid list-none gap-2 p-0" aria-label={t("students.list")}>
        {students.data?.results.map((student) => (
          <li key={student.id}>
            <Row student={student} />
          </li>
        ))}
      </ul>
      <Pager page={students.page} pages={students.pages} onPage={students.goTo} />
    </>
  );
}
