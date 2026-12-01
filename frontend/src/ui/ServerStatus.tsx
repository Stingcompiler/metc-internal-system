import { useQuery } from "@tanstack/react-query";

import { fetchHealth } from "../api/health";
import type { StatusKey } from "../design/status";
import { t } from "../i18n";
import { Button } from "./Button";
import { StatusBadge } from "./StatusBadge";

/** Tells an employee whether a failed sign-in is their password or the connection. */
export function ServerStatus() {
  const health = useQuery({ queryKey: ["health"], queryFn: fetchHealth });

  let status: StatusKey = "server.checking";
  if (health.isSuccess) {
    status = "server.online";
  } else if (health.isError) {
    status = "server.offline";
  }

  return (
    <section aria-live="polite">
      <div className="flex items-center justify-between gap-3">
        <h2 className="m-0 text-sm font-semibold text-muted">{t("server.title")}</h2>
        <StatusBadge status={status} />
      </div>
      {health.isError && (
        <div className="mt-2">
          <p className="m-0 text-sm text-muted">{t("server.offlineHint")}</p>
          <Button variant="secondary" className="mt-2" onClick={() => void health.refetch()}>
            {t("server.retry")}
          </Button>
        </div>
      )}
    </section>
  );
}
