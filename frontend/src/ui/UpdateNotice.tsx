import { useRegisterSW } from "virtual:pwa-register/react";

import { t } from "../i18n";
import { Button } from "./Button";

/**
 * Registers the service worker that keeps the interface on the device, and says when a newer
 * version is ready. The page changes only when the employee chooses, so a form being filled
 * is never lost to an update.
 */
export function UpdateNotice() {
  const {
    needRefresh: [ready],
    updateServiceWorker,
  } = useRegisterSW();
  if (!ready) {
    return null;
  }
  return (
    <div
      role="status"
      className="flex flex-wrap items-center justify-between gap-2 bg-info-bg px-4 py-2 text-sm text-info-text"
    >
      <p className="m-0">{t("update.ready")}</p>
      <Button variant="secondary" onClick={() => void updateServiceWorker(true)}>
        {t("update.apply")}
      </Button>
    </div>
  );
}
