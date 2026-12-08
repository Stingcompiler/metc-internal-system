import { useState } from "react";
import type { ReactNode } from "react";
import { Link } from "react-router";

import { usePagedList } from "../api/paging";
import { clearanceFees, clearanceReviews, useClearance } from "../api/registry";
import type { Clearance, ClearanceFee, ClearanceReview } from "../api/registry";
import { formatCount, formatDate, formatDateTime } from "../design/format";
import { t } from "../i18n";
import type { MessageKey } from "../i18n";
import { Alert } from "../ui/Alert";
import { Latin } from "../ui/Facts";
import { Field } from "../ui/Field";
import { Money, currencyName } from "../ui/Money";
import { Pager } from "../ui/Pager";
import { SelectField } from "../ui/SelectField";
import { TableScroll } from "../ui/TableScroll";
import { BehindHeading, CARD, CELL, Opens, useDepartments, useFilters } from "./registryParts";

type Row = Clearance["rows"][number];
type Stage = "unpaid" | "unconfirmed" | "confirmed";

const STAGE_LABELS: Record<Stage, MessageKey> = {
  unpaid: "reports.feeUnpaid",
  unconfirmed: "reports.feeUnconfirmed",
  confirmed: "reports.feeConfirmed",
};

function isStage(stage: string): stage is Stage {
  return stage in STAGE_LABELS;
}

/** The days a report or a page behind it reads, one day or a span. */
function daysOf(since?: string | null, until?: string | null): ReactNode {
  if (since && since === until) return formatDate(since);
  return `${since ? formatDate(since) : "…"} – ${until ? formatDate(until) : "…"}`;
}

/** A row's name: its kind and currency, or the currency's total. */
function rowName(row: Row, total: boolean): string {
  return `${total ? t("reports.total") : row.kind_name} · ${currencyName(row.currency)}`;
}

function Columns({ names }: { names: string[] }) {
  return (
    <thead>
      <tr className="text-sm text-muted">
        {names.map((name) => (
          <th key={name} scope="col" className={CELL}>
            {name}
          </th>
        ))}
      </tr>
    </thead>
  );
}

/**
 * Finance's clearance and certificate fees: what it found when it reviewed a request's
 * dues on the days, nothing owed or something, and each certificate fee still to be paid
 * or to be confirmed today, and confirmed on the days. By kind, each currency on its own.
 * Every count opens the reviews or the requests it is made of.
 */
