import { useState } from "react";
import { Link } from "react-router";

import { usePagedList } from "../api/paging";
import { creditsBehind, useCredits } from "../api/registry";
import type { CreditBehind } from "../api/registry";
import { adminStatusKey } from "../api/students";
import { formatCount, formatDate, formatDateTime } from "../design/format";
import { t } from "../i18n";
import { Alert } from "../ui/Alert";
import { Latin } from "../ui/Facts";
import { Money, currencyName } from "../ui/Money";
import { Pager } from "../ui/Pager";
import { SelectField } from "../ui/SelectField";
import { StatusBadge } from "../ui/StatusBadge";
import { TableScroll } from "../ui/TableScroll";
import { BehindHeading, CARD, CELL, Opens, useDepartments, useFilters } from "./registryParts";

/**
 * Finance's student credit: what the college owes students today, paid money no charge
 * holds, by the student's standing and in each currency apart, so the credit of who left
 * stays in sight. Every count opens the students.
 */
export function CreditsReport() {
  const departments = useDepartments();
  const [department, setDepartment] = useState("");
  const filters: Record<string, string> = {};
  if (department) filters.department = department;
  const report = useCredits(filters);

  const found = report.data;
  const departmentName = departments.data?.find((one) => String(one.id) === department)?.name;
  const base: Record<string, string> = department ? { department } : {};

  return (
    <section aria-labelledby="report-credits" className={CARD}>
      <h2 id="report-credits" className="m-0 text-lg font-semibold text-heading">
        {t("reports.credits")}
      </h2>
      <p className="m-0 text-sm text-muted">{t("reports.creditsIntro")}</p>
      <div className="flex flex-wrap gap-3" data-print="hide">
        <SelectField
          id="report-credits-department"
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
      {found && (
        <p className="m-0 text-sm" aria-label={t("reports.filters")}>
          {t("reports.department")}: {departmentName ?? t("reports.allDepartments")} ·{" "}
          {t("reports.extractedAt")}: {formatDateTime(found.extracted_at)}
        </p>
      )}

      {report.error && <Alert tone="danger">{report.error.message}</Alert>}
      {report.isPending && <p className="m-0 text-muted" role="status">{t("common.loading")}</p>}
      {found && found.totals.length === 0 && <p className="m-0 text-muted">{t("reports.noCredits")}</p>}
      {found && found.totals.length > 0 && (
        <TableScroll label={t("reports.credits")}>
          <table className="w-full border-collapse text-base">
            <caption className="sr-only">{t("reports.credits")}</caption>
            <thead>
              <tr className="text-sm text-muted">
                <th scope="col" className={CELL}>
                  {t("reports.standing")}
                </th>
                <th scope="col" className={CELL}>
                  {t("reports.holders")}
                </th>
                <th scope="col" className={CELL}>
                  {t("reports.held")}
                </th>
              </tr>
            </thead>
            <tbody>
              {found.rows.map((row) => (
                <tr key={`${row.admin_status}-${row.currency}`}>
                  <th scope="row" className={`${CELL} font-normal`}>
                    {row.admin_status_label}
                  </th>
                  <td className={CELL}>
                    <Opens
                      count={row.students}
                      to={creditsBehind({ ...base, status: row.admin_status, currency: row.currency })}
                      label={`${row.admin_status_label} · ${currencyName(row.currency)}`}
                    />
                  </td>
                  <td className={CELL}>
                    <Money amount={row.amount} currency={row.currency} />
                  </td>
                </tr>
              ))}
            </tbody>
            <tfoot>
              {found.totals.map((row) => (
                <tr key={row.currency} className="font-semibold">
                  <th scope="row" className={CELL}>
                    {t("reports.total")} · {currencyName(row.currency)}
                  </th>
                  <td className={CELL}>
                    <Opens
                      count={row.students}
                      to={creditsBehind({ ...base, currency: row.currency })}
                      label={`${t("reports.total")} · ${currencyName(row.currency)}`}
                    />
                  </td>
                  <td className={CELL}>
                    <Money amount={row.amount} currency={row.currency} />
                  </td>
                </tr>
              ))}
            </tfoot>
          </table>
        </TableScroll>
      )}
    </section>
  );
}

const CREDIT_PARAMS = ["department", "status", "currency"] as const;

/** The students behind one number of the credit report, the largest credit first. */
export function CreditsBehindPage() {
  const filters = useFilters(CREDIT_PARAMS);
  const holders = usePagedList<CreditBehind>(
    ["reports", "credits", "students"],
    "/reports/credits/students/",
    filters,
  );
  const first = holders.data?.results[0];
  const parts: string[] = [];
  if (filters.department && first) parts.push(`${t("reports.department")}: ${first.department_name}`);
  if (filters.status && first) parts.push(`${t("reports.standing")}: ${first.admin_status_label}`);
  if (filters.currency) parts.push(`${t("reports.currency")}: ${currencyName(filters.currency)}`);

  return (
    <>
      <BehindHeading title={t("reports.creditsBehind")} focus={holders.top} />
      {parts.length > 0 && (
        <p className="m-0 text-sm" aria-label={t("reports.filters")}>
          {parts.join(" · ")}
        </p>
      )}

      {holders.error && <Alert tone="danger">{holders.error.message}</Alert>}
      {holders.isPending && <p className="m-0 text-muted" role="status">{t("common.loading")}</p>}
      {holders.data && (
        <p className="m-0 text-sm text-muted" role="status">
          {t("reports.count")}: {formatCount(holders.data.count)}
        </p>
      )}
      {holders.data?.count === 0 && <p className="m-0 text-muted">{t("reports.noCredits")}</p>}
      {holders.data && holders.data.count > 0 && (
        <TableScroll label={t("reports.creditsBehind")}>
          <table className="w-full border-collapse text-base">
            <caption className="sr-only">{t("reports.creditsBehind")}</caption>
            <thead>
              <tr className="text-sm text-muted">
                <th scope="col" className={CELL}>
                  {t("reports.student")}
                </th>
                <th scope="col" className={CELL}>
                  {t("reports.held")}
                </th>
                <th scope="col" className={CELL}>
                  {t("reports.lastMoved")}
                </th>
              </tr>
            </thead>
            <tbody>
              {holders.data.results.map((row) => {
                const admin = adminStatusKey(row.admin_status);
                return (
                  <tr key={row.enrollment}>
                    <th scope="row" className={`${CELL} font-normal`}>
                      <Link to={`/students/${row.student}`} className="text-link">
                        {row.name_ar}
                      </Link>
                      <span className="block text-sm text-muted">
                        <Latin>{row.system_no}</Latin> · {row.program_name}
                      </span>
                      {admin && <StatusBadge status={admin} />}
                    </th>
                    <td className={CELL}>
                      <Money amount={row.held} currency={row.currency} />
                    </td>
                    <td className={CELL}>{formatDate(row.last_moved_at)}</td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </TableScroll>
      )}
      <Pager page={holders.page} pages={holders.pages} onPage={holders.goTo} />
    </>
  );
}
