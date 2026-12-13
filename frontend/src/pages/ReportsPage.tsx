import { useQuery } from "@tanstack/react-query";
import { Fragment, useState } from "react";
import type { ReactNode } from "react";
import { Link, useParams } from "react-router";

import {
  CERTIFICATE_STATE,
  DECISION_OUTCOMES,
  decidedList,
  trackedList,
  useAcademicDecisions,
  useCertificateKinds,
  useCertificateTracking,
} from "../api/certificates";
import type { CertificateStatus, DecisionOutcome } from "../api/certificates";
import { api } from "../api/client";
import type { Schemas } from "../api/client";
import {
  DELEGATION_STATE,
  delegationDiscountsPath,
  useDelegationDiscounts,
  useDelegationUse,
} from "../api/discounts";
import type { DelegationUse } from "../api/discounts";
import { formatCount, formatDate, formatDateTime, formatPercent } from "../design/format";
import { t } from "../i18n";
import type { MessageKey } from "../i18n";
import { useAccount } from "../session/SessionProvider";
import { usePermissions } from "../session/useMe";
import { Alert } from "../ui/Alert";
import { Button } from "../ui/Button";
import { CheckField } from "../ui/CheckField";
import { Field } from "../ui/Field";
import { Money } from "../ui/Money";
import { SelectField } from "../ui/SelectField";
import { StatusBadge } from "../ui/StatusBadge";
import { TableScroll } from "../ui/TableScroll";
import { AwaitingPaymentReport } from "./AwaitingPaymentReport";
import { ClearanceReport } from "./ClearanceReport";
import { InstalmentsReport } from "./InstalmentsReport";
import { TransfersReport } from "./TransfersReport";
import { CollectionComparison } from "./CollectionComparison";
import { CollectionReport } from "./CollectionReport";
import { CreditsReport } from "./CreditsReport";
import { CashCountsReport } from "./CashCountsReport";
import { ArrearsReport } from "./ArrearsReport";
import { BudgetReport } from "./BudgetReport";
import { GraduatesReport } from "./GraduatesReport";
import { MovesReport } from "./MovesReport";
import { PendingDocumentsReport } from "./PendingDocumentsReport";
import { PermitsReport } from "./PermitsReport";
import { StatusChangesReport } from "./StatusChangesReport";
import { StudentCountsReport } from "./StudentCountsReport";
import { UnsettledReceiptsReport } from "./UnsettledReceiptsReport";

const CARD = "grid gap-3 card";
const CELL = "border-b border-line px-2 py-2 text-start";

/**
 * Where the certificate requests stand, as far as this office reads them: how many in each
 * status, who each waits on and since when the oldest. Every number opens its requests.
 */
function useDepartments() {
  const me = useAccount();
  return useQuery({
    queryKey: ["departments", me.id],
    queryFn: () => api<Schemas["Department"][]>("/college/departments/"),
  });
}

/** The kind and department a certificate report is narrowed to, chosen on screen only. */
function KindAndDepartment({
  id,
  kind,
  department,
  onKind,
  onDepartment,
}: {
  id: string;
  kind: string;
  department: string;
  onKind: (kind: string) => void;
  onDepartment: (department: string) => void;
}) {
  const kinds = useCertificateKinds();
  const departments = useDepartments();
  return (
    <>
      <SelectField
        id={`${id}-kind`}
        label={t("certificates.kind")}
        className="max-w-xs"
        value={kind}
        onChange={(event) => onKind(event.target.value)}
      >
        <option value="">{t("reports.allKinds")}</option>
        {kinds.data?.map((one) => (
          <option key={one.id} value={one.id}>
            {one.name}
          </option>
        ))}
      </SelectField>
      <SelectField
        id={`${id}-department`}
        label={t("reports.department")}
        className="max-w-xs"
        value={department}
        onChange={(event) => onDepartment(event.target.value)}
      >
        <option value="">{t("reports.allDepartments")}</option>
        {departments.data?.map((one) => (
          <option key={one.id} value={one.id}>
            {one.name}
          </option>
        ))}
      </SelectField>
    </>
  );
}