export function ClearanceReport() {
  const departments = useDepartments();
  const [department, setDepartment] = useState("");
  const [from, setFrom] = useState("");
  const [to, setTo] = useState("");
  const filters: Record<string, string> = {};
  if (department) filters.department = department;
  if (from) filters.from = from;
  if (to) filters.to = to;
  const report = useClearance(filters);

  const found = report.data;
  const departmentName = departments.data?.find((one) => String(one.id) === department)?.name;
  const reviewsOf = (row: Row, total: boolean, outcome: string) =>
    clearanceReviews({ ...filters, ...(total ? {} : { kind: String(row.kind) }), outcome, currency: row.currency });
  const feesOf = (row: Row, total: boolean, stage: Stage) =>
    clearanceFees({ stage, ...filters, ...(total ? {} : { kind: String(row.kind) }), currency: row.currency });

  const reviewLine = (row: Row, total: boolean) => (
    <tr key={`${row.kind}-${row.currency}`} className={total ? "font-semibold" : undefined}>
      <th scope="row" className={`${CELL} ${total ? "" : "font-normal"}`}>
        {rowName(row, total)}
      </th>
      <td className={CELL}>
        <Opens
          count={row.cleared}
          to={reviewsOf(row, total, "cleared")}
          label={`${rowName(row, total)} · ${t("reports.clearedCount")}`}
        />
      </td>
      <td className={CELL}>
        <Opens
          count={row.settlement}
          to={reviewsOf(row, total, "settlement")}
          label={`${rowName(row, total)} · ${t("reports.settlementCount")}`}
        />
      </td>
      <td className={CELL}>
        <Money amount={row.owed} currency={row.currency} />
      </td>
    </tr>
  );

  const feeLine = (row: Row, total: boolean) => (
    <tr key={`${row.kind}-${row.currency}`} className={total ? "font-semibold" : undefined}>
      <th scope="row" className={`${CELL} ${total ? "" : "font-normal"}`}>
        {rowName(row, total)}
      </th>
      {(["unpaid", "unconfirmed", "confirmed"] as const).map((stage) => (
        <td key={stage} className={CELL}>
          <Opens
            count={row[stage]}
            to={feesOf(row, total, stage)}
            label={`${rowName(row, total)} · ${t(STAGE_LABELS[stage])}`}
          />
          {stage === "unpaid" && row.unpaid > 0 && (
            <span className="block text-sm text-muted">
              {t("reports.feeRemaining")}: <Money amount={row.remaining} currency={row.currency} />
            </span>
          )}
          {stage === "confirmed" && row.confirmed > 0 && (
            <span className="block text-sm text-muted">
              {t("reports.feeConfirmedAmount")}: <Money amount={row.confirmed_amount} currency={row.currency} />
            </span>
          )}
        </td>
      ))}
    </tr>
  );

  return (
    <section aria-labelledby="report-clearance" className={CARD}>
      <h2 id="report-clearance" className="m-0 text-lg font-semibold text-heading">
        {t("reports.clearance")}
      </h2>
      <p className="m-0 text-sm text-muted">{t("reports.clearanceIntro")}</p>
      <div className="flex flex-wrap items-end gap-3" data-print="hide">
        <SelectField
          id="report-clearance-department"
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
          id="report-clearance-from"
          type="date"
          label={t("reports.from")}
          className="max-w-xs"
          value={from}
          onChange={(event) => setFrom(event.target.value)}
        />
        <Field
          id="report-clearance-to"
          type="date"
          label={t("reports.to")}
          className="max-w-xs"
          value={to}
          onChange={(event) => setTo(event.target.value)}
        />
      </div>
      {found && (
        <p className="m-0 text-sm" aria-label={t("reports.filters")}>
          {t("reports.clearanceDays")}: {daysOf(found.since, found.until)} · {t("reports.department")}:{" "}
          {departmentName ?? t("reports.allDepartments")} · {t("reports.extractedAt")}:{" "}
          {formatDateTime(found.extracted_at)}
        </p>
      )}

      {report.error && <Alert tone="danger">{report.error.message}</Alert>}
      {report.isPending && <p className="m-0 text-muted" role="status">{t("common.loading")}</p>}
      {found && found.rows.length === 0 && <p className="m-0 text-muted">{t("reports.noClearance")}</p>}
      {found && found.rows.length > 0 && (
        <>
          <h3 className="m-0 text-base font-semibold text-heading">{t("reports.clearanceReviews")}</h3>
          <TableScroll label={t("reports.clearanceReviews")}>
            <table className="w-full border-collapse text-base">
              <caption className="sr-only">{t("reports.clearanceReviews")}</caption>
              <Columns
                names={[
                  t("reports.certificateKind"),
                  t("reports.clearedCount"),
                  t("reports.settlementCount"),
                  t("reports.foundOwed"),
                ]}
              />
              <tbody>{found.rows.map((row) => reviewLine(row, false))}</tbody>
              <tfoot>{found.totals.map((row) => reviewLine(row, true))}</tfoot>
            </table>
          </TableScroll>
          <h3 className="m-0 text-base font-semibold text-heading">{t("reports.certificateFees")}</h3>
          <TableScroll label={t("reports.certificateFees")}>
            <table className="w-full border-collapse text-base">
              <caption className="sr-only">{t("reports.certificateFees")}</caption>
              <Columns
                names={[
                  t("reports.certificateKind"),
                  t("reports.feeUnpaid"),
                  t("reports.feeUnconfirmed"),
                  t("reports.feeConfirmed"),
                ]}
              />
              <tbody>{found.rows.map((row) => feeLine(row, false))}</tbody>
              <tfoot>{found.totals.map((row) => feeLine(row, true))}</tfoot>
            </table>
          </TableScroll>
        </>
      )}
    </section>
  );
}

/** What a page behind a number was opened by, as one line. */
function FiltersLine({ parts }: { parts: ReactNode[] }) {
  if (parts.length === 0) return null;
  return (
    <p className="m-0 text-sm" aria-label={t("reports.filters")}>
      {parts.map((part, index) => (
        <span key={index}>
          {index > 0 && " · "}
          {part}
        </span>
      ))}
    </p>
  );
}

/** The days a page behind a number reads: those it was opened with, or else today. */
function daysPart(filters: Record<string, string>): string {
  const days = filters.from || filters.to ? String(daysOf(filters.from, filters.to)) : t("reports.today");
  return `${t("reports.clearanceDays")}: ${days}`;
}

const REVIEW_PARAMS = ["department", "from", "to", "kind", "outcome", "currency"] as const;

