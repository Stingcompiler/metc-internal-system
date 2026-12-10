import { useMutation, useQueryClient } from "@tanstack/react-query";
import { Link, useNavigate } from "react-router";

import { api, ApiError } from "../api/client";
import { cashSessionKey, openingExpected, useCurrencies, useLatestSession } from "../api/treasury";
import type { CashSession } from "../api/treasury";
import { t } from "../i18n";
import { Alert } from "../ui/Alert";
import { CountGrid } from "../ui/CountGrid";
import type { CashCount } from "../ui/CountGrid";

/** Refusals that name the session already open, which the clerk goes to instead. */
const HELD = new Set(["SESSION_ALREADY_OPEN"]);

export function CashOpenPage() {
  const navigate = useNavigate();
  const queryClient = useQueryClient();
  const currencies = useCurrencies();
  const lastClosed = useLatestSession("closed");
  const open = useMutation({
    mutationFn: (counts: CashCount[]) =>
      api<CashSession>("/treasury/sessions/", { method: "POST", body: { counts } }),
    onSuccess: async (session) => {
      queryClient.setQueryData(cashSessionKey(session.id), session);
      await queryClient.invalidateQueries({ queryKey: ["treasury", "sessions"] });
      await navigate(`/treasury/sessions/${session.id}`, { state: { opened: true } });
    },
  });
  const failure = open.error instanceof ApiError ? open.error : null;
  const held =
    failure && HELD.has(failure.code) ? Number(failure.currentState.session_id) : null;

  let body;
  if (currencies.isPending || lastClosed.isPending) {
    body = <p className="m-0 text-muted" role="status">{t("common.loading")}</p>;
  } else if (currencies.error || lastClosed.error) {
    body = <Alert tone="danger">{(currencies.error ?? lastClosed.error)?.message}</Alert>;
  } else {
    const rows = currencies.data.map((currency) => ({
      currency: currency.code,
      expected: openingExpected(lastClosed.data, currency.code),
    }));
    body = (
      <>
        {lastClosed.data?.closed_automatically && (
          <Alert tone="warning">{t("cash.papersFirst")}</Alert>
        )}
        <CountGrid
        rows={rows}
        submitLabel={t("cash.openBox")}
        busy={open.isPending}
        failure={failure}
        onSubmit={(counts) => open.mutate(counts)}
        failureAction={
          held !== null && (
            <Link to={`/treasury/sessions/${held}`} className="text-link">
              {t("cash.openSession")}
            </Link>
          )
        }
      />
      </>
    );
  }

  return (
    <>
      <h1 className="m-0 text-xl font-bold text-heading wide:text-2xl">{t("cash.openTitle")}</h1>
      <p className="m-0 text-muted">{t("cash.openIntro")}</p>
      {body}
      <Link to="/treasury" className="text-base text-link">
        {t("common.back")}
      </Link>
    </>
  );
}
