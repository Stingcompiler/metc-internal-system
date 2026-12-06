import { useQuery } from "@tanstack/react-query";

import { fetchHealth } from "../api/health";
import { t } from "../i18n";
import { Alert } from "./Alert";
import { Button } from "./Button";

/**
 * Tells an employee that a sign-in can fail because of the connection, not their password.
 * While the server answers it says nothing: a word on every visit is one more thing to read.
 */
export function ServerStatus() {
  const health = useQuery({ queryKey: ["health"], queryFn: fetchHealth });

  if (!health.isError) {
    return null;
  }
  return (
    <Alert tone="danger">
      <p className="m-0 font-semibold">{t("server.offline")}</p>
      <p className="m-0 mt-1">{t("server.offlineHint")}</p>
      <Button
        variant="secondary"
        className="mt-2"
        busy={health.isFetching}
        onClick={() => void health.refetch()}
      >
        {t("server.retry")}
      </Button>
    </Alert>
  );
}
