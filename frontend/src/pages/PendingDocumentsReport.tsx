import { useState } from "react";
import { Link } from "react-router";

import { usePagedList } from "../api/paging";
import type { PendingDocuments } from "../api/registry";
import { adminStatusKey } from "../api/students";
import { formatCount, formatDate } from "../design/format";
import { t } from "../i18n";
import { Alert } from "../ui/Alert";
import { Latin } from "../ui/Facts";
import { Pager } from "../ui/Pager";
import { SelectField } from "../ui/SelectField";
import { StatusBadge } from "../ui/StatusBadge";
import { TableScroll } from "../ui/TableScroll";
import { CARD, CELL, useDepartments } from "./registryParts";

/**
 * The registry's files still awaiting an admission document, the longest admitted first:
 * the paper awaited, and what became of the student since. No permit is issued meanwhile.
 */
export function PendingDocumentsReport() {
  const departments = useDepartments();
  const [department, setDepartment] = useState("");
  const filters: Record<string, string> = {};
  if (department) filters.department = department;
  const files = usePagedList<PendingDocuments>(
    ["reports", "pending-documents"],
    "/reports/pending-documents/",
    filters,
  );
  const departmentName = departments.data?.find((one) => String(one.id) === department)?.name;

  return (
    <section aria-labelledby="report-pending-documents" className={CARD}>
      <h2
        id="report-pending-documents"
        ref={files.top}
        tabIndex={-1}
        className="m-0 text-lg font-semibold text-heading"
      >
        {t("reports.pendingDocuments")}
      </h2>
      <p className="m-0 text-sm text-muted">{t("reports.pendingDocumentsIntro")}</p>
      <div className="flex flex-wrap gap-3" data-print="hide">
        <SelectField
          id="report-pending-documents-department"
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
      {files.data && (
        <p className="m-0 text-sm" aria-label={t("reports.filters")}>
          {t("reports.department")}: {departmentName ?? t("reports.allDepartments")} ·{" "}
          {t("reports.count")}: {formatCount(files.data.count)}
        </p>
      )}

      {files.error && <Alert tone="danger">{files.error.message}</Alert>}
      {files.isPending && <p className="m-0 text-muted" role="status">{t("common.loading")}</p>}
      {files.data?.count === 0 && <p className="m-0 text-muted">{t("reports.noPendingDocuments")}</p>}
      {files.data && files.data.count > 0 && (
        <TableScroll label={t("reports.pendingDocuments")}>
          <table className="w-full border-collapse text-base">
            <caption className="sr-only">{t("reports.pendingDocuments")}</caption>
            <thead>
              <tr className="text-sm text-muted">
                <th scope="col" className={CELL}>
                  {t("reports.student")}
                </th>
                <th scope="col" className={CELL}>
                  {t("reports.missingDocument")}
                </th>
                <th scope="col" className={CELL}>
                  {t("reports.admittedOn")}
                </th>
              </tr>
            </thead>
            <tbody>
              {files.data.results.map((row) => {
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
                    <td className={CELL}>{row.docs_note}</td>
                    <td className={CELL}>
                      {formatDate(row.created_at)}
                      <span className="block text-sm text-muted">
                        <Latin>{row.admission_year_name}</Latin> · {row.admission_path_label}
                      </span>
                    </td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </TableScroll>
      )}
      <Pager page={files.page} pages={files.pages} onPage={files.goTo} />
    </section>
  );
}
