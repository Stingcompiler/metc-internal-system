import { useState } from "react";
import { Link, useSearchParams } from "react-router";

import { usePagedList } from "../api/paging";
import { STATUS_CHANGES, changesBehind, useStatusChanges } from "../api/registry";
import type { ChangeBehind, StatusChangeCount } from "../api/registry";
import { formatCount, formatDate, formatDateTime } from "../design/format";
import { t } from "../i18n";
import { Alert } from "../ui/Alert";
import { Button } from "../ui/Button";
import { Latin } from "../ui/Facts";
import { Field } from "../ui/Field";
import { Pager } from "../ui/Pager";
import { SelectField } from "../ui/SelectField";
import { TableScroll } from "../ui/TableScroll";
import { CARD, CELL, Opens, TermName, useDepartments } from "./registryParts";

/** The days a report is narrowed to, as its filter line names them. */
function daysOf(from: string, to: string): string {
  return from || to
    ? `${t("reports.days")}: ${from ? formatDate(from) : "…"} – ${to ? formatDate(to) : "…"}`
    : `${t("reports.days")}: ${t("reports.allDays")}`;
}

/**
 * The registry's freezes and withdrawals: each program's decisions approved within the
 * days, freezes and their lifting, withdrawals by cause, and returns. Every number opens
 * the decisions it is made of.
 */
