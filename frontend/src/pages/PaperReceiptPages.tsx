import { useMutation, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { Link, useParams } from "react-router";

import { api, ApiError } from "../api/client";
import { usePagedList } from "../api/paging";
import { PAPER_LIST, PAPER_REASON, paperKey, paperState, usePaperReceipt } from "../api/paper";
import type { PaperReceipt } from "../api/paper";
import { useAttemptKey } from "../api/permits";
import { statementKey } from "../api/students";
import { formatCount, formatDate, formatDateTime } from "../design/format";
import { t } from "../i18n";
import type { MessageKey } from "../i18n";
import { usePermissions } from "../session/useMe";
import { Alert } from "../ui/Alert";
import { Button } from "../ui/Button";
import { ButtonLink } from "../ui/ButtonLink";
import { ConfirmDialog } from "../ui/ConfirmDialog";
import { Fact, Facts, Latin } from "../ui/Facts";
import { Money } from "../ui/Money";
import { Pager } from "../ui/Pager";
import { SelectField } from "../ui/SelectField";
import { StatusBadge } from "../ui/StatusBadge";
import { TextAreaField } from "../ui/TextAreaField";
import { useArrival } from "../ui/useArrival";

const CARD = "grid gap-3 card";

type Shown = "unsettled" | "all";

/** Who paid, as the system knows the student or as the paper wrote it. */
function whoPaid(paper: PaperReceipt): string {
  if (paper.student) {
    return paper.student.name_ar;
  }
  return paper.written_name || paper.written_student_no || t("paper.payerUnknown");
}

function reason(paper: PaperReceipt): string {
  const key = PAPER_REASON[paper.reason];
  return key ? t(key) : paper.reason;
}

export function PaperReceiptsPage() {
  const [shown, setShown] = useState<Shown>("unsettled");
  const filters: Record<string, string> = shown === "unsettled" ? { outcome: "unsettled" } : {};
  const papers = usePagedList<PaperReceipt>(
    [...PAPER_LIST],
    "/payments/emergency-receipts/",
    filters,
  );

  return (
    <>
      <h1 ref={papers.top} tabIndex={-1} className="m-0 text-xl font-bold text-heading wide:text-2xl">
        {t("paper.title")}
      </h1>
      <p className="m-0 text-muted">{t("paper.intro")}</p>
      <ButtonLink to="/receipts/paper/new" variant="primary">
        {t("paper.post")}
      </ButtonLink>
      <SelectField
        id="paper-shown"
        label={t("paper.shown")}
        className="max-w-xs"
        value={shown}
        onChange={(event) => setShown(event.target.value as Shown)}
      >
        <option value="unsettled">{t("paper.shownUnsettled")}</option>
        <option value="all">{t("paper.shownAll")}</option>
      </SelectField>

      {papers.error && <Alert tone="danger">{papers.error.message}</Alert>}
      {papers.isPending && <p className="m-0 text-muted" role="status">{t("common.loading")}</p>}
      {papers.data && (
        <p className="m-0 text-sm text-muted" role="status">
          {t("paper.count")}: {formatCount(papers.data.count)}
        </p>
      )}
      {papers.data?.count === 0 && (
        <p className="m-0 text-muted">
          {t(shown === "unsettled" ? "paper.noneUnsettled" : "paper.none")}
        </p>
      )}

      {papers.data && papers.data.count > 0 && (
        <ul className="m-0 grid list-none gap-2 p-0" aria-label={t("paper.list")}>
          {papers.data.results.map((paper) => (
            <li key={paper.id}>
              <Link
                to={`/receipts/paper/${paper.id}`}
                className="grid gap-1 card [--card-p:0.75rem] text-ink no-underline"
              >
                <span className="flex flex-wrap items-baseline justify-between gap-x-3">
                  <span className="font-semibold">
                    {t("paper.one")} <Latin>{paper.paper_number}</Latin>
                  </span>
                  <Money amount={paper.amount} currency={paper.currency} />
                </span>
                <span className="flex flex-wrap items-center gap-x-2 text-sm text-muted">
                  <StatusBadge status={paperState(paper)} />
                  {whoPaid(paper)} · {formatDate(paper.business_date)}
                </span>
                {paper.reason && <span className="text-sm">{reason(paper)}</span>}
              </Link>
            </li>
          ))}
        </ul>
      )}
      <Pager page={papers.page} pages={papers.pages} onPage={papers.goTo} />
    </>
  );
}

type Decision = "released" | "rejected";

const REVIEW: Record<Exclude<PaperReceipt["review"], "">, MessageKey> = {
  pending: "paper.reviewPending",
  rejected: "paper.reviewRejected",
  released: "paper.reviewReleased",
};

/**
 * The finance manager's decision on credit a paper brought. Each decision has its own
 * attempt key: a refused rejection must not spend the key a release would send.
 */
function Decide({ paper }: { paper: PaperReceipt }) {
  const queryClient = useQueryClient();
  const keys: Record<Decision, string> = { released: useAttemptKey(), rejected: useAttemptKey() };
  const [asked, setAsked] = useState<Decision | null>(null);
  const [note, setNote] = useState("");
  const [missing, setMissing] = useState(false);

  const decide = useMutation({
    mutationFn: (outcome: Decision) =>
      api<PaperReceipt>(`/payments/emergency-receipts/${paper.id}/decision/`, {
        method: "POST",
        body: { outcome, note: note.trim(), attempt_key: keys[outcome] },
      }),
    onSuccess: (decided) => {
      queryClient.setQueryData(paperKey(paper.id), decided);
      void queryClient.invalidateQueries({ queryKey: PAPER_LIST });
      if (paper.enrollment_id !== null) {
        void queryClient.invalidateQueries({ queryKey: statementKey(paper.enrollment_id) });
      }
      setAsked(null);
    },
  });
  const refused = decide.error instanceof ApiError ? decide.error : null;

  function ask(outcome: Decision | null) {
    decide.reset();
    setMissing(false);
    setAsked(outcome);
  }
  function confirm(outcome: Decision) {
    const empty = note.trim() === "";
    setMissing(empty);
    if (!empty) decide.mutate(outcome);
  }
  const dialog = (outcome: Decision, title: MessageKey, body: MessageKey) => (
    <ConfirmDialog
      open={asked === outcome}
      onOpenChange={(open) => ask(open ? outcome : null)}
      title={`${t(title)}: ${t("paper.one")} ${paper.paper_number}`}
      description={t(body)}
      confirmLabel={t(title)}
      danger={outcome === "rejected"}
      busy={decide.isPending}
      error={refused && !refused.fieldErrors.note ? refused.message : null}
      onConfirm={() => confirm(outcome)}
    >
      <p className="m-0 text-base">
        <Money amount={paper.amount} currency={paper.currency} />
      </p>
      <TextAreaField
        id={`paper-${outcome}-${paper.id}`}
        label={t("paper.decisionNote")}
        value={note}
        onChange={(event) => setNote(event.target.value)}
        error={missing ? t("field.required") : refused?.fieldErrors.note?.[0]}
      />
    </ConfirmDialog>
  );

  return (
    <div className="flex flex-wrap gap-2">
      <Button onClick={() => ask("released")}>{t("paper.release")}</Button>
      {/* What was rejected stays held: only a release is left to decide. */}
      {paper.review === "pending" && (
        <Button variant="secondary" onClick={() => ask("rejected")}>
          {t("paper.reject")}
        </Button>
      )}
      {dialog("released", "paper.release", "paper.releaseBody")}
      {dialog("rejected", "paper.reject", "paper.rejectBody")}
    </div>
  );
}

/** Where the credit a paper brought stands with finance, and what was decided on it. */
function Review({ paper }: { paper: PaperReceipt }) {
  const { can } = usePermissions();
  if (paper.review === "") {
    return null;
  }
  return (
    <section aria-labelledby="paper-review" className={CARD}>
      <h2 id="paper-review" className="m-0 text-lg font-semibold text-heading">
        {t("paper.review")}
      </h2>
      <p className="m-0 text-base">{t(REVIEW[paper.review])}</p>
      {paper.decisions.length > 0 && (
        <ul className="m-0 grid list-none gap-2 p-0" aria-label={t("paper.decisions")}>
          {paper.decisions.map((decision) => (
            <li key={decision.id} className="grid gap-1 border-t border-line pt-2">
              <span className="text-sm text-muted">
                {decision.outcome_label} · {decision.decided_by} ·{" "}
                {formatDateTime(decision.decided_at)}
              </span>
              <span className="text-base">{decision.note}</span>
            </li>
          ))}
        </ul>
      )}
      {paper.review !== "released" && can("payments.paper_credit") && <Decide paper={paper} />}
    </section>
  );
}

const POSTED: Record<PaperReceipt["outcome"], MessageKey> = {
  allocated: "paper.postedAllocated",
  credited: "paper.postedCredited",
  held: "paper.postedHeld",
};

export function PaperReceiptPage() {
  const id = Number(useParams().id);
  const { posted } = useArrival<"posted">();
  const { can } = usePermissions();
  const paper = usePaperReceipt(id);

  if (paper.isPending) {
    return <p className="m-0 text-muted" role="status">{t("common.loading")}</p>;
  }
  if (paper.error) {
    // A paper of another department is answered as if it were not there.
    const missing = paper.error instanceof ApiError && paper.error.status === 404;
    return (
      <>
        <Alert tone="danger">{missing ? t("paper.notFound") : paper.error.message}</Alert>
        <Link to="/receipts/paper" className="text-base text-link">
          {t("common.back")}
        </Link>
      </>
    );
  }
  const found = paper.data;

  return (
    <>
      <div className="flex flex-wrap items-center gap-3">
        <h1 className="m-0 text-xl font-bold text-heading wide:text-2xl">
          {t("paper.one")} <Latin>{found.paper_number}</Latin>
        </h1>
        <StatusBadge status={paperState(found)} />
      </div>
      {posted && (
        <Alert tone="success">
          {t(found.counted_in ? "paper.postedAfterCount" : POSTED[found.outcome])}
        </Alert>
      )}

      <section aria-labelledby="paper-facts" className={CARD}>
        <h2 id="paper-facts" className="m-0 text-lg font-semibold text-heading">
          {t("paper.details")}
        </h2>
        <Facts>
          <Fact label={t("paper.amount")}>
            <span className="text-amount">
              <Money amount={found.amount} currency={found.currency} />
            </span>
          </Fact>
          <Fact label={t("paper.businessDate")}>
            {can("treasury.read") ? (
              <Link to={`/treasury/sessions/${found.session_id}`} className="text-link">
                {formatDate(found.business_date)}
              </Link>
            ) : (
              formatDate(found.business_date)
            )}
          </Fact>
          {found.reason && <Fact label={t("paper.reason")}>{reason(found)}</Fact>}
          {found.student && (
            <Fact label={t("permit.student")}>
              <Link to={`/students/${found.student.id}`} className="text-link">
                {found.student.name_ar}
              </Link>{" "}
              · <Latin>{found.student.system_no}</Latin>
            </Fact>
          )}
          {found.permit_id !== null && (
            <Fact label={t("receipt.permit")}>
              <Link to={`/permits/${found.permit_id}`} className="text-link">
                {t("permit.title")} <Latin>{found.permit_number}</Latin>
              </Link>
            </Fact>
          )}
          {found.receipt_id !== null && (
            <Fact label={t("paper.receipt")}>
              <Link to={`/receipts/${found.receipt_id}`} className="text-link">
                {t("receipt.title")} <Latin>{found.receipt_number}</Latin>
              </Link>
            </Fact>
          )}
          <Fact label={t("paper.postedBy")}>
            {found.posted_by} · {formatDateTime(found.posted_at)}
          </Fact>
          {found.note && <Fact label={t("paper.note")}>{found.note}</Fact>}
        </Facts>
      </section>

      {found.counted_in && (
        <section aria-labelledby="paper-counted" className={CARD}>
          <h2 id="paper-counted" className="m-0 text-lg font-semibold text-heading">
            {t("paper.countedIn")}
          </h2>
          <p className="m-0 text-base">{t("paper.countedInBody")}</p>
          <Facts>
            <Fact label={t("paper.countedInCount")}>
              {can("treasury.read") ? (
                <Link to={`/treasury/sessions/${found.counted_in.session_id}`} className="text-link">
                  {found.counted_in.kind_label} · {formatDate(found.counted_in.opened_on)}
                </Link>
              ) : (
                <>
                  {found.counted_in.kind_label} · {formatDate(found.counted_in.opened_on)}
                </>
              )}
            </Fact>
            <Fact label={t("paper.countedInOver")}>
              <Money amount={found.counted_in.difference} currency={found.currency} />
            </Fact>
            <Fact label={t("paper.countedInWhy")}>{found.counted_in.explanation}</Fact>
          </Facts>
        </section>
      )}

      <Review paper={found} />

      <section aria-labelledby="paper-written" className={CARD}>
        <h2 id="paper-written" className="m-0 text-lg font-semibold text-heading">
          {t("paper.written")}
        </h2>
        <Facts>
          <Fact label={t("paper.writtenPermit")}>
            {found.written_permit !== null ? <Latin>{found.written_permit}</Latin> : "—"}
          </Fact>
          <Fact label={t("paper.writtenStudentNo")}>
            {found.written_student_no ? <Latin>{found.written_student_no}</Latin> : "—"}
          </Fact>
          <Fact label={t("paper.writtenName")}>{found.written_name || "—"}</Fact>
        </Facts>
      </section>

      <Link to="/receipts/paper" className="text-base text-link">
        {t("paper.backToList")}
      </Link>
    </>
  );
}
