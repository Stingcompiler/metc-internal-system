import { Link } from "react-router";

import { PAPER_REASON, PAPER_STATE } from "../api/paper";
import { useUnsettledReceipts } from "../api/registry";
import type { UnsettledReceiptReport } from "../api/registry";
import { formatCount, formatDate, formatDateTime } from "../design/format";
import { t } from "../i18n";
import { Alert } from "../ui/Alert";
import { Latin } from "../ui/Facts";
import { Money, currencyName } from "../ui/Money";
import { StatusBadge } from "../ui/StatusBadge";
import { TableScroll } from "../ui/TableScroll";
import { CARD, CELL } from "./registryParts";

type Paper = UnsettledReceiptReport["papers"][number];

function payer(paper: Paper) {
  if (paper.student) {
    return (
      <Link to={`/students/${paper.student.id}`} className="text-link">
        {paper.student.name_ar}
      </Link>
    );
  }
  return paper.written_name || paper.written_student_no || t("paper.payerUnknown");
}

function reason(paper: Paper): string {
  const key = PAPER_REASON[paper.reason];
  return key ? t(key) : paper.reason;
}

/**
 * Finance's paper receipts not settled: the student's credit held for review and the money
 * held until the student is known, counted by outcome and currency, then each paper, the
 * oldest first, with its age and who posted it. Every paper opens its page.
 */
export function UnsettledReceiptsReport() {
  const report = useUnsettledReceipts();
  const found = report.data;

  return (
    <section aria-labelledby="report-unsettled" className={CARD}>
      <h2 id="report-unsettled" className="m-0 text-lg font-semibold text-heading">
        {t("reports.unsettled")}
      </h2>
      <p className="m-0 text-sm text-muted">{t("reports.unsettledIntro")}</p>
      {found && (
        <p className="m-0 text-sm" aria-label={t("reports.filters")}>
          {t("reports.extractedAt")}: {formatDateTime(found.extracted_at)}
        </p>
      )}

      {report.error && <Alert tone="danger">{report.error.message}</Alert>}
      {report.isPending && <p className="m-0 text-muted" role="status">{t("common.loading")}</p>}
      {found && found.papers.length === 0 && <p className="m-0 text-muted">{t("reports.noUnsettled")}</p>}
      {found && found.papers.length > 0 && (
        <>
          <TableScroll label={t("reports.unsettledTotals")}>
            <table className="w-full border-collapse text-base">
              <caption className="sr-only">{t("reports.unsettledTotals")}</caption>
              <thead>
                <tr className="text-sm text-muted">
                  {[
                    t("reports.outcome"),
                    t("reports.currency"),
                    t("reports.papers"),
                    t("reports.amount"),
                    t("reports.oldestDay"),
                  ].map((column) => (
                    <th key={column} scope="col" className={CELL}>
                      {column}
                    </th>
                  ))}
                </tr>
              </thead>
              <tbody>
                {found.totals.map((row) => (
                  <tr key={`${row.outcome}-${row.currency}`}>
                    <th scope="row" className={`${CELL} font-normal`}>
                      <StatusBadge status={PAPER_STATE[row.outcome]} />
                    </th>
                    <td className={CELL}>{currencyName(row.currency)}</td>
                    <td className={CELL}>{formatCount(row.papers)}</td>
                    <td className={CELL}>
                      <Money amount={row.amount} currency={row.currency} />
                    </td>
                    <td className={CELL}>{formatDate(row.oldest)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </TableScroll>

          <TableScroll label={t("reports.unsettled")}>
            <table className="w-full border-collapse text-base">
              <caption className="sr-only">{t("reports.unsettled")}</caption>
              <thead>
                <tr className="text-sm text-muted">
                  {[
                    t("paper.one"),
                    t("paper.businessDate"),
                    t("reports.ageDays"),
                    t("reports.payer"),
                    t("reports.amount"),
                    t("paper.reason"),
                    t("paper.postedBy"),
                  ].map((column) => (
                    <th key={column} scope="col" className={CELL}>
                      {column}
                    </th>
                  ))}
                </tr>
              </thead>
              <tbody>
                {found.papers.map((paper) => (
                  <tr key={paper.id}>
                    <th scope="row" className={`${CELL} font-normal`}>
                      <Link to={`/receipts/paper/${paper.id}`} className="text-link">
                        <Latin>{paper.paper_number}</Latin>
                      </Link>
                      <span className="block">
                        <StatusBadge status={PAPER_STATE[paper.outcome]} />
                      </span>
                    </th>
                    <td className={CELL}>{formatDate(paper.business_date)}</td>
                    <td className={CELL}>{formatCount(paper.age)}</td>
                    <td className={CELL}>{payer(paper)}</td>
                    <td className={CELL}>
                      <Money amount={paper.amount} currency={paper.currency} />
                    </td>
                    <td className={CELL}>
                      {reason(paper)}
                    </td>
                    <td className={CELL}>{paper.posted_by}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </TableScroll>
        </>
      )}
    </section>
  );
}
