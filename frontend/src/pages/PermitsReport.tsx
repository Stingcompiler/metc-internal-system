import { useState } from "react";
import type { RefObject } from "react";
import { Link, useSearchParams } from "react-router";

import { usePagedList } from "../api/paging";
import {
  PERMIT_KINDS,
  PERMIT_STATES,
  excludedBehind,
  permitsBehind,
  usePermitCounts,
} from "../api/registry";
import type { ExcludedBehind, PermitBehind, PermitCount } from "../api/registry";
import { formatCount, formatDate, formatDateTime } from "../design/format";
import { t } from "../i18n";
import { Alert } from "../ui/Alert";
import { Button } from "../ui/Button";
import { Latin } from "../ui/Facts";
import { Money } from "../ui/Money";
import { Pager } from "../ui/Pager";
import { SelectField } from "../ui/SelectField";
import { StatusBadge } from "../ui/StatusBadge";
import { TableScroll } from "../ui/TableScroll";
import { CARD, CELL, Opens, TermName, useDepartments, useYearChoices } from "./registryParts";

/**
 * The registry's permits of a year: each program's, by the state each is in today, and who
 * the year's batches left out and why. Every number opens the documents it is made of.
 */
export function PermitsReport() {
  const years = useYearChoices();
  const departments = useDepartments();
  const [year, setYear] = useState("");
  const [department, setDepartment] = useState("");
  const [kind, setKind] = useState("");
  const filters: Record<string, string> = {};
  if (year) filters.year = year;
  if (department) filters.department = department;
  if (kind) filters.kind = kind;
  const report = usePermitCounts(filters);

  const counted = report.data?.year;
  const rows = report.data?.rows ?? [];
  const exclusions = report.data?.exclusions ?? [];
  const departmentName = departments.data?.find((one) => String(one.id) === department)?.name;
  const kindName = PERMIT_KINDS.find((one) => one.value === kind);
  // What every number of the report is narrowed to: the year counted and the department.
  const base: Record<string, string> = counted ? { year: String(counted.id) } : {};
  if (department) base.department = department;
  const ofKind: Record<string, string> = kind ? { ...base, kind } : base;

  function opening(row: PermitCount, state: string): string {
    return permitsBehind({ ...ofKind, program: String(row.program), state });
  }

  return (
    <section aria-labelledby="report-permits" className={CARD}>
      <h2 id="report-permits" className="m-0 text-lg font-semibold text-heading">
        {t("reports.permits")}
      </h2>
      <p className="m-0 text-sm text-muted">{t("reports.permitsIntro")}</p>
      <div className="flex flex-wrap gap-3" data-print="hide">
        <SelectField
          id="report-permits-year"
          label={t("reports.year")}
          className="max-w-xs"
          value={year}
          onChange={(event) => setYear(event.target.value)}
        >
          <option value="">{t("reports.latestYear")}</option>
          {years.map((one) => (
            <option key={one.id} value={one.id}>
              {one.name}
            </option>
          ))}
        </SelectField>
        <SelectField
          id="report-permits-department"
          label={t("reports.department")}
          className="max-w-xs"
          value={department}
          onChange={(event) => setDepartment(event.target.value)}
        >
          <option value="">{t("reports.allDepartments")}</option>
          {departments.data?.map((one) => (
            <option key={one.id} value={one.id}>
              {one.name}
            </option>
          ))}
        </SelectField>
        <SelectField
          id="report-permits-kind"
          label={t("reports.permitKind")}
          className="max-w-xs"
          value={kind}
          onChange={(event) => setKind(event.target.value)}
        >
          <option value="">{t("reports.allPermitKinds")}</option>
          {PERMIT_KINDS.map((one) => (
            <option key={one.value} value={one.value}>
              {t(one.label)}
            </option>
          ))}
        </SelectField>
      </div>
      {report.data && (
        <p className="m-0 text-sm" aria-label={t("reports.filters")}>
          {t("reports.year")}: {counted ? <Latin>{counted.name}</Latin> : "—"} ·{" "}
          {t("reports.department")}: {departmentName ?? t("reports.allDepartments")} ·{" "}
          {t("reports.permitKind")}: {kindName ? t(kindName.label) : t("reports.allPermitKinds")}{" "}
          · {t("reports.extractedAt")}: {formatDateTime(report.data.extracted_at)}
        </p>
      )}

      {report.error && <Alert tone="danger">{report.error.message}</Alert>}
      {report.isPending && <p className="m-0 text-muted">{t("common.loading")}</p>}
      {report.data && !counted && <p className="m-0 text-muted">{t("reports.noYear")}</p>}
      {report.data && counted && rows.length === 0 && (
        <p className="m-0 text-muted">{t("reports.noPermits")}</p>
      )}
      {report.data && rows.length > 0 && (
        <TableScroll label={t("reports.permits")}>
          <table className="w-full border-collapse text-base">
            <caption className="sr-only">{t("reports.permits")}</caption>
            <thead>
              <tr className="text-sm text-muted">
                <th scope="col" className={CELL}>
                  {t("reports.program")}
                </th>
                {PERMIT_STATES.map((column) => (
                  <th key={column.key} scope="col" className={CELL}>
                    {t(column.label)}
                  </th>
                ))}
              </tr>
            </thead>
            <tbody>
              {rows.map((row) => (
                <tr key={row.program}>
                  <th scope="row" className={`${CELL} font-normal`}>
                    {row.program_name}
                    <span className="block text-sm text-muted">{row.department_name}</span>
                  </th>
                  {PERMIT_STATES.map((column) => (
                    <td key={column.key} className={CELL}>
                      <Opens
                        count={row[column.key]}
                        to={opening(row, column.key)}
                        label={`${row.program_name} · ${t(column.label)}`}
                      />
                    </td>
                  ))}
                </tr>
              ))}
            </tbody>
            <tfoot>
              <tr className="font-semibold">
                <th scope="row" className={CELL}>
                  {t("reports.total")}
                </th>
                {PERMIT_STATES.map((column) => (
                  <td key={column.key} className={CELL}>
                    <Opens
                      count={report.data[column.key]}
                      to={permitsBehind({ ...ofKind, state: column.key })}
                      label={`${t("reports.total")} · ${t(column.label)}`}
                    />
                  </td>
                ))}
              </tr>
            </tfoot>
          </table>
        </TableScroll>
      )}

      {report.data && counted && (
        <>
          <h3 className="m-0 text-base font-semibold text-heading">{t("reports.excluded")}</h3>
          <p className="m-0 text-sm text-muted">{t("reports.excludedIntro")}</p>
          {exclusions.length === 0 ? (
            <p className="m-0 text-muted">{t("reports.noExcluded")}</p>
          ) : (
            <TableScroll label={t("reports.excluded")}>
              <table className="w-full border-collapse text-base">
                <caption className="sr-only">{t("reports.excluded")}</caption>
                <thead>
                  <tr className="text-sm text-muted">
                    <th scope="col" className={CELL}>
                      {t("reports.reason")}
                    </th>
                    <th scope="col" className={CELL}>
                      {t("reports.count")}
                    </th>
                  </tr>
                </thead>
                <tbody>
                  {exclusions.map((one) => (
                    <tr key={one.reason}>
                      <th scope="row" className={`${CELL} font-normal`}>
                        {one.reason_label}
                      </th>
                      <td className={CELL}>
                        <Opens
                          count={one.count}
                          to={excludedBehind({ ...base, reason: one.reason })}
                          label={one.reason_label}
                        />
                      </td>
                    </tr>
                  ))}
                </tbody>
                <tfoot>
                  <tr className="font-semibold">
                    <th scope="row" className={CELL}>
                      {t("reports.total")}
                    </th>
                    <td className={CELL}>
                      <Opens
                        count={report.data.excluded}
                        to={excludedBehind(base)}
                        label={`${t("reports.excluded")} · ${t("reports.total")}`}
                      />
                    </td>
                  </tr>
                </tfoot>
              </table>
            </TableScroll>
          )}
        </>
      )}
    </section>
  );
}

