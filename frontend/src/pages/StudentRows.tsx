import { useQuery } from "@tanstack/react-query";
import { Link } from "react-router";

import { api } from "../api/client";
import type { Schemas } from "../api/client";
import { PAYMENT_STATUS, standingKey } from "../api/students";
import type { StudentBrief } from "../api/students";
import { formatCount } from "../design/format";
import { t } from "../i18n";
import { Alert } from "../ui/Alert";
import { Latin } from "../ui/Facts";
import { Money } from "../ui/Money";
import { StatusBadge } from "../ui/StatusBadge";
import { TableScroll } from "../ui/TableScroll";
import { useWide } from "../ui/useWide";

type Owed = Schemas["Owed"];

function Row({ student, owed }: { student: StudentBrief; owed: Map<number, Owed> | undefined }) {
  return (
    <Link
      to={`/students/${student.id}`}
      className="grid gap-1 card [--card-p:0.75rem] text-ink no-underline"
    >
      <span className="flex flex-wrap items-baseline justify-between gap-x-3">
        <span className="flex flex-wrap items-center gap-x-2 gap-y-1 font-semibold">
          {student.name_ar}
          {student.incomplete && <StatusBadge status="student.incomplete" />}
        </span>
        <Latin>{student.system_no}</Latin>
      </span>
      {student.enrollments.map((enrollment) => {
        const now = enrollment.current;
        const left = owed?.get(enrollment.id);
        return (
          // One line an enrollment, wrapping only when the screen runs out: the program, where
          // the student stands, and what is owed at its end (design review D-5).
          <span
            key={enrollment.id}
            className="flex flex-wrap items-center justify-between gap-x-3 gap-y-1 text-sm text-muted"
          >
            <span className="flex flex-wrap items-center gap-x-2 gap-y-1">
              <span>
                {enrollment.program_name} · <Latin>{enrollment.admission_year_name}</Latin>
              </span>
              <StatusBadge status={standingKey(enrollment.admin_status)} />
              {enrollment.docs_status === "pending" && (
                <StatusBadge status="admission.docsPending" />
              )}
              {now ? (
                <>
                  <span>
                    {t("students.level")} {formatCount(now.level_no)} · {t("students.semester")}{" "}
                    {formatCount(now.semester_no)} · <Latin>{now.year_name}</Latin>
                  </span>
                  {now.payment_status && (
                    <StatusBadge status={PAYMENT_STATUS[now.payment_status]} />
                  )}
                </>
              ) : (
                <span>{t("students.notRegistered")}</span>
              )}
            </span>
            {left && (
              <span className="text-ink">
                {t("students.owed")}: <Money amount={left.owed} currency={left.currency} />
              </span>
            )}
          </span>
        );
      })}
    </Link>
  );
}

const CELL = "border-b border-line py-2 text-start align-middle";
/**
 * What must read whole on one line: a number, a year, an amount, a heading. Not a name and
 * not a program: the college's own are long, and a line that cannot break pushes the last
 * column out of the card on a laptop's screen.
 */
const WHOLE = `${CELL} whitespace-nowrap`;

/**
 * The same page as a table on a wide screen: a row an enrollment, the number and the name
 * once for a student with two. What is owed closes the row, as it closes the card.
 */
