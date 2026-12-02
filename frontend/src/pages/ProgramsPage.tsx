import { useQuery } from "@tanstack/react-query";
import { useState } from "react";
import { Link } from "react-router";

import { api } from "../api/client";
import type { Schemas } from "../api/client";
import type { Program } from "../api/college";
import { usePagedList } from "../api/paging";
import { formatCount } from "../design/format";
import { t } from "../i18n";
import { useAccount } from "../session/SessionProvider";
import { Alert } from "../ui/Alert";
import { Pager } from "../ui/Pager";
import { SelectField } from "../ui/SelectField";
import { StatusBadge } from "../ui/StatusBadge";

export function ProgramsPage() {
  const me = useAccount();
  const [department, setDepartment] = useState("");
  const departments = useQuery({
    queryKey: ["departments", me.id],
    queryFn: () => api<Schemas["Department"][]>("/college/departments/"),
  });
  const programs = usePagedList<Program>(
    ["programs"],
    "/college/programs/",
    department ? { department } : {},
  );

  return (
    <>
      <div className="flex flex-wrap items-center justify-between gap-3">
        <h1 ref={programs.top} tabIndex={-1} className="m-0 text-xl font-bold text-heading">
          {t("programs.title")}
        </h1>
        <Link
          to="/college/programs/new"
          className="inline-flex min-h-11 items-center rounded-control bg-primary px-4 text-base font-semibold text-on-primary no-underline"
        >
          {t("programs.new")}
        </Link>
      </div>

      <SelectField
        id="programs-department"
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

      {programs.error && <Alert tone="danger">{programs.error.message}</Alert>}
      {programs.isPending && <p className="m-0 text-muted">{t("common.loading")}</p>}
      {programs.data && (
        <p className="m-0 text-sm text-muted" role="status">
          {t("programs.count")}: {formatCount(programs.data.count)}
        </p>
      )}
      {programs.data?.count === 0 && <p className="m-0 text-muted">{t("programs.none")}</p>}

      <ul className="m-0 grid list-none gap-2 p-0">
        {programs.data?.results.map((program) => (
          <li key={program.id}>
            <Link
              to={`/college/programs/${program.id}`}
              className="flex min-h-14 flex-wrap items-center justify-between gap-2 rounded-control border border-line bg-surface p-3 text-ink no-underline"
            >
              <span>
                <span className="block font-semibold">{program.name}</span>
                <span className="block text-sm text-muted">
                  {program.degree_label} · {program.department.name}
                </span>
              </span>
              {!program.is_active && <StatusBadge status="program.inactive" />}
            </Link>
          </li>
        ))}
      </ul>
      <Pager page={programs.page} pages={programs.pages} onPage={programs.goTo} />
      <Link to="/college" className="text-base text-link">
        {t("common.back")}
      </Link>
    </>
  );
}