/** The filters a page behind a number carries, read from its address. */
function useFilters(names: readonly string[]): Record<string, string> {
  const [params] = useSearchParams();
  const filters: Record<string, string> = {};
  for (const name of names) {
    const value = params.get(name);
    if (value) filters[name] = value;
  }
  return filters;
}

/** A page behind a number: the way back to the reports, its heading, and printing it. */
function BehindHeading({ title, focus }: { title: string; focus: RefObject<HTMLHeadingElement | null> }) {
  return (
    <>
      <Link to="/reports" className="text-base text-link" data-print="hide">
        {t("reports.backToReports")}
      </Link>
      <div className="flex flex-wrap items-center justify-between gap-3">
        <h1 ref={focus} tabIndex={-1} className="m-0 text-xl font-bold text-heading">
          {title}
        </h1>
        <Button variant="secondary" onClick={() => window.print()}>
          {t("reports.print")}
        </Button>
      </div>
    </>
  );
}

const PERMIT_PARAMS = ["year", "department", "program", "kind", "state"] as const;

/** A permit's state today as its badge, or in words for a state this page does not know. */
function StateBadge({ row }: { row: PermitBehind }) {
  const state = PERMIT_STATES.find((one) => one.key === row.state);
  return state ? <StatusBadge status={state.label} /> : <>{row.state_label}</>;
}

