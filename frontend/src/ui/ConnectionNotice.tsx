import { useQueryClient } from "@tanstack/react-query";
import { useSyncExternalStore } from "react";

import { oldestShown, onShownChange } from "../api/kept";
import { isReachable, lastAnswerAt, onReachChange } from "../api/reach";
import { formatDateTime } from "../design/format";
import { t } from "../i18n";
import { storedLastSync } from "../session/device";

/** Whether the server answers, as it changes: not whether the device has a network. */
export function useOnline(): boolean {
  return useSyncExternalStore(onReachChange, isReachable, () => true);
}

/** When the server last answered this device: on this page, or before it was opened again. */
function useLastSync(): number {
  const read = () => lastAnswerAt() || storedLastSync() || 0;
  return useSyncExternalStore(onReachChange, read, read);
}

/** When the oldest answer now shown from the device's copy was read, if any is. */
function useOldestShown(): number | null {
  return useSyncExternalStore(onShownChange, oldestShown, oldestShown);
}

/** Whether a page is waiting for something this device never read. */
function useWaiting(): boolean {
  const cache = useQueryClient().getQueryCache();
  const waiting = () =>
    cache
      .getAll()
      .some(
        (query) =>
          query.getObserversCount() > 0 &&
          query.state.status === "pending" &&
          query.state.fetchStatus === "paused",
      );
  return useSyncExternalStore((changed) => cache.subscribe(changed), waiting, waiting);
}

/**
 * Says the connection is gone and since when: the pages keep showing what they read, from
 * the device's copy where it has one, and nothing is confirmed until the connection is
 * back (plan §11). It says how old the oldest copy on show is, and that what the device
 * never read has to wait. When the server answers, the pages read again on their own,
 * permissions with them.
 */
export function ConnectionNotice() {
  const online = useOnline();
  const lastSync = useLastSync();
  const oldest = useOldestShown();
  const waiting = useWaiting();
  // Nothing on the page while connected: an empty status region would stand beside the
  // pages' own, and say nothing.
  if (online) {
    return null;
  }
  return (
    <p role="status" className="m-0 bg-warning-bg px-4 py-2 text-sm text-warning-text">
      {t("connection.offline")} {t("connection.lastSync")}:{" "}
      {lastSync ? formatDateTime(new Date(lastSync).toISOString()) : t("connection.never")}
      {oldest !== null && (
        <>
          {". "}
          {t("connection.fromDevice")}: {formatDateTime(new Date(oldest).toISOString())}
        </>
      )}
      {waiting && (
        <>
          {". "}
          {t("connection.waiting")}
        </>
      )}
    </p>
  );
}
