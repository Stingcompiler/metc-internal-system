import { useQuery } from "@tanstack/react-query";
import { useState } from "react";
import { Link, useSearchParams } from "react-router";

import { api } from "../api/client";
import type { Schemas } from "../api/client";
import { useYears } from "../api/college";
import { usePagedList } from "../api/paging";
import {
  REGISTRATION_PAYMENTS,
  registrationsBehind,
  useStudentCounts,
} from "../api/registry";
import type { RegistrationBehind, RegistrationCount, RegistrationPayment } from "../api/registry";
import { PAYMENT_STATUS } from "../api/students";
import { formatCount, formatDateTime } from "../design/format";
import { t } from "../i18n";
import { useAccount } from "../session/SessionProvider";
import { Alert } from "../ui/Alert";
import { Button } from "../ui/Button";
import { Latin } from "../ui/Facts";
import { Pager } from "../ui/Pager";
import { SelectField } from "../ui/SelectField";
import { StatusBadge } from "../ui/StatusBadge";

const CARD = "grid gap-3 rounded-control border border-line bg-surface p-4";
const CELL = "border-b border-line px-2 py-2 text-start";

/** Every term of the college, the latest first, named by its year. */
function useTermChoices() {
  const years = useYears();
  return [...(years.data ?? [])]
    .sort((one, other) => other.start_year - one.start_year)
    .flatMap((year) =>
      [...year.terms]
        .sort((one, other) => other.half - one.half)
        .map((term) => ({
          id: String(term.id),
          label: `${year.name} · ${term.half_label}`,
          year_name: year.name,
          half_label: term.half_label,
        })),
    );
}

/** A term in an Arabic line: its half, then its year kept left to right. */
function TermName({ term }: { term: { year_name: string; half_label: string } }) {
  return (
    <>
      {term.half_label} <Latin>{term.year_name}</Latin>
    </>
  );
}

function useDepartments() {
  const me = useAccount();
  return useQuery({
    queryKey: ["departments", me.id],
    queryFn: () => api<Schemas["Department"][]>("/college/departments/"),
  });
}

/** A count that opens the registrations it counts, or a plain zero. */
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

function totalOf(row: RegistrationCount): number {
  return row.unregistered + row.registered + row.fully_registered;
}

/**
 * The registry's student counts for a term: each program's semesters by how far each
 * registration is paid, every number opening the registrations it is made of.
 */
