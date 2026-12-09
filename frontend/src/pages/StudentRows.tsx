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

type Owed = Schemas["Owed"];

function Row({ student, owed }: { student: StudentBrief; owed: Map<number, Owed> | undefined }) {
  return (
    <Link
      to={`/students/${student.id}`}
      className="grid gap-1 card [--card-p:0.75rem] text-ink no-underline"
    >
      <span className="flex flex-wrap items-baseline justify-between gap-x-3">
        <span className="font-semibold">{student.name_ar}</span>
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

/**
 * A page of student files, each saying where the student stands. What each owes is asked
 * once the page is known, and beside the list, so a slow sum never holds the names back.
 */
export function StudentRows({ students }: { students: StudentBrief[] | undefined }) {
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
      <ul className="m-0 grid list-none gap-2 p-0" aria-label={t("students.list")}>
        {students?.map((student) => (
          <li key={student.id}>
            <Row student={student} owed={owed.data} />
          </li>
        ))}
      </ul>
    </>
  );
}
