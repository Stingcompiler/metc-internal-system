import { useState } from "react";
import { Link } from "react-router";

import { collectedBehind, useCollectionComparison } from "../api/registry";
import type { CollectionComparison as Report } from "../api/registry";
import { formatAmount, formatDateTime } from "../design/format";
import { t } from "../i18n";
import { Alert } from "../ui/Alert";
import { Latin } from "../ui/Facts";
import { Money, currencyName } from "../ui/Money";
import { SelectField } from "../ui/SelectField";
import { TableScroll } from "../ui/TableScroll";
import { CARD, CELL, useDepartments } from "./registryParts";

type Bar = { key: string; label: string; amount: string | null; currency: string };

/**
 * A plain bar for each year, as long as its amount against the year that took in the most.
 * The bars only draw what the table beside them says; the amounts are written next to them.
 */
function Bars({ label, bars }: { label: string; bars: Bar[] }) {
  const most = Math.max(...bars.map((bar) => Number(bar.amount ?? 0)), 0);
  return (
    <figure className="m-0 grid gap-2" aria-label={label}>
      {bars.map((bar) => {
        const share = bar.amount === null || most === 0 ? 0 : (Number(bar.amount) / most) * 100;
        return (
          <div key={bar.key} className="grid grid-cols-[6rem_1fr] items-center gap-2 text-sm">
            <Latin>{bar.label}</Latin>
            <div className="grid gap-1">
              <svg aria-hidden="true" className="h-3 w-full" data-testid={`bar-${bar.key}`}>
                <rect width="100%" height="100%" className="fill-line" rx="2" />
                <rect width={`${share}%`} height="100%" className="fill-primary" rx="2" />
              </svg>
              <span>
                {bar.amount === null ? t("reports.noRateYear") : <Money amount={bar.amount} currency={bar.currency} />}
              </span>
            </div>
          </div>
        );
      })}
    </figure>
  );
}

/** What one currency's receipts took in, department by department and year by year. */
function CurrencyPart({
  found,
  currency,
  filters,
}: {
  found: Report;
  currency: string;
  filters: Record<string, string>;
}) {
  const cells = found.cells.filter((cell) => cell.currency === currency);
  const totals = found.totals.filter((total) => total.currency === currency);
  const name = currencyName(currency);
  const title = `${t("reports.comparisonIn")} ${name}`;
  const yearName = (id: number) => found.years.find((year) => year.id === id)?.name ?? "";
  const opens = (amount: string, to: Record<string, string>, label: string) => (
    <Link
      to={collectedBehind({ ...filters, ...to, currency })}
      className="text-link"
      aria-label={`${label}: ${formatAmount(amount)} ${name}`}
    >
      <Money amount={amount} currency={currency} />
    </Link>
  );

  return (
    <>
      <h3 className="m-0 text-base font-semibold text-heading">{title}</h3>
      <Bars
        label={`${title} · ${t("reports.comparisonBars")}`}
        bars={totals.map((total) => ({
          key: `${currency}-${total.year}`,
          label: yearName(total.year),
          amount: total.amount,
          currency,
        }))}
      />
      <TableScroll label={title}>
        <table className="w-full border-collapse text-base">
          <caption className="sr-only">{title}</caption>
          <thead>
            <tr className="text-sm text-muted">
              <th scope="col" className={CELL}>
                {t("reports.department")}
              </th>
              {found.years.map((year) => (
                <th key={year.id} scope="col" className={CELL}>
                  <Latin>{year.name}</Latin>
                </th>
              ))}
            </tr>
          </thead>
          <tbody>
            {found.departments
              .filter((department) => cells.some((cell) => cell.department === department.id))
              .map((department) => (
                <tr key={department.id}>
                  <th scope="row" className={`${CELL} font-normal`}>
                    {department.name}
                  </th>
                  {found.years.map((year) => {
                    const cell = cells.find((one) => one.department === department.id && one.year === year.id);
                    return (
                      <td key={year.id} className={CELL}>
                        {cell
                          ? opens(
                              cell.amount,
                              { year: String(year.id), department: String(department.id) },
                              `${department.name} · ${year.name}`,
                            )
                          : "—"}
                      </td>
                    );
                  })}
                </tr>
              ))}
          </tbody>
          <tfoot>
            <tr className="font-semibold">
              <th scope="row" className={CELL}>
                {t("reports.total")}
              </th>
              {found.years.map((year) => {
                const total = totals.find((one) => one.year === year.id);
                return (
                  <td key={year.id} className={CELL}>
                    {total
                      ? opens(total.amount, { year: String(year.id) }, `${t("reports.total")} · ${year.name}`)
                      : "—"}
                  </td>
                );
              })}
            </tr>
          </tfoot>
        </table>
      </TableScroll>
    </>
  );
}

/**
 * Finance's collection compared by year and department: plain bars of each year's total in
 * each currency, a table of every department's year as their alternative, and every year
 * worth its receipts in the base currency at the rate when each was posted. A year is the
 * year of the receipt's permit. Every amount opens the receipts it is made of.
 */
export function CollectionComparison() {
  const departments = useDepartments();
  const [department, setDepartment] = useState("");
  const filters: Record<string, string> = {};
  if (department) filters.department = department;
  const report = useCollectionComparison(filters);
  const found = report.data;
  const departmentName = departments.data?.find((one) => String(one.id) === department)?.name;
  const currencies = [...new Set(found?.totals.map((total) => total.currency) ?? [])];

  return (
    <section aria-labelledby="report-comparison" className={CARD}>
      <h2 id="report-comparison" className="m-0 text-lg font-semibold text-heading">
        {t("reports.comparison")}
      </h2>
      <p className="m-0 text-sm text-muted">{t("reports.comparisonIntro")}</p>
      <div className="flex flex-wrap gap-3" data-print="hide">
        <SelectField
          id="report-comparison-department"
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
      {found && (
        <p className="m-0 text-sm" aria-label={t("reports.filters")}>
          {t("reports.department")}: {departmentName ?? t("reports.allDepartments")} · {t("reports.extractedAt")}:{" "}
          {formatDateTime(found.extracted_at)}
        </p>
      )}

      {report.error && <Alert tone="danger">{report.error.message}</Alert>}
      {report.isPending && <p className="m-0 text-muted" role="status">{t("common.loading")}</p>}
      {found?.years.length === 0 && <p className="m-0 text-muted">{t("reports.noComparison")}</p>}
      {found && found.years.length > 0 && (
        <>
          {currencies.map((currency) => (
            <CurrencyPart key={currency} found={found} currency={currency} filters={filters} />
          ))}
          <h3 className="m-0 text-base font-semibold text-heading">
            {t("reports.comparisonInBase")} {currencyName(found.base_currency)}
          </h3>
          <p className="m-0 text-sm text-muted">{t("reports.comparisonBaseNote")}</p>
          <Bars
            label={`${t("reports.comparisonInBase")} ${currencyName(found.base_currency)}`}
            bars={found.base_totals.map((total) => ({
              key: `base-${total.year}`,
              label: found.years.find((year) => year.id === total.year)?.name ?? "",
              amount: total.amount,
              currency: found.base_currency,
            }))}
          />
        </>
      )}
    </section>
  );
}
