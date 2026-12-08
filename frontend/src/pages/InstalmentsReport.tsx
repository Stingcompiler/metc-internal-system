import { useState } from "react";
import { Link } from "react-router";

import { usePagedList } from "../api/paging";
import { advancePaid, instalmentPermits, useInstalments } from "../api/registry";
import type { AdvancePaid, InstalmentPermit, InstalmentsReport as Report } from "../api/registry";
import { formatCount, formatDate, formatDateTime } from "../design/format";
import { t } from "../i18n";
import { Alert } from "../ui/Alert";
import { Latin } from "../ui/Facts";
import { Money, currencyName } from "../ui/Money";
import { Pager } from "../ui/Pager";
import { SelectField } from "../ui/SelectField";
import { TableScroll } from "../ui/TableScroll";
import { BehindHeading, CARD, CELL, Opens, TermName, useDepartments, useFilters } from "./registryParts";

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

function termText(term: Report["advance"][number]["term"]): string {
  return `${term.half_label} ${term.year_name}`;
}

/**
 * Finance's instalments and advance payments: every live permit for a term's registration or
 * tuition share is a date the accounts act on, by how soon its last day comes, and an
 * instalment when it leaves something of its charges after it; then what students paid on a
 * term they are not registered in yet, by term. As it stands today; every count opens what
 * it is made of.
 */
export function InstalmentsReport() {
  const departments = useDepartments();
  const [department, setDepartment] = useState("");
  const filters: Record<string, string> = {};
  if (department) filters.department = department;
  const report = useInstalments(filters);
  const found = report.data;
  const departmentName = departments.data?.find((one) => String(one.id) === department)?.name;

  return (
    <section aria-labelledby="report-instalments" className={CARD}>
      <h2 id="report-instalments" className="m-0 text-lg font-semibold text-heading">
        {t("reports.instalments")}
      </h2>
      <p className="m-0 text-sm text-muted">{t("reports.instalmentsIntro")}</p>
      <div className="flex flex-wrap gap-3" data-print="hide">
        <SelectField
          id="report-instalments-department"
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
          {t("reports.department")}: {departmentName ?? t("reports.allDepartments")} · {t("reports.today")}:{" "}
          {formatDate(found.today)} · {t("reports.extractedAt")}: {formatDateTime(found.extracted_at)}
        </p>
      )}

      {report.error && <Alert tone="danger">{report.error.message}</Alert>}
      {report.isPending && <p className="m-0 text-muted" role="status">{t("common.loading")}</p>}
      {found && (
        <>
          <h3 className="m-0 text-base font-semibold text-heading">{t("reports.duePermits")}</h3>
          {found.due.length === 0 && <p className="m-0 text-muted">{t("reports.noDue")}</p>}
          {found.due.length > 0 && (
            <TableScroll label={t("reports.duePermits")}>
              <table className="w-full border-collapse text-base">
                <caption className="sr-only">{t("reports.duePermits")}</caption>
                <Columns
                  names={[
                    t("reports.dueWindow"),
                    t("reports.livePermits"),
                    t("reports.amount"),
                    t("reports.instalmentsCount"),
                    t("reports.leftAfter"),
                  ]}
                />
                <tbody>
                  {found.due.map((row) => {
                    const name = `${row.window_label} · ${currencyName(row.currency)}`;
                    const of = { ...filters, window: row.window, currency: row.currency };
                    return (
                      <tr key={`${row.window}-${row.currency}`}>
                        <th scope="row" className={`${CELL} font-normal`}>
                          {name}
                        </th>
                        <td className={CELL}>
                          <Opens
                            count={row.permits}
                            to={instalmentPermits(of)}
                            label={`${name} · ${t("reports.livePermits")}`}
                          />
                        </td>
                        <td className={CELL}>
                          <Money amount={row.amount} currency={row.currency} />
                        </td>
                        <td className={CELL}>
                          <Opens
                            count={row.instalments}
                            to={instalmentPermits({ ...of, partial: "1" })}
                            label={`${name} · ${t("reports.instalmentsCount")}`}
                          />
                        </td>
                        <td className={CELL}>
                          <Money amount={row.left_after} currency={row.currency} />
                        </td>
                      </tr>
                    );
                  })}
                </tbody>
              </table>
            </TableScroll>
          )}

          <h3 className="m-0 text-base font-semibold text-heading">{t("reports.advancePayments")}</h3>
          {found.advance.length === 0 && <p className="m-0 text-muted">{t("reports.noAdvance")}</p>}
          {found.advance.length > 0 && (
            <TableScroll label={t("reports.advancePayments")}>
              <table className="w-full border-collapse text-base">
                <caption className="sr-only">{t("reports.advancePayments")}</caption>
                <Columns names={[t("reports.term"), t("reports.holders"), t("reports.paidAhead")]} />
                <tbody>
                  {found.advance.map((row) => (
                    <tr key={`${row.term.id}-${row.currency}`}>
                      <th scope="row" className={`${CELL} font-normal`}>
                        <TermName term={row.term} />
                        <span className="block text-sm text-muted">{currencyName(row.currency)}</span>
                      </th>
                      <td className={CELL}>
                        <Opens
                          count={row.students}
                          to={advancePaid({ ...filters, term: String(row.term.id), currency: row.currency })}
                          label={`${termText(row.term)} · ${currencyName(row.currency)}`}
                        />
                      </td>
                      <td className={CELL}>
                        <Money amount={row.amount} currency={row.currency} />
                      </td>
                    </tr>
                  ))}
                </tbody>
                <tfoot>
                  {found.advance_totals.map((row) => (
                    <tr key={row.currency} className="font-semibold">
                      <th scope="row" className={CELL}>
                        {t("reports.total")} · {currencyName(row.currency)}
                      </th>
                      <td className={CELL}>{formatCount(row.students)}</td>
                      <td className={CELL}>
                        <Money amount={row.amount} currency={row.currency} />
                      </td>
                    </tr>
                  ))}
                </tfoot>
              </table>
            </TableScroll>
          )}
        </>
      )}
    </section>
  );
}