/** What a printed report was narrowed to, named, and when it was taken. */
function FilterLine({
  kind,
  department,
  days,
  extractedAt,
}: {
  kind: string;
  department: string;
  days?: string;
  extractedAt?: string;
}) {
  const kinds = useCertificateKinds();
  const departments = useDepartments();
  const kindName = kinds.data?.find((one) => String(one.id) === kind)?.name;
  const departmentName = departments.data?.find((one) => String(one.id) === department)?.name;
  return (
    <p className="m-0 text-sm" aria-label={t("reports.filters")}>
      {t("certificates.kind")}: {kindName ?? t("reports.allKinds")} · {t("reports.department")}:{" "}
      {departmentName ?? t("reports.allDepartments")}
      {days && <> · {days}</>}
      {extractedAt && (
        <>
          {" "}
          · {t("reports.extractedAt")}: {formatDateTime(extractedAt)}
        </>
      )}
    </p>
  );
}

function CertificateTrackingReport() {
  const [kind, setKind] = useState("");
  const [department, setDepartment] = useState("");
  const filters: Record<string, string> = {};
  if (kind) filters.kind = kind;
  if (department) filters.department = department;
  const report = useCertificateTracking(filters);

  const rows = report.data?.statuses ?? [];
  const total = rows.reduce((sum, row) => sum + row.count, 0);

  return (
    <section aria-labelledby="report-certificates" className={CARD}>
      <h2 id="report-certificates" className="m-0 text-lg font-semibold text-heading">
        {t("reports.certificates")}
      </h2>
      <p className="m-0 text-sm text-muted">{t("reports.certificatesIntro")}</p>
      <div className="flex flex-wrap gap-3" data-print="hide">
        <KindAndDepartment
          id="report-certificates"
          kind={kind}
          department={department}
          onKind={setKind}
          onDepartment={setDepartment}
        />
      </div>
      <FilterLine kind={kind} department={department} extractedAt={report.data?.extracted_at} />

      {report.error && <Alert tone="danger">{report.error.message}</Alert>}
      {report.isPending && <p className="m-0 text-muted" role="status">{t("common.loading")}</p>}
      {report.data && (
        <TableScroll label={t("reports.certificates")}>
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
        </TableScroll>
      )}
    </section>
  );
}

const OUTCOME_LABEL: Record<DecisionOutcome, "certificates.outcome.eligible" | "certificates.outcome.incomplete" | "certificates.outcome.ineligible"> = {
  eligible: "certificates.outcome.eligible",
  incomplete: "certificates.outcome.incomplete",
  ineligible: "certificates.outcome.ineligible",
};

/** A count that opens the requests it counts, or a plain zero. */
function Opens({ count, to, label }: { count: number; to: string; label: string }) {
  if (count === 0) {
    return <>{formatCount(0)}</>;
  }
  return (
    <Link to={to} className="text-link" aria-label={`${label}: ${formatCount(count)}`}>
      {formatCount(count)}
    </Link>
  );
}

/**
 * Academic affairs' decisions on the requests this office reads: by kind and department,
 * each count opening its requests, then every return with what was asked for and when.
 */