/** The dues reviews behind one number of the clearance report, in the order they were made. */
export function ClearanceReviewsPage() {
  const filters = useFilters(REVIEW_PARAMS);
  const reviews = usePagedList<ClearanceReview>(
    ["reports", "clearance", "reviews"],
    "/reports/clearance/reviews/",
    filters,
  );
  const first = reviews.data?.results[0];
  const parts: string[] = [daysPart(filters)];
  if (filters.department && first) parts.push(`${t("reports.department")}: ${first.request.department_name}`);
  if (filters.kind && first) parts.push(`${t("reports.certificateKind")}: ${first.request.kind_name}`);
  if (filters.outcome && first) parts.push(`${t("reports.outcome")}: ${first.outcome_label}`);
  if (filters.currency) parts.push(`${t("reports.currency")}: ${currencyName(filters.currency)}`);

  return (
    <>
      <BehindHeading title={t("reports.clearanceReviewsBehind")} focus={reviews.top} />
      <FiltersLine parts={parts} />
      {reviews.error && <Alert tone="danger">{reviews.error.message}</Alert>}
      {reviews.isPending && <p className="m-0 text-muted" role="status">{t("common.loading")}</p>}
      {reviews.data && (
        <p className="m-0 text-sm text-muted" role="status">
          {t("reports.count")}: {formatCount(reviews.data.count)}
        </p>
      )}
      {reviews.data?.count === 0 && <p className="m-0 text-muted">{t("reports.noClearanceRows")}</p>}
      {reviews.data && reviews.data.count > 0 && (
        <TableScroll label={t("reports.clearanceReviewsBehind")}>
          <table className="w-full border-collapse text-base">
            <caption className="sr-only">{t("reports.clearanceReviewsBehind")}</caption>
            <Columns
              names={[
                t("reports.request"),
                t("reports.student"),
                t("reports.outcome"),
                t("reports.owed"),
                t("reports.reviewedBy"),
              ]}
            />
            <tbody>
              {reviews.data.results.map((row) => (
                <tr key={row.id}>
                  <th scope="row" className={`${CELL} font-normal`}>
                    <Link to={`/certificates/${row.request.id}`} className="text-link">
                      <Latin>{row.request.number}</Latin>
                    </Link>
                    <span className="block text-sm text-muted">{row.request.kind_name}</span>
                  </th>
                  <td className={CELL}>
                    <Link to={`/students/${row.request.student.id}`} className="text-link">
                      {row.request.student.name_ar}
                    </Link>
                    <span className="block text-sm text-muted">
                      <Latin>{row.request.student.system_no}</Latin> · {row.request.department_name}
                    </span>
                  </td>
                  <td className={CELL}>{row.outcome_label}</td>
                  <td className={CELL}>
                    <Money amount={row.owed} currency={row.currency} />
                  </td>
                  <td className={CELL}>
                    {row.reviewed_by}
                    <span className="block text-sm text-muted">{formatDateTime(row.reviewed_at)}</span>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </TableScroll>
      )}
      <Pager page={reviews.page} pages={reviews.pages} onPage={reviews.goTo} />
    </>
  );
}

const FEE_PARAMS = ["stage", "department", "from", "to", "kind", "currency"] as const;

/** The certificate requests behind one fee number of the clearance report. */
export function ClearanceFeesPage() {
  const filters = useFilters(FEE_PARAMS);
  const requests = usePagedList<ClearanceFee>(
    ["reports", "clearance", "fees"],
    "/reports/clearance/fees/",
    filters,
  );
  const first = requests.data?.results[0];
  const stage = filters.stage ?? "";
  const confirmed = stage === "confirmed";
  const parts: string[] = [];
  if (isStage(stage)) parts.push(`${t("reports.feeStage")}: ${t(STAGE_LABELS[stage])}`);
  // Only what was confirmed is read on the days; the rest is as it stands today.
  if (confirmed) parts.push(daysPart(filters));
  if (filters.department && first) parts.push(`${t("reports.department")}: ${first.department_name}`);
  if (filters.kind && first) parts.push(`${t("reports.certificateKind")}: ${first.kind_name}`);
  if (filters.currency) parts.push(`${t("reports.currency")}: ${currencyName(filters.currency)}`);

  return (
    <>
      <BehindHeading title={t("reports.clearanceFeesBehind")} focus={requests.top} />
      <FiltersLine parts={parts} />
      {requests.error && <Alert tone="danger">{requests.error.message}</Alert>}
      {requests.isPending && <p className="m-0 text-muted" role="status">{t("common.loading")}</p>}
      {requests.data && (
        <p className="m-0 text-sm text-muted" role="status">
          {t("reports.count")}: {formatCount(requests.data.count)}
        </p>
      )}
      {requests.data?.count === 0 && <p className="m-0 text-muted">{t("reports.noClearanceRows")}</p>}
      {requests.data && requests.data.count > 0 && (
        <TableScroll label={t("reports.clearanceFeesBehind")}>
          <table className="w-full border-collapse text-base">
            <caption className="sr-only">{t("reports.clearanceFeesBehind")}</caption>
            <Columns
              names={[
                t("reports.request"),
                t("reports.student"),
                t("reports.feeAmount"),
                t("reports.feeRemaining"),
                confirmed ? t("reports.confirmedOn") : t("reports.waitingSince"),
              ]}
            />
            <tbody>
              {requests.data.results.map((row) => (
                <tr key={row.id}>
                  <th scope="row" className={`${CELL} font-normal`}>
                    <Link to={`/certificates/${row.id}`} className="text-link">
                      <Latin>{row.number}</Latin>
                    </Link>
                    <span className="block text-sm text-muted">{row.kind_name}</span>
                  </th>
                  <td className={CELL}>
                    <Link to={`/students/${row.student.id}`} className="text-link">
                      {row.student.name_ar}
                    </Link>
                    <span className="block text-sm text-muted">
                      <Latin>{row.student.system_no}</Latin> · {row.department_name}
                    </span>
                  </td>
                  <td className={CELL}>
                    <Money amount={row.amount} currency={row.currency} />
                  </td>
                  <td className={CELL}>
                    <Money amount={row.remaining} currency={row.currency} />
                  </td>
                  <td className={CELL}>{formatDateTime(row.since)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </TableScroll>
      )}
      <Pager page={requests.page} pages={requests.pages} onPage={requests.goTo} />
    </>
  );
}
