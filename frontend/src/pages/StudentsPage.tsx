import { useState } from "react";
import type { FormEvent } from "react";

import { usePagedList } from "../api/paging";
import type { StudentBrief } from "../api/students";
import { formatCount } from "../design/format";
import { t } from "../i18n";
import { usePermissions } from "../session/useMe";
import { Alert } from "../ui/Alert";
import { Button } from "../ui/Button";
import { ButtonLink } from "../ui/ButtonLink";
import { DraftsWaiting } from "./DraftsWaiting";
import { Field } from "../ui/Field";
import { Pager } from "../ui/Pager";
import { NO_FILTER, StudentFilters, byOwed, filtersSet } from "./StudentFilters";
import { OwedTotal } from "./OwedTotal";
import type { StudentFilter } from "./StudentFilters";
import { StudentRows } from "./StudentRows";
import { StudentsExport } from "./StudentsExport";

export function StudentsPage() {
  const { can } = usePermissions();
  const [typed, setTyped] = useState("");
  const [sought, setSought] = useState("");
  const [filter, setFilter] = useState<StudentFilter>(NO_FILTER);

  const filters: Record<string, string> = {};
  if (sought) filters.q = sought;
  for (const [name, value] of Object.entries(filter)) {
    if (value) filters[name] = value;
  }
  // Narrowed or ordered by what is owed, the list is read where that is known.
  const students = usePagedList<StudentBrief>(
    ["students", "list"],
    byOwed(filter) ? "/fees/students/" : "/students/",
    filters,
  );
  const narrowed = Boolean(sought) || filtersSet(filter) > 0;

  function search(event: FormEvent) {
    event.preventDefault();
    setSought(typed.trim());
  }

  return (
    <>
      <div className="flex flex-wrap items-center justify-between gap-3">
        <h1 ref={students.top} tabIndex={-1} className="m-0 text-xl font-bold text-heading wide:text-2xl">
          {t("students.title")}
        </h1>
        {can("students.write") && (
          <div className="flex flex-wrap gap-2">
            <ButtonLink to="/students/old/new" variant="secondary">
              {t("old.link")}
            </ButtonLink>
            <ButtonLink to="/students/new" variant="primary">
              {t("students.new")}
            </ButtonLink>
          </div>
        )}
      </div>

      {can("students.write") && <DraftsWaiting />}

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
      <StudentFilters filter={filter} onChange={setFilter} found={students.data?.count} />

      {students.error && <Alert tone="danger">{students.error.message}</Alert>}
      {students.isPending && <p className="m-0 text-muted" role="status">{t("common.loading")}</p>}
      {students.data && (
        <div className="flex flex-wrap items-center justify-between gap-2">
          <p className="m-0 text-sm text-muted" role="status">
            {t("students.count")}: {formatCount(students.data.count)}
          </p>
          <div className="flex flex-wrap items-center gap-3">
            {filtersSet(filter) > 0 && (
              <button
                type="button"
                onClick={() => setFilter(NO_FILTER)}
                className="text-sm font-semibold text-link underline"
              >
                {t("filters.clear")}
              </button>
            )}
            {students.data.count > 0 && <StudentsExport filters={filters} />}
          </div>
        </div>
      )}
      {students.data?.count === 0 && (
        <p className="m-0 text-muted">{t(narrowed ? "students.noMatch" : "students.none")}</p>
      )}

      <StudentRows students={students.data?.results} />
      {(students.data?.count ?? 0) > 0 && <OwedTotal filters={filters} />}
      <Pager page={students.page} pages={students.pages} onPage={students.goTo} />
    </>
  );
}