function AcademicDecisionsReport() {
  const [kind, setKind] = useState("");
  const [department, setDepartment] = useState("");
  const [from, setFrom] = useState("");
  const [to, setTo] = useState("");
  const filters: Record<string, string> = {};
  if (kind) filters.kind = kind;
  if (department) filters.department = department;
  if (from) filters.from = from;
  if (to) filters.to = to;
  const report = useAcademicDecisions(filters);

  const rows = report.data?.counts ?? [];
  const returns = report.data?.returns ?? [];
  const totals = Object.fromEntries(
    DECISION_OUTCOMES.map((outcome) => [outcome, rows.reduce((sum, row) => sum + row[outcome], 0)]),
  ) as Record<DecisionOutcome, number>;
  const days =
    from || to
      ? `${t("reports.days")}: ${from ? formatDate(from) : "…"} – ${to ? formatDate(to) : "…"}`
      : `${t("reports.days")}: ${t("reports.allDays")}`;

  return (
    <section aria-labelledby="report-decisions" className={CARD}>
      <h2 id="report-decisions" className="m-0 text-lg font-semibold text-heading">
        {t("reports.decisions")}
      </h2>
      <p className="m-0 text-sm text-muted">{t("reports.decisionsIntro")}</p>
      <div className="flex flex-wrap gap-3" data-print="hide">
        <KindAndDepartment
          id="report-decisions"
          kind={kind}
          department={department}
          onKind={setKind}
          onDepartment={setDepartment}
        />
        <Field
          id="report-decisions-from"
          type="date"
          label={t("reports.from")}
          className="max-w-xs"
          value={from}
          onChange={(event) => setFrom(event.target.value)}
        />
        <Field
          id="report-decisions-to"
          type="date"
          label={t("reports.to")}
          className="max-w-xs"
          value={to}
          onChange={(event) => setTo(event.target.value)}
        />
      </div>
      <FilterLine
        kind={kind}
        department={department}
        days={days}
        extractedAt={report.data?.extracted_at}
      />

      {report.error && <Alert tone="danger">{report.error.message}</Alert>}
      {report.isPending && <p className="m-0 text-muted" role="status">{t("common.loading")}</p>}
      {report.data && rows.length === 0 && (
        <p className="m-0 text-muted">{t("reports.noDecisions")}</p>
      )}
      {rows.length > 0 && (
        <TableScroll label={t("reports.decisions")}>
          <table className="w-full border-collapse text-base">
            <caption className="sr-only">{t("reports.decisions")}</caption>
            <thead>
              <tr className="text-sm text-muted">
                <th scope="col" className={CELL}>
                  {t("certificates.kind")}
                </th>
                <th scope="col" className={CELL}>
                  {t("reports.department")}
                </th>
                {DECISION_OUTCOMES.map((outcome) => (
                  <th key={outcome} scope="col" className={CELL}>
                    {t(OUTCOME_LABEL[outcome])}
                  </th>
                ))}
              </tr>
            </thead>
            <tbody>
              {rows.map((row) => {
                const name = `${row.kind_name} · ${row.department_name}`;
                return (
                  <tr key={`${row.kind}-${row.department}`}>
                    <th scope="row" className={`${CELL} font-normal`}>
                      {row.kind_name}
                    </th>
                    <td className={CELL}>{row.department_name}</td>
                    {DECISION_OUTCOMES.map((outcome) => (
                      <td key={outcome} className={CELL}>
                        <Opens
                          count={row[outcome]}
                          label={`${name} · ${t(OUTCOME_LABEL[outcome])}`}
                          to={decidedList(outcome, {
                            kind: String(row.kind),
                            department: String(row.department),
                            from,
                            to,
                          })}
                        />
                      </td>
                    ))}
                  </tr>
                );
              })}
            </tbody>
            <tfoot>
              <tr className="font-semibold">
                <th scope="row" className={CELL}>
                  {t("reports.total")}
                </th>
                <td className={CELL} />
                {DECISION_OUTCOMES.map((outcome) => (
                  <td key={outcome} className={CELL}>
                    <Opens
                      count={totals[outcome]}
                      label={`${t("reports.total")} · ${t(OUTCOME_LABEL[outcome])}`}
                      to={decidedList(outcome, { kind, department, from, to })}
                    />
                  </td>
                ))}
              </tr>
            </tfoot>
          </table>
        </TableScroll>
      )}

      {report.data && (
        <>
          <h3 id="report-returns" className="m-0 text-base font-semibold text-heading">
            {t("reports.returns")}
          </h3>
          {returns.length === 0 && <p className="m-0 text-muted">{t("reports.noReturns")}</p>}
          {report.data.returns_total > returns.length && (
            <p className="m-0 text-sm text-muted">
              {t("reports.returnsShown")} {formatCount(returns.length)} {t("reports.returnsOf")}{" "}
              {formatCount(report.data.returns_total)}
            </p>
          )}
          {returns.length > 0 && (
            <ul className="m-0 grid list-none gap-2 p-0" aria-labelledby="report-returns">
              {returns.map((one, index) => (
                <li key={`${one.request}-${index}`} className="grid gap-1 border-t border-line pt-2">
                  <div className="flex flex-wrap items-center justify-between gap-2">
                    <Link to={`/certificates/${one.request}`} className="text-link">
                      {t("certificates.one")} {formatCount(one.number)} · {one.name_ar}
                    </Link>
                    <StatusBadge status={CERTIFICATE_STATE[one.status as CertificateStatus]} />
                  </div>
                  <span className="text-sm text-muted">
                    {one.kind_name} · {one.department_name} · {formatDateTime(one.at)}
                  </span>
                  <span className="text-base">{one.reason}</span>
                </li>
              ))}
            </ul>
          )}
        </>
      )}
    </section>
  );
}