export function StudentCountsReport() {
  const terms = useTermChoices();
  const departments = useDepartments();
  const [term, setTerm] = useState("");
  const [department, setDepartment] = useState("");
  const filters: Record<string, string> = {};
  if (term) filters.term = term;
  if (department) filters.department = department;
  const report = useStudentCounts(filters);

  const counted = report.data?.term;
  const rows = report.data?.rows ?? [];
  const departmentName = departments.data?.find((one) => String(one.id) === department)?.name;
  // What every number of the report is narrowed to: the term counted and the department.
  const base: Record<string, string> = counted ? { term: String(counted.id) } : {};
  if (department) base.department = department;

  function opening(row: RegistrationCount, payment?: RegistrationPayment): string {
    const narrowed: Record<string, string> = {
      ...base,
      program: String(row.program),
      semester: String(row.semester_no),
    };
    if (payment) narrowed.payment = payment;
    return registrationsBehind(narrowed);
  }

  return (
    <section aria-labelledby="report-students" className={CARD}>
      <h2 id="report-students" className="m-0 text-lg font-semibold text-heading">
        {t("reports.students")}
      </h2>
      <p className="m-0 text-sm text-muted">{t("reports.studentsIntro")}</p>
      <div className="flex flex-wrap gap-3" data-print="hide">
        <SelectField
          id="report-students-term"
          label={t("reports.term")}
          className="max-w-xs"
          value={term}
          onChange={(event) => setTerm(event.target.value)}
        >
          <option value="">{t("reports.latestTerm")}</option>
          {terms.map((one) => (
            <option key={one.id} value={one.id}>
              {one.label}
            </option>
          ))}
        </SelectField>
        <SelectField
          id="report-students-department"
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
      {report.data && (
        <p className="m-0 text-sm" aria-label={t("reports.filters")}>
          {t("reports.term")}: {counted ? <TermName term={counted} /> : "—"} ·{" "}
          {t("reports.department")}:{" "}
          {departmentName ?? t("reports.allDepartments")} · {t("reports.extractedAt")}:{" "}
          {formatDateTime(report.data.extracted_at)}
        </p>
      )}

      {report.error && <Alert tone="danger">{report.error.message}</Alert>}
      {report.isPending && <p className="m-0 text-muted">{t("common.loading")}</p>}
      {report.data && !counted && <p className="m-0 text-muted">{t("reports.noTerm")}</p>}
      {report.data && counted && rows.length === 0 && (
        <p className="m-0 text-muted">{t("reports.noStudents")}</p>
      )}
      {report.data && rows.length > 0 && (
        <>
          <div className="overflow-x-auto">
            <table className="w-full border-collapse text-base">
              <caption className="sr-only">{t("reports.students")}</caption>
              <thead>
                <tr className="text-sm text-muted">
                  <th scope="col" className={CELL}>
                    {t("reports.program")}
                  </th>
                  <th scope="col" className={CELL}>
                    {t("reports.level")}
                  </th>
                  <th scope="col" className={CELL}>
                    {t("reports.semester")}
                  </th>
                  {REGISTRATION_PAYMENTS.map((payment) => (
                    <th key={payment} scope="col" className={CELL}>
                      {t(PAYMENT_STATUS[payment])}
                    </th>
                  ))}
                  <th scope="col" className={CELL}>
                    {t("reports.registrations")}
                  </th>
                </tr>
              </thead>
              <tbody>
                {rows.map((row) => {
                  const name = `${row.program_name} · ${t("reports.semester")} ${formatCount(row.semester_no)}`;
                  return (
                    <tr key={`${row.program}-${row.semester_no}`}>
                      <th scope="row" className={`${CELL} font-normal`}>
                        {row.program_name}
                        <span className="block text-sm text-muted">{row.department_name}</span>
                      </th>
                      <td className={CELL}>{formatCount(row.level_no)}</td>
                      <td className={CELL}>{formatCount(row.semester_no)}</td>
                      {REGISTRATION_PAYMENTS.map((payment) => (
                        <td key={payment} className={CELL}>
                          <Opens
                            count={row[payment]}
                            to={opening(row, payment)}
                            label={`${name} · ${t(PAYMENT_STATUS[payment])}`}
                          />
                        </td>
                      ))}
                      <td className={CELL}>
                        <Opens count={totalOf(row)} to={opening(row)} label={name} />
                      </td>
                    </tr>
                  );
                })}
              </tbody>
              <tfoot>
                <tr className="font-semibold">
                  <th scope="row" className={CELL} colSpan={3}>
                    {t("reports.total")}
                  </th>
                  {REGISTRATION_PAYMENTS.map((payment) => (
                    <td key={payment} className={CELL}>
                      <Opens
                        count={report.data[payment]}
                        to={registrationsBehind({ ...base, payment })}
                        label={`${t("reports.total")} · ${t(PAYMENT_STATUS[payment])}`}
                      />
                    </td>
                  ))}
                  <td className={CELL}>
                    <Opens
                      count={rows.reduce((sum, row) => sum + totalOf(row), 0)}
                      to={registrationsBehind(base)}
                      label={`${t("reports.total")} · ${t("reports.registrations")}`}
                    />
                  </td>
                </tr>
              </tfoot>
            </table>
          </div>
          <p className="m-0 text-base">
            {t("reports.studentsTotal")}: <strong>{formatCount(report.data.students)}</strong> ·{" "}
            <span className="text-sm text-muted">{t("reports.studentsOnce")}</span>
          </p>
        </>
      )}
    </section>
  );
}

const PARAMS = ["term", "department", "program", "semester", "payment"] as const;

