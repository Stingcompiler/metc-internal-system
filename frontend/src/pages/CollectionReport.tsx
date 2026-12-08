import { useState } from "react";
import type { ReactNode } from "react";
import { Link } from "react-router";

import { useYears } from "../api/college";
import { usePagedList } from "../api/paging";
import { collectedBehind, useCollection } from "../api/registry";
import type { CollectedBehind, Collection } from "../api/registry";
import { formatAmount, formatCount, formatDate, formatDateTime } from "../design/format";
import { t } from "../i18n";
import { Alert } from "../ui/Alert";
import { Latin } from "../ui/Facts";
import { Field } from "../ui/Field";
import { Money, currencyName } from "../ui/Money";
import { Pager } from "../ui/Pager";
import { SelectField } from "../ui/SelectField";
import { TableScroll } from "../ui/TableScroll";
import { BehindHeading, CARD, CELL, Opens, useDepartments, useFilters } from "./registryParts";

/** An amount that opens the receipts it is made of. */
function OpensAmount({ amount, currency, to, label }: { amount: string; currency: string; to: string; label: string }) {
  return (
    <Link
      to={to}
      className="text-link"
      aria-label={`${label}: ${formatAmount(amount)} ${currencyName(currency)}`}
    >
      <Money amount={amount} currency={currency} />
    </Link>
  );
}

/** One of the report's tables, under its own heading. */
function Part({ id, title, columns, children }: { id: string; title: string; columns: string[]; children: ReactNode }) {
  return (
    <>
      <h3 id={id} className="m-0 text-base font-semibold text-heading">
        {title}
      </h3>
      <TableScroll label={title}>
        <table className="w-full border-collapse text-base">
          <caption className="sr-only">{title}</caption>
          <thead>
            <tr className="text-sm text-muted">
              {columns.map((column) => (
                <th key={column} scope="col" className={CELL}>
                  {column}
                </th>
              ))}
            </tr>
          </thead>
          <tbody>{children}</tbody>
        </table>
      </TableScroll>
    </>
  );
}

function daysOf(report: Collection): ReactNode {
  const { since, until } = report;
  if (since && since === until) return formatDate(since);
  return `${since ? formatDate(since) : "…"} – ${until ? formatDate(until) : "…"}`;
}

/**
 * Finance's collection of the business days: what the receipts took in, each currency on
 * its own, by the employee who collected, by the fee each settled, and by how the money
 * came in. Without days it is today's. Every number opens the receipts it is made of.
 */
