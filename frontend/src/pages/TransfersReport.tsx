import { useState } from "react";
import { Link } from "react-router";

import { usePagedList } from "../api/paging";
import { transfersBehind, useTransfers } from "../api/registry";
import type { MovedMoney, TransfersReport as Report } from "../api/registry";
import { formatCount, formatDate, formatDateTime } from "../design/format";
import { t } from "../i18n";
import { Alert } from "../ui/Alert";
import { Latin } from "../ui/Facts";
import { Field } from "../ui/Field";
import { Money, currencyName } from "../ui/Money";
import { Pager } from "../ui/Pager";
import { StatusBadge } from "../ui/StatusBadge";
import { TableScroll } from "../ui/TableScroll";
import { BehindHeading, CARD, CELL, Opens, useFilters } from "./registryParts";

type Account = Report["accounts"][number]["account"];

function Columns({ names }: { names: string[] }) {
  return (
    <thead>
      <tr className="text-sm text-muted">
        {names.map((name) => (
          <th key={name} scope="col" className={CELL}>
            {name}
          </th>
        ))}
      </tr>
    </thead>
  );
}

function accountName(account: Account): string {
  return `${account.bank_name} · ${account.account_name}`;
}

/**
 * Finance's reconciliation and transfers: the money moved between the college's own
 * accounts on the days, from the box into the banks, between two accounts, from a bank
 * into the box, and what the banks charged, each currency on its own, with how many the
 * bank's statement has not matched yet; then every bank account with its balance today and
 * its last match with the bank. Without days it is the month so far. Every count opens
 * its documents.
 */
