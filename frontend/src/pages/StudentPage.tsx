import { Link, useParams } from "react-router";

import { ApiError } from "../api/client";
import { adminStatusKey, useStatement, useStudent } from "../api/students";
import type { Enrollment } from "../api/students";
import { formatCount, formatDate } from "../design/format";
import { t } from "../i18n";
import { Alert } from "../ui/Alert";
import { Fact, Facts, Latin } from "../ui/Facts";
import { Money } from "../ui/Money";
import { StatementView } from "../ui/StatementView";
import { StatusBadge } from "../ui/StatusBadge";
import { useArrival } from "../ui/useArrival";

const CARD = "grid gap-3 rounded-control border border-line bg-surface p-4";
const HEADING = "m-0 text-lg font-semibold text-heading";

/** A value the file may lack, said in words rather than left blank. */
function Kept({ value, latin = false }: { value: string | undefined; latin?: boolean }) {
  if (!value) {
    return <span className="text-muted">{t("student.notRecorded")}</span>;
  }
  return latin ? <Latin>{value}</Latin> : <>{value}</>;
}

function EnrollmentCard({ enrollment }: { enrollment: Enrollment }) {
  const statement = useStatement(enrollment.id);
  const headingId = `enrollment-${enrollment.id}`;
  const admin = adminStatusKey(enrollment.admin_status);
  const pending = enrollment.docs_status === "pending";
  const discounted = enrollment.entry_discount !== "0.00";

  return (
    <section aria-labelledby={headingId} className={CARD}>
      <div className="flex flex-wrap items-center justify-between gap-2">
        <h2 id={headingId} className={HEADING}>
          {t("enrollment.title")}: {enrollment.program.name}
        </h2>
        <span className="flex flex-wrap gap-2">
          {pending && <StatusBadge status="admission.docsPending" />}
          {admin && <StatusBadge status={admin} />}
        </span>
      </div>
      <Facts>
        <Fact label={t("programs.department")}>{enrollment.program.department.name}</Fact>
        <Fact label={t("enrollment.admissionYear")}>
          <Latin>{enrollment.admission_year.name}</Latin>
        </Fact>
        <Fact label={t("enrollment.path")}>{enrollment.admission_path_label}</Fact>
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

      <h3 className="m-0 text-base font-semibold text-heading">{t("statement.title")}</h3>
      {statement.isPending && <p className="m-0 text-muted">{t("common.loading")}</p>}
      {statement.error && <Alert tone="danger">{statement.error.message}</Alert>}
      {statement.data && <StatementView statement={statement.data} />}
    </section>
  );
}

export function StudentPage() {
  const id = Number(useParams().id);
  const { admitted } = useArrival<"admitted">();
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
      </section>

      {student.enrollments.map((enrollment) => (
        <EnrollmentCard key={enrollment.id} enrollment={enrollment} />
      ))}

      <Link to="/students" className="text-base text-link">
        {t("common.back")}
      </Link>
    </>
  );
}
