import { useState } from "react";
import type { ReactNode } from "react";
import { Link } from "react-router";

import { usePagedList } from "../api/paging";
import { budgetVouchers, collectedBehind, useBudget } from "../api/registry";
import type { Budget, BudgetVoucher } from "../api/registry";
import { formatAmount, formatCount, formatDate, formatDateTime, formatMonth } from "../design/format";
import { t } from "../i18n";
import { Alert } from "../ui/Alert";
import { Latin } from "../ui/Facts";
import { Field } from "../ui/Field";
import { Money, currencyName } from "../ui/Money";
import { Pager } from "../ui/Pager";
import { TableScroll } from "../ui/TableScroll";
import { BehindHeading, CARD, CELL, useFilters } from "./registryParts";

type Line = Budget["revenue"][number];

const CREDITED = "credited";

/** A month as a month input writes it, YYYY-MM, from its first day. */
function monthOf(day: string): string {
  return day.slice(0, 7);
}

/** One side of the month, each line opening the documents it is made of. */
function Side({
  title,
  lines,
  base,
  opens,
}: {
  title: string;
  lines: Line[];
  base: string;
  opens: (line: Line) => string;
}) {
  return (
    <>
      <h3 className="m-0 text-base font-semibold text-heading">{title}</h3>
      <TableScroll label={title}>
        <table className="w-full border-collapse text-base">
          <caption className="sr-only">{title}</caption>
          <thead>
            <tr className="text-sm text-muted">
              {[t("reports.line"), t("reports.amount"), t("reports.baseWorth")].map((column) => (
                <th key={column} scope="col" className={CELL}>
                  {column}
                </th>
              ))}
            </tr>
          </thead>
          <tbody>
            {lines.map((line) => (
              <tr key={`${line.key}-${line.currency}`}>
                <th scope="row" className={`${CELL} font-normal`}>
                  {line.name}
                </th>
                <td className={CELL}>
                  <Link
                    to={opens(line)}
                    className="text-link"
                    aria-label={`${line.name}: ${formatAmount(line.amount)} ${currencyName(line.currency)}`}
                  >
                    <Money amount={line.amount} currency={line.currency} />
                  </Link>
                </td>
                <td className={CELL}>
                  {line.base_amount === null ? (
                    <span className="text-muted">{t("reports.noRate")}</span>
                  ) : (
                    <Money amount={line.base_amount} currency={base} />
                  )}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </TableScroll>
    </>
  );
}

function inBase(found: Budget): ReactNode {
  if (found.base_revenue === null || found.base_spending === null || found.base_net === null) {
    return <Alert tone="warning">{t("reports.baseUnknown")}</Alert>;
  }
  const base = found.base_currency;
  return (
    <p className="m-0 text-base" aria-label={t("reports.inBase")}>
      {t("reports.inBase")}: {t("reports.revenue")} <Money amount={found.base_revenue} currency={base} /> ·{" "}
      {t("reports.spending")} <Money amount={found.base_spending} currency={base} /> · {t("reports.net")}{" "}
      <Money amount={found.base_net} currency={base} />
    </p>
  );
}

/**
 * The finance manager's monthly budget: the month's revenue from students by fee and its
 * spending by kind, each currency on its own, what each is worth in the base currency at
 * the rate of its documents, and what is left in each. Revenue opens its receipts and
 * spending its vouchers.
 */
export function BudgetReport() {
  const [month, setMonth] = useState("");
  const report = useBudget(month);
  const found = report.data;
  const nothing = found && found.revenue.length === 0 && found.spending.length === 0;

  return (
    <section aria-labelledby="report-budget" className={CARD}>
      <h2 id="report-budget" className="m-0 text-lg font-semibold text-heading">
        {t("reports.budget")}
      </h2>
      <p className="m-0 text-sm text-muted">{t("reports.budgetIntro")}</p>
      <div className="flex flex-wrap items-end gap-3" data-print="hide">
        <Field
          id="report-budget-month"
          type="month"
          label={t("reports.month")}
          className="max-w-xs"
          value={month}
          onChange={(event) => setMonth(event.target.value)}
        />
      </div>
      {found && (
        <p className="m-0 text-sm" aria-label={t("reports.filters")}>
          {t("reports.month")}: {formatMonth(found.since)} · {t("reports.extractedAt")}:{" "}
          {formatDateTime(found.extracted_at)}
        </p>
      )}

      {report.error && <Alert tone="danger">{report.error.message}</Alert>}
      {report.isPending && <p className="m-0 text-muted" role="status">{t("common.loading")}</p>}
      {nothing && <p className="m-0 text-muted">{t("reports.noBudget")}</p>}
      {found && !nothing && (
        <>
          <Side
            title={t("reports.revenue")}
            lines={found.revenue}
            base={found.base_currency}
            opens={(line) =>
              collectedBehind({
                from: found.since,
                to: found.until,
                ...(line.key === CREDITED ? { credited: "1" } : { fee: line.key }),
                currency: line.currency,
              })
            }
          />
          <Side
            title={t("reports.spending")}
            lines={found.spending}
            base={found.base_currency}
            opens={(line) =>
              budgetVouchers({ month: monthOf(found.since), type: line.key, currency: line.currency })
            }
          />
          <TableScroll label={t("reports.budgetTotals")}>
            <table className="w-full border-collapse text-base">
              <caption className="sr-only">{t("reports.budgetTotals")}</caption>
              <thead>
                <tr className="text-sm text-muted">
                  {[t("reports.currency"), t("reports.revenue"), t("reports.spending"), t("reports.net")].map(
                    (column) => (
                      <th key={column} scope="col" className={CELL}>
                        {column}
                      </th>
                    ),
                  )}
                </tr>
              </thead>
              <tbody>
                {found.totals.map((row) => (
                  <tr key={row.currency}>
                    <th scope="row" className={`${CELL} font-normal`}>
                      {currencyName(row.currency)}
                    </th>
                    <td className={CELL}>
                      <Money amount={row.revenue} currency={row.currency} />
                    </td>
                    <td className={CELL}>
                      <Money amount={row.spending} currency={row.currency} />
                    </td>
                    <td className={`${CELL} font-semibold`}>
                      <Money amount={row.net} currency={row.currency} />
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </TableScroll>
          {inBase(found)}
        </>
      )}
    </section>
  );
}

const VOUCHER_PARAMS = ["month", "type", "currency"] as const;

/** The vouchers behind one spending number of the budget, in the order they were paid. */
export function BudgetVouchersPage() {
  const filters = useFilters(VOUCHER_PARAMS);
  const vouchers = usePagedList<BudgetVoucher>(
    ["reports", "budget", "vouchers"],
    "/reports/budget/vouchers/",
    filters,
  );
  const first = vouchers.data?.results[0];

  return (
    <>
      <BehindHeading title={t("reports.budgetVouchers")} focus={vouchers.top} />
      <p className="m-0 text-sm" aria-label={t("reports.filters")}>
        {filters.month && (
          <>
            {t("reports.month")}: {formatMonth(`${filters.month}-01`)}
          </>
        )}
        {filters.type && first && (
          <>
            {" "}
            · {t("reports.expenseType")}: {first.type_name}
          </>
        )}
        {filters.currency && (
          <>
            {" "}
            · {t("reports.currency")}: {currencyName(filters.currency)}
          </>
        )}
      </p>

      {vouchers.error && <Alert tone="danger">{vouchers.error.message}</Alert>}
      {vouchers.isPending && <p className="m-0 text-muted" role="status">{t("common.loading")}</p>}
      {vouchers.data && (
        <p className="m-0 text-sm text-muted" role="status">
          {t("reports.count")}: {formatCount(vouchers.data.count)}
        </p>
      )}
      {vouchers.data?.count === 0 && <p className="m-0 text-muted">{t("reports.noVouchers")}</p>}
      {vouchers.data && vouchers.data.count > 0 && (
        <TableScroll label={t("reports.budgetVouchers")}>
          <table className="w-full border-collapse text-base">
            <caption className="sr-only">{t("reports.budgetVouchers")}</caption>
            <thead>
              <tr className="text-sm text-muted">
                {[
                  t("reports.voucher"),
                  t("reports.expenseType"),
                  t("reports.payee"),
                  t("reports.amount"),
                  t("reports.approvalRef"),
                ].map((column) => (
                  <th key={column} scope="col" className={CELL}>
                    {column}
                  </th>
                ))}
              </tr>
            </thead>
            <tbody>
              {vouchers.data.results.map((row) => (
                <tr key={row.id}>
                  <th scope="row" className={`${CELL} font-normal`}>
                    <Link to={`/expenses/vouchers/${row.id}`} className="text-link">
                      <Latin>{row.number}</Latin>
                    </Link>
                    <span className="block text-sm text-muted">{formatDate(row.business_date)}</span>
                  </th>
                  <td className={CELL}>{row.type_name}</td>
                  <td className={CELL}>
                    {row.payee}
                    <span className="block text-sm text-muted">{row.purpose}</span>
                  </td>
                  <td className={CELL}>
                    <Money amount={row.amount} currency={row.currency} />
                  </td>
                  <td className={CELL}>{row.approval_reference}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </TableScroll>
      )}
      <Pager page={vouchers.page} pages={vouchers.pages} onPage={vouchers.goTo} />
    </>
  );
}
