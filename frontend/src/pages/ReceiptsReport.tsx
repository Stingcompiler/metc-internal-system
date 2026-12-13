import { Link, useSearchParams } from "react-router";

import { usePagedList } from "../api/paging";
import { useCollectedReceipts } from "../api/registry";
import type { CollectedReceipt } from "../api/registry";
import { useCurrencies } from "../api/treasury";
import { formatCount, formatDate, formatDateTime, formatMonth } from "../design/format";
import { daysIn } from "../design/period";
import { t } from "../i18n";
import { Alert } from "../ui/Alert";
import { Latin } from "../ui/Facts";
import { Money, currencyName } from "../ui/Money";
import { Pager } from "../ui/Pager";
import { PeriodPicker, periodDays, usePeriod } from "../ui/PeriodPicker";
import { SelectField } from "../ui/SelectField";
import { TableScroll } from "../ui/TableScroll";
import { BehindHeading, CARD, CELL, useDepartments, useFilters } from "./registryParts";

const NARROWED_BY = ["department", "collector", "method", "currency"] as const;
/** Past two months a period is read month by month: a year of days is no table to read. */
const DAYS_BY_DAY = 62;

/**
 * The receipts collected over a period, each on its business day: what the whole period
 * came to in each currency, what each day or month did, and the receipts one by one. The
 * period and what narrows it live in the address, so the way back from a receipt opens
 * the same report.
 */