/** The registrations behind one number of the counts, by the student's name, a page at a time. */
export function StudentRegistrationsPage() {
  const [params] = useSearchParams();
  const terms = useTermChoices();
  const filters: Record<string, string> = {};
  for (const name of PARAMS) {
    const value = params.get(name);
    if (value) filters[name] = value;
  }
  const registrations = usePagedList<RegistrationBehind>(
    ["reports", "students", "registrations"],
    "/reports/students/registrations/",
    filters,
  );
  const first = registrations.data?.results[0];
  const chosen = terms.find((one) => one.id === filters.term);
  const payment = REGISTRATION_PAYMENTS.find((one) => one === filters.payment);

  return (
    <>
      <Link to="/reports" className="text-base text-link" data-print="hide">
        {t("reports.backToReports")}
      </Link>
      <div className="flex flex-wrap items-center justify-between gap-3">
        <h1
          ref={registrations.top}
          tabIndex={-1}
          className="m-0 text-xl font-bold text-heading"
        >
          {t("reports.registrationsBehind")}
        </h1>
        <Button variant="secondary" onClick={() => window.print()}>
          {t("reports.print")}
        </Button>
      </div>
      <p className="m-0 text-sm" aria-label={t("reports.filters")}>
        {t("reports.term")}: {chosen ? <TermName term={chosen} /> : t("reports.latestTerm")}
        {filters.department && first && (
          <>
            {" "}
            · {t("reports.department")}: {first.department_name}
          </>
        )}
        {filters.program && first && (
          <>
            {" "}
            · {t("reports.program")}: {first.program_name}
          </>
        )}
        {filters.semester && (
          <>
            {" "}
            · {t("reports.semester")}: {formatCount(Number(filters.semester))}
          </>
        )}{" "}
        · {t("reports.registrationStatus")}:{" "}
        {payment ? t(PAYMENT_STATUS[payment]) : t("reports.allStatuses")}
      </p>

      {registrations.error && <Alert tone="danger">{registrations.error.message}</Alert>}
      {registrations.isPending && <p className="m-0 text-muted">{t("common.loading")}</p>}
      {registrations.data && (
        <p className="m-0 text-sm text-muted" role="status">
          {t("reports.count")}: {formatCount(registrations.data.count)}
        </p>
      )}
      {registrations.data?.count === 0 && (
        <p className="m-0 text-muted">{t("reports.noRegistrations")}</p>
      )}
      {registrations.data && registrations.data.count > 0 && (
        <div className="overflow-x-auto">
          <table className="w-full border-collapse text-base">
            <caption className="sr-only">{t("reports.registrationsBehind")}</caption>
            <thead>
              <tr className="text-sm text-muted">
                <th scope="col" className={CELL}>
                  {t("reports.student")}
                </th>
                <th scope="col" className={CELL}>
                  {t("reports.program")}
                </th>
                <th scope="col" className={CELL}>
                  {t("reports.semester")}
                </th>
                <th scope="col" className={CELL}>
                  {t("reports.kind")}
                </th>
                <th scope="col" className={CELL}>
                  {t("reports.registrationStatus")}
                </th>
              </tr>
            </thead>
            <tbody>
              {registrations.data.results.map((row) => (
                <tr key={row.id}>
                  <th scope="row" className={`${CELL} font-normal`}>
                    <Link to={`/students/${row.student}`} className="text-link">
                      {row.name_ar}
                    </Link>
                    <span className="block text-sm text-muted">
                      <Latin>{row.system_no}</Latin>
                    </span>
                  </th>
                  <td className={CELL}>
                    {row.program_name}
                    <span className="block text-sm text-muted">{row.department_name}</span>
                  </td>
                  <td className={CELL}>
                    {formatCount(row.semester_no)}
                    <span className="block text-sm text-muted">
                      {t("reports.level")} {formatCount(row.level_no)}
                    </span>
                  </td>
                  <td className={CELL}>{row.kind_label}</td>
                  <td className={CELL}>
                    <StatusBadge status={PAYMENT_STATUS[row.payment_status]} />
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
      <Pager page={registrations.page} pages={registrations.pages} onPage={registrations.goTo} />
    </>
  );
}
