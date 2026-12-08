import { useState } from "react";

import { MOVE_COLUMNS, registrationsBehind, useMoves } from "../api/registry";
import type { MoveCount } from "../api/registry";
import { formatDateTime } from "../design/format";
import { t } from "../i18n";
import { Alert } from "../ui/Alert";
import { Latin } from "../ui/Facts";
import { SelectField } from "../ui/SelectField";
import { TableScroll } from "../ui/TableScroll";
import { CARD, CELL, Opens, useDepartments, useYearChoices } from "./registryParts";

/**
 * The registry's moves in one year: each program's registrations that moved within the year
 * or into it, repeat the level, wait on the academic review, or were suspended. Every number
 * opens the registrations it is made of.
 */
export function MovesReport() {
  const years = useYearChoices();
  const departments = useDepartments();
  const [year, setYear] = useState("");
  const [department, setDepartment] = useState("");
  const filters: Record<string, string> = {};
  if (year) filters.year = year;
  if (department) filters.department = department;
  const report = useMoves(filters);

  const counted = report.data?.year;
  const rows = report.data?.rows ?? [];
  const departmentName = departments.data?.find((one) => String(one.id) === department)?.name;
  // What every number of the report is narrowed to: the year counted and the department.
  const base: Record<string, string> = counted ? { year: String(counted.id) } : {};
  if (department) base.department = department;

  function opening(row: MoveCount, opens: Record<string, string>): string {
    return registrationsBehind({ ...base, program: String(row.program), ...opens });
  }

  return (
    <section aria-labelledby="report-moves" className={CARD}>
      <h2 id="report-moves" className="m-0 text-lg font-semibold text-heading">
        {t("reports.moves")}
      </h2>
      <p className="m-0 text-sm text-muted">{t("reports.movesIntro")}</p>
      <div className="flex flex-wrap gap-3" data-print="hide">
        <SelectField
          id="report-moves-year"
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
          id="report-moves-department"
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
        <p className="m-0 text-muted">{t("reports.noMoves")}</p>
      )}
      {report.data && rows.length > 0 && (
        <TableScroll label={t("reports.moves")}>
          <table className="w-full border-collapse text-base">
            <caption className="sr-only">{t("reports.moves")}</caption>
            <thead>
              <tr className="text-sm text-muted">
                <th scope="col" className={CELL}>
                  {t("reports.program")}
                </th>
                {MOVE_COLUMNS.map((column) => (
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
                  {MOVE_COLUMNS.map((column) => (
                    <td key={column.key} className={CELL}>
                      <Opens
                        count={row[column.key]}
                        to={opening(row, column.opens)}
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
                {MOVE_COLUMNS.map((column) => (
                  <td key={column.key} className={CELL}>
                    <Opens
                      count={report.data[column.key]}
                      to={registrationsBehind({ ...base, ...column.opens })}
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
