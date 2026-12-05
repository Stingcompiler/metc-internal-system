import { useQuery } from "@tanstack/react-query";
import { Link, useParams } from "react-router";

import { api, ApiError } from "../api/client";
import { useDecisions } from "../api/decisions";
import { pagePath } from "../api/paging";
import type { Listing } from "../api/paging";
import type { Permit } from "../api/permits";
import { useEnrollmentCertificates } from "../api/certificates";
import { adminStatusKey, examineeYears, useStatement, useStudent } from "../api/students";
import type { Enrollment } from "../api/students";
import { formatCount, formatDate } from "../design/format";
import { t } from "../i18n";
import { usePermissions } from "../session/useMe";
import { Alert } from "../ui/Alert";
import { Fact, Facts, Latin } from "../ui/Facts";
import { Money } from "../ui/Money";
import { StatementView } from "../ui/StatementView";
import { DiscountTuition } from "./DiscountTuition";
import { StatusBadge } from "../ui/StatusBadge";
import { useArrival } from "../ui/useArrival";
import { RequestList } from "./CertificateRequestPages";
import { DecisionActions, DecisionList } from "./EnrollmentDecisions";
import { ExamineeBadge, ExamineeSection } from "./EnrollmentExaminee";
import { PermitRow } from "./PermitsPage";
import { correctable } from "./RegistrationCorrectionPage";
import { SpendCredit } from "./SpendCredit";

const CARD = "grid gap-3 rounded-control border border-line bg-surface p-4";
const HEADING = "m-0 text-lg font-semibold text-heading";

/** A value the file may lack, said in words rather than left blank. */
function Kept({ value, latin = false }: { value: string | undefined; latin?: boolean }) {
  if (!value) {
    return <span className="text-muted">{t("student.notRecorded")}</span>;
  }
  return latin ? <Latin>{value}</Latin> : <>{value}</>;
}

/** The permits issued for one enrollment, the latest first. */
function EnrollmentPermits({ enrollmentId }: { enrollmentId: number }) {
  const filters = { enrollment: String(enrollmentId) };
  const permits = useQuery({
    queryKey: ["permits", "list", "enrollment", enrollmentId],
    queryFn: () => api<Listing<Permit>>(pagePath("/permits/", filters)),
  });
  if (permits.isPending) {
    return <p className="m-0 text-muted">{t("common.loading")}</p>;
  }
  if (permits.error) {
    return <Alert tone="danger">{permits.error.message}</Alert>;
  }
  if (permits.data.count === 0) {
    return <p className="m-0 text-muted">{t("enrollment.noPermits")}</p>;
  }
  return (
    <ul className="m-0 grid list-none gap-2 p-0" aria-label={t("enrollment.permits")}>
      {permits.data.results.map((permit) => (
        <li key={permit.id}>
          <PermitRow permit={permit} />
        </li>
      ))}
    </ul>
  );
}

/**
 * The other end of a transfer: a link to its card when the reader sees it, and words
 * when it sits in a department outside theirs.
 */
function TransferEnd({ id, enrollments }: { id: number; enrollments: Enrollment[] }) {
  const other = enrollments.find((entry) => entry.id === id);
  if (!other) {
    return <span className="text-muted">{t("enrollment.elsewhere")}</span>;
  }
  return (
    <a href={`#enrollment-${other.id}`} className="text-link">
      {other.program.name}
    </a>
  );
}

interface EnrollmentCardProps {
  studentId: number;
  enrollment: Enrollment;
  /** Every enrollment of the file the reader sees, to name the other end of a transfer. */
  enrollments: Enrollment[];
  /** Whether this reader may change the file: the links to its forms follow from it. */
  writes: boolean;
}

