import { useState } from "react";
import { Link, useParams } from "react-router";

import { ApiError } from "../api/client";
import { usePagedList } from "../api/paging";
import { PAPER_REASON, PAPER_STATE, usePaperReceipt } from "../api/paper";
import type { PaperReceipt } from "../api/paper";
import { formatCount, formatDate, formatDateTime } from "../design/format";
import { t } from "../i18n";
import type { MessageKey } from "../i18n";
import { usePermissions } from "../session/useMe";
import { Alert } from "../ui/Alert";
import { Fact, Facts, Latin } from "../ui/Facts";
import { Money } from "../ui/Money";
import { Pager } from "../ui/Pager";
import { SelectField } from "../ui/SelectField";
import { StatusBadge } from "../ui/StatusBadge";
import { useArrival } from "../ui/useArrival";

const CARD = "grid gap-3 rounded-control border border-line bg-surface p-4";
const ACTION =
  "inline-flex min-h-11 items-center justify-self-start rounded-control bg-primary px-4 text-base font-semibold text-on-primary no-underline";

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
    ["receipts", "paper", "list"],
    "/payments/emergency-receipts/",
    filters,
  );

  return (
    <>
      <h1 ref={papers.top} tabIndex={-1} className="m-0 text-xl font-bold text-heading">
        {t("paper.title")}
      </h1>
      <p className="m-0 text-muted">{t("paper.intro")}</p>
      <Link to="/receipts/paper/new" className={ACTION}>
        {t("paper.post")}
      </Link>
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
      {papers.isPending && <p className="m-0 text-muted">{t("common.loading")}</p>}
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
                className="grid gap-1 rounded-control border border-line bg-surface p-3 text-ink no-underline"
              >
                <span className="flex flex-wrap items-baseline justify-between gap-x-3">
                  <span className="font-semibold">
                    {t("paper.one")} <Latin>{paper.paper_number}</Latin>
                  </span>
                  <Money amount={paper.amount} currency={paper.currency} />
                </span>
                <span className="flex flex-wrap items-center gap-x-2 text-sm text-muted">
                  <StatusBadge status={PAPER_STATE[paper.outcome]} />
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
    return <p className="m-0 text-muted">{t("common.loading")}</p>;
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
        <h1 className="m-0 text-xl font-bold text-heading">
          {t("paper.one")} <Latin>{found.paper_number}</Latin>
        </h1>
        <StatusBadge status={PAPER_STATE[found.outcome]} />
      </div>
      {posted && <Alert tone="success">{t(POSTED[found.outcome])}</Alert>}

      <section aria-labelledby="paper-facts" className={CARD}>
        <h2 id="paper-facts" className="m-0 text-lg font-semibold text-heading">
          {t("paper.details")}
        </h2>
        <Facts>
          <Fact label={t("paper.amount")}>
            <span className="text-xl font-bold">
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
