import { Link, useParams } from "react-router";

import { ApiError } from "../api/client";
import { usePagedList } from "../api/paging";
import { SESSION_STATE, useCashSession } from "../api/treasury";
import type { CashFigures, Movement } from "../api/treasury";
import { formatDate, formatDateTime } from "../design/format";
import { t } from "../i18n";
import { usePermissions } from "../session/useMe";
import { Alert } from "../ui/Alert";
import { Fact, Facts } from "../ui/Facts";
import { currencyName, Money } from "../ui/Money";
import { Pager } from "../ui/Pager";
import { StatusBadge } from "../ui/StatusBadge";
import { useArrival } from "../ui/useArrival";

const CARD = "grid gap-3 rounded-control border border-line bg-surface p-4";

/** A difference is shown with what explains it; none is shown as none. */
function Counted({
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
      {movements.isPending && <p className="m-0 text-muted">{t("common.loading")}</p>}
      {movements.data?.count === 0 && <p className="m-0 text-muted">{t("cash.noMovements")}</p>}
      <ul className="m-0 grid list-none gap-2 p-0" aria-label={t("cash.ledger")}>
        {movements.data?.results.map((movement) => (
          <li
            key={movement.id}
            className="flex flex-wrap items-baseline justify-between gap-x-4 border-t border-line pt-2"
          >
            <span>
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
  const { opened, closed } = useArrival<"opened" | "closed">();
  const { can } = usePermissions();
  const session = useCashSession(id);

  if (session.isPending) {
    return <p className="m-0 text-muted">{t("common.loading")}</p>;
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
        <h1 className="m-0 text-xl font-bold text-heading">
          {t("cash.sessionTitle")} {formatDate(found.business_date)}
        </h1>
        <StatusBadge status={SESSION_STATE[found.status ?? "open"]} />
      </div>
      {opened && <Alert tone="success">{t("cash.openedDone")}</Alert>}
      {closed && <Alert tone="success">{t("cash.closedDone")}</Alert>}

      <section aria-labelledby="cash-facts" className={CARD}>
        <h2 id="cash-facts" className="m-0 text-lg font-semibold text-heading">
          {t("cash.details")}
        </h2>
        <Facts>
          <Fact label={t("cash.openedBy")}>
            {found.opened_by}
            {found.opened_at && <> · {formatDateTime(found.opened_at)}</>}
          </Fact>
          {found.closed_by && (
            <Fact label={t("cash.closedBy")}>
              {found.closed_by}
              {found.closed_at && <> · {formatDateTime(found.closed_at)}</>}
            </Fact>
          )}
        </Facts>
      </section>

      {found.figures.map((row) => (
        <CurrencyFigures key={row.currency} row={row} />
      ))}

      {isOpen && can("treasury.keep") && (
        <Link
          to={`/treasury/sessions/${found.id}/close`}
          className="inline-flex min-h-11 items-center justify-self-start rounded-control border border-field-border bg-surface px-4 text-base font-semibold text-ink no-underline"
        >
          {t("cash.closeBox")}
        </Link>
      )}

      <Ledger sessionId={found.id} />

      <Link to="/treasury" className="text-base text-link">
        {t("cash.title")}
      </Link>
    </>
  );
}