function EnrollmentCard({ studentId, enrollment, enrollments, writes }: EnrollmentCardProps) {
  const { can } = usePermissions();
  // A registrar with a delegation in force today; the command checks the rest.
  const reduces = writes && can("discounts.grant");
  const statement = useStatement(enrollment.id);
  const decisions = useDecisions(enrollment.id);
  const waiting = decisions.data?.some((entry) => entry.state === "awaiting_payment") ?? false;
  const forms = `/students/${studentId}/enrollments/${enrollment.id}`;
  const headingId = `enrollment-${enrollment.id}`;
  const admin = adminStatusKey(enrollment.admin_status);
  // A graduate pays what is still owed on a permit of their own.
  const payable = admin === null || enrollment.admin_status === "graduated";
  const pending = enrollment.docs_status === "pending";
  const discounted = enrollment.entry_discount !== "0.00";
  const correctableId = statement.data
    ? correctable(statement.data)?.latest.registration.id
    : undefined;

  return (
    <section aria-labelledby={headingId} className={CARD}>
      <div className="flex flex-wrap items-center justify-between gap-2">
        <h2 id={headingId} className={HEADING}>
          {t("enrollment.title")}: {enrollment.program.name}
        </h2>
        <span className="flex flex-wrap gap-2">
          {pending && <StatusBadge status="admission.docsPending" />}
          {admin && <StatusBadge status={admin} />}
          <ExamineeBadge enrollment={enrollment} />
          {waiting && <StatusBadge status="enrollment.requestPending" />}
        </span>
      </div>
      <Facts>
        <Fact label={t("programs.department")}>{enrollment.program.department.name}</Fact>
        <Fact label={t("enrollment.admissionYear")}>
          <Latin>{enrollment.admission_year.name}</Latin>
        </Fact>
        <Fact label={t("enrollment.path")}>{enrollment.admission_path_label}</Fact>
        {enrollment.transferred_from && (
          <Fact label={t("enrollment.transferredFrom")}>
            <TransferEnd id={enrollment.transferred_from} enrollments={enrollments} />
          </Fact>
        )}
        {enrollment.transferred_to && (
          <Fact label={t("enrollment.transferredTo")}>
            <TransferEnd id={enrollment.transferred_to} enrollments={enrollments} />
          </Fact>
        )}
        <Fact label={t("enrollment.entryLevel")}>{formatCount(enrollment.entry_level_no ?? 1)}</Fact>
        {enrollment.admission_path !== "regular" && (
          <>
            <Fact label={t("enrollment.priorQualification")}>
              <Kept value={enrollment.prior_qualification} />
            </Fact>
            <Fact label={t("enrollment.decisionReference")}>
              <Kept value={enrollment.entry_decision_reference} />
            </Fact>
          </>
        )}
        <Fact label={t("enrollment.tuition")}>
          <Money amount={enrollment.tuition_annual_base} currency={enrollment.currency} />
        </Fact>
        {discounted && (
          <>
            <Fact label={t("enrollment.discount")}>
              <Money amount={enrollment.entry_discount} currency={enrollment.currency} />
            </Fact>
            <Fact label={t("enrollment.tuitionNet")}>
              <Money amount={enrollment.tuition_annual_net} currency={enrollment.currency} />
            </Fact>
          </>
        )}
        <Fact label={t("enrollment.docs")}>
          {pending ? (
            <>
              {t("enrollment.docsMissing")}: {enrollment.docs_note}
            </>
          ) : (
            t("enrollment.docsComplete")
          )}
        </Fact>
      </Facts>
      {writes && (
        <Link to={`${forms}/docs`} className="text-base text-link">
          {t("enrollment.updateDocs")}
        </Link>
      )}

      <div className="flex flex-wrap items-center justify-between gap-2">
        <h3 className="m-0 text-base font-semibold text-heading">{t("statement.title")}</h3>
        {/* Only an active enrollment takes a new registration. */}
        {writes && admin === null && (
          <Link
            to={`${forms}/register`}
            className="inline-flex min-h-11 items-center rounded-control border border-field-border bg-surface px-4 text-base font-semibold text-ink no-underline"
          >
            {t("enrollment.register")}
          </Link>
        )}
      </div>
      {statement.isPending && <p className="m-0 text-muted">{t("common.loading")}</p>}
      {statement.error && <Alert tone="danger">{statement.error.message}</Alert>}
      {statement.data && (
        <StatementView
          statement={statement.data}
          action={(entry) => (
            <>
              {reduces &&
                statement.data &&
                entry.charges
                  .filter((charge) => charge.fee_type === "tuition")
                  .map((charge) => (
                    <DiscountTuition key={charge.id} statement={statement.data} charge={charge} />
                  ))}
              {/* Credit that covers a term pays it with no permit, under the permit's own
                  conditions. The term is one the student studies, or one of a year whose exams
                  they sit from outside. It stays mounted after paying, so its message outlives
                  the term it paid. */}
              {writes &&
                payable &&
                !pending &&
                statement.data &&
                (entry.registration !== null ||
                  examineeYears(enrollment).has(entry.term.year_id)) && (
                  <SpendCredit statement={statement.data} entry={entry} />
                )}
              {/* A review that comes after a move corrects the latest registration. */}
              {writes &&
                entry.registration !== null &&
                entry.registration.id === correctableId && (
                <Link to={`${forms}/registration-correction`} className="text-base text-link">
                  {t("registrationCorrection.open")}
                </Link>
              )}
            </>
          )}
        />
      )}

      <div className="flex flex-wrap items-center justify-between gap-2">
        <h3 className="m-0 text-base font-semibold text-heading">{t("enrollment.permits")}</h3>
        {/* A permit is issued for an active student or a graduate whose admission papers are complete. */}
        {writes && payable && !pending && (
          <Link
            to={`${forms}/permit`}
            className="inline-flex min-h-11 items-center rounded-control border border-field-border bg-surface px-4 text-base font-semibold text-ink no-underline"
          >
            {t("enrollment.issuePermit")}
          </Link>
        )}
      </div>
      <EnrollmentPermits enrollmentId={enrollment.id} />

      <ExamineeSection
        studentId={studentId}
        enrollment={enrollment}
        forms={forms}
        writes={writes}
        waiting={waiting}
      />

      <div className="flex flex-wrap items-center justify-between gap-2">
        <h3 className="m-0 text-base font-semibold text-heading">{t("decisions.title")}</h3>
        {writes && decisions.data && (
          <DecisionActions forms={forms} admin={enrollment.admin_status} pending={waiting} />
        )}
      </div>
      <DecisionList decisions={decisions.data} error={decisions.error} writes={writes} />

      <EnrollmentCertificates studentId={studentId} enrollmentId={enrollment.id} writes={writes} />
    </section>
  );
}