/** What a page behind a number was opened by, as one line. */
function FiltersLine({ parts }: { parts: string[] }) {
  if (parts.length === 0) return null;
  return (
    <p className="m-0 text-sm" aria-label={t("reports.filters")}>
      {parts.join(" · ")}
    </p>
  );
}

const PERMIT_PARAMS = ["department", "window", "currency", "partial"] as const;

/** The live permits behind one due number, the nearest last day first. */
export function InstalmentPermitsPage() {
  const filters = useFilters(PERMIT_PARAMS);
  const permits = usePagedList<InstalmentPermit>(
    ["reports", "instalments", "permits"],
    "/reports/instalments/permits/",
    filters,
  );
  const first = permits.data?.results[0];
  const parts: string[] = [];
  if (filters.department && first) parts.push(`${t("reports.department")}: ${first.department_name}`);
  if (filters.window && first) parts.push(`${t("reports.dueWindow")}: ${first.window_label}`);
  if (filters.currency) parts.push(`${t("reports.currency")}: ${currencyName(filters.currency)}`);
  if (filters.partial === "1") parts.push(t("reports.instalmentsOnly"));

  return (
    <>
      <BehindHeading title={t("reports.duePermitsBehind")} focus={permits.top} />
      <FiltersLine parts={parts} />
      {permits.error && <Alert tone="danger">{permits.error.message}</Alert>}
      {permits.isPending && <p className="m-0 text-muted" role="status">{t("common.loading")}</p>}
      {permits.data && (
        <p className="m-0 text-sm text-muted" role="status">
          {t("reports.count")}: {formatCount(permits.data.count)}
        </p>
      )}
      {permits.data?.count === 0 && <p className="m-0 text-muted">{t("reports.noDueRows")}</p>}
      {permits.data && permits.data.count > 0 && (
        <TableScroll label={t("reports.duePermitsBehind")}>
          <table className="w-full border-collapse text-base">
            <caption className="sr-only">{t("reports.duePermitsBehind")}</caption>
            <Columns
              names={[
                t("reports.permit"),
                t("reports.student"),
                t("reports.permitAmount"),
                t("reports.remainingOnCharges"),
                t("permit.expiresOn"),
              ]}
            />
            <tbody>
              {permits.data.results.map((row) => (
                <tr key={row.id}>
                  <th scope="row" className={`${CELL} font-normal`}>
                    <Link to={`/permits/${row.id}`} className="text-link">
                      <Latin>{row.number}</Latin>
                    </Link>
                    <span className="block text-sm text-muted">{row.kind_label}</span>
                  </th>
                  <td className={CELL}>
                    <Link to={`/students/${row.student}`} className="text-link">
                      {row.name_ar}
                    </Link>
                    <span className="block text-sm text-muted">
                      <Latin>{row.system_no}</Latin> · {row.department_name}
                    </span>
                  </td>
                  <td className={CELL}>
                    <Money amount={row.total} currency={row.currency} />
                  </td>
                  <td className={CELL}>
                    <Money amount={row.remaining} currency={row.currency} />
                  </td>
                  <td className={CELL}>
                    {formatDate(row.expires_on)}
                    <span className="block text-sm text-muted">{row.window_label}</span>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </TableScroll>
      )}
      <Pager page={permits.page} pages={permits.pages} onPage={permits.goTo} />
    </>
  );
}

const ADVANCE_PARAMS = ["department", "term", "currency"] as const;

/** The students behind one advance number, by term and then by name. */
export function AdvancePaidPage() {
  const filters = useFilters(ADVANCE_PARAMS);
  const students = usePagedList<AdvancePaid>(
    ["reports", "instalments", "advance"],
    "/reports/instalments/advance/",
    filters,
  );
  const first = students.data?.results[0];
  const parts: string[] = [];
  if (filters.department && first) parts.push(`${t("reports.department")}: ${first.department_name}`);
  if (filters.term && first) parts.push(`${t("reports.term")}: ${termText(first.term)}`);
  if (filters.currency) parts.push(`${t("reports.currency")}: ${currencyName(filters.currency)}`);

  return (
    <>
      <BehindHeading title={t("reports.advanceBehind")} focus={students.top} />
      <FiltersLine parts={parts} />
      {students.error && <Alert tone="danger">{students.error.message}</Alert>}
      {students.isPending && <p className="m-0 text-muted" role="status">{t("common.loading")}</p>}
      {students.data && (
        <p className="m-0 text-sm text-muted" role="status">
          {t("reports.count")}: {formatCount(students.data.count)}
        </p>
      )}
      {students.data?.count === 0 && <p className="m-0 text-muted">{t("reports.noDueRows")}</p>}
      {students.data && students.data.count > 0 && (
        <TableScroll label={t("reports.advanceBehind")}>
          <table className="w-full border-collapse text-base">
            <caption className="sr-only">{t("reports.advanceBehind")}</caption>
            <Columns
              names={[
                t("reports.student"),
                t("reports.term"),
                t("reports.registrationShare"),
                t("reports.tuitionShare"),
                t("reports.paidAhead"),
              ]}
            />
            <tbody>
              {students.data.results.map((row) => (
                <tr key={`${row.enrollment}-${row.term.id}`}>
                  <th scope="row" className={`${CELL} font-normal`}>
                    <Link to={`/students/${row.student}`} className="text-link">
                      {row.name_ar}
                    </Link>
                    <span className="block text-sm text-muted">
                      <Latin>{row.system_no}</Latin> · {row.department_name}
                    </span>
                  </th>
                  <td className={CELL}>
                    <TermName term={row.term} />
                  </td>
                  <td className={CELL}>
                    <Money amount={row.registration} currency={row.currency} />
                  </td>
                  <td className={CELL}>
                    <Money amount={row.tuition} currency={row.currency} />
                  </td>
                  <td className={CELL}>
                    <Money amount={row.paid} currency={row.currency} />
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </TableScroll>
      )}
      <Pager page={students.page} pages={students.pages} onPage={students.goTo} />
    </>
  );
}
