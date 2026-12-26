import { useQuery } from "@tanstack/react-query";
import { Printer } from "lucide-react";
import { useEffect, useRef } from "react";
import { Link, useSearchParams } from "react-router";

import { api } from "../api/client";
import type { Schemas } from "../api/client";
import { PAYMENT_STATUS, standingKey } from "../api/students";
import { formatCount, formatDateTime } from "../design/format";
import { STATUS } from "../design/status";
import { t } from "../i18n";
import { Alert } from "../ui/Alert";
import { Button } from "../ui/Button";
import { Latin } from "../ui/Facts";
import { Money } from "../ui/Money";
import { CELL as SCREEN_CELL } from "./registryParts";

// Tighter on paper, so a sheet holds more rows; a number or a year never breaks across lines.
const CELL = `${SCREEN_CELL} print:px-1 print:py-1`;
const KEEP = "whitespace-nowrap";

type Printed = Schemas["PrintedList"];

/** The filters of the student list this page prints, and nothing else from its address. */
const FILTERS = [
  "q",
  "department",
  "program",
  "year",
  "study_year",
  "semester",
  "status",
  "registration",
  "owes",
  "order",
];

/**
 * The student list as it is narrowed, every page of it, laid out to print on A4 across, or to
 * save as PDF from the browser's print window. The server keeps each opening in the audit log.
 */
export function StudentsPrintPage() {
  const [params] = useSearchParams();
  const filters = new URLSearchParams();
  for (const name of FILTERS) {
    const value = params.get(name);
    if (value) filters.set(name, value);
  }
  const query = filters.toString();
  const printed = useQuery({
    queryKey: ["students", "print", query],
    queryFn: () => api<Printed>(`/fees/students/print/${query ? `?${query}` : ""}`),
    // Each opening is a row in the log: the page does not ask again on its own.
    staleTime: Infinity,
    refetchOnWindowFocus: false,
    retry: false,
  });
  const top = useRef<HTMLHeadingElement>(null);
  useEffect(() => top.current?.focus(), []);
  const data = printed.data;

  return (
    <div className="grid gap-4 print-across">
      <Link to="/students" className="text-base text-link" data-print="hide">
        {t("print.backToStudents")}
      </Link>
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div className="grid gap-1">
          <p className="m-0 text-sm font-semibold text-heading">{t("app.name")}</p>
          <h1 ref={top} tabIndex={-1} className="m-0 text-xl font-bold text-heading wide:text-2xl">
            {t("print.studentsTitle")}
          </h1>
        </div>
        <Button variant="secondary" disabled={!data} onClick={() => window.print()}>
          <Printer aria-hidden="true" className="size-4" />
          {t("reports.print")}
        </Button>
      </div>
      <p className="m-0 text-sm text-muted" data-print="hide">
        {t("print.pdfHint")}
      </p>

      {printed.error && <Alert tone="danger">{printed.error.message}</Alert>}
      {printed.isPending && <p className="m-0 text-muted" role="status">{t("common.loading")}</p>}
      {data && (
        <p className="m-0 text-sm" aria-label={t("reports.filters")}>
          {data.filters.length > 0 ? data.filters.join(" · ") : t("print.noFilters")} ·{" "}
          {t("reports.extractedAt")}: {formatDateTime(data.taken_at)} · {t("print.takenBy")}:{" "}
          {data.taken_by} · {t("students.count")}: {formatCount(data.students)}
          {/* A student with two enrollments is two rows: then the rows are said apart. */}
          {data.count !== data.students && (
            <>
              {" "}
              · {t("print.rows")}: {formatCount(data.count)}
            </>
          )}
        </p>
      )}
      {data && data.count === 0 && <p className="m-0 text-muted">{t("students.noMatch")}</p>}
      {data && data.count > 0 && (
        <div className="overflow-x-auto print:overflow-visible">
          <table aria-label={t("print.studentsTitle")} className="w-full border-collapse text-sm print:text-[9pt]">
            <thead>
              <tr className="text-heading">
                <th scope="col" className={CELL}>{t("student.systemNo")}</th>
                <th scope="col" className={CELL}>{t("students.col.name")}</th>
                <th scope="col" className={CELL}>{t("student.universityNo")}</th>
                <th scope="col" className={CELL}>{t("programs.department")}</th>
                <th scope="col" className={CELL}>{t("enrollment.program")}</th>
                <th scope="col" className={CELL}>{t("students.col.year")}</th>
                <th scope="col" className={CELL}>{t("students.col.standing")}</th>
                <th scope="col" className={CELL}>{t("students.col.where")}</th>
                <th scope="col" className={CELL}>{t("print.lastTerm")}</th>
                <th scope="col" className={CELL}>{t("students.col.registration")}</th>
                <th scope="col" className={`${CELL} text-end`}>{t("students.col.owed")}</th>
              </tr>
            </thead>
            <tbody>
              {data.rows.map((row, index) => (
                <tr key={`${row.system_no}-${index}`} className="break-inside-avoid">
                  <td className={`${CELL} ${KEEP}`}><Latin>{row.system_no}</Latin></td>
                  <td className={`${CELL} font-semibold`}>{row.name_ar}</td>
                  <td className={`${CELL} ${KEEP}`}>{row.university_no ? <Latin>{row.university_no}</Latin> : "—"}</td>
                  <td className={CELL}>{row.department}</td>
                  <td className={CELL}>{row.program}</td>
                  <td className={`${CELL} ${KEEP}`}><Latin>{row.admission_year}</Latin></td>
                  <td className={CELL}>{t(STATUS[standingKey(row.admin_status)].label)}</td>
                  <td className={`${CELL} ${KEEP}`}>
                    {row.level_no !== null && row.semester_no !== null
                      ? `${formatCount(row.level_no)} · ${formatCount(row.semester_no)}`
                      : "—"}
                  </td>
                  <td className={`${CELL} ${KEEP}`}>
                    {row.term_year ? (
                      <>
                        {row.term_half_label} <Latin>{row.term_year}</Latin>
                      </>
                    ) : (
                      "—"
                    )}
                  </td>
                  <td className={CELL}>
                    {row.payment_status
                      ? t(STATUS[PAYMENT_STATUS[row.payment_status]].label)
                      : t("students.col.notYet")}
                  </td>
                  <td className={`${CELL} text-end`}>
                    <Money amount={row.owed} currency={row.currency} />
                  </td>
                </tr>
              ))}
              {/* At the end of the rows, not in a footer: a footer would print on every sheet. */}
              {data.totals.map((total) => (
                <tr key={total.currency} className="break-inside-avoid font-bold text-heading">
                  <th scope="row" colSpan={10} className={CELL}>
                    {t("print.totalOwed")}
                  </th>
                  <td className={`${CELL} text-end`}>
                    <Money amount={total.owed} currency={total.currency} />
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </div>
  );
}
