import { useState } from "react";
import { Link } from "react-router";

import { usePagedList } from "../api/paging";
import { graduatesBehind, useGraduates } from "../api/registry";
import type { GraduateBehind } from "../api/registry";
import { formatCount, formatDate, formatDateTime } from "../design/format";
import { t } from "../i18n";
import { Alert } from "../ui/Alert";
import { Latin } from "../ui/Facts";
import { Money } from "../ui/Money";
import { Pager } from "../ui/Pager";
import { SelectField } from "../ui/SelectField";
import { TableScroll } from "../ui/TableScroll";
import {
  BehindHeading,
  CARD,
  CELL,
  Opens,
  TermName,
  useDepartments,
  useFilters,
  useYearChoices,
} from "./registryParts";

const COLUMNS = [
  { key: "graduates", label: "reports.graduated", opens: {} },
  { key: "owing", label: "reports.stillOwing", opens: { owing: "1" } },
] as const;

/**
 * The registry's graduates of a year: each program's, by the term each graduation closed,
 * and how many still owe, since graduation lifts nothing. Every number opens the graduates.
 */
export function GraduatesReport() {
  const years = useYearChoices();
  const departments = useDepartments();
  const [year, setYear] = useState("");
  const [department, setDepartment] = useState("");
  const filters: Record<string, string> = {};
  if (year) filters.year = year;
  if (department) filters.department = department;
  const report = useGraduates(filters);

  const counted = report.data?.year;
  const rows = report.data?.rows ?? [];
  const departmentName = departments.data?.find((one) => String(one.id) === department)?.name;
  // What every number of the report is narrowed to: the year counted and the department.
  const base: Record<string, string> = counted ? { year: String(counted.id) } : {};
  if (department) base.department = department;

  return (
    <section aria-labelledby="report-graduates" className={CARD}>
      <h2 id="report-graduates" className="m-0 text-lg font-semibold text-heading">
        {t("reports.graduates")}
      </h2>
      <p className="m-0 text-sm text-muted">{t("reports.graduatesIntro")}</p>
      <div className="flex flex-wrap gap-3" data-print="hide">
        <SelectField
          id="report-graduates-year"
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
          id="report-graduates-department"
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
      </div>
      {report.data && (
        <p className="m-0 text-sm" aria-label={t("reports.filters")}>
          {t("reports.year")}: {counted ? <Latin>{counted.name}</Latin> : "—"} ·{" "}
          {t("reports.department")}: {departmentName ?? t("reports.allDepartments")} ·{" "}
          {t("reports.extractedAt")}: {formatDateTime(report.data.extracted_at)}
        </p>
      )}

      {report.error && <Alert tone="danger">{report.error.message}</Alert>}
      {report.isPending && <p className="m-0 text-muted" role="status">{t("common.loading")}</p>}
      {report.data && !counted && <p className="m-0 text-muted">{t("reports.noYear")}</p>}
      {report.data && counted && rows.length === 0 && (
        <p className="m-0 text-muted">{t("reports.noGraduates")}</p>
      )}
      {report.data && rows.length > 0 && (
        <TableScroll label={t("reports.graduates")}>
          <table className="w-full border-collapse text-base">
            <caption className="sr-only">{t("reports.graduates")}</caption>
            <thead>
              <tr className="text-sm text-muted">
                <th scope="col" className={CELL}>
                  {t("reports.program")}
                </th>
                {COLUMNS.map((column) => (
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
                  {COLUMNS.map((column) => (
                    <td key={column.key} className={CELL}>
                      <Opens
                        count={row[column.key]}
                        to={graduatesBehind({ ...base, program: String(row.program), ...column.opens })}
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
                {COLUMNS.map((column) => (
                  <td key={column.key} className={CELL}>
                    <Opens
                      count={report.data[column.key]}
                      to={graduatesBehind({ ...base, ...column.opens })}
                      label={`${t("reports.total")} · ${t(column.label)}`}
                    />
                  </td>
                ))}
              </tr>
            </tfoot>
          </table>
        </TableScroll>
      )}
    </section>
  );
}

const GRADUATE_PARAMS = ["year", "department", "program", "owing"] as const;

/** The graduates behind one number of the graduates report, by name, with what each owes. */
export function GraduatesBehindPage() {
  const filters = useFilters(GRADUATE_PARAMS);
  const graduates = usePagedList<GraduateBehind>(
    ["reports", "graduates", "list"],
    "/reports/graduates/list/",
    filters,
  );
  const first = graduates.data?.results[0];

  return (
    <>
      <BehindHeading title={t("reports.graduatesBehind")} focus={graduates.top} />
      <p className="m-0 text-sm" aria-label={t("reports.filters")}>
        {t("reports.year")}: {first ? <Latin>{first.term.year_name}</Latin> : "—"}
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
        {filters.owing === "1" && <> · {t("reports.stillOwing")}</>}
      </p>

      {graduates.error && <Alert tone="danger">{graduates.error.message}</Alert>}
      {graduates.isPending && <p className="m-0 text-muted" role="status">{t("common.loading")}</p>}
      {graduates.data && (
        <p className="m-0 text-sm text-muted" role="status">
          {t("reports.count")}: {formatCount(graduates.data.count)}
        </p>
      )}
      {graduates.data?.count === 0 && <p className="m-0 text-muted">{t("reports.noGraduates")}</p>}
      {graduates.data && graduates.data.count > 0 && (
        <TableScroll label={t("reports.graduatesBehind")}>
          <table className="w-full border-collapse text-base">
            <caption className="sr-only">{t("reports.graduatesBehind")}</caption>
            <thead>
              <tr className="text-sm text-muted">
                <th scope="col" className={CELL}>
                  {t("reports.student")}
                </th>
                <th scope="col" className={CELL}>
                  {t("reports.graduationTerm")}
                </th>
                <th scope="col" className={CELL}>
                  {t("reports.reference")}
                </th>
                <th scope="col" className={CELL}>
                  {t("reports.owedNow")}
                </th>
              </tr>
            </thead>
            <tbody>
              {graduates.data.results.map((row) => (
                <tr key={row.id}>
                  <th scope="row" className={`${CELL} font-normal`}>
                    <Link to={`/students/${row.student}`} className="text-link">
                      {row.name_ar}
                    </Link>
                    <span className="block text-sm text-muted">
                      <Latin>{row.system_no}</Latin>
                      {row.university_no && (
                        <>
                          {" "}
                          · <Latin>{row.university_no}</Latin>
                        </>
                      )}{" "}
                      · {row.program_name}
                    </span>
                  </th>
                  <td className={CELL}>
                    <TermName term={row.term} />
                  </td>
                  <td className={CELL}>
                    {row.reference}
                    {row.approved_at && (
                      <span className="block text-sm text-muted">{formatDate(row.approved_at)}</span>
                    )}
                  </td>
                  <td className={CELL}>
                    <Money amount={row.owed} currency={row.currency} />
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </TableScroll>
      )}
      <Pager page={graduates.page} pages={graduates.pages} onPage={graduates.goTo} />
    </>
  );
}
