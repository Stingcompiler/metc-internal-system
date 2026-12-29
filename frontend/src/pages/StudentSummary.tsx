import type { ReactNode } from "react";

import { useDecisions } from "../api/decisions";
import { adminStatusKey, PAYMENT_STATUS, useStatement } from "../api/students";
import type { Enrollment, Statement, Student } from "../api/students";
import { formatCount } from "../design/format";
import { t } from "../i18n";
import { usePermissions } from "../session/useMe";
import { Alert } from "../ui/Alert";
import { ButtonLink } from "../ui/ButtonLink";
import { Latin } from "../ui/Facts";
import { Money } from "../ui/Money";
import { StatusBadge } from "../ui/StatusBadge";
import { ExamineeBadge } from "./EnrollmentExaminee";

/**
 * Whether a permit may be issued on the enrollment: an active student, or a graduate who
 * pays what is still owed, whose admission papers are complete. The command checks the rest.
 */
export function permitOpen(enrollment: Enrollment): boolean {
  const payable =
    adminStatusKey(enrollment.admin_status) === null || enrollment.admin_status === "graduated";
  return payable && enrollment.docs_status !== "pending";
}

/** Where the enrollment's statement starts on the file, for the summary to lead to it. */
export const statementAnchor = (enrollmentId: number) => `statement-${enrollmentId}`;

/** The latest term the student studies: a term a correction cancelled is not one. */
export function latestStudied(statement: Statement) {
  return [...statement.terms]
    .reverse()
    .find(
        (entry) =>
        entry.registration !== null && entry.registration.academic_decision !== "cancelled",
    );
}

/** "0.00" is how the server writes nothing. */
const NOTHING = "0.00";

interface FigureProps {
  label: string;
  children: ReactNode;
  /** The figure the desk looks for first, drawn larger. */
  lead?: boolean;
}

function Figure({ label, children, lead = false }: FigureProps) {
  return (
    <div className="grid content-start gap-1 rounded-control bg-canvas p-3">
      <dt className="text-sm text-muted">{label}</dt>
      <dd className={lead ? "m-0 text-2xl font-bold text-heading" : "m-0 text-lg font-semibold"}>
        {children}
      </dd>
    </div>
  );
}

interface EnrollmentSummaryProps {
  studentId: number;
  enrollment: Enrollment;
  writes: boolean;
}

function EnrollmentSummary({ studentId, enrollment, writes }: EnrollmentSummaryProps) {
  const statement = useStatement(enrollment.id);
  const decisions = useDecisions(enrollment.id);
  const waiting = decisions.data?.some((entry) => entry.state === "awaiting_payment") ?? false;
  const admin = adminStatusKey(enrollment.admin_status);
  const forms = `/students/${studentId}/enrollments/${enrollment.id}`;
  const headingId = `summary-${enrollment.id}`;
  const latest = statement.data ? latestStudied(statement.data) : undefined;
  const owes = statement.data !== undefined && statement.data.remaining !== NOTHING;

  return (
    <div aria-labelledby={headingId} role="group" className="grid gap-3">
      <div className="flex flex-wrap items-center gap-2">
        <h3 id={headingId} className="m-0 text-base font-semibold text-heading">
          {enrollment.program.name}
        </h3>
        {enrollment.docs_status === "pending" && <StatusBadge status="admission.docsPending" />}
        {admin && <StatusBadge status={admin} />}
        <ExamineeBadge enrollment={enrollment} />
        {waiting && <StatusBadge status="enrollment.requestPending" />}
        {latest?.registration && (
          <StatusBadge
            status={PAYMENT_STATUS[latest.registration.payment_status ?? "unregistered"]}
          />
        )}
      </div>
      {statement.isPending && (
        <p className="m-0 text-muted" role="status">
          {t("common.loading")}
        </p>
      )}
      {statement.error && <Alert tone="danger">{statement.error.message}</Alert>}
      {statement.data && (
        <>
          <p className="m-0 text-base text-muted">
            {latest?.registration ? (
              <>
                {t("statement.semester")} {formatCount(latest.registration.semester_no)} ·{" "}
                {t("enrollment.level")} {formatCount(latest.registration.level_no)} ·{" "}
                {latest.term.half_label} <Latin>{latest.term.year_name}</Latin>
              </>
            ) : (
              t("summary.notStudied")
            )}
          </p>
          <dl className="m-0 grid gap-3 sm:grid-cols-3">
            <Figure label={t("statement.remaining")} lead>
              <Money amount={statement.data.remaining} currency={statement.data.currency} />
            </Figure>
            <Figure label={t("statement.paid")}>
              <Money amount={statement.data.paid} currency={statement.data.currency} />
            </Figure>
            <Figure label={t("statement.net")}>
              <Money amount={statement.data.net} currency={statement.data.currency} />
            </Figure>
            {statement.data.credit !== NOTHING && (
              <Figure label={t("statement.credit")}>
                <Money amount={statement.data.credit} currency={statement.data.currency} />
              </Figure>
            )}
            {statement.data.credit_held !== NOTHING && (
              <Figure label={t("statement.creditHeld")}>
                <Money amount={statement.data.credit_held} currency={statement.data.currency} />
              </Figure>
            )}
          </dl>
        </>
      )}
      <div className="flex flex-wrap items-center gap-2">
        {writes && owes && permitOpen(enrollment) && (
          <ButtonLink to={`${forms}/permit`} variant="primary">
            {t("enrollment.issuePermit")}
          </ButtonLink>
        )}
        {/* Only an active enrollment takes a new registration. */}
        {writes && admin === null && (
          <ButtonLink to={`${forms}/register`}>{t("enrollment.register")}</ButtonLink>
        )}
        <a href={`#${statementAnchor(enrollment.id)}`} className="ms-auto text-base text-link">
          {t("summary.toStatement")}
        </a>
      </div>
    </div>
  );
}

/**
 * Where the student stands now, first on the file: each enrollment's status, the term they
 * study, what they owe, and the next step. The cards below keep every detail.
 */
export function StudentSummary({ student }: { student: Student }) {
  const { can } = usePermissions();
  const writes = can("students.write");
  if (student.enrollments.length === 0) return null;
  return (
    <section aria-labelledby="student-summary" className="grid gap-4 card">
      <h2 id="student-summary" className="m-0 text-lg font-semibold text-heading">
        {t("summary.title")}
      </h2>
      {student.enrollments.map((enrollment, index) => (
        <div key={enrollment.id} className={index > 0 ? "border-t border-line pt-4" : undefined}>
          <EnrollmentSummary studentId={student.id} enrollment={enrollment} writes={writes} />
        </div>
      ))}
    </section>
  );
}
