import { Link, useParams } from "react-router";

import { ApiError } from "../api/client";
import { usePagedList } from "../api/paging";
import { SESSION_STATE, useCashSession } from "../api/treasury";
import type {
  AccountTransfer,
  BankWithdrawal,
  CashFigures,
  CashFlow,
  Movement,
} from "../api/treasury";
import { formatCount, formatDate, formatDateTime } from "../design/format";
import { t } from "../i18n";
import type { MessageKey } from "../i18n";
import { usePermissions } from "../session/useMe";
import { Alert } from "../ui/Alert";
import { ButtonLink } from "../ui/ButtonLink";
import { Fact, Facts, Latin } from "../ui/Facts";
import { currencyName, Money } from "../ui/Money";
import { Pager } from "../ui/Pager";
import { StatusBadge } from "../ui/StatusBadge";
import { useArrival } from "../ui/useArrival";

const CARD = "grid gap-3 card";

/** A difference is shown with what explains it; none is shown as none. */
export function Counted({
  counted,
  difference,
  explanation,
  currency,
}: {
  counted: string;
  difference: string;
  explanation: string;
  currency: string;
}) {
  return (
    <>
      <Money amount={counted} currency={currency} />
      {difference !== "0.00" && (
        <span className="block text-sm text-warning-text">
          {t("cash.difference")}: <Money amount={difference} currency={currency} />
          {explanation && <> · {explanation}</>}
        </span>
      )}
    </>
  );
}

function CurrencyFigures({ row }: { row: CashFigures }) {
  const id = `figures-${row.currency}`;
  return (
    <section aria-labelledby={id} className={CARD}>
      <h2 id={id} className="m-0 text-lg font-semibold text-heading">
        {currencyName(row.currency)}
      </h2>
      <Facts>
        <Fact label={t("cash.openingCounted")}>
          <Counted
            counted={row.opening_counted}
            difference={row.opening_difference}
            explanation={row.opening_explanation}
            currency={row.currency}
          />
        </Fact>
        <Fact label={t("cash.in")}>
          <Money amount={row.cash_in} currency={row.currency} />
        </Fact>
        <Fact label={t("cash.out")}>
          <Money amount={row.cash_out} currency={row.currency} />
        </Fact>
        <Fact label={t("cash.expectedNow")}>
          <span className="font-semibold">
            <Money amount={row.expected} currency={row.currency} />
          </span>
        </Fact>
        {row.closing_counted !== null && (
          <Fact label={t("cash.closingCounted")}>
            <Counted
              counted={row.closing_counted}
              difference={row.closing_difference ?? "0.00"}
              explanation={row.closing_explanation}
              currency={row.currency}
            />
          </Fact>
        )}
      </Facts>
      <Flows flows={row.flows} currency={row.currency} />
    </section>
  );
}

/** What moved through the box, by the kind of document a clerk would match it against. */
const FLOWS: Partial<Record<string, MessageKey>> = {
  "payments.receipt in": "cash.flowReceipts",
  "payments.receipt out": "cash.flowChange",
  "treasury.transfer out": "cash.flowDeposits",
  "treasury.bankwithdrawal in": "cash.flowWithdrawals",
  "payments.emergencyreceipt in": "cash.flowPaper",
  "expenses.expensevoucher out": "cash.flowExpenses",
};

function flowName(flow: CashFlow): string {
  const key = FLOWS[`${flow.document_type} ${flow.direction}`];
  return key ? t(key) : `${t("cash.flowOther")} · ${t(flow.direction === "in" ? "cash.in" : "cash.out")}`;
}

function Flows({ flows, currency }: { flows: CashFlow[]; currency: string }) {
  if (flows.length === 0) {
    return null;
  }
  return (
    <ul className="m-0 grid list-none gap-2 p-0" aria-label={t("cash.flows")}>
      {flows.map((flow) => (
        <li
          key={`${flow.document_type} ${flow.direction}`}
          className="flex flex-wrap items-baseline justify-between gap-x-4 border-t border-line pt-2"
        >
          <span>
            {flowName(flow)}
            <span className="block text-sm text-muted">
              {t("cash.documents")} {formatCount(flow.documents)}
            </span>
          </span>
          <Money amount={flow.total} currency={currency} />
        </li>
      ))}
    </ul>
  );
}