/** The permits behind one number of the permits report, the latest first. */
export function PermitsBehindPage() {
  const filters = useFilters(PERMIT_PARAMS);
  const permits = usePagedList<PermitBehind>(
    ["reports", "permits", "list"],
    "/reports/permits/list/",
    filters,
  );
  const first = permits.data?.results[0];
  const state = PERMIT_STATES.find((one) => one.key === filters.state);
  const kind = PERMIT_KINDS.find((one) => one.value === filters.kind);

  return (
    <>
      <BehindHeading title={t("reports.permitsBehind")} focus={permits.top} />
      <p className="m-0 text-sm" aria-label={t("reports.filters")}>
        {t("reports.year")}: {first ? <Latin>{first.year_name}</Latin> : "—"}
        {filters.department && first && (
          <>
            {" "}
            · {t("reports.department")}: {first.department_name}
          </>
        )}
        {filters.program && first && (
          <>
            {" "}
            · {t("reports.program")}: {first.program_name}
          </>
        )}
        {kind && (
          <>
            {" "}
            · {t("reports.permitKind")}: {t(kind.label)}
          </>
        )}
        {state && <> · {t(state.label)}</>}
      </p>

      {permits.error && <Alert tone="danger">{permits.error.message}</Alert>}
      {permits.isPending && <p className="m-0 text-muted">{t("common.loading")}</p>}
      {permits.data && (
        <p className="m-0 text-sm text-muted" role="status">
          {t("reports.count")}: {formatCount(permits.data.count)}
        </p>
      )}
      {permits.data?.count === 0 && <p className="m-0 text-muted">{t("reports.noPermits")}</p>}
      {permits.data && permits.data.count > 0 && (
        <TableScroll label={t("reports.permitsBehind")}>
          <table className="w-full border-collapse text-base">
            <caption className="sr-only">{t("reports.permitsBehind")}</caption>
            <thead>
              <tr className="text-sm text-muted">
                <th scope="col" className={CELL}>
                  {t("reports.permit")}
                </th>
                <th scope="col" className={CELL}>
                  {t("reports.student")}
                </th>
                <th scope="col" className={CELL}>
                  {t("reports.permitKind")}
                </th>
                <th scope="col" className={CELL}>
                  {t("reports.amount")}
                </th>
                <th scope="col" className={CELL}>
                  {t("permits.state")}
                </th>
              </tr>
            </thead>
            <tbody>
              {permits.data.results.map((row) => (
                <tr key={row.id}>
                  <th scope="row" className={`${CELL} font-normal`}>
                    <Link to={`/permits/${row.id}`} className="text-link">
                      <Latin>{row.number}</Latin>
                    </Link>
                    <span className="block text-sm text-muted">{formatDateTime(row.created_at)}</span>
                  </th>
                  <td className={CELL}>
                    <Link to={`/students/${row.student}`} className="text-link">
                      {row.name_ar}
                    </Link>
                    <span className="block text-sm text-muted">
                      <Latin>{row.system_no}</Latin> · {row.program_name}
                    </span>
                  </td>
                  <td className={CELL}>{row.kind_label}</td>
                  <td className={CELL}>
                    <Money amount={row.total} currency={row.currency} />
                  </td>
                  <td className={CELL}>
                    <StateBadge row={row} />
                    <span className="block text-sm text-muted">
                      {t("permit.expiresOn")}: {formatDate(row.expires_on)}
                    </span>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </TableScroll>
      )}
      <Pager page={permits.page} pages={permits.pages} onPage={permits.goTo} />
    </>
  );
}

const EXCLUDED_PARAMS = ["year", "department", "reason"] as const;

/** Who the year's batches left out for one reason, with the note the batch wrote. */
export function ExcludedBehindPage() {
  const filters = useFilters(EXCLUDED_PARAMS);
  const rows = usePagedList<ExcludedBehind>(
    ["reports", "permits", "excluded"],
    "/reports/permits/excluded/",
    filters,
  );
  const first = rows.data?.results[0];

  return (
    <>
      <BehindHeading title={t("reports.excludedBehind")} focus={rows.top} />
      <p className="m-0 text-sm" aria-label={t("reports.filters")}>
        {t("reports.year")}: {first ? <Latin>{first.term.year_name}</Latin> : "—"}
        {filters.department && first && (
          <>
            {" "}
            · {t("reports.department")}: {first.department_name}
          </>
        )}
        {filters.reason && first && (
          <>
            {" "}
            · {t("reports.reason")}: {first.reason_label}
          </>
        )}
      </p>

      {rows.error && <Alert tone="danger">{rows.error.message}</Alert>}
      {rows.isPending && <p className="m-0 text-muted">{t("common.loading")}</p>}
      {rows.data && (
        <p className="m-0 text-sm text-muted" role="status">
          {t("reports.count")}: {formatCount(rows.data.count)}
        </p>
      )}
      {rows.data?.count === 0 && <p className="m-0 text-muted">{t("reports.noExcluded")}</p>}
      {rows.data && rows.data.count > 0 && (
        <TableScroll label={t("reports.excludedBehind")}>
          <table className="w-full border-collapse text-base">
            <caption className="sr-only">{t("reports.excludedBehind")}</caption>
            <thead>
              <tr className="text-sm text-muted">
                <th scope="col" className={CELL}>
                  {t("reports.student")}
                </th>
                <th scope="col" className={CELL}>
                  {t("reports.semester")}
                </th>
                <th scope="col" className={CELL}>
                  {t("reports.reason")}
                </th>
              </tr>
            </thead>
            <tbody>
              {rows.data.results.map((row) => (
                <tr key={row.id}>
                  <th scope="row" className={`${CELL} font-normal`}>
                    <Link to={`/students/${row.student}`} className="text-link">
                      {row.name_ar}
                    </Link>
                    <span className="block text-sm text-muted">
                      <Latin>{row.system_no}</Latin> · {row.program_name}
                    </span>
                  </th>
                  <td className={CELL}>
                    {formatCount(row.semester_no)}
                    <span className="block text-sm text-muted">
                      <TermName term={row.term} />
                    </span>
                  </td>
                  <td className={CELL}>
                    {row.reason_label}
                    <span className="block text-sm text-muted">{row.note}</span>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </TableScroll>
      )}
      <Pager page={rows.page} pages={rows.pages} onPage={rows.goTo} />
    </>
  );
}