export function TransfersReport() {
  const [from, setFrom] = useState("");
  const [to, setTo] = useState("");
  const filters: Record<string, string> = {};
  if (from) filters.from = from;
  if (to) filters.to = to;
  const report = useTransfers(filters);
  const found = report.data;

  const documents = (row: Report["moved"][number], unreconciled: boolean) =>
    transfersBehind({
      from: found?.since ?? "",
      to: found?.until ?? "",
      kind: row.kind,
      currency: row.currency,
      ...(unreconciled ? { unreconciled: "1" } : {}),
    });

  return (
    <section aria-labelledby="report-transfers" className={CARD}>
      <h2 id="report-transfers" className="m-0 text-lg font-semibold text-heading">
        {t("reports.transfers")}
      </h2>
      <p className="m-0 text-sm text-muted">{t("reports.transfersIntro")}</p>
      <div className="flex flex-wrap items-end gap-3" data-print="hide">
        <Field
          id="report-transfers-from"
          type="date"
          label={t("reports.from")}
          className="max-w-xs"
          value={from}
          onChange={(event) => setFrom(event.target.value)}
        />
        <Field
          id="report-transfers-to"
          type="date"
          label={t("reports.to")}
          className="max-w-xs"
          value={to}
          onChange={(event) => setTo(event.target.value)}
        />
      </div>
      {found && (
        <p className="m-0 text-sm" aria-label={t("reports.filters")}>
          {t("reports.businessDays")}: {formatDate(found.since)} – {formatDate(found.until)} ·{" "}
          {t("reports.extractedAt")}: {formatDateTime(found.extracted_at)}
        </p>
      )}

      {report.error && <Alert tone="danger">{report.error.message}</Alert>}
      {report.isPending && <p className="m-0 text-muted" role="status">{t("common.loading")}</p>}
      {found && (
        <>
          <h3 className="m-0 text-base font-semibold text-heading">{t("reports.movedMoney")}</h3>
          {found.moved.length === 0 && <p className="m-0 text-muted">{t("reports.noMoved")}</p>}
          {found.moved.length > 0 && (
            <TableScroll label={t("reports.movedMoney")}>
              <table className="w-full border-collapse text-base">
                <caption className="sr-only">{t("reports.movedMoney")}</caption>
                <Columns
                  names={[
                    t("reports.movedKind"),
                    t("reports.movedCount"),
                    t("reports.amount"),
                    t("reports.unreconciledCount"),
                  ]}
                />
                <tbody>
                  {found.moved.map((row) => {
                    const name = `${row.kind_label} · ${currencyName(row.currency)}`;
                    return (
                      <tr key={`${row.kind}-${row.currency}`}>
                        <th scope="row" className={`${CELL} font-normal`}>
                          {name}
                        </th>
                        <td className={CELL}>
                          <Opens
                            count={row.count}
                            to={documents(row, false)}
                            label={`${name} · ${t("reports.movedCount")}`}
                          />
                        </td>
                        <td className={CELL}>
                          <Money amount={row.amount} currency={row.currency} />
                        </td>
                        <td className={CELL}>
                          <Opens
                            count={row.unreconciled}
                            to={documents(row, true)}
                            label={`${name} · ${t("reports.unreconciledCount")}`}
                          />
                        </td>
                      </tr>
                    );
                  })}
                </tbody>
              </table>
            </TableScroll>
          )}

          <h3 className="m-0 text-base font-semibold text-heading">{t("reports.bankAccounts")}</h3>
          {found.accounts.length === 0 && <p className="m-0 text-muted">{t("reports.noBankAccounts")}</p>}
          {found.accounts.length > 0 && (
            <TableScroll label={t("reports.bankAccounts")}>
              <table className="w-full border-collapse text-base">
                <caption className="sr-only">{t("reports.bankAccounts")}</caption>
                <Columns
                  names={[
                    t("reports.bankAccount"),
                    t("reports.balanceToday"),
                    t("reports.reconciledThrough"),
                    t("reports.reconciliationDifference"),
                    t("reports.rowsAfter"),
                  ]}
                />
                <tbody>
                  {found.accounts.map((row) => {
                    const currency = row.account.currency;
                    return (
                      <tr key={row.account.id}>
                        <th scope="row" className={`${CELL} font-normal`}>
                          <Link to={`/treasury/banks/${row.account.id}/statement`} className="text-link">
                            {accountName(row.account)}
                          </Link>
                          <span className="block text-sm text-muted">
                            {currencyName(currency)}
                            {!row.is_active && <> · {t("banks.inactive")}</>}
                          </span>
                        </th>
                        <td className={CELL}>
                          <Money amount={row.balance} currency={currency} />
                        </td>
                        <td className={CELL}>
                          {row.reconciled_through ? (
                            <Link
                              to={`/treasury/banks/${row.account.id}/reconciliations`}
                              className="text-link"
                            >
                              {formatDate(row.reconciled_through)}
                            </Link>
                          ) : (
                            t("reports.neverReconciled")
                          )}
                        </td>
                        <td className={CELL}>
                          {row.difference !== null && (
                            <>
                              <Money amount={row.difference} currency={currency} />
                              {row.bank_balance !== null && row.ledger_balance !== null && (
                                <span className="block text-sm text-muted">
                                  {t("reports.bankAndLedger")}: <Money amount={row.bank_balance} currency={currency} />{" "}
                                  / <Money amount={row.ledger_balance} currency={currency} />
                                </span>
                              )}
                              {row.explanation && (
                                <span className="block text-sm text-muted">{row.explanation}</span>
                              )}
                            </>
                          )}
                        </td>
                        <td className={CELL}>{formatCount(row.unreconciled_rows)}</td>
                      </tr>
                    );
                  })}
                </tbody>
              </table>
            </TableScroll>
          )}
        </>
      )}
    </section>
  );
}

/** One side of a document: a bank account, or else the box with its session; a fee has no other side. */
function Side({ account, session }: { account: MovedMoney["from_account"]; session: number | null }) {
  if (account) {
    return (
      <Link to={`/treasury/banks/${account.id}/statement`} className="text-link">
        {accountName(account)}
      </Link>
    );
  }
  if (session !== null) {
    return (
      <Link to={`/treasury/sessions/${session}`} className="text-link">
        {t("banks.fromBox")}
      </Link>
    );
  }
  return null;
}

