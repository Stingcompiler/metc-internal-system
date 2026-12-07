import { useQuery } from "@tanstack/react-query";
import { useState } from "react";
import type { FormEvent } from "react";
import { Link } from "react-router";

import { api } from "../api/client";
import type { Schemas } from "../api/client";
import { usePagedList } from "../api/paging";
import { PAYMENT_STATUS, standingKey } from "../api/students";
import type { StudentBrief } from "../api/students";
import { formatCount } from "../design/format";
import { t } from "../i18n";
import { useAccount } from "../session/SessionProvider";
import { usePermissions } from "../session/useMe";
import { Alert } from "../ui/Alert";
import { Button } from "../ui/Button";
import { ButtonLink } from "../ui/ButtonLink";
import { Latin } from "../ui/Facts";
import { Money } from "../ui/Money";
import { Field } from "../ui/Field";
import { Pager } from "../ui/Pager";
import { SelectField } from "../ui/SelectField";
import { StatusBadge } from "../ui/StatusBadge";

type Owed = Schemas["Owed"];

function Row({ student, owed }: { student: StudentBrief; owed: Map<number, Owed> | undefined }) {
  return (
    <Link
      to={`/students/${student.id}`}
      className="grid gap-1 card [--card-p:0.75rem] text-ink no-underline"
    >
      <span className="flex flex-wrap items-baseline justify-between gap-x-3">
        <span className="font-semibold">{student.name_ar}</span>
        <Latin>{student.system_no}</Latin>
      </span>
      {student.enrollments.map((enrollment) => {
        const now = enrollment.current;
        const left = owed?.get(enrollment.id);
        return (
          <span key={enrollment.id} className="grid gap-1 text-sm text-muted">
            <span className="flex flex-wrap items-center gap-2">
              <span>
                {enrollment.program_name} · <Latin>{enrollment.admission_year_name}</Latin>
              </span>
              <StatusBadge status={standingKey(enrollment.admin_status)} />
              {enrollment.docs_status === "pending" && (
                <StatusBadge status="admission.docsPending" />
              )}
            </span>
            <span className="flex flex-wrap items-center justify-between gap-2">
              {now ? (
                <span className="flex flex-wrap items-center gap-2">
                  <span>
                    {t("students.level")} {formatCount(now.level_no)} · {t("students.semester")}{" "}
                    {formatCount(now.semester_no)} · <Latin>{now.year_name}</Latin>
                  </span>
                  {now.payment_status && (
                    <StatusBadge status={PAYMENT_STATUS[now.payment_status]} />
                  )}
                </span>
              ) : (
                <span>{t("students.notRegistered")}</span>
              )}
              {left && (
                <span className="text-ink">
                  {t("students.owed")}: <Money amount={left.owed} currency={left.currency} />
                </span>
              )}
            </span>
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

  // What each enrollment on this page owes: asked once the page is known, and beside the
  // list, so a slow sum never holds the names back.
  const shown = (students.data?.results ?? []).flatMap((student) =>
    student.enrollments.map((enrollment) => enrollment.id),
  );
  const owed = useQuery({
    queryKey: ["students", "owed", shown],
    enabled: shown.length > 0,
    queryFn: async () => {
      const asked = shown.map((id) => `enrollment=${id}`).join("&");
      const rows = await api<Owed[]>(`/fees/owed/?${asked}`);
      return new Map(rows.map((row) => [row.enrollment, row]));
    },
  });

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
          <ButtonLink
            to="/students/new" variant="primary"
          >
            {t("students.new")}
          </ButtonLink>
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

      {owed.error && <Alert tone="warning">{t("students.owedUnknown")}</Alert>}
      <ul className="m-0 grid list-none gap-2 p-0" aria-label={t("students.list")}>
        {students.data?.results.map((student) => (
          <li key={student.id}>
            <Row student={student} owed={owed.data} />
          </li>
        ))}
      </ul>
      <Pager page={students.page} pages={students.pages} onPage={students.goTo} />
    </>
  );
}
