import { QueryClient, onlineManager } from "@tanstack/react-query";

import { outOfReach } from "./client";
import { isReachable, onReachChange } from "./reach";

/**
 * The cache every page reads through, told about the connection by the server's own
 * answers (`reach.ts`) rather than by the browser.
 *
 * - A read that gets no answer is not a failed read: it waits, keeping what the page
 *   already shows, and goes again by itself when the server is back.
 * - A command never waits on the device to be sent later on its own: out of reach it
 *   fails at once and says so, and the employee sends it again when they choose to
 *   (plan §11: nothing is confirmed without a connection).
 */
export function createQueryClient(): QueryClient {
  onlineManager.setEventListener((setOnline) => {
    setOnline(isReachable());
    return onReachChange(() => setOnline(isReachable()));
  });
  return new QueryClient({
    defaultOptions: {
      queries: {
        // A read is tried once even out of reach: the client answers it from the device's
        // copy when it has one (`kept.ts`). Without one it waits, as below.
        networkMode: "offlineFirst",
        retry: (_failures, error) => outOfReach(error),
        // No pause between the two: the failed request has already marked the server out
        // of reach, so the retry waits for it to answer rather than for a clock.
        retryDelay: 0,
        refetchOnWindowFocus: false,
      },
      mutations: { networkMode: "always" },
    },
  });
}
