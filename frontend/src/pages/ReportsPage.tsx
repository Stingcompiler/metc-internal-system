import { useQuery } from "@tanstack/react-query";
import { useState } from "react";
import { Link } from "react-router";

import { trackedList, useCertificateKinds, useCertificateTracking } from "../api/certificates";
import { api } from "../api/client";
import type { Schemas } from "../api/client";
import { formatCount, formatDateTime } from "../design/format";
import { t } from "../i18n";
import { useAccount } from "../session/SessionProvider";
import { usePermissions } from "../session/useMe";
import { Alert } from "../ui/Alert";
import { Button } from "../ui/Button";
import { SelectField } from "../ui/SelectField";

const CARD = "grid gap-3 rounded-control border border-line bg-surface p-4";
const CELL = "border-b border-line px-2 py-2 text-start";

/**
 * Where the certificate requests stand, as far as this office reads them: how many in each
 * status, who each waits on and since when the oldest. Every number opens its requests.
 */
function CertificateTrackingReport() {
  const me = useAccount();
  const kinds = useCertificateKinds();
  const departments = useQuery({
    queryKey: ["departments", me.id],
    queryFn: () => api<Schemas["Department"][]>("/college/departments/"),
  });
  const [kind, setKind] = useState("");
  const [department, setDepartment] = useState("");
  const filters: Record<string, string> = {};
  if (kind) filters.kind = kind;
  if (department) filters.department = department;
  const report = useCertificateTracking(filters);

  const kindName = kinds.data?.find((one) => String(one.id) === kind)?.name;
  const departmentName = departments.data?.find((one) => String(one.id) === department)?.name;
  const rows = report.data?.statuses ?? [];
  const total = rows.reduce((sum, row) => sum + row.count, 0);

  return (
    <section aria-labelledby="report-certificates" className={CARD}>
      <h2 id="report-certificates" className="m-0 text-lg font-semibold text-heading">
        {t("reports.certificates")}
      </h2>
      <p className="m-0 text-sm text-muted">{t("reports.certificatesIntro")}</p>
      <div className="flex flex-wrap gap-3" data-print="hide">
        <SelectField
          id="report-certificates-kind"
          label={t("certificates.kind")}
          className="max-w-xs"
          value={kind}
          onChange={(event) => setKind(event.target.value)}
        >
          <option value="">{t("reports.allKinds")}</option>
          {kinds.data?.map((one) => (
            <option key={one.id} value={one.id}>
              {one.name}
            </option>
          ))}
        </SelectField>
        <SelectField
          id="report-certificates-department"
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
      <p className="m-0 text-sm" aria-label={t("reports.filters")}>
        {t("certificates.kind")}: {kindName ?? t("reports.allKinds")} · {t("reports.department")}:{" "}
        {departmentName ?? t("reports.allDepartments")}
        {report.data && (
          <>
            {" "}
            · {t("reports.extractedAt")}: {formatDateTime(report.data.extracted_at)}
          </>
        )}
      </p>

      {report.error && <Alert tone="danger">{report.error.message}</Alert>}
      {report.isPending && <p className="m-0 text-muted">{t("common.loading")}</p>}
      {report.data && (
        <div className="overflow-x-auto">
          <table className="w-full border-collapse text-base">
            <caption className="sr-only">{t("reports.certificates")}</caption>
            <thead>
              <tr className="text-sm text-muted">
                <th scope="col" className={CELL}>
                  {t("reports.status")}
                </th>
                <th scope="col" className={CELL}>
                  {t("reports.waitsOn")}
                </th>
                <th scope="col" className={CELL}>
                  {t("reports.count")}
                </th>
                <th scope="col" className={CELL}>
                  {t("reports.oldestSince")}
                </th>
              </tr>
            </thead>
            <tbody>
              {rows.map((row) => (
                <tr key={row.status}>
                  <th scope="row" className={`${CELL} font-normal`}>
                    {row.status_label}
                  </th>
                  <td className={CELL}>{row.waits_on_label || "—"}</td>
                  <td className={CELL}>
                    {row.count > 0 ? (
                      <Link
                        to={trackedList(row.status, filters)}
                        className="text-link"
                        aria-label={`${row.status_label}: ${formatCount(row.count)}`}
                      >
                        {formatCount(row.count)}
                      </Link>
                    ) : (
                      formatCount(0)
                    )}
                  </td>
                  <td className={CELL}>
                    {row.waits_on && row.oldest_since ? formatDateTime(row.oldest_since) : "—"}
                  </td>
                </tr>
              ))}
            </tbody>
            <tfoot>
              <tr className="font-semibold">
                <th scope="row" className={CELL}>
                  {t("reports.total")}
                </th>
                <td className={CELL} />
                <td className={CELL}>{formatCount(total)}</td>
                <td className={CELL} />
              </tr>
            </tfoot>
          </table>
        </div>
      )}
    </section>
  );
}

/** Each office's reports, printed with their filters and when they were taken. */
export function ReportsPage() {
  const { can } = usePermissions();
  const decides = can("certificates.decide");

  return (
    <>
      <div className="flex flex-wrap items-center justify-between gap-3">
        <h1 className="m-0 text-xl font-bold text-heading">{t("reports.title")}</h1>
        <Button variant="secondary" onClick={() => window.print()}>
          {t("reports.print")}
        </Button>
      </div>
      <p className="m-0 text-muted">{t("reports.intro")}</p>
      {decides && (
        <Link
          to={trackedList("academic_review", {})}
          className="text-base text-link"
          data-print="hide"
        >
          {t("reports.awaitingMyDecision")}
        </Link>
      )}
      <CertificateTrackingReport />
    </>
  );
}
