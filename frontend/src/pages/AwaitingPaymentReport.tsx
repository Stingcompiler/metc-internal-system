import { useState } from "react";
import { Link } from "react-router";

import { usePagedList } from "../api/paging";
import type { AwaitingPayment } from "../api/registry";
import { formatCount, formatDate, formatDateTime } from "../design/format";
import { t } from "../i18n";
import { Alert } from "../ui/Alert";
import { Latin } from "../ui/Facts";
import { Money } from "../ui/Money";
import { Pager } from "../ui/Pager";
import { SelectField } from "../ui/SelectField";
import { StatusBadge } from "../ui/StatusBadge";
import { TableScroll } from "../ui/TableScroll";
import { CARD, CELL, TermName, useDepartments } from "./registryParts";

const KINDS = [
  { value: "freeze", label: "reports.freezes" },
  { value: "withdrawal", label: "reports.withdrawals" },
] as const;

/**
 * The registry's freeze and withdrawal requests that wait for their payment, the longest
 * waiting first: who asked, when, and the permit each waits on, until when it can be paid.
 */
export function AwaitingPaymentReport() {
  const departments = useDepartments();
  const [kind, setKind] = useState("");
  const [department, setDepartment] = useState("");
  const filters: Record<string, string> = {};
  if (kind) filters.kind = kind;
  if (department) filters.department = department;
  const requests = usePagedList<AwaitingPayment>(
    ["reports", "awaiting-payment"],
    "/reports/awaiting-payment/",
    filters,
  );
  const departmentName = departments.data?.find((one) => String(one.id) === department)?.name;
  const kindName = KINDS.find((one) => one.value === kind);

  return (
    <section aria-labelledby="report-awaiting" className={CARD}>
      <h2
        id="report-awaiting"
        ref={requests.top}
        tabIndex={-1}
        className="m-0 text-lg font-semibold text-heading"
      >
        {t("reports.awaiting")}
      </h2>
      <p className="m-0 text-sm text-muted">{t("reports.awaitingIntro")}</p>
      <div className="flex flex-wrap gap-3" data-print="hide">
        <SelectField
          id="report-awaiting-kind"
          label={t("reports.request")}
          className="max-w-xs"
          value={kind}
          onChange={(event) => setKind(event.target.value)}
        >
          <option value="">{t("reports.allRequests")}</option>
          {KINDS.map((one) => (
            <option key={one.value} value={one.value}>
              {t(one.label)}
            </option>
          ))}
        </SelectField>
        <SelectField
          id="report-awaiting-department"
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
      {requests.data && (
        <p className="m-0 text-sm" aria-label={t("reports.filters")}>
          {t("reports.request")}: {kindName ? t(kindName.label) : t("reports.allRequests")} ·{" "}
          {t("reports.department")}: {departmentName ?? t("reports.allDepartments")} ·{" "}
          {t("reports.count")}: {formatCount(requests.data.count)}
        </p>
      )}

      {requests.error && <Alert tone="danger">{requests.error.message}</Alert>}
      {requests.isPending && <p className="m-0 text-muted" role="status">{t("common.loading")}</p>}
      {requests.data?.count === 0 && <p className="m-0 text-muted">{t("reports.noAwaiting")}</p>}
      {requests.data && requests.data.count > 0 && (
        <TableScroll label={t("reports.awaiting")}>
          <table className="w-full border-collapse text-base">
            <caption className="sr-only">{t("reports.awaiting")}</caption>
            <thead>
              <tr className="text-sm text-muted">
                <th scope="col" className={CELL}>
                  {t("reports.student")}
                </th>
                <th scope="col" className={CELL}>
                  {t("reports.request")}
                </th>
                <th scope="col" className={CELL}>
                  {t("reports.reason")}
                </th>
                <th scope="col" className={CELL}>
                  {t("reports.requestedAt")}
                </th>
                <th scope="col" className={CELL}>
                  {t("reports.permit")}
                </th>
              </tr>
            </thead>
            <tbody>
              {requests.data.results.map((row) => (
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
                    {row.kind_label}
                    <span className="block text-sm text-muted">
                      {row.term && <TermName term={row.term} />} · {row.timing_label}
                    </span>
                  </td>
                  <td className={CELL}>{row.reason}</td>
                  <td className={CELL}>
                    {formatDateTime(row.requested_at)}
                    <span className="block text-sm text-muted">
                      {t("reports.requestedBy")}: {row.requested_by_name}
                    </span>
                  </td>
                  <td className={CELL}>
                    {row.permit ? (
                      <>
                        <Link to={`/permits/${row.permit.id}`} className="text-link">
                          <Latin>{row.permit.number}</Latin>
                        </Link>
                        <span className="block">
                          <Money amount={row.permit.total} currency={row.permit.currency} />
                        </span>
                        <span className="block text-sm text-muted">
                          {t("permit.expiresOn")}: {formatDate(row.permit.expires_on)}
                        </span>
                        <StatusBadge
                          status={row.permit.expired ? "permit.expired" : "permit.issued"}
                        />
                      </>
                    ) : (
                      "—"
                    )}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </TableScroll>
      )}
      <Pager page={requests.page} pages={requests.pages} onPage={requests.goTo} />
    </section>
  );
}