function Table({ students, owed }: { students: StudentBrief[]; owed: Map<number, Owed> | undefined }) {
  return (
    <TableScroll label={t("students.list")}>
      <table className="w-full border-collapse text-sm [--cell-px:0.5rem]">
        <caption className="sr-only">{t("students.list")}</caption>
        <thead>
          <tr className="bg-neutral-bg text-sm text-heading">
            <th scope="col" className={WHOLE}>{t("student.systemNo")}</th>
            <th scope="col" className={WHOLE}>{t("students.col.name")}</th>
            <th scope="col" className={WHOLE}>{t("enrollment.program")}</th>
            <th scope="col" className={WHOLE}>{t("students.col.year")}</th>
            <th scope="col" className={WHOLE}>{t("students.col.standing")}</th>
            <th scope="col" className={WHOLE}>{t("students.col.where")}</th>
            <th scope="col" className={WHOLE}>{t("students.col.registration")}</th>
            <th scope="col" className={`${WHOLE} text-end`}>{t("students.col.owed")}</th>
          </tr>
        </thead>
        <tbody>
          {students.flatMap((student) => {
            const span = Math.max(student.enrollments.length, 1);
            const who = (
              <>
                <td rowSpan={span} className={WHOLE}>
                  <Latin>{student.system_no}</Latin>
                </td>
                <th scope="rowgroup" rowSpan={span} className={`${CELL} min-w-40 text-base font-semibold`}>
                  <Link to={`/students/${student.id}`} className="no-underline hover:underline">
                    {student.name_ar}
                  </Link>
                  {student.incomplete && (
                    <span className="mt-1 block font-normal">
                      <StatusBadge status="student.incomplete" />
                    </span>
                  )}
                </th>
              </>
            );
            if (student.enrollments.length === 0) {
              return [
                <tr key={student.id}>
                  {who}
                  <td colSpan={6} className={CELL} />
                </tr>,
              ];
            }
            return student.enrollments.map((enrollment, index) => {
              const now = enrollment.current;
              const left = owed?.get(enrollment.id);
              return (
                <tr key={enrollment.id}>
                  {index === 0 && who}
                  <td className={`${CELL} min-w-32`}>{enrollment.program_name}</td>
                  <td className={`${WHOLE} text-muted`}>
                    <Latin>{enrollment.admission_year_name}</Latin>
                  </td>
                  <td className={CELL}>
                    <span className="flex flex-wrap gap-1">
                      <StatusBadge status={standingKey(enrollment.admin_status)} />
                      {enrollment.docs_status === "pending" && (
                        <StatusBadge status="admission.docsPending" />
                      )}
                    </span>
                  </td>
                  <td className={`${WHOLE} text-muted`}>
                    {now ? (
                      <>
                        {formatCount(now.level_no)} · {formatCount(now.semester_no)} (
                        <Latin>{now.year_name}</Latin>)
                      </>
                    ) : (
                      "—"
                    )}
                  </td>
                  <td className={CELL}>
                    {now?.payment_status ? (
                      <StatusBadge status={PAYMENT_STATUS[now.payment_status]} />
                    ) : (
                      <span className="whitespace-nowrap text-muted">{t("students.col.notYet")}</span>
                    )}
                  </td>
                  <td className={`${WHOLE} text-end font-semibold`}>
                    {left && <Money amount={left.owed} currency={left.currency} />}
                  </td>
                </tr>
              );
            });
          })}
        </tbody>
      </table>
    </TableScroll>
  );
}

/**
 * A page of student files, each saying where the student stands. What each owes is asked
 * once the page is known, and beside the list, so a slow sum never holds the names back.
 */
export function StudentRows({ students }: { students: StudentBrief[] | undefined }) {
  const wide = useWide();
  const shown = (students ?? []).flatMap((student) =>
    student.enrollments.map((enrollment) => enrollment.id),
  );
  const owed = useQuery({
    queryKey: ["students", "owed", shown],
    enabled: shown.length > 0,
    queryFn: async () => {
      const asked = shown.map((id) => `enrollment=${id}`).join("&");
      const rows = await api<Owed[]>(`/fees/owed/?${asked}`);
      return new Map(rows.map((row) => [row.enrollment, row]));
    },
  });

  return (
    <>
      {owed.error && <Alert tone="warning">{t("students.owedUnknown")}</Alert>}
      {wide && students && students.length > 0 ? (
        <Table students={students} owed={owed.data} />
      ) : (
        <ul className="m-0 grid list-none gap-2 p-0" aria-label={t("students.list")}>
          {students?.map((student) => (
            <li key={student.id}>
              <Row student={student} owed={owed.data} />
            </li>
          ))}
        </ul>
      )}
    </>
  );
}