const PARAMS = ["from", "to", "kind", "currency", "unreconciled"] as const;

/** The documents behind one number of the transfers report, in the order they were made. */
export function TransfersBehindPage() {
  const filters = useFilters(PARAMS);
  const documents = usePagedList<MovedMoney>(["reports", "transfers", "list"], "/reports/transfers/list/", filters);
  const first = documents.data?.results[0];
  const parts: string[] = [];
  if (filters.from || filters.to) {
    const since = filters.from ? formatDate(filters.from) : "…";
    const until = filters.to ? formatDate(filters.to) : "…";
    parts.push(`${t("reports.businessDays")}: ${since} – ${until}`);
  }
  if (filters.kind && first) parts.push(`${t("reports.movedKind")}: ${first.kind_label}`);
  if (filters.currency) parts.push(`${t("reports.currency")}: ${currencyName(filters.currency)}`);
  if (filters.unreconciled === "1") parts.push(t("reports.unreconciledOnly"));

  return (
    <>
      <BehindHeading title={t("reports.transfersBehind")} focus={documents.top} />
      {parts.length > 0 && (
        <p className="m-0 text-sm" aria-label={t("reports.filters")}>
          {parts.join(" · ")}
        </p>
      )}
      {documents.error && <Alert tone="danger">{documents.error.message}</Alert>}
      {documents.isPending && <p className="m-0 text-muted" role="status">{t("common.loading")}</p>}
      {documents.data && (
        <p className="m-0 text-sm text-muted" role="status">
          {t("reports.count")}: {formatCount(documents.data.count)}
        </p>
      )}
      {documents.data?.count === 0 && <p className="m-0 text-muted">{t("reports.noTransfersRows")}</p>}
      {documents.data && documents.data.count > 0 && (
        <TableScroll label={t("reports.transfersBehind")}>
          <table className="w-full border-collapse text-base">
            <caption className="sr-only">{t("reports.transfersBehind")}</caption>
            <Columns
              names={[
                t("reports.document"),
                t("reports.day"),
                t("reports.movedFrom"),
                t("reports.movedTo"),
                t("reports.amount"),
                t("banks.reconcile"),
              ]}
            />
            <tbody>
              {documents.data.results.map((row) => (
                <tr key={`${row.kind}-${row.id}`}>
                  <th scope="row" className={`${CELL} font-normal`}>
                    {row.kind_label}
                    <span className="block text-sm text-muted">
                      <Latin>{row.reference}</Latin>
                      {row.approval_reference && (
                        <>
                          {" "}
                          · {t("reports.approvalRef")}: {row.approval_reference}
                        </>
                      )}
                    </span>
                  </th>
                  <td className={CELL}>
                    {formatDate(row.business_date)}
                    {row.bank_date && row.bank_date !== row.business_date && (
                      <span className="block text-sm text-muted">
                        {t("reports.bankDate")}: {formatDate(row.bank_date)}
                      </span>
                    )}
                  </td>
                  <td className={CELL}>
                    <Side account={row.from_account} session={row.session} />
                  </td>
                  <td className={CELL}>
                    <Side account={row.to_account} session={row.session} />
                  </td>
                  <td className={CELL}>
                    <Money amount={row.amount} currency={row.currency} />
                    {row.received_amount && row.received_currency && row.received_currency !== row.currency && (
                      <span className="block text-sm text-muted">
                        {t("reports.received")}:{" "}
                        <Money amount={row.received_amount} currency={row.received_currency} />
                      </span>
                    )}
                  </td>
                  <td className={CELL}>
                    {row.reconciled ? t("reports.matched") : <StatusBadge status="transfer.pending" />}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </TableScroll>
      )}
      <Pager page={documents.page} pages={documents.pages} onPage={documents.goTo} />
    </>
  );
}
