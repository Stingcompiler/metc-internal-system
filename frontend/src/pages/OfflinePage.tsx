import { useState } from "react";

import { formatDateTime } from "../design/format";
import { t } from "../i18n";
import { useSession } from "../session/SessionProvider";
import { Button } from "../ui/Button";
import { PageFrame } from "../ui/PageFrame";

/**
 * The app opened again without a connection, on a device where an account is signed in,
 * and nothing may be shown (plan §11, 11.1): the screen is locked, which the server alone
 * opens, or the device holds no copy for the account. An account whose screen was not
 * locked reads on from the device's copies instead and never sees this page. It goes back
 * in on its own when the server answers, and from the button before that.
 */
export function OfflinePage({ lastSync, locked }: { lastSync: number; locked: boolean }) {
  const { retry } = useSession();
  const [trying, setTrying] = useState(false);

  return (
    <PageFrame title={t("offline.title")} lead={t("offline.signedIn")}>
      <div className="grid gap-3 card wide:[--card-p:1.5rem]">
        <p className="m-0 font-semibold text-warning-text" role="status">
          {t("connection.lastSync")}: {formatDateTime(new Date(lastSync).toISOString())}
        </p>
        <p className="m-0">{t(locked ? "offline.locked" : "offline.nothingKept")}</p>
        <p className="m-0 text-muted">{t("offline.cash")}</p>
        <Button
          variant="secondary"
          busy={trying}
          onClick={() => {
            setTrying(true);
            void retry().finally(() => setTrying(false));
          }}
        >
          {t("offline.retry")}
        </Button>
      </div>
    </PageFrame>
  );
}