export function CollectionReport() {
  const departments = useDepartments();
  const [department, setDepartment] = useState("");
  const [from, setFrom] = useState("");
  const [to, setTo] = useState("");
  const filters: Record<string, string> = {};
  if (from) filters.from = from;
  if (to) filters.to = to;
  if (department) filters.department = department;
  const report = useCollection(filters);

  const found = report.data;
  const departmentName = departments.data?.find((one) => String(one.id) === department)?.name;
  // Every number opens the very days the report counted, even when read another day.
  const base: Record<string, string> = {};
  if (found?.since) base.from = found.since;
  if (found?.until) base.to = found.until;
  if (department) base.department = department;
  const behind = (opens: Record<string, string>) => collectedBehind({ ...base, ...opens });

  return (
    <section aria-labelledby="report-collection" className={CARD}>
      <h2 id="report-collection" className="m-0 text-lg font-semibold text-heading">
        {t("reports.collection")}
      </h2>
      <p className="m-0 text-sm text-muted">{t("reports.collectionIntro")}</p>
      <div className="flex flex-wrap gap-3" data-print="hide">
        <SelectField
          id="report-collection-department"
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
          id="report-collection-from"
          type="date"
          label={t("reports.from")}
          className="max-w-xs"
          value={from}
          onChange={(event) => setFrom(event.target.value)}
        />
        <Field
          id="report-collection-to"
          type="date"
          label={t("reports.to")}
          className="max-w-xs"
          value={to}
          onChange={(event) => setTo(event.target.value)}
        />
      </div>
      {found && (
        <p className="m-0 text-sm" aria-label={t("reports.filters")}>
          {t("reports.businessDays")}: {daysOf(found)} · {t("reports.department")}:{" "}
          {departmentName ?? t("reports.allDepartments")} · {t("reports.extractedAt")}:{" "}
          {formatDateTime(found.extracted_at)}
        </p>
      )}

      {report.error && <Alert tone="danger">{report.error.message}</Alert>}
      {report.isPending && <p className="m-0 text-muted" role="status">{t("common.loading")}</p>}
      {found && found.totals.length === 0 && <p className="m-0 text-muted">{t("reports.noCollection")}</p>}
      {found && found.totals.length > 0 && (
        <>
          <TableScroll label={t("reports.collection")}>
            <table className="w-full border-collapse text-base">
              <caption className="sr-only">{t("reports.collection")}</caption>
              <thead>
                <tr className="text-sm text-muted">
                  <th scope="col" className={CELL}>
                    {t("reports.currency")}
                  </th>
                  <th scope="col" className={CELL}>
                    {t("reports.receipts")}
                  </th>
                  <th scope="col" className={CELL}>
                    {t("reports.amount")}
                  </th>
                </tr>
              </thead>
              <tbody>
                {found.totals.map((row) => (
                  <tr key={row.currency}>
                    <th scope="row" className={`${CELL} font-normal`}>
                      {currencyName(row.currency)}
                    </th>
                    <td className={CELL}>
                      <Opens
                        count={row.receipts}
                        to={behind({ currency: row.currency })}
                        label={`${t("reports.receipts")} · ${currencyName(row.currency)}`}
                      />
                    </td>
                    <td className={CELL}>
                      <Money amount={row.amount} currency={row.currency} />
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </TableScroll>

          <Part
            id="report-collection-collectors"
            title={t("reports.byCollector")}
            columns={[t("reports.collector"), t("reports.receipts"), t("reports.amount")]}
          >
            {found.collectors.map((row) => (
              <tr key={`${row.collector}-${row.currency}`}>
                <th scope="row" className={`${CELL} font-normal`}>
                  {row.collector_name}
                </th>
                <td className={CELL}>{formatCount(row.receipts)}</td>
                <td className={CELL}>
                  <OpensAmount
                    amount={row.amount}
                    currency={row.currency}
                    to={behind({ collector: String(row.collector), currency: row.currency })}
                    label={row.collector_name}
                  />
                </td>
              </tr>
            ))}
          </Part>

          <Part
            id="report-collection-fees"
            title={t("reports.byFee")}
            columns={[t("reports.fee"), t("reports.amount")]}
          >
            {found.fees.map((row) => (
              <tr key={`${row.fee_type}-${row.currency}`}>
                <th scope="row" className={`${CELL} font-normal`}>
                  {row.fee_label}
                </th>
                <td className={CELL}>
                  <OpensAmount
                    amount={row.amount}
                    currency={row.currency}
                    to={behind({ fee: row.fee_type, currency: row.currency })}
                    label={row.fee_label}
                  />
                </td>
              </tr>
            ))}
            {found.credited.map((row) => (
              <tr key={`credited-${row.currency}`}>
                <th scope="row" className={`${CELL} font-normal`}>
                  {t("reports.credited")}
                </th>
                <td className={CELL}>
                  <OpensAmount
                    amount={row.amount}
                    currency={row.currency}
                    to={behind({ credited: "1", currency: row.currency })}
                    label={t("reports.credited")}
                  />
                </td>
              </tr>
            ))}
          </Part>

          <Part
            id="report-collection-methods"
            title={t("reports.byMethod")}
            columns={[t("reports.method"), t("reports.amount")]}
          >
            {found.methods.map((row) => {
              const where = row.bank_account === null ? t("reports.cash") : row.bank_account_name;
              const opens: Record<string, string> = { method: row.method, currency: row.currency };
              if (row.bank_account !== null) opens.account = String(row.bank_account);
              return (
                <tr key={`${row.method}-${row.bank_account ?? "box"}-${row.currency}`}>
                  <th scope="row" className={`${CELL} font-normal`}>
                    {where}
                  </th>
                  <td className={CELL}>
                    <OpensAmount amount={row.amount} currency={row.currency} to={behind(opens)} label={where} />
                  </td>
                </tr>
              );
            })}
            {found.change.map((row) => (
              <tr key={`change-${row.currency}`}>
                <th scope="row" className={`${CELL} font-normal`}>
                  {t("reports.changeHandedBack")}
                </th>
                <td className={CELL}>
                  <OpensAmount
                    amount={row.amount}
                    currency={row.currency}
                    to={behind({ change: "1", currency: row.currency })}
                    label={t("reports.changeHandedBack")}
                  />
                </td>
              </tr>
            ))}
          </Part>
        </>
      )}
    </section>
  );
}

const COLLECTED_PARAMS = [
  "from",
  "to",
  "department",
  "collector",
  "fee",
  "method",
  "account",
  "currency",
  "change",
  "credited",
  "year",
] as const;

/**
 * The receipts behind one number of the collection report, or of its comparison by year,
 * the latest first. A year without days stands for all its days.
 */
export function CollectedBehindPage() {
  const filters = useFilters(COLLECTED_PARAMS);
  const years = useYears();
  const year = years.data?.find((one) => String(one.id) === filters.year);
  const wholeYear = filters.year && !filters.from && !filters.to;
  const receipts = usePagedList<CollectedBehind>(
    ["reports", "collection", "receipts"],
    "/reports/collection/receipts/",
    filters,
  );
  const days =
    filters.from && filters.from === filters.to
      ? formatDate(filters.from)
      : `${filters.from ? formatDate(filters.from) : "…"} – ${filters.to ? formatDate(filters.to) : "…"}`;

  return (
    <>
      <BehindHeading title={t("reports.collectedBehind")} focus={receipts.top} />
      <p className="m-0 text-sm" aria-label={t("reports.filters")}>
        {wholeYear ? (
          <>
            {t("reports.year")}: <Latin>{year?.name ?? ""}</Latin>
          </>
        ) : (
          <>
            {t("reports.businessDays")}: {days}
            {year && (
              <>
                {" "}
                · {t("reports.year")}: <Latin>{year.name}</Latin>
              </>
            )}
          </>
        )}
      </p>

      {receipts.error && <Alert tone="danger">{receipts.error.message}</Alert>}
      {receipts.isPending && <p className="m-0 text-muted" role="status">{t("common.loading")}</p>}
      {receipts.data && (
        <p className="m-0 text-sm text-muted" role="status">
          {t("reports.count")}: {formatCount(receipts.data.count)}
        </p>
      )}
      {receipts.data?.count === 0 && <p className="m-0 text-muted">{t("reports.noCollection")}</p>}
      {receipts.data && receipts.data.count > 0 && (
        <TableScroll label={t("reports.collectedBehind")}>
          <table className="w-full border-collapse text-base">
            <caption className="sr-only">{t("reports.collectedBehind")}</caption>
            <thead>
              <tr className="text-sm text-muted">
                <th scope="col" className={CELL}>
                  {t("reports.receipt")}
                </th>
                <th scope="col" className={CELL}>
                  {t("reports.student")}
                </th>
                <th scope="col" className={CELL}>
                  {t("reports.collector")}
                </th>
                <th scope="col" className={CELL}>
                  {t("reports.amount")}
                </th>
              </tr>
            </thead>
            <tbody>
              {receipts.data.results.map((row) => (
                <tr key={row.id}>
                  <th scope="row" className={`${CELL} font-normal`}>
                    <Link to={`/receipts/${row.id}`} className="text-link">
                      <Latin>{row.number}</Latin>
                    </Link>
                    <span className="block text-sm text-muted">
                      {formatDate(row.business_date)}
                      {row.source === "emergency" && <> · {t("reports.paperReceipt")}</>}
                    </span>
                  </th>
                  <td className={CELL}>
                    <Link to={`/students/${row.student}`} className="text-link">
                      {row.name_ar}
                    </Link>
                    <span className="block text-sm text-muted">
                      <Latin>{row.system_no}</Latin> · {row.program_name}
                    </span>
                  </td>
                  <td className={CELL}>{row.received_by_name}</td>
                  <td className={CELL}>
                    <Money amount={row.total} currency={row.currency} />
                    {row.credited !== "0.00" && (
                      <span className="block text-sm text-muted">
                        {t("reports.credited")}: <Money amount={row.credited} currency={row.currency} />
                      </span>
                    )}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </TableScroll>
      )}
      <Pager page={receipts.page} pages={receipts.pages} onPage={receipts.goTo} />
    </>
  );
}
