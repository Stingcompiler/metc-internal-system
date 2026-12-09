import { useMutation, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import type { FormEvent, ReactNode } from "react";
import { Link, useNavigate, useParams, useSearchParams } from "react-router";

import { api, ApiError } from "../api/client";
import { isGeneral, useYears } from "../api/college";
import {
  BATCH_STATE,
  batchesKey,
  useAttemptKey,
  useBatches,
  useBatchPreview,
  useBatchReport,
} from "../api/permits";
import type { BatchCandidate, BatchPreview, BatchReport } from "../api/permits";
import { answerLost } from "../api/receipts";
import { dayAfter, formatDate, formatDateTime, parseWhole } from "../design/format";
import { t } from "../i18n";
import { Alert } from "../ui/Alert";
import { Button } from "../ui/Button";
import { ConfirmDialog } from "../ui/ConfirmDialog";
import { Fact, Facts, Latin } from "../ui/Facts";
import { Field } from "../ui/Field";
import { Money } from "../ui/Money";
import { PendingAttempt } from "../ui/PendingAttempt";
import { SelectField } from "../ui/SelectField";
import { StatusBadge } from "../ui/StatusBadge";
import { useArrival } from "../ui/useArrival";

const CARD = "grid gap-3 card";

/** A program runs to ten semesters at most; the odd ones fall in the year's first term. */
const SEMESTERS = Array.from({ length: 10 }, (_, index) => index + 1);

/** A batch's permits are given a week to be collected unless the chief registrar says otherwise. */
const DAYS_TO_COLLECT = 7;

function inTerm(semesterNo: number): string {
  return t(semesterNo % 2 === 1 ? "batch.inFirst" : "batch.inSecond");
}

function YearName({ yearId }: { yearId: number }) {
  const year = useYears().data?.find((candidate) => candidate.id === yearId);
  return year ? <Latin>{year.name}</Latin> : null;
}

/** Who the student is: the same line in the preview and in the report. */
function Who({ registration }: { registration: BatchCandidate["registration"] }) {
  return (
    <span>
      {registration.student.name_ar} · <Latin>{registration.student.system_no}</Latin> ·{" "}
      {registration.department}
    </span>
  );
}

function Group({
  id,
  title,
  count,
  children,
}: {
  id: string;
  title: string;
  count: number;
  children: ReactNode;
}) {
  return (
    <section aria-labelledby={id} className={CARD}>
      <h2 id={id} className="m-0 text-lg font-semibold text-heading">
        {title}: <Latin>{count}</Latin>
      </h2>
      {count > 0 && (
        <ul aria-labelledby={id} className="m-0 grid list-none gap-2 p-0">
          {children}
        </ul>
      )}
    </section>
  );
}

function Row({ children }: { children: ReactNode }) {
  return <li className="grid gap-1 border-t border-line pt-2">{children}</li>;
}

/** The day each permit of the batch may be collected until, sent once and kept for a resend. */
function IssueForm({ preview }: { preview: BatchPreview }) {
  const navigate = useNavigate();
  const queryClient = useQueryClient();
  const attemptKey = useAttemptKey();
  const yearId = preview.year.id;
  const [expiresOn, setExpiresOn] = useState(dayAfter(DAYS_TO_COLLECT));
  const [problem, setProblem] = useState<string>();
  const [confirming, setConfirming] = useState(false);
  // What was sent: once an answer is lost, the same command is sent again as it was.
  const [sent, setSent] = useState<Record<string, unknown> | null>(null);

  const issue = useMutation({
    mutationFn: (body: Record<string, unknown>) =>
      api<BatchReport>("/permits/batches/", { method: "POST", body }),
    onSuccess: async (report) => {
      queryClient.setQueryData([...batchesKey(yearId), "report", report.id], report);
      await Promise.all(
        [["permits"], ["students"]].map((queryKey) => queryClient.invalidateQueries({ queryKey })),
      );
      await navigate(`/college/years/${yearId}/permit-batches/${report.id}`, {
        state: { issued: true },
      });
    },
    onError: (error) => {
      if (answerLost(error instanceof ApiError ? error : null)) setConfirming(false);
    },
  });
  const failure = issue.error instanceof ApiError ? issue.error : null;
  const lost = answerLost(failure);
  const existing = failure?.code === "BATCH_EXISTS" ? Number(failure.currentState.batch_id) : null;

  function submit(event: FormEvent) {
    event.preventDefault();
    if (!expiresOn) {
      setProblem(t("field.required"));
      return;
    }
    setProblem(undefined);
    issue.reset();
    setConfirming(true);
  }

  function send() {
    const body = {
      year_id: yearId,
      semester_no: preview.semester_no,
      expires_on: expiresOn,
      attempt_key: attemptKey,
    };
    setSent(body);
    issue.mutate(body);
  }

  return (
    <form onSubmit={submit} noValidate className={CARD}>
      {isGeneral(failure) && !lost && !confirming && (
        <Alert tone="danger">
          {failure.message}{" "}
          {existing !== null && (
            <Link to={`/college/years/${yearId}/permit-batches/${existing}`} className="text-link">
              {t("batch.openReport")}
            </Link>
          )}
        </Alert>
      )}
      <Field
        id="batch-expires"
        type="date"
        label={t("batch.expiresOn")}
        hint={t("batch.expiresHint")}
        min={dayAfter(0)}
        value={expiresOn}
        readOnly={sent !== null && (lost || issue.isPending)}
        onChange={(event) => setExpiresOn(event.target.value)}
        error={problem ?? failure?.fieldErrors.expires_on?.[0]}
      />
      {lost && sent !== null ? (
        <PendingAttempt checking={issue.isPending} onCheck={() => issue.mutate(sent)} />
      ) : (
        <div>
          <Button type="submit">{t("batch.submit")}</Button>
        </div>
      )}
      <ConfirmDialog
        open={confirming}
        onOpenChange={setConfirming}
        title={t("batch.submit")}
        description={t("batch.confirm")}
        confirmLabel={t("batch.submit")}
        busy={issue.isPending}
        error={failure && !lost ? failure.message : null}
        onConfirm={send}
      />
    </form>
  );
}

function Preview({ yearId, semesterNo }: { yearId: number; semesterNo: number }) {
  const preview = useBatchPreview(yearId, semesterNo);
  if (preview.isPending) {
    return <p className="m-0 text-muted" role="status">{t("common.loading")}</p>;
  }
  if (preview.error) {
    return <Alert tone="danger">{preview.error.message}</Alert>;
  }
  const { batch, to_issue, excluded } = preview.data;
  if (batch) {
    return (
      <Alert tone="neutral">
        {t("batch.exists")}{" "}
        <Link to={`/college/years/${yearId}/permit-batches/${batch.id}`} className="text-link">
          {t("batch.openReport")}
        </Link>
      </Alert>
    );
  }
  return (
    <>
      <Group id="batch-to-issue" title={t("batch.toIssue")} count={to_issue.length}>
        {to_issue.map((candidate) => (
          <Row key={candidate.registration.id}>
            <Who registration={candidate.registration} />
            <span className="text-sm">
              {t("batch.amount")}:{" "}
              <Money amount={candidate.due} currency={candidate.registration.currency} />
            </span>
            {candidate.credit !== "0.00" && (
              <span className="text-sm text-muted">
                {t("batch.credit")}:{" "}
                <Money amount={candidate.credit} currency={candidate.registration.currency} />
              </span>
            )}
          </Row>
        ))}
      </Group>
      <Group id="batch-excluded" title={t("batch.excluded")} count={excluded.length}>
        {excluded.map((candidate) => (
          <Row key={candidate.registration.id}>
            <Who registration={candidate.registration} />
            <span className="text-sm text-ink">{candidate.note}</span>
          </Row>
        ))}
      </Group>
      {to_issue.length === 0 ? (
        <Alert tone="neutral">{t("batch.nothing")}</Alert>
      ) : (
        <IssueForm preview={preview.data} />
      )}
    </>
  );
}

/** The year's batches, and the preview of the semester the chief registrar chooses. */
export function PermitBatchesPage() {
  const yearId = Number(useParams().id);
  const [search, setSearch] = useSearchParams();
  const chosen = parseWhole(search.get("semester") ?? "");
  const semesterNo = chosen !== null && SEMESTERS.includes(chosen) ? chosen : null;
  const batches = useBatches(yearId);

  return (
    <>
      <h1 className="m-0 text-xl font-bold text-heading wide:text-2xl">
        {t("batch.title")} <YearName yearId={yearId} />
      </h1>
      <p className="m-0 text-base text-muted">{t("batch.intro")}</p>

      <section aria-labelledby="batch-started" className={CARD}>
        <h2 id="batch-started" className="m-0 text-lg font-semibold text-heading">
          {t("batch.started")}
        </h2>
        {batches.isPending && <p className="m-0 text-muted" role="status">{t("common.loading")}</p>}
        {batches.error && <Alert tone="danger">{batches.error.message}</Alert>}
        {batches.data?.length === 0 && <p className="m-0 text-muted">{t("batch.none")}</p>}
        {batches.data && batches.data.length > 0 && (
          <ul aria-labelledby="batch-started" className="m-0 grid list-none gap-2 p-0">
            {batches.data.map((batch) => (
              <Row key={batch.id}>
                <span className="flex flex-wrap items-center gap-2">
                  <Link
                    to={`/college/years/${yearId}/permit-batches/${batch.id}`}
                    className="text-link"
                  >
                    {t("batch.semester")} <Latin>{batch.semester_no}</Latin>
                  </Link>
                  <StatusBadge status={BATCH_STATE[batch.status]} />
                </span>
                <span className="text-sm text-muted">
                  {t("batch.issuedRows")}: <Latin>{batch.issued}</Latin> ·{" "}
                  {t("batch.excludedCount")}: <Latin>{batch.excluded}</Latin>
                </span>
              </Row>
            ))}
          </ul>
        )}
      </section>

      <SelectField
        id="batch-semester"
        label={t("batch.semester")}
        hint={t("batch.semesterHint")}
        value={semesterNo === null ? "" : String(semesterNo)}
        onChange={(event) =>
          setSearch(event.target.value ? { semester: event.target.value } : {}, { replace: true })
        }
      >
        <option value="">{t("batch.chooseSemester")}</option>
        {SEMESTERS.map((n) => (
          <option key={n} value={n}>
            {n} · {inTerm(n)}
          </option>
        ))}
      </SelectField>
      {semesterNo !== null && <Preview key={semesterNo} yearId={yearId} semesterNo={semesterNo} />}

      <Link to={`/college/years/${yearId}`} className="text-base text-link">
        {t("common.back")}
      </Link>
    </>
  );
}

/** Resumes a batch that was cut off: it goes on from the registrations it has not reached. */
function Resume({ report, onResumed }: { report: BatchReport; onResumed: () => void }) {
  const queryClient = useQueryClient();
  const yearId = report.year.id;
  const resume = useMutation({
    mutationFn: () =>
      api<BatchReport>(`/permits/batches/${report.id}/resume/`, { method: "POST" }),
    onSuccess: async (done) => {
      queryClient.setQueryData([...batchesKey(yearId), "report", done.id], done);
      onResumed();
      await Promise.all(
        [["permits"], ["students"]].map((queryKey) => queryClient.invalidateQueries({ queryKey })),
      );
    },
  });
  return (
    <div className="grid gap-2 rounded-control bg-warning-bg p-3 text-warning-text">
      <p className="m-0">{t("batch.cutOff")}</p>
      {resume.error && <p className="m-0">{resume.error.message}</p>}
      <Button
        variant="secondary"
        busy={resume.isPending}
        onClick={() => resume.mutate()}
        className="justify-self-start"
      >
        {t("batch.resume")}
      </Button>
    </div>
  );
}

function Report({ report, issuedNow }: { report: BatchReport; issuedNow: boolean }) {
  const issued = report.rows.filter((row) => row.outcome === "issued");
  const excluded = report.rows.filter((row) => row.outcome === "excluded");
  const [resumed, setResumed] = useState(false);
  return (
    <>
      {issuedNow && <Alert tone="success">{t("batch.issuedDone")}</Alert>}
      {resumed && report.status === "done" && <Alert tone="success">{t("batch.resumed")}</Alert>}
      <section aria-label={t("batch.details")} className={CARD}>
        <Facts>
          <Fact label={t("batch.state")}>
            <StatusBadge status={BATCH_STATE[report.status]} />
          </Fact>
          <Fact label={t("batch.semester")}>
            <Latin>{report.semester_no}</Latin> · {inTerm(report.semester_no)}
          </Fact>
          <Fact label={t("batch.expiresOn")}>{formatDate(report.expires_on)}</Fact>
          <Fact label={t("batch.startedBy")}>
            {report.started_by.full_name} · {formatDateTime(report.started_at)}
          </Fact>
          {report.finished_at && (
            <Fact label={t("batch.finishedAt")}>{formatDateTime(report.finished_at)}</Fact>
          )}
          {report.waiting > 0 && (
            <Fact label={t("batch.waiting")}>
              <Latin>{report.waiting}</Latin>
            </Fact>
          )}
        </Facts>
      </section>
      {report.status === "running" && (
        <Resume key={report.id} report={report} onResumed={() => setResumed(true)} />
      )}
      <Group id="batch-issued" title={t("batch.issuedRows")} count={issued.length}>
        {issued.map((row) => (
          <Row key={row.registration.id}>
            <Who registration={row.registration} />
            {/* The link stands on its own line: links here are told by colour alone. */}
            {row.permit && (
              <>
                <Link to={`/permits/${row.permit.id}`} className="text-base text-link">
                  {t("permit.title")} <Latin>{row.permit.number}</Latin>
                </Link>
                <span className="text-sm">
                  <Money amount={row.permit.total} currency={row.permit.currency} />
                </span>
              </>
            )}
          </Row>
        ))}
      </Group>
      <Group id="batch-left-out" title={t("batch.excluded")} count={excluded.length}>
        {excluded.map((row) => (
          <Row key={row.registration.id}>
            <Who registration={row.registration} />
            <span className="text-sm text-ink">{row.note}</span>
          </Row>
        ))}
      </Group>
    </>
  );
}

/** What a batch did: who was issued a permit, and who was left out and why. */
export function PermitBatchPage() {
  const params = useParams();
  const yearId = Number(params.id);
  const batchId = Number(params.batchId);
  const { issued } = useArrival<"issued">();
  const report = useBatchReport(yearId, batchId);

  return (
    <>
      <h1 className="m-0 text-xl font-bold text-heading wide:text-2xl">
        {t("batch.report")} <YearName yearId={yearId} />
      </h1>
      {report.isPending && <p className="m-0 text-muted" role="status">{t("common.loading")}</p>}
      {report.error && <Alert tone="danger">{report.error.message}</Alert>}
      {report.data && <Report report={report.data} issuedNow={Boolean(issued)} />}
      <Link to={`/college/years/${yearId}/permit-batches`} className="text-base text-link">
        {t("common.back")}
      </Link>
    </>
  );
}
