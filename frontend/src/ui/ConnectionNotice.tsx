import { useQueryClient } from "@tanstack/react-query";
import { useSyncExternalStore } from "react";

import { formatDateTime } from "../design/format";
import { t } from "../i18n";

function onConnectionChange(changed: () => void): () => void {
  window.addEventListener("online", changed);
  window.addEventListener("offline", changed);
  return () => {
    window.removeEventListener("online", changed);
    window.removeEventListener("offline", changed);
  };
}

/** Whether the device says it has a connection, as it changes. */
export function useOnline(): boolean {
  return useSyncExternalStore(
    onConnectionChange,
    () => navigator.onLine,
    () => true,
  );
}

/** When anything shown was last read from the server: the newest answer in the cache. */
function useLastSync(): number {
  const cache = useQueryClient().getQueryCache();
  const newest = () =>
    cache.getAll().reduce((latest, query) => Math.max(latest, query.state.dataUpdatedAt), 0);
  return useSyncExternalStore((changed) => cache.subscribe(changed), newest, newest);
}

/**
 * Says the connection is gone, and since when what is on the screen was read: the pages
 * keep showing what they read, and nothing is confirmed until the connection is back (plan
 * §11). When it returns, the pages read again on their own, permissions with them.
 */
export function ConnectionNotice() {
  const online = useOnline();
  const lastSync = useLastSync();
  // Nothing on the page while connected: an empty status region would stand beside the
  // pages' own, and say nothing.
  if (online) {
    return null;
  }
  return (
    <p role="status" className="m-0 bg-warning-bg px-4 py-2 text-sm text-warning-text">
      {t("connection.offline")} {t("connection.lastSync")}:{" "}
      {lastSync ? formatDateTime(new Date(lastSync).toISOString()) : t("connection.never")}
    </p>
  );
}