/** The enrollment's certificate requests, and where the registrar opens a new one. */
function EnrollmentCertificates({
  studentId,
  enrollmentId,
  writes,
}: {
  studentId: number;
  enrollmentId: number;
  writes: boolean;
}) {
  const requests = useEnrollmentCertificates(enrollmentId);
  return (
    <>
      <div className="flex flex-wrap items-center justify-between gap-2">
        <h3 className="m-0 text-base font-semibold text-heading">
          {t("certificates.enrollment")}
        </h3>
        {/* Any enrollment may ask: a graduate or one who left asks for a transcript too. */}
        {writes && (
          <Link
            to={`/certificates/new?student=${studentId}&enrollment=${enrollmentId}`}
            className="inline-flex min-h-11 items-center rounded-control border border-field-border bg-surface px-4 text-base font-semibold text-ink no-underline"
          >
            {t("certificates.new")}
          </Link>
        )}
      </div>
      {requests.isPending && <p className="m-0 text-muted">{t("common.loading")}</p>}
      {requests.error && <Alert tone="danger">{requests.error.message}</Alert>}
      {requests.data?.results.length === 0 && (
        <p className="m-0 text-muted">{t("certificates.enrollmentNone")}</p>
      )}
      {requests.data && requests.data.results.length > 0 && (
        <RequestList requests={requests.data.results} label={t("certificates.enrollment")} />
      )}
    </>
  );
}