/** The document a ledger row belongs to, as a clerk would name it. */
const DOCUMENTS: Partial<Record<string, MessageKey>> = {
  "payments.receipt": "ledger.receipt",
  "payments.emergencyreceipt": "ledger.paperReceipt",
  "treasury.transfer": "ledger.transfer",
  "treasury.bankwithdrawal": "ledger.withdrawal",
  "treasury.bankaccount": "ledger.opening",
  "expenses.expensevoucher": "ledger.expenseVoucher",
};

function documentName(type: string) {
  const key = DOCUMENTS[type];
  return key ? `${t(key)} · ` : "";
}

/** Cash taken from this session to the bank, each with the day the bank enters it. */
function Deposits({ sessionId }: { sessionId: number }) {
  const transfers = usePagedList<AccountTransfer>(["treasury", "transfers"], "/treasury/transfers/", {
    session: String(sessionId),
  });
  if (transfers.error) {
    return <Alert tone="danger">{transfers.error.message}</Alert>;
  }
  if (!transfers.data || transfers.data.count === 0) {
    return null;
  }
  return (
    <section aria-labelledby="cash-deposits" className={CARD}>
      <h2 id="cash-deposits" className="m-0 text-lg font-semibold text-heading">
        {t("cash.deposits")}
      </h2>
      <ul className="m-0 grid list-none gap-2 p-0" aria-label={t("cash.deposits")}>
        {transfers.data.results.map((transfer) => (
          <li
            key={transfer.id}
            className="flex flex-wrap items-baseline justify-between gap-x-4 gap-y-1 border-t border-line pt-2"
          >
            <span>
              {transfer.bank_account} · {transfer.reference}
              <span className="block text-sm text-muted">
                {t("cash.bankDate")} {formatDate(transfer.bank_date)} · {transfer.created_by}
              </span>
            </span>
            <span className="flex flex-wrap items-center gap-2">
              {transfer.pending_reconciliation && <StatusBadge status="transfer.pending" />}
              <Money amount={transfer.amount} currency={transfer.currency} />
            </span>
          </li>
        ))}
      </ul>
      <Pager page={transfers.page} pages={transfers.pages} onPage={transfers.goTo} />
    </section>
  );
}

/** Cash drawn from the bank into this session, each with the bank's reference and its approval. */
function Withdrawals({ sessionId }: { sessionId: number }) {
  const withdrawals = usePagedList<BankWithdrawal>(
    ["treasury", "withdrawals"],
    "/treasury/withdrawals/",
    { session: String(sessionId) },
  );
  if (withdrawals.error) {
    return <Alert tone="danger">{withdrawals.error.message}</Alert>;
  }
  if (!withdrawals.data || withdrawals.data.count === 0) {
    return null;
  }
  return (
    <section aria-labelledby="cash-withdrawals" className={CARD}>
      <h2 id="cash-withdrawals" className="m-0 text-lg font-semibold text-heading">
        {t("cash.withdrawals")}
      </h2>
      <ul className="m-0 grid list-none gap-2 p-0" aria-label={t("cash.withdrawals")}>
        {withdrawals.data.results.map((withdrawal) => (
          <li
            key={withdrawal.id}
            className="flex flex-wrap items-baseline justify-between gap-x-4 gap-y-1 border-t border-line pt-2"
          >
            <span>
              {withdrawal.bank_account} · {withdrawal.reference}
              <span className="block text-sm text-muted">
                {t("cash.approvedBy")} {withdrawal.approval_reference} · {withdrawal.created_by}
              </span>
            </span>
            <Money amount={withdrawal.amount} currency={withdrawal.currency} />
          </li>
        ))}
      </ul>
      <Pager page={withdrawals.page} pages={withdrawals.pages} onPage={withdrawals.goTo} />
    </section>
  );
}