/** A delegation's days, its first and last. */
function period(delegation: DelegationUse) {
  return `${formatDate(delegation.valid_from)} – ${formatDate(delegation.valid_to)}`;
}

/**
 * Academic affairs' delegations to reduce tuition, as far as this user sees them: each
 * ceiling, period and reference, and what was reduced under it. Each count opens its
 * reductions.
 */
function DelegationsReport() {
  const [inForceOnly, setInForceOnly] = useState(false);
  const report = useDelegationUse(inForceOnly);
  const rows = report.data?.delegations ?? [];

  return (
    <section aria-labelledby="report-delegations" className={CARD}>
      <h2 id="report-delegations" className="m-0 text-lg font-semibold text-heading">
        {t("reports.delegations")}
      </h2>
      <p className="m-0 text-sm text-muted">{t("reports.delegationsIntro")}</p>
      <div data-print="hide">
        <CheckField
          id="report-delegations-in-force"
          label={t("reports.inForceOnly")}
          checked={inForceOnly}
          onChange={(event) => setInForceOnly(event.target.checked)}
        />
      </div>
      <p className="m-0 text-sm" aria-label={t("reports.filters")}>
        {inForceOnly ? t("reports.inForceOnly") : t("reports.allDelegations")}
        {report.data && (
          <>
            {" "}
            · {t("reports.extractedAt")}: {formatDateTime(report.data.extracted_at)}
          </>
        )}
      </p>

      {report.error && <Alert tone="danger">{report.error.message}</Alert>}
      {report.isPending && <p className="m-0 text-muted" role="status">{t("common.loading")}</p>}
      {report.data && rows.length === 0 && (
        <p className="m-0 text-muted">{t("reports.noDelegations")}</p>
      )}
      {rows.length > 0 && (
        <TableScroll label={t("reports.delegations")}>
          <table className="w-full border-collapse text-base">
            <caption className="sr-only">{t("reports.delegations")}</caption>
            <thead>
              <tr className="text-sm text-muted">
                <th scope="col" className={CELL}>
                  {t("reports.registrar")}
                </th>
                <th scope="col" className={CELL}>
                  {t("reports.ceiling")}
                </th>
                <th scope="col" className={CELL}>
                  {t("reports.period")}
                </th>
                <th scope="col" className={CELL}>
                  {t("reports.reference")}
                </th>
                <th scope="col" className={CELL}>
                  {t("reports.status")}
                </th>
                <th scope="col" className={CELL}>
                  {t("reports.discountCount")}
                </th>
                <th scope="col" className={CELL}>
                  {t("reports.discountSum")}
                </th>
                <th scope="col" className={CELL}>
                  {t("reports.highestPercent")}
                </th>
              </tr>
            </thead>
            <tbody>
              {rows.map((row) => (
                <tr key={row.delegation}>
                  <th scope="row" className={`${CELL} font-normal`}>
                    {row.registrar_name}
                  </th>
                  <td className={CELL}>{formatPercent(row.max_percent)}</td>
                  <td className={`${CELL} whitespace-nowrap`}>{period(row)}</td>
                  <td className={CELL}>
                    {row.reference}
                    <span className="block text-sm text-muted">
                      {t("reports.grantedBy")}: {row.granted_by_name}
                    </span>
                  </td>
                  <td className={CELL}>
                    <StatusBadge status={DELEGATION_STATE[row.state]} />
                    {row.revoked_at && (
                      <span className="block text-sm text-muted">
                        {t("reports.revoked")} {formatDate(row.revoked_at)}: {row.revoke_reason}
                      </span>
                    )}
                  </td>
                  <td className={CELL}>
                    <Opens
                      count={row.used_count}
                      label={`${row.registrar_name} · ${t("reports.discountCount")}`}
                      to={delegationDiscountsPath(row.delegation)}
                    />
                  </td>
                  <td className={CELL}>
                    {row.used.map((sum) => (
                      <span key={sum.currency} className="block">
                        <Money amount={sum.amount} currency={sum.currency} />
                      </span>
                    ))}
                  </td>
                  <td className={CELL}>
                    {row.highest_percent ? formatPercent(row.highest_percent) : ""}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </TableScroll>
      )}
    </section>
  );
}

/** The reductions made under one delegation, the latest first, printed like a report. */
export function DelegationDiscountsPage() {
  const id = Number(useParams().id);
  const { can } = usePermissions();
  const delegation = useDelegationUse(false).data?.delegations.find(
    (one) => one.delegation === id,
  );
  const discounts = useDelegationDiscounts(id);
  const rows = discounts.data ?? [];

  return (
    <>
      <Link to="/reports" className="text-base text-link" data-print="hide">
        {t("reports.backToReports")}
      </Link>
      <div className="flex flex-wrap items-center justify-between gap-3">
        <h1 className="m-0 text-xl font-bold text-heading wide:text-2xl">
          {t("reports.delegationDiscounts")}
          {delegation && <> · {delegation.registrar_name}</>}
        </h1>
        <Button variant="secondary" onClick={() => window.print()}>
          {t("reports.print")}
        </Button>
      </div>
      {delegation && (
        <p className="m-0 text-sm" aria-label={t("reports.filters")}>
          {t("reports.ceiling")}: {formatPercent(delegation.max_percent)} · {t("reports.period")}:{" "}
          {period(delegation)} · {t("reports.reference")}: {delegation.reference}
        </p>
      )}

      {discounts.error && <Alert tone="danger">{discounts.error.message}</Alert>}
      {discounts.isPending && <p className="m-0 text-muted" role="status">{t("common.loading")}</p>}
      {discounts.data && rows.length === 0 && (
        <p className="m-0 text-muted">{t("reports.noDiscounts")}</p>
      )}
      {rows.length > 0 && (
        <TableScroll label={t("reports.delegationDiscounts")}>
          <table className="w-full border-collapse text-base">
            <caption className="sr-only">{t("reports.delegationDiscounts")}</caption>
            <thead>
              <tr className="text-sm text-muted">
                <th scope="col" className={CELL}>
                  {t("reports.student")}
                </th>
                <th scope="col" className={CELL}>
                  {t("reports.term")}
                </th>
                <th scope="col" className={CELL}>
                  {t("reports.percent")}
                </th>
                <th scope="col" className={CELL}>
                  {t("reports.amount")}
                </th>
                <th scope="col" className={CELL}>
                  {t("reports.reason")}
                </th>
                <th scope="col" className={CELL}>
                  {t("reports.decidedBy")}
                </th>
              </tr>
            </thead>
            <tbody>
              {rows.map((row) => (
                <tr key={row.discount}>
                  <th scope="row" className={`${CELL} font-normal`}>
                    {can("students.read") ? (
                      <Link to={`/students/${row.student}`} className="text-link">
                        {row.student_name}
                      </Link>
                    ) : (
                      row.student_name
                    )}
                    <span className="block text-sm text-muted">{row.system_no}</span>
                  </th>
                  <td className={CELL}>{row.term}</td>
                  <td className={CELL}>{formatPercent(row.percent)}</td>
                  <td className={CELL}>
                    <Money amount={row.amount} currency={row.currency} />
                  </td>
                  <td className={CELL}>{row.reason}</td>
                  <td className={CELL}>
                    {row.decided_by_name}
                    <span className="block text-sm text-muted">
                      {formatDateTime(row.decided_at)}
                    </span>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </TableScroll>
      )}
    </>
  );
}

/** Each office's reports, printed with their filters and when they were taken. */
export function ReportsPage() {
  const { can } = usePermissions();
  const decides = can("certificates.decide");
  const seesDelegations = can("discounts.delegate") || can("students.write");
  const readsStudents = can("students.read");
  const collects = can("payments.collect");
  const readsTreasury = can("treasury.read");
  const readsBudget = can("reports.budget");
  // The registry's reports are its own (plan §7): finance reads student files to collect.
  const readsRegistry = can("reports.registry");
  const readsCertificates = readsStudents || decides;

  // In the order of the page. The list at the top is made of the same rows, so a report
  // cannot be on the page and missing from it.
  const reports: ReadonlyArray<{ show: boolean; id: string; title: MessageKey; report: ReactNode }> = [
    { show: readsRegistry, id: "report-students", title: "reports.students", report: <StudentCountsReport /> },
    { show: readsRegistry, id: "report-moves", title: "reports.moves", report: <MovesReport /> },
    { show: readsRegistry, id: "report-status-changes", title: "reports.statusChanges", report: <StatusChangesReport /> },
    { show: readsRegistry, id: "report-awaiting", title: "reports.awaiting", report: <AwaitingPaymentReport /> },
    { show: readsRegistry, id: "report-permits", title: "reports.permits", report: <PermitsReport /> },
    { show: readsRegistry, id: "report-pending-documents", title: "reports.pendingDocuments", report: <PendingDocumentsReport /> },
    { show: readsRegistry, id: "report-graduates", title: "reports.graduates", report: <GraduatesReport /> },
    { show: collects, id: "report-collection", title: "reports.collection", report: <CollectionReport /> },
    { show: collects, id: "report-comparison", title: "reports.comparison", report: <CollectionComparison /> },
    { show: readsTreasury, id: "report-cash-counts", title: "reports.cashCounts", report: <CashCountsReport /> },
    { show: readsTreasury, id: "report-transfers", title: "reports.transfers", report: <TransfersReport /> },
    { show: collects, id: "report-arrears", title: "reports.arrears", report: <ArrearsReport /> },
    { show: collects, id: "report-instalments", title: "reports.instalments", report: <InstalmentsReport /> },
    { show: collects, id: "report-credits", title: "reports.credits", report: <CreditsReport /> },
    { show: collects, id: "report-unsettled", title: "reports.unsettled", report: <UnsettledReceiptsReport /> },
    { show: collects, id: "report-clearance", title: "reports.clearance", report: <ClearanceReport /> },
    { show: readsBudget, id: "report-budget", title: "reports.budget", report: <BudgetReport /> },
    { show: readsCertificates, id: "report-certificates", title: "reports.certificates", report: <CertificateTrackingReport /> },
    { show: readsRegistry || decides, id: "report-decisions", title: "reports.decisions", report: <AcademicDecisionsReport /> },
    { show: seesDelegations, id: "report-delegations", title: "reports.delegations", report: <DelegationsReport /> },
  ];
  const shown = reports.filter((row) => row.show);

  return (
    <>
      <div className="flex flex-wrap items-center justify-between gap-3">
        <h1 className="m-0 text-xl font-bold text-heading wide:text-2xl">{t("reports.title")}</h1>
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
      {collects && (
        <nav aria-label={t("reports.separate")} data-print="hide">
          <h2 className="m-0 text-base font-semibold text-heading">{t("reports.separate")}</h2>
          <ul className="m-0 flex list-none flex-wrap gap-x-4 gap-y-1 p-0">
            <li>
              <Link to="/reports/receipts" className="inline-block py-2 text-base text-link">
                {t("receiptsReport.title")}
              </Link>
            </li>
          </ul>
        </nav>
      )}
      {shown.length > 1 && (
        <nav aria-label={t("reports.index")} data-print="hide">
          <ul className="m-0 flex list-none flex-wrap gap-x-4 gap-y-1 p-0">
            {shown.map((row) => (
              <li key={row.id}>
                <a href={`#${row.id}`} className="inline-block py-2 text-base text-link">
                  {t(row.title)}
                </a>
              </li>
            ))}
          </ul>
        </nav>
      )}
      {shown.map((row) => (
        <Fragment key={row.id}>{row.report}</Fragment>
      ))}
    </>
  );
}