export function StudentPage() {
  const id = Number(useParams().id);
  const {
    admitted,
    saved,
    registered,
    requested,
    decided,
    marked,
    transferred,
    spent,
    corrected,
    suspended,
  } = useArrival<
    | "admitted"
    | "saved"
    | "registered"
    | "requested"
    | "decided"
    | "marked"
    | "transferred"
    | "spent"
    | "corrected"
    | "suspended"
  >();
  const { can } = usePermissions();
  const writes = can("students.write");
  const file = useStudent(id);

  if (file.isPending) {
    return <p className="m-0 text-muted">{t("common.loading")}</p>;
  }
  if (file.error) {
    // A file in another department is answered as if it were not there.
    const missing = file.error instanceof ApiError && file.error.status === 404;
    return (
      <>
        <Alert tone="danger">{missing ? t("student.notFound") : file.error.message}</Alert>
        <Link to="/students" className="text-base text-link">
          {t("common.back")}
        </Link>
      </>
    );
  }
  const student = file.data;

  return (
    <>
      <div className="grid gap-1">
        <h1 className="m-0 text-xl font-bold text-heading">{student.name_ar}</h1>
        <p className="m-0 text-base text-muted">
          {t("student.systemNo")}: <Latin>{student.system_no}</Latin>
        </p>
      </div>
      {admitted && <Alert tone="success">{t("student.admitted")}</Alert>}
      {saved && <Alert tone="success">{t("common.saved")}</Alert>}
      {registered && <Alert tone="success">{t("register.done")}</Alert>}
      {requested && <Alert tone="success">{t("decisions.requested")}</Alert>}
      {decided && <Alert tone="success">{t("decisions.decided")}</Alert>}
      {marked && <Alert tone="success">{t("examineeMark.done")}</Alert>}
      {transferred && <Alert tone="success">{t("transfer.done")}</Alert>}
      {spent && <Alert tone="success">{t("examPermit.spent")}</Alert>}
      {corrected && <Alert tone="success">{t("registrationCorrection.done")}</Alert>}
      {suspended && <Alert tone="success">{t("registrationCorrection.suspendedDone")}</Alert>}

      <section aria-labelledby="student-identity" className={CARD}>
        <h2 id="student-identity" className={HEADING}>
          {t("student.identity")}
        </h2>
        <Facts>
          <Fact label={t("student.nameEn")}>
            <Latin>{student.name_en}</Latin>
          </Fact>
          <Fact label={t("student.universityNo")}>
            <Kept value={student.university_no} latin />
          </Fact>
          <Fact label={t("student.birthDate")}>{formatDate(student.birth_date)}</Fact>
          <Fact label={t("student.nationality")}>{student.nationality}</Fact>
          <Fact label={student.id_document_kind_label}>
            <Latin>{student.id_document_no}</Latin>
          </Fact>
          <Fact label={t("student.certificateType")}>{student.prior_certificate_type.name}</Fact>
          <Fact label={t("student.certificateDate")}>
            {formatDate(student.prior_certificate_date)}
          </Fact>
        </Facts>
        {writes && (
          <Link to={`/students/${student.id}/correction`} className="text-base text-link">
            {t("student.correct")}
          </Link>
        )}
      </section>

      <section aria-labelledby="student-contact" className={CARD}>
        <h2 id="student-contact" className={HEADING}>
          {t("student.contact")}
        </h2>
        <Facts>
          <Fact label={t("student.phone")}>
            <Latin>{student.phone}</Latin>
          </Fact>
          <Fact label={t("student.email")}>
            <Kept value={student.email} latin />
          </Fact>
          <Fact label={t("student.guardianName")}>{student.guardian_name}</Fact>
          <Fact label={t("student.guardianPhone")}>
            <Latin>{student.guardian_phone}</Latin>
          </Fact>
          <Fact label={t("student.guardianAddress")}>
            <Kept value={student.guardian_address} />
          </Fact>
          <Fact label={t("student.guardianOccupation")}>
            <Kept value={student.guardian_occupation} />
          </Fact>
        </Facts>
        {writes && (
          <Link to={`/students/${student.id}/contact`} className="text-base text-link">
            {t("student.editContact")}
          </Link>
        )}
      </section>

      {student.enrollments.map((enrollment) => (
        <EnrollmentCard
          key={enrollment.id}
          studentId={student.id}
          enrollment={enrollment}
          enrollments={student.enrollments}
          writes={writes}
        />
      ))}

      <Link to="/students" className="text-base text-link">
        {t("common.back")}
      </Link>
    </>
  );
}
