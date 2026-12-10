import { useState } from "react";
import { Link } from "react-router";

import { useCashCounts } from "../api/registry";
import { SESSION_STATE } from "../api/treasury";
import { formatCount, formatDate, formatDateTime } from "../design/format";
import { t } from "../i18n";
import { Alert } from "../ui/Alert";
import { CheckField } from "../ui/CheckField";
import { Latin } from "../ui/Facts";
import { Field } from "../ui/Field";
import { Money, currencyName } from "../ui/Money";
import { StatusBadge } from "../ui/StatusBadge";
import { TableScroll } from "../ui/TableScroll";
import { Counted } from "./CashSessionPage";
import { CARD, CELL } from "./registryParts";

/**
 * Finance's cash count: each day of the box in each currency as its session shows it,
 * counted at opening against the last closing, the cash in and out, what was expected,
 * and the closing count, each difference with what explains it. Without days it is the
 * month so far. Every day opens its session.
 */
export function CashCountsReport() {
  const [from, setFrom] = useState("");
  const [to, setTo] = useState("");
  const [differences, setDifferences] = useState(false);
  const filters: Record<string, string> = {};
  if (from) filters.from = from;
  if (to) filters.to = to;
  if (differences) filters.differences = "1";
  const report = useCashCounts(filters);
  const found = report.data;

  return (
    <section aria-labelledby="report-cash-counts" className={CARD}>
      <h2 id="report-cash-counts" className="m-0 text-lg font-semibold text-heading">
        {t("reports.cashCounts")}
      </h2>
      <p className="m-0 text-sm text-muted">{t("reports.cashCountsIntro")}</p>
      <div className="flex flex-wrap items-end gap-3" data-print="hide">
        <Field
          id="report-cash-counts-from"
          type="date"
          label={t("reports.from")}
          className="max-w-xs"
          value={from}
          onChange={(event) => setFrom(event.target.value)}
        />
        <Field
          id="report-cash-counts-to"
          type="date"
          label={t("reports.to")}
          className="max-w-xs"
          value={to}
          onChange={(event) => setTo(event.target.value)}
        />
        <CheckField
          id="report-cash-counts-differences"
          label={t("reports.differencesOnly")}
          checked={differences}
          onChange={(event) => setDifferences(event.target.checked)}
        />
      </div>
      {found && (
        <p className="m-0 text-sm" aria-label={t("reports.filters")}>
          {t("reports.businessDays")}: {formatDate(found.since)} – {formatDate(found.until)}
          {found.differences_only && <> · {t("reports.differencesOnly")}</>} ·{" "}
          {t("reports.extractedAt")}: {formatDateTime(found.extracted_at)}
        </p>
      )}

      {report.error && <Alert tone="danger">{report.error.message}</Alert>}
      {report.isPending && <p className="m-0 text-muted" role="status">{t("common.loading")}</p>}
      {found && found.totals.length === 0 && <p className="m-0 text-muted">{t("reports.noCashDays")}</p>}
      {found && found.totals.length > 0 && (
        <>
          <TableScroll label={t("reports.cashTotals")}>
            <table className="w-full border-collapse text-base">
              <caption className="sr-only">{t("reports.cashTotals")}</caption>
              <thead>
                <tr className="text-sm text-muted">
                  {[
                    t("reports.currency"),
                    t("reports.cashDays"),
                    t("cash.in"),
                    t("cash.out"),
                    t("reports.daysDiffering"),
                    t("cash.difference"),
                  ].map((column) => (
                    <th key={column} scope="col" className={CELL}>
                      {column}
                    </th>
                  ))}
                </tr>
              </thead>
              <tbody>
                {found.totals.map((row) => (
                  <tr key={row.currency}>
                    <th scope="row" className={`${CELL} font-normal`}>
                      {currencyName(row.currency)}
                    </th>
                    <td className={CELL}>{formatCount(row.days)}</td>
                    <td className={CELL}>
                      <Money amount={row.cash_in} currency={row.currency} />
                    </td>
                    <td className={CELL}>
                      <Money amount={row.cash_out} currency={row.currency} />
                    </td>
                    <td className={CELL}>{formatCount(row.differences)}</td>
                    <td className={CELL}>
                      <Money amount={row.difference} currency={row.currency} />
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </TableScroll>

          <TableScroll label={t("reports.cashCounts")}>
            <table className="w-full border-collapse text-base">
              <caption className="sr-only">{t("reports.cashCounts")}</caption>
              <thead>
                <tr className="text-sm text-muted">
                  {[
                    t("reports.session"),
                    t("cash.openingCounted"),
                    t("cash.in"),
                    t("cash.out"),
                    t("cash.expected"),
                    t("cash.closingCounted"),
                  ].map((column) => (
                    <th key={column} scope="col" className={CELL}>
                      {column}
                    </th>
                  ))}
                </tr>
              </thead>
              <tbody>
                {found.days.map((row) => (
                  <tr key={`${row.session}-${row.currency}`}>
                    <th scope="row" className={`${CELL} font-normal`}>
                      <Link to={`/treasury/sessions/${row.session}`} className="text-link">
                        <Latin>{formatDateTime(row.opened_at)}</Latin>
                      </Link>
                      <span className="block text-sm text-muted">{currencyName(row.currency)}</span>
                      {row.closed_automatically && (
                        <span className="block text-sm text-muted">{t("cash.closedAuto")}</span>
                      )}
                      {row.status === "open" && (
                        <StatusBadge status={SESSION_STATE[row.status as keyof typeof SESSION_STATE]} />
                      )}
                    </th>
                    <td className={CELL}>
                      <Counted
                        counted={row.opening_counted}
                        difference={row.opening_difference}
                        explanation={row.opening_explanation}
                        currency={row.currency}
                      />
                    </td>
                    <td className={CELL}>
                      <Money amount={row.cash_in} currency={row.currency} />
                    </td>
                    <td className={CELL}>
                      <Money amount={row.cash_out} currency={row.currency} />
                    </td>
                    <td className={CELL}>
                      <Money amount={row.expected} currency={row.currency} />
                    </td>
                    <td className={CELL}>
                      {row.closing_counted === null ? (
                        <span className="text-muted">
                          {t(row.closed_automatically ? "reports.notCounted" : "reports.stillOpen")}
                        </span>
                      ) : (
                        <Counted
                          counted={row.closing_counted}
                          difference={row.closing_difference ?? "0.00"}
                          explanation={row.closing_explanation}
                          currency={row.currency}
                        />
                      )}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </TableScroll>
        </>
      )}
    </section>
  );
}
