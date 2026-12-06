import { ArrowRightLeft, Landmark } from "lucide-react";
import { Link } from "react-router";

import { usePagedList } from "../api/paging";
import { SESSION_STATE, useLatestSession } from "../api/treasury";
import type { CashSession } from "../api/treasury";
import { formatDate } from "../design/format";
import { t } from "../i18n";
import { usePermissions } from "../session/useMe";
import { Alert } from "../ui/Alert";
import { Money } from "../ui/Money";
import { Pager } from "../ui/Pager";
import { StatusBadge } from "../ui/StatusBadge";
import { Tile, Tiles } from "../ui/Tiles";

const CARD = "grid gap-3 rounded-control border border-line bg-surface p-4";
const ACTION =
  "inline-flex min-h-11 items-center justify-self-start rounded-control bg-primary px-4 text-base font-semibold text-on-primary no-underline";

/** What is in the box now, in each currency, as the ledger has it. */
function NowHeld({ session }: { session: CashSession }) {
  return (
    <ul className="m-0 grid list-none gap-1 p-0">
      {session.figures.map((row) => (
        <li key={row.currency} className="flex flex-wrap justify-between gap-x-4">
          <span className="text-muted">{t("cash.expectedNow")}</span>
          <Money amount={row.expected} currency={row.currency} />
        </li>
      ))}
    </ul>
  );
}

function Today() {
  const { can } = usePermissions();
  const open = useLatestSession("open");

  if (open.isPending) {
    return <p className="m-0 text-muted">{t("common.loading")}</p>;
  }
  if (open.error) {
    return <Alert tone="danger">{open.error.message}</Alert>;
  }
  const session = open.data;
  return (
    <section aria-labelledby="cash-today" className={CARD}>
      <div className="flex flex-wrap items-center justify-between gap-2">
        <h2 id="cash-today" className="m-0 text-lg font-semibold text-heading">
          {t("cash.box")}
        </h2>
        <StatusBadge status={session ? "cash.open" : "cash.closed"} />
      </div>
      {session ? (
        <>
          <p className="m-0">
            {t("cash.openSince")} {formatDate(session.business_date)} · {session.opened_by}
          </p>
          <NowHeld session={session} />
          <div className="flex flex-wrap gap-3">
            <Link to={`/treasury/sessions/${session.id}`} className={ACTION}>
              {t("cash.openSession")}
            </Link>
            {can("treasury.keep") && (
              <Link
                to="/treasury/deposits/new"
                className="inline-flex min-h-11 items-center rounded-control border border-field-border bg-surface px-4 text-base font-semibold text-ink no-underline"
              >
                {t("cash.deposit")}
              </Link>
            )}
            {can("treasury.keep") && (
              <Link
                to="/treasury/withdrawals/new"
                className="inline-flex min-h-11 items-center rounded-control border border-field-border bg-surface px-4 text-base font-semibold text-ink no-underline"
              >
                {t("cash.withdraw")}
              </Link>
            )}
          </div>
        </>
      ) : (
        <>
          <p className="m-0 text-muted">{t("cash.closedNow")}</p>
          {can("treasury.keep") && (
            <Link to="/treasury/open" className={ACTION}>
              {t("cash.openBox")}
            </Link>
          )}
        </>
      )}
    </section>
  );
}

export function TreasuryPage() {
  const sessions = usePagedList<CashSession>(["treasury", "sessions", "list"], "/treasury/sessions/");

  return (
    <>
      <h1 ref={sessions.top} tabIndex={-1} className="m-0 text-xl font-bold text-heading">
        {t("cash.title")}
      </h1>
      <Today />
      <nav aria-label={t("cash.more")}>
        <Tiles>
          <Tile to="/treasury/rates" icon={ArrowRightLeft}>
            {t("cash.rates")}
          </Tile>
          <Tile to="/treasury/banks" icon={Landmark}>
            {t("cash.banks")}
          </Tile>
        </Tiles>
      </nav>

      <h2 className="m-0 text-lg font-semibold text-heading">{t("cash.sessions")}</h2>
      {sessions.error && <Alert tone="danger">{sessions.error.message}</Alert>}
      {sessions.isPending && <p className="m-0 text-muted">{t("common.loading")}</p>}
      {sessions.data?.count === 0 && <p className="m-0 text-muted">{t("cash.noSessions")}</p>}
      <ul className="m-0 grid list-none gap-2 p-0" aria-label={t("cash.sessions")}>
        {sessions.data?.results.map((session) => (
          <li key={session.id}>
            <Link
              to={`/treasury/sessions/${session.id}`}
              className="flex flex-wrap items-center justify-between gap-2 rounded-control border border-line bg-surface p-3 text-ink no-underline"
            >
              <span className="font-semibold">{formatDate(session.business_date)}</span>
              <span className="text-sm text-muted">{session.opened_by}</span>
              <StatusBadge status={SESSION_STATE[session.status ?? "open"]} />
            </Link>
          </li>
        ))}
      </ul>
      <Pager page={sessions.page} pages={sessions.pages} onPage={sessions.goTo} />
    </>
  );
}
