import { ArrowRightLeft, BookOpenCheck, Landmark } from "lucide-react";
import { Link } from "react-router";

import { usePagedList } from "../api/paging";
import { SESSION_STATE, useLatestSession } from "../api/treasury";
import type { CashSession } from "../api/treasury";
import { formatDateTime } from "../design/format";
import { t } from "../i18n";
import { usePermissions } from "../session/useMe";
import { Alert } from "../ui/Alert";
import { ButtonLink } from "../ui/ButtonLink";
import { Money } from "../ui/Money";
import { Pager } from "../ui/Pager";
import { StatusBadge } from "../ui/StatusBadge";
import { Tile, Tiles } from "../ui/Tiles";

const CARD = "grid gap-3 card";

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
    return <p className="m-0 text-muted" role="status">{t("common.loading")}</p>;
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
            {t("cash.openSince")} {formatDateTime(session.opened_at)} ·{" "}
            {session.opened_by}
          </p>
          <p className="m-0 text-sm text-muted">
            {t("cash.closesAt")} {formatDateTime(session.closes_at)}
          </p>
          <NowHeld session={session} />
          <div className="flex flex-wrap gap-3">
            <ButtonLink to={`/treasury/sessions/${session.id}`} variant="primary">
              {t("cash.openSession")}
            </ButtonLink>
            {can("treasury.keep") && (
              <ButtonLink
                to="/treasury/deposits/new"
              >
                {t("cash.deposit")}
              </ButtonLink>
            )}
            {can("treasury.keep") && (
              <ButtonLink
                to="/treasury/withdrawals/new"
              >
                {t("cash.withdraw")}
              </ButtonLink>
            )}
          </div>
        </>
      ) : (
        <>
          <p className="m-0 text-muted">{t("cash.closedNow")}</p>
          {can("treasury.keep") && (
            <ButtonLink to="/treasury/open" variant="primary">
              {t("cash.openBox")}
            </ButtonLink>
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
      <h1 ref={sessions.top} tabIndex={-1} className="m-0 text-xl font-bold text-heading wide:text-2xl">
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
          <Tile to="/treasury/paper-books" icon={BookOpenCheck}>
            {t("paperBook.title")}
          </Tile>
        </Tiles>
      </nav>

      <h2 className="m-0 text-lg font-semibold text-heading">{t("cash.sessions")}</h2>
      {sessions.error && <Alert tone="danger">{sessions.error.message}</Alert>}
      {sessions.isPending && <p className="m-0 text-muted" role="status">{t("common.loading")}</p>}
      {sessions.data?.count === 0 && <p className="m-0 text-muted">{t("cash.noSessions")}</p>}
      <ul className="m-0 grid list-none gap-2 p-0" aria-label={t("cash.sessions")}>
        {sessions.data?.results.map((session) => (
          <li key={session.id}>
            <Link
              to={`/treasury/sessions/${session.id}`}
              className="flex flex-wrap items-center justify-between gap-2 card [--card-p:0.75rem] text-ink no-underline"
            >
              <span className="font-semibold">
                {formatDateTime(session.opened_at)}
              </span>
              <span className="text-sm text-muted">{session.opened_by}</span>
              <span className="flex flex-wrap items-center gap-2">
                {session.closed_automatically && (
                  <span className="text-sm text-muted">{t("cash.closedAuto")}</span>
                )}
                <StatusBadge status={SESSION_STATE[session.status ?? "open"]} />
              </span>
            </Link>
          </li>
        ))}
      </ul>
      <Pager page={sessions.page} pages={sessions.pages} onPage={sessions.goTo} />
    </>
  );
}
