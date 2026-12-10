import { useMutation, useQueryClient } from "@tanstack/react-query";
import { Link, useNavigate, useParams } from "react-router";

import { api, ApiError } from "../api/client";
import { cashSessionKey, useCashSession } from "../api/treasury";
import type { CashSession } from "../api/treasury";
import { formatDateTime } from "../design/format";
import { t } from "../i18n";
import { Alert } from "../ui/Alert";
import { CountGrid } from "../ui/CountGrid";
import { Latin } from "../ui/Facts";
import type { CashCount } from "../ui/CountGrid";

export function CashClosePage() {
  const id = Number(useParams().id);
  const navigate = useNavigate();
  const queryClient = useQueryClient();
  const session = useCashSession(id);
  const close = useMutation({
    mutationFn: (counts: CashCount[]) =>
      api<CashSession>(`/treasury/sessions/${id}/close/`, { method: "POST", body: { counts } }),
    onSuccess: async (after) => {
      queryClient.setQueryData(cashSessionKey(after.id), after);
      await queryClient.invalidateQueries({ queryKey: ["treasury", "sessions"] });
      await navigate(`/treasury/sessions/${after.id}`, { state: { closed: true } });
    },
  });
  const failure = close.error instanceof ApiError ? close.error : null;

  let body;
  if (session.isPending) {
    body = <p className="m-0 text-muted" role="status">{t("common.loading")}</p>;
  } else if (session.error) {
    body = <Alert tone="danger">{session.error.message}</Alert>;
  } else if (session.data.status === "closed") {
    body = <Alert tone="info">{t("cash.alreadyClosed")}</Alert>;
  } else {
    body = (
      <>
        <p className="m-0 text-muted">
          {t("cash.closeIntro")} <Latin>{formatDateTime(session.data.opened_at)}</Latin>.
        </p>
        <CountGrid
          rows={session.data.figures.map((row) => ({
            currency: row.currency,
            expected: row.expected,
          }))}
          submitLabel={t("cash.closeBox")}
          busy={close.isPending}
          failure={failure}
          onSubmit={(counts) => close.mutate(counts)}
        />
      </>
    );
  }

  return (
    <>
      <h1 className="m-0 text-xl font-bold text-heading wide:text-2xl">{t("cash.closeTitle")}</h1>
      {body}
      <Link to={`/treasury/sessions/${id}`} className="text-base text-link">
        {t("common.back")}
      </Link>
    </>
  );
}