export function StatusChangesReport() {
  const departments = useDepartments();
  const [department, setDepartment] = useState("");
  const [from, setFrom] = useState("");
  const [to, setTo] = useState("");
  // What the report and every one of its numbers is narrowed to.
  const base: Record<string, string> = {};
  if (from) base.from = from;
  if (to) base.to = to;
  if (department) base.department = department;
  const report = useStatusChanges(base);

  const rows = report.data?.rows ?? [];
  const departmentName = departments.data?.find((one) => String(one.id) === department)?.name;

  function opening(row: StatusChangeCount, change: string): string {
    return changesBehind({ ...base, program: String(row.program), change });
  }

  return (
    <section aria-labelledby="report-status-changes" className={CARD}>
      <h2 id="report-status-changes" className="m-0 text-lg font-semibold text-heading">
        {t("reports.statusChanges")}
      </h2>
      <p className="m-0 text-sm text-muted">{t("reports.statusChangesIntro")}</p>
      <div className="flex flex-wrap gap-3" data-print="hide">
        <SelectField
          id="report-status-changes-department"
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
        <Field
          id="report-status-changes-from"
          type="date"
          label={t("reports.from")}
          className="max-w-xs"
          value={from}
          onChange={(event) => setFrom(event.target.value)}
        />
        <Field
          id="report-status-changes-to"
          type="date"
          label={t("reports.to")}
          className="max-w-xs"
          value={to}
          onChange={(event) => setTo(event.target.value)}
        />
      </div>
      {report.data && (
        <p className="m-0 text-sm" aria-label={t("reports.filters")}>
          {daysOf(from, to)} · {t("reports.department")}:{" "}
          {departmentName ?? t("reports.allDepartments")} · {t("reports.extractedAt")}:{" "}
          {formatDateTime(report.data.extracted_at)}
        </p>
      )}

      {report.error && <Alert tone="danger">{report.error.message}</Alert>}
      {report.isPending && <p className="m-0 text-muted" role="status">{t("common.loading")}</p>}
      {report.data && rows.length === 0 && (
        <p className="m-0 text-muted">{t("reports.noStatusChanges")}</p>
      )}
      {report.data && rows.length > 0 && (
        <TableScroll label={t("reports.statusChanges")}>
          <table className="w-full border-collapse text-base">
            <caption className="sr-only">{t("reports.statusChanges")}</caption>
            <thead>
              <tr className="text-sm text-muted">
                <th scope="col" className={CELL}>
                  {t("reports.program")}
                </th>
                {STATUS_CHANGES.map((column) => (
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
                  {STATUS_CHANGES.map((column) => (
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
                {STATUS_CHANGES.map((column) => (
                  <td key={column.key} className={CELL}>
                    <Opens
                      count={report.data[column.key]}
                      to={changesBehind({ ...base, change: column.key })}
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

const PARAMS = ["from", "to", "department", "program", "change"] as const;

/** The approved decisions behind one number of the freezes and withdrawals, the latest first. */
export function ChangesBehindPage() {
  const [params] = useSearchParams();
  const filters: Record<string, string> = {};
  for (const name of PARAMS) {
    const value = params.get(name);
    if (value) filters[name] = value;
  }
  const decisions = usePagedList<ChangeBehind>(
    ["reports", "status-changes", "decisions"],
    "/reports/status-changes/decisions/",
    filters,
  );
  const first = decisions.data?.results[0];
  const change = STATUS_CHANGES.find((column) => column.key === filters.change);

  return (
    <>
      <Link to="/reports" className="text-base text-link" data-print="hide">
        {t("reports.backToReports")}
      </Link>
      <div className="flex flex-wrap items-center justify-between gap-3">
        <h1 ref={decisions.top} tabIndex={-1} className="m-0 text-xl font-bold text-heading wide:text-2xl">
          {t("reports.changesBehind")}
        </h1>
        <Button variant="secondary" onClick={() => window.print()}>
          {t("reports.print")}
        </Button>
      </div>
      <p className="m-0 text-sm" aria-label={t("reports.filters")}>
        {daysOf(filters.from ?? "", filters.to ?? "")}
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
        {change && <> · {t(change.label)}</>}
      </p>

      {decisions.error && <Alert tone="danger">{decisions.error.message}</Alert>}
      {decisions.isPending && <p className="m-0 text-muted" role="status">{t("common.loading")}</p>}
      {decisions.data && (
        <p className="m-0 text-sm text-muted" role="status">
          {t("reports.count")}: {formatCount(decisions.data.count)}
        </p>
      )}
      {decisions.data?.count === 0 && <p className="m-0 text-muted">{t("reports.noChanges")}</p>}
      {decisions.data && decisions.data.count > 0 && (
        <TableScroll label={t("reports.changesBehind")}>
          <table className="w-full border-collapse text-base">
            <caption className="sr-only">{t("reports.changesBehind")}</caption>
            <thead>
              <tr className="text-sm text-muted">
                <th scope="col" className={CELL}>
                  {t("reports.student")}
                </th>
                <th scope="col" className={CELL}>
                  {t("reports.program")}
                </th>
                <th scope="col" className={CELL}>
                  {t("reports.decision")}
                </th>
                <th scope="col" className={CELL}>
                  {t("reports.term")}
                </th>
                <th scope="col" className={CELL}>
                  {t("reports.reason")}
                </th>
                <th scope="col" className={CELL}>
                  {t("reports.approvedAt")}
                </th>
              </tr>
            </thead>
            <tbody>
              {decisions.data.results.map((row) => (
                <tr key={row.id}>
                  <th scope="row" className={`${CELL} font-normal`}>
                    <Link to={`/students/${row.student}`} className="text-link">
                      {row.name_ar}
                    </Link>
                    <span className="block text-sm text-muted">
                      <Latin>{row.system_no}</Latin>
                    </span>
                  </th>
                  <td className={CELL}>
                    {row.program_name}
                    <span className="block text-sm text-muted">{row.department_name}</span>
                  </td>
                  <td className={CELL}>
                    {row.kind_label}
                    {row.cause && <span className="block text-sm text-muted">{row.cause_label}</span>}
                  </td>
                  <td className={CELL}>
                    {row.term ? <TermName term={row.term} /> : "—"}
                    {row.timing && (
                      <span className="block text-sm text-muted">{row.timing_label}</span>
                    )}
                  </td>
                  <td className={CELL}>
                    {row.reason}
                    {row.reference && (
                      <span className="block text-sm text-muted">
                        {t("reports.reference")}: {row.reference}
                      </span>
                    )}
                  </td>
                  <td className={CELL}>{row.approved_at ? formatDateTime(row.approved_at) : "—"}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </TableScroll>
      )}
      <Pager page={decisions.page} pages={decisions.pages} onPage={decisions.goTo} />
    </>
  );
}
