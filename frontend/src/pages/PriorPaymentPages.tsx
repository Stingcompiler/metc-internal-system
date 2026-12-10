import { useMutation, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import type { FormEvent } from "react";
import { Link, useNavigate, useParams } from "react-router";

import { api, ApiError } from "../api/client";
import { isGeneral } from "../api/college";
import { usePagedList } from "../api/paging";
import { useAttemptKey } from "../api/permits";
import { PRIOR_LIST, PRIOR_STATE, usePriorPayments } from "../api/priorPayments";
import type { PriorPayment } from "../api/priorPayments";
import { statementKey, useStatement } from "../api/students";
import type { Enrollment, Student } from "../api/students";
import { formatCount, formatDateTime, parseAmount } from "../design/format";
import { t } from "../i18n";
import { usePermissions } from "../session/useMe";
import { Alert } from "../ui/Alert";
import { Button } from "../ui/Button";
import { ButtonLink } from "../ui/ButtonLink";
import { ConfirmDialog } from "../ui/ConfirmDialog";
import { Fact, Facts, Latin } from "../ui/Facts";
import { Field } from "../ui/Field";
import { Money } from "../ui/Money";
import { MoneyField } from "../ui/MoneyField";
import { Pager } from "../ui/Pager";
import { SelectField } from "../ui/SelectField";
import { StatusBadge } from "../ui/StatusBadge";
import { TextAreaField } from "../ui/TextAreaField";
import { StudentFormPage } from "./StudentFormPage";

type Problems = Partial<Record<"amount" | "reference", string>>;

function RecordForm({ student, enrollment }: { student: Student; enrollment: Enrollment }) {
  const navigate = useNavigate();
  const queryClient = useQueryClient();
  const attemptKey = useAttemptKey();
  const statement = useStatement(enrollment.id);
  const [amount, setAmount] = useState("");
  const [reference, setReference] = useState("");
  const [problems, setProblems] = useState<Problems>({});

  const record = useMutation({
    mutationFn: (paid: string) =>
      api<PriorPayment>("/payments/prior-payments/", {
        method: "POST",
        body: {
          enrollment_id: enrollment.id,
          amount: paid,
          reference: reference.trim(),
          attempt_key: attemptKey,
        },
      }),
    onSuccess: async () => {
      await queryClient.invalidateQueries({ queryKey: PRIOR_LIST });
      await navigate(`/students/${student.id}`, { replace: true, state: { priorRecorded: true } });
    },
  });
  const failure = record.error instanceof ApiError ? record.error : null;

  function submit(event: FormEvent) {
    event.preventDefault();
    const found: Problems = {};
    const paid = parseAmount(amount);
    if (!amount.trim()) found.amount = t("field.required");
    else if (paid === null) found.amount = t("money.invalid");
    else if (Number(paid) <= 0) found.amount = t("prior.amountPositive");
    if (!reference.trim()) found.reference = t("field.required");
    setProblems(found);
    if (Object.keys(found).length === 0 && paid !== null) {
      record.mutate(paid);
    }
  }

  return (
    <>
      {isGeneral(failure) && <Alert tone="danger">{failure.message}</Alert>}
      <form onSubmit={submit} noValidate className="grid gap-4 card">
        <p className="m-0 font-semibold">{enrollment.program.name}</p>
        {statement.data && (
          <Facts>
            <Fact label={t("prior.owedNow")}>
              <Money amount={statement.data.remaining} currency={statement.data.currency} />
            </Fact>
          </Facts>
        )}
        <MoneyField
          id="prior-amount"
          label={t("prior.amount")}
          hint={t("prior.amountHint")}
          currency={enrollment.currency}
          value={amount}
          onChange={(event) => setAmount(event.target.value)}
          error={problems.amount || failure?.fieldErrors.amount?.[0]}
        />
        <Field
          id="prior-reference"
          label={t("prior.reference")}
          hint={t("prior.referenceHint")}
          maxLength={120}
          value={reference}
          onChange={(event) => setReference(event.target.value)}
          error={problems.reference || failure?.fieldErrors.reference?.[0]}
        />
        <Alert tone="info">{t("prior.awaits")}</Alert>
        <Button type="submit" busy={record.isPending}>
          {t("prior.submit")}
        </Button>
      </form>
    </>
  );
}

/** The registrar records what a student paid on paper before the system. */
export function PriorPaymentNewPage() {
  const enrollmentId = Number(useParams().enrollmentId);
  return (
    <StudentFormPage title={t("prior.title")} intro={t("prior.intro")}>
      {(student) => {
        const enrollment = student.enrollments.find((entry) => entry.id === enrollmentId);
        if (!enrollment) {
          return <Alert tone="danger">{t("enrollment.notFound")}</Alert>;
        }
        return <RecordForm key={enrollment.id} student={student} enrollment={enrollment} />;
      }}
    </StudentFormPage>
  );
}

function Recorded({ prior }: { prior: PriorPayment }) {
  return (
    <span className="text-sm text-muted">
      {t("prior.recordedBy")}: {prior.recorded_by} · <Latin>{formatDateTime(prior.recorded_at)}</Latin>
    </span>
  );
}

/**
 * On the file: what was recorded as paid before the system and where it stands, and the
 * way to record it for whoever writes the file while none stands.
 */
export function PriorPaymentsOnFile({
  studentId,
  enrollment,
  writes,
}: {
  studentId: number;
  enrollment: Enrollment;
  writes: boolean;
}) {
  const recorded = usePriorPayments(enrollment.id);
  const rows = recorded.data?.results ?? [];
  const standing = rows.some((prior) => prior.status !== "rejected");
  const offered = writes && recorded.data !== undefined && !standing;
  if (rows.length === 0 && !offered) {
    return null;
  }
  return (
    <section className="grid gap-2" aria-label={t("prior.onFile")}>
      <h3 className="m-0 text-base font-semibold text-heading">{t("prior.onFile")}</h3>
      {rows.length > 0 && (
        <ul className="m-0 grid list-none gap-2 p-0">
          {rows.map((prior) => (
            <li key={prior.id} className="grid gap-1 rounded-control border border-line p-3">
              <span className="flex flex-wrap items-center justify-between gap-x-3 gap-y-1">
                <span className="flex flex-wrap items-center gap-2">
                  <StatusBadge status={PRIOR_STATE[prior.status]} />
                  <span>{prior.reference}</span>
                </span>
                <Money amount={prior.amount} currency={prior.currency} />
              </span>
              <Recorded prior={prior} />
              {prior.decided_by && prior.decided_at && (
                <span className="text-sm text-muted">
                  {t("prior.decidedBy")}: {prior.decided_by} ·{" "}
                  <Latin>{formatDateTime(prior.decided_at)}</Latin>
                </span>
              )}
              {prior.status === "approved" && <span className="text-sm">{t("prior.notRevenue")}</span>}
              {prior.decision_note && (
                <span className="text-sm">
                  {t("prior.rejectReason")}: {prior.decision_note}
                </span>
              )}
            </li>
          ))}
        </ul>
      )}
      {offered && (
        <ButtonLink to={`/students/${studentId}/enrollments/${enrollment.id}/prior-payment`}>
          {t("prior.title")}
        </ButtonLink>
      )}
    </section>
  );
}

function Decide({ prior }: { prior: PriorPayment }) {
  const queryClient = useQueryClient();
  const attemptKey = useAttemptKey();
  const [asked, setAsked] = useState<"approve" | "reject" | null>(null);
  const [reason, setReason] = useState("");
  const [missing, setMissing] = useState(false);

  async function decided() {
    await queryClient.invalidateQueries({ queryKey: PRIOR_LIST });
    void queryClient.invalidateQueries({ queryKey: statementKey(prior.enrollment_id) });
    void queryClient.invalidateQueries({ queryKey: ["students"] });
    setAsked(null);
  }
  const approve = useMutation({
    mutationFn: () =>
      api<PriorPayment>(`/payments/prior-payments/${prior.id}/approval/`, {
        method: "POST",
        body: { attempt_key: attemptKey },
      }),
    onSuccess: decided,
  });
  const reject = useMutation({
    mutationFn: () =>
      api<PriorPayment>(`/payments/prior-payments/${prior.id}/rejection/`, {
        method: "POST",
        body: { reason: reason.trim() },
      }),
    onSuccess: decided,
  });
  const refused = reject.error instanceof ApiError ? reject.error : null;

  return (
    <div className="flex flex-wrap gap-2">
      <Button onClick={() => setAsked("approve")}>{t("prior.approve")}</Button>
      <Button variant="secondary" onClick={() => setAsked("reject")}>
        {t("prior.reject")}
      </Button>
      <ConfirmDialog
        open={asked === "approve"}
        onOpenChange={(open) => setAsked(open ? "approve" : null)}
        title={`${t("prior.approve")}: ${prior.student.name_ar}`}
        description={t("prior.approveBody")}
        confirmLabel={t("prior.approve")}
        busy={approve.isPending}
        error={approve.error instanceof ApiError ? approve.error.message : null}
        onConfirm={() => approve.mutate()}
      >
        <p className="m-0 text-base">
          {prior.reference}: <Money amount={prior.amount} currency={prior.currency} />
        </p>
      </ConfirmDialog>
      <ConfirmDialog
        open={asked === "reject"}
        onOpenChange={(open) => setAsked(open ? "reject" : null)}
        title={`${t("prior.reject")}: ${prior.student.name_ar}`}
        description={t("prior.rejectBody")}
        confirmLabel={t("prior.reject")}
        danger
        busy={reject.isPending}
        error={refused && !refused.fieldErrors.reason ? refused.message : null}
        onConfirm={() => {
          const empty = reason.trim() === "";
          setMissing(empty);
          if (!empty) reject.mutate();
        }}
      >
        <TextAreaField
          id={`prior-reject-${prior.id}`}
          label={t("prior.rejectReason")}
          value={reason}
          onChange={(event) => setReason(event.target.value)}
          error={missing ? t("field.required") : refused?.fieldErrors.reason?.[0]}
        />
      </ConfirmDialog>
    </div>
  );
}

type Shown = PriorPayment["status"] | "all";

/** The finance manager's place: what awaits a decision, and what was decided. */
export function PriorPaymentsPage() {
  const { can } = usePermissions();
  const [shown, setShown] = useState<Shown>("awaiting");
  const filters: Record<string, string> = shown === "all" ? {} : { status: shown };
  const list = usePagedList<PriorPayment>(
    [...PRIOR_LIST, "list"],
    "/payments/prior-payments/",
    filters,
  );

  return (
    <>
      <h1 ref={list.top} tabIndex={-1} className="m-0 text-xl font-bold text-heading wide:text-2xl">
        {t("prior.listTitle")}
      </h1>
      <p className="m-0 text-muted">{t("prior.listIntro")}</p>
      <SelectField
        id="prior-shown"
        label={t("prior.shown")}
        className="max-w-xs"
        value={shown}
        onChange={(event) => setShown(event.target.value as Shown)}
      >
        <option value="awaiting">{t("priorPayment.awaiting")}</option>
        <option value="approved">{t("priorPayment.approved")}</option>
        <option value="rejected">{t("priorPayment.rejected")}</option>
        <option value="all">{t("prior.shownAll")}</option>
      </SelectField>

      {list.error && <Alert tone="danger">{list.error.message}</Alert>}
      {list.isPending && <p className="m-0 text-muted" role="status">{t("common.loading")}</p>}
      {list.data && (
        <p className="m-0 text-sm text-muted" role="status">
          {t("prior.count")}: {formatCount(list.data.count)}
        </p>
      )}
      {list.data?.count === 0 && (
        <p className="m-0 text-muted">
          {t(shown === "awaiting" ? "prior.noneAwaiting" : "prior.none")}
        </p>
      )}

      {list.data && list.data.count > 0 && (
        <ul className="m-0 grid list-none gap-3 p-0" aria-label={t("prior.list")}>
          {list.data.results.map((prior) => (
            <li key={prior.id} className="grid gap-2 card" aria-label={prior.student.name_ar}>
              <span className="flex flex-wrap items-baseline justify-between gap-x-3">
                <Link to={`/students/${prior.student.id}`} className="font-semibold text-link">
                  {prior.student.name_ar} · <Latin>{prior.student.system_no}</Latin>
                </Link>
                <Money amount={prior.amount} currency={prior.currency} />
              </span>
              <span className="flex flex-wrap items-center gap-2 text-sm">
                <StatusBadge status={PRIOR_STATE[prior.status]} />
                {prior.program}
              </span>
              <Facts>
                <Fact label={t("prior.reference")}>{prior.reference}</Fact>
                {prior.due_now !== null && (
                  <Fact label={t("prior.owedNow")}>
                    <Money amount={prior.due_now} currency={prior.currency} />
                  </Fact>
                )}
              </Facts>
              <Recorded prior={prior} />
              {prior.decision_note && (
                <span className="text-sm">
                  {t("prior.rejectReason")}: {prior.decision_note}
                </span>
              )}
              {prior.status === "awaiting" && can("payments.prior") && <Decide prior={prior} />}
            </li>
          ))}
        </ul>
      )}
      <Pager page={list.page} pages={list.pages} onPage={list.goTo} />
    </>
  );
}