/** What moved through the box in this session, the latest first. */
function Ledger({ sessionId }: { sessionId: number }) {
  const movements = usePagedList<Movement>(["treasury", "movements"], "/treasury/movements/", {
    session: String(sessionId),
  });
  return (
    <section aria-labelledby="cash-ledger" className={CARD}>
      <h2 id="cash-ledger" className="m-0 text-lg font-semibold text-heading">
        {t("cash.ledger")}
      </h2>
      {movements.error && <Alert tone="danger">{movements.error.message}</Alert>}
      {movements.isPending && <p className="m-0 text-muted" role="status">{t("common.loading")}</p>}
      {movements.data?.count === 0 && <p className="m-0 text-muted">{t("cash.noMovements")}</p>}
      <ul className="m-0 grid list-none gap-2 p-0" aria-label={t("cash.ledger")}>
        {movements.data?.results.map((movement) => (
          <li
            key={movement.id}
            className="flex flex-wrap items-baseline justify-between gap-x-4 border-t border-line pt-2"
          >
            <span>
              {documentName(movement.document_type)}
              {movement.direction_label} · {movement.created_by}
              {movement.created_at && (
                <span className="block text-sm text-muted">
                  {formatDateTime(movement.created_at)}
                </span>
              )}
            </span>
            <Money amount={movement.amount} currency={movement.currency} />
          </li>
        ))}
      </ul>
      <Pager page={movements.page} pages={movements.pages} onPage={movements.goTo} />
    </section>
  );
}

export function CashSessionPage() {
  const id = Number(useParams().id);
  const { opened, closed, deposited, withdrawn } = useArrival<
    "opened" | "closed" | "deposited" | "withdrawn"
  >();
  const { can } = usePermissions();
  const session = useCashSession(id);

  if (session.isPending) {
    return <p className="m-0 text-muted" role="status">{t("common.loading")}</p>;
  }
  if (session.error) {
    const missing = session.error instanceof ApiError && session.error.status === 404;
    return (
      <>
        <Alert tone="danger">{missing ? t("cash.notFound") : session.error.message}</Alert>
        <Link to="/treasury" className="text-base text-link">
          {t("common.back")}
        </Link>
      </>
    );
  }
  const found = session.data;
  const isOpen = found.status === "open";

  return (
    <>
      <div className="flex flex-wrap items-center justify-between gap-2">
        <h1 className="m-0 text-xl font-bold text-heading wide:text-2xl">
          {t("cash.sessionTitle")} <Latin>{formatDateTime(found.opened_at)}</Latin>
        </h1>
        <StatusBadge status={SESSION_STATE[found.status ?? "open"]} />
      </div>
      {opened && <Alert tone="success">{t("cash.openedDone")}</Alert>}
      {closed && <Alert tone="success">{t("cash.closedDone")}</Alert>}
      {deposited && <Alert tone="success">{t("cash.deposited")}</Alert>}
      {withdrawn && <Alert tone="success">{t("cash.withdrawn")}</Alert>}
      {found.closed_automatically && <Alert tone="warning">{t("cash.closedAutoNote")}</Alert>}

      <section aria-labelledby="cash-facts" className={CARD}>
        <h2 id="cash-facts" className="m-0 text-lg font-semibold text-heading">
          {t("cash.details")}
        </h2>
        <Facts>
          <Fact label={t("cash.openedBy")}>
            {found.opened_by}
            <> · {formatDateTime(found.opened_at)}</>
          </Fact>
          {found.closed_by && (
            <Fact label={t("cash.closedBy")}>
              {found.closed_by}
              {found.closed_at && <> · {formatDateTime(found.closed_at)}</>}
            </Fact>
          )}
          {found.closed_automatically && found.closed_at && (
            <Fact label={t("cash.closedAuto")}>
              <Latin>{formatDateTime(found.closed_at)}</Latin>
            </Fact>
          )}
          {isOpen && (
            <Fact label={t("cash.closesAt")}>
              <Latin>{formatDateTime(found.closes_at)}</Latin>
            </Fact>
          )}
        </Facts>
      </section>

      {found.figures.map((row) => (
        <CurrencyFigures key={row.currency} row={row} />
      ))}

      {isOpen && can("treasury.keep") && (
        <div className="flex flex-wrap gap-3">
          <ButtonLink to="/treasury/deposits/new">
            {t("cash.deposit")}
          </ButtonLink>
          <ButtonLink to="/treasury/withdrawals/new">
            {t("cash.withdraw")}
          </ButtonLink>
          <ButtonLink to={`/treasury/sessions/${found.id}/close`}>
            {t("cash.closeBox")}
          </ButtonLink>
        </div>
      )}

      <Deposits sessionId={found.id} />
      <Withdrawals sessionId={found.id} />
      <Ledger sessionId={found.id} />

      <Link to="/treasury" className="text-base text-link">
        {t("cash.title")}
      </Link>
    </>
  );
}
