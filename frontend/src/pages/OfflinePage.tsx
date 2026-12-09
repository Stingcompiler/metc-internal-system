import { useState } from "react";

import { formatDateTime } from "../design/format";
import { t } from "../i18n";
import { useSession } from "../session/SessionProvider";
import { Button } from "../ui/Button";
import { PageFrame } from "../ui/PageFrame";

/**
 * The app opened again without a connection, on a device where an account is signed in
 * (plan §11, 11.1): the interface, since when nothing was read, and the plain fact that
 * nothing of the college is kept here to show. It goes back in on its own when the device
 * says the connection is back, and from the button before that.
 */
export function OfflinePage({ lastSync }: { lastSync: number }) {
  const { retry } = useSession();
  const [trying, setTrying] = useState(false);

  return (
    <PageFrame title={t("offline.title")} lead={t("offline.signedIn")}>
      <div className="grid gap-3 card wide:[--card-p:1.5rem]">
        <p className="m-0 font-semibold text-warning-text" role="status">
          {t("connection.lastSync")}: {formatDateTime(new Date(lastSync).toISOString())}
        </p>
        <p className="m-0">{t("offline.nothingKept")}</p>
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
