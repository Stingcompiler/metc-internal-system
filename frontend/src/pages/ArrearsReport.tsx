import { useState } from "react";
import { Link } from "react-router";

import { usePagedList } from "../api/paging";
import { arrearsBehind, useArrears } from "../api/registry";
import type { ArrearsBehind } from "../api/registry";
import { adminStatusKey } from "../api/students";
import type { Enrollment } from "../api/students";
import { formatCount, formatDateTime } from "../design/format";
import { STATUS } from "../design/status";
import { t } from "../i18n";
import { Alert } from "../ui/Alert";
import { Latin } from "../ui/Facts";
import { Money, currencyName } from "../ui/Money";
import { Pager } from "../ui/Pager";
import { SelectField } from "../ui/SelectField";
import { StatusBadge } from "../ui/StatusBadge";
import { TableScroll } from "../ui/TableScroll";
import {
  BehindHeading,
  CARD,
  CELL,
  Opens,
  TermName,
  useDepartments,
  useFilters,
} from "./registryParts";

type Standing = NonNullable<Enrollment["admin_status"]>;

const STANDINGS: Standing[] = [
  "active",
  "frozen",
  "withdrawn",
  "graduated",
  "financially_suspended",
  "transferred",
];

/** A student's standing in words: an active one carries no badge, so it has its own. */
function standingLabel(standing: string): string {
  const key = adminStatusKey(standing as Standing);
  return key ? t(STATUS[key].label) : t("reports.activeStanding");
}

/**
 * Finance's arrears: what students owe today on every charge due, by fee and in each
 * currency apart, narrowed by the student's standing, since nothing is written off.
 * Every count opens the students.
 */
export function ArrearsReport() {
  const departments = useDepartments();
  const [department, setDepartment] = useState("");
  const [standing, setStanding] = useState("");
  const filters: Record<string, string> = {};
  if (department) filters.department = department;
  if (standing) filters.status = standing;
  const report = useArrears(filters);

  const found = report.data;
  const departmentName = departments.data?.find((one) => String(one.id) === department)?.name;

  return (
    <section aria-labelledby="report-arrears" className={CARD}>
      <h2 id="report-arrears" className="m-0 text-lg font-semibold text-heading">
        {t("reports.arrears")}
      </h2>
      <p className="m-0 text-sm text-muted">{t("reports.arrearsIntro")}</p>
      <div className="flex flex-wrap gap-3" data-print="hide">
        <SelectField
          id="report-arrears-department"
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
          id="report-arrears-standing"
          label={t("reports.standing")}
          className="max-w-xs"
          value={standing}
          onChange={(event) => setStanding(event.target.value)}
        >
          <option value="">{t("reports.allStandings")}</option>
          {STANDINGS.map((one) => (
            <option key={one} value={one}>
              {standingLabel(one)}
            </option>
          ))}
        </SelectField>
      </div>
      {found && (
        <p className="m-0 text-sm" aria-label={t("reports.filters")}>
          {t("reports.department")}: {departmentName ?? t("reports.allDepartments")} ·{" "}
          {t("reports.standing")}: {found.status ? standingLabel(found.status) : t("reports.allStandings")} ·{" "}
          {t("reports.extractedAt")}: {formatDateTime(found.extracted_at)}
        </p>
      )}

      {report.error && <Alert tone="danger">{report.error.message}</Alert>}
      {report.isPending && <p className="m-0 text-muted" role="status">{t("common.loading")}</p>}
      {found && found.totals.length === 0 && <p className="m-0 text-muted">{t("reports.noArrears")}</p>}
      {found && found.totals.length > 0 && (
        <TableScroll label={t("reports.arrears")}>
          <table className="w-full border-collapse text-base">
            <caption className="sr-only">{t("reports.arrears")}</caption>
            <thead>
              <tr className="text-sm text-muted">
                <th scope="col" className={CELL}>
                  {t("reports.fee")}
                </th>
                <th scope="col" className={CELL}>
                  {t("reports.holders")}
                </th>
                <th scope="col" className={CELL}>
                  {t("reports.amount")}
                </th>
              </tr>
            </thead>
            <tbody>
              {found.fees.map((row) => (
                <tr key={`${row.fee_type}-${row.currency}`}>
                  <th scope="row" className={`${CELL} font-normal`}>
                    {row.fee_label}
                  </th>
                  <td className={CELL}>
                    <Opens
                      count={row.students}
                      to={arrearsBehind({ ...filters, fee: row.fee_type, currency: row.currency })}
                      label={`${row.fee_label} · ${currencyName(row.currency)}`}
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
                      to={arrearsBehind({ ...filters, currency: row.currency })}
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

const ARREARS_PARAMS = ["department", "status", "fee", "currency"] as const;

/** The students behind one number of the arrears report, the largest debt first. */
export function ArrearsBehindPage() {
  const filters = useFilters(ARREARS_PARAMS);
  const owing = usePagedList<ArrearsBehind>(
    ["reports", "arrears", "students"],
    "/reports/arrears/students/",
    filters,
  );
  const first = owing.data?.results[0];
  const parts: string[] = [];
  if (filters.department && first) parts.push(`${t("reports.department")}: ${first.department_name}`);
  if (filters.status) parts.push(`${t("reports.standing")}: ${standingLabel(filters.status)}`);
  if (filters.fee && first) parts.push(`${t("reports.fee")}: ${first.fee_label}`);
  if (filters.currency) parts.push(`${t("reports.currency")}: ${currencyName(filters.currency)}`);

  return (
    <>
      <BehindHeading title={t("reports.arrearsBehind")} focus={owing.top} />
      {parts.length > 0 && (
        <p className="m-0 text-sm" aria-label={t("reports.filters")}>
          {parts.join(" · ")}
        </p>
      )}

      {owing.error && <Alert tone="danger">{owing.error.message}</Alert>}
      {owing.isPending && <p className="m-0 text-muted" role="status">{t("common.loading")}</p>}
      {owing.data && (
        <p className="m-0 text-sm text-muted" role="status">
          {t("reports.count")}: {formatCount(owing.data.count)}
        </p>
      )}
      {owing.data?.count === 0 && <p className="m-0 text-muted">{t("reports.noArrears")}</p>}
      {owing.data && owing.data.count > 0 && (
        <TableScroll label={t("reports.arrearsBehind")}>
          <table className="w-full border-collapse text-base">
            <caption className="sr-only">{t("reports.arrearsBehind")}</caption>
            <thead>
              <tr className="text-sm text-muted">
                <th scope="col" className={CELL}>
                  {t("reports.student")}
                </th>
                <th scope="col" className={CELL}>
                  {t("reports.owed")}
                </th>
                <th scope="col" className={CELL}>
                  {t("reports.owingSince")}
                </th>
              </tr>
            </thead>
            <tbody>
              {owing.data.results.map((row) => {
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
                      <Money amount={row.owed} currency={row.currency} />
                    </td>
                    <td className={CELL}>
                      <TermName term={row.since} />
                    </td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </TableScroll>
      )}
      <Pager page={owing.page} pages={owing.pages} onPage={owing.goTo} />
    </>
  );
}