export function ReceiptsReportPage() {
  const [period, setPeriod] = usePeriod();
  const [params, setParams] = useSearchParams();
  const narrowed = useFilters(NARROWED_BY);
  const departments = useDepartments();
  const currencies = useCurrencies();
  const narrow = (name: (typeof NARROWED_BY)[number], value: string) => {
    const kept = new URLSearchParams(params);
    if (value) kept.set(name, value);
    else kept.delete(name);
    setParams(kept, { replace: true });
  };

  const filters = { from: period.from, to: period.to, ...narrowed };
  const byMonth = daysIn(period) > DAYS_BY_DAY;
  const report = useCollectedReceipts({ ...filters, by: byMonth ? "month" : "day" });
  const receipts = usePagedList<CollectedReceipt>(
    ["reports", "receipts", "list"],
    "/reports/receipts/list/",
    filters,
  );
  const found = report.data;
  const spans = byMonth ? t("receiptsReport.byMonth") : t("receiptsReport.byDay");

  return (
    <>
      <BehindHeading title={t("receiptsReport.title")} focus={receipts.top} />
      <p className="m-0 text-muted">{t("receiptsReport.intro")}</p>
      <PeriodPicker id="receipts-report" period={period} onChange={setPeriod} />
      <div className="flex flex-wrap gap-3" data-print="hide">
        <SelectField
          id="receipts-report-department"
          label={t("reports.department")}
          className="max-w-xs"
          value={narrowed.department ?? ""}
          onChange={(event) => narrow("department", event.target.value)}
        >
          <option value="">{t("reports.allDepartments")}</option>
          {departments.data?.map((one) => (
            <option key={one.id} value={one.id}>
              {one.name}
            </option>
          ))}
        </SelectField>
        <SelectField
          id="receipts-report-collector"
          label={t("reports.collector")}
          className="max-w-xs"
          value={narrowed.collector ?? ""}
          onChange={(event) => narrow("collector", event.target.value)}
        >
          <option value="">{t("receiptsReport.allCollectors")}</option>
          {found?.collectors.map((one) => (
            <option key={one.id} value={one.id}>
              {one.name}
            </option>
          ))}
        </SelectField>
        <SelectField
          id="receipts-report-method"
          label={t("reports.method")}
          className="max-w-xs"
          value={narrowed.method ?? ""}
          onChange={(event) => narrow("method", event.target.value)}
        >
          <option value="">{t("receiptsReport.allMethods")}</option>
          <option value="cash">{t("reports.cash")}</option>
          <option value="bank">{t("receiptsReport.bank")}</option>
        </SelectField>
        <SelectField
          id="receipts-report-currency"
          label={t("reports.currency")}
          className="max-w-xs"
          value={narrowed.currency ?? ""}
          onChange={(event) => narrow("currency", event.target.value)}
        >
          <option value="">{t("receiptsReport.allCurrencies")}</option>
          {currencies.data?.map((one) => (
            <option key={one.code} value={one.code}>
              {currencyName(one.code)}
            </option>
          ))}
        </SelectField>
      </div>
      <p className="m-0 text-sm" aria-label={t("reports.filters")}>
        {t("reports.businessDays")}: {periodDays(found ? { from: found.since, to: found.until } : period)}
        {found && (
          <>
            {" "}
            · {t("reports.extractedAt")}: {formatDateTime(found.extracted_at)}
          </>
        )}
      </p>
      {narrowed.method && <p className="m-0 text-sm text-muted">{t("receiptsReport.methodNote")}</p>}

      {report.error && <Alert tone="danger">{report.error.message}</Alert>}
      {report.isPending && <p className="m-0 text-muted" role="status">{t("common.loading")}</p>}
      {found?.totals.length === 0 && <p className="m-0 text-muted">{t("receiptsReport.none")}</p>}
      {found && found.totals.length > 0 && (
        <>
          <section aria-labelledby="receipts-report-totals" className={CARD}>
            <h2 id="receipts-report-totals" className="m-0 text-lg font-semibold text-heading">
              {t("receiptsReport.totals")}
            </h2>
            <TableScroll label={t("receiptsReport.totals")}>
              <table className="w-full border-collapse whitespace-nowrap text-base">
                <caption className="sr-only">{t("receiptsReport.totals")}</caption>
                <thead>
                  <tr className="text-sm text-muted">
                    <th scope="col" className={CELL}>{t("reports.currency")}</th>
                    <th scope="col" className={CELL}>{t("reports.receipts")}</th>
                    <th scope="col" className={CELL}>{t("reports.total")}</th>
                  </tr>
                </thead>
                <tbody>
                  {found.totals.map((row) => (
                    <tr key={row.currency}>
                      <th scope="row" className={`${CELL} font-normal`}>{currencyName(row.currency)}</th>
                      <td className={`${CELL} tabular-nums`}>{formatCount(row.receipts)}</td>
                      <td className={`${CELL} font-semibold`}>
                        <Money amount={row.amount} currency={row.currency} />
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </TableScroll>
          </section>
          <section aria-labelledby="receipts-report-spans" className={CARD}>
            <h2 id="receipts-report-spans" className="m-0 text-lg font-semibold text-heading">
              {spans}
            </h2>
            <TableScroll label={spans}>
              <table className="w-full border-collapse whitespace-nowrap text-base">
                <caption className="sr-only">{spans}</caption>
                <thead>
                  <tr className="text-sm text-muted">
                    <th scope="col" className={CELL}>
                      {byMonth ? t("receiptsReport.month") : t("reports.day")}
                    </th>
                    <th scope="col" className={CELL}>{t("reports.receipts")}</th>
                    <th scope="col" className={CELL}>{t("reports.total")}</th>
                  </tr>
                </thead>
                <tbody>
                  {found.spans.map((row) => (
                    <tr key={`${row.start}-${row.currency}`}>
                      <th scope="row" className={`${CELL} font-normal`}>
                        {found.by === "month" ? formatMonth(row.start) : formatDate(row.start)}
                      </th>
                      <td className={`${CELL} tabular-nums`}>{formatCount(row.receipts)}</td>
                      <td className={CELL}>
                        <Money amount={row.amount} currency={row.currency} />
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </TableScroll>
          </section>
        </>
      )}

      {receipts.error && !report.error && <Alert tone="danger">{receipts.error.message}</Alert>}
      {receipts.data && receipts.data.count > 0 && (
        <section aria-labelledby="receipts-report-list" className={CARD}>
          <h2 id="receipts-report-list" className="m-0 text-lg font-semibold text-heading">
            {t("receiptsReport.list")}
          </h2>
          <p className="m-0 text-sm text-muted" role="status">
            {t("reports.count")}: {formatCount(receipts.data.count)}
          </p>
          <TableScroll label={t("receiptsReport.list")}>
            <table className="w-full border-collapse whitespace-nowrap text-base">
              <caption className="sr-only">{t("receiptsReport.list")}</caption>
              <thead>
                <tr className="text-sm text-muted">
                  <th scope="col" className={CELL}>{t("reports.receipt")}</th>
                  <th scope="col" className={CELL}>{t("reports.student")}</th>
                  <th scope="col" className={CELL}>{t("receiptsReport.settled")}</th>
                  <th scope="col" className={CELL}>{t("reports.collector")}</th>
                  <th scope="col" className={CELL}>{t("reports.amount")}</th>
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
                    <td className={CELL}>
                      {row.fees.join(t("receiptsReport.and"))}
                      <span className="block text-sm text-muted">{row.methods.join(t("receiptsReport.and"))}</span>
                    </td>
                    <td className={CELL}>{row.received_by_name}</td>
                    <td className={CELL}>
                      <Money amount={row.total} currency={row.currency} />
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </TableScroll>
          <Pager page={receipts.page} pages={receipts.pages} onPage={receipts.goTo} />
        </section>
      )}
    </>
  );
}
