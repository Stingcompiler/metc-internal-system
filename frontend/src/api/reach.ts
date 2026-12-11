/**
 * Whether the server answers.
 *
 * The browser only knows whether the device has a network: a laptop on the college's
 * Wi-Fi whose line to the internet is cut still says it is online. So the answer comes
 * from the requests themselves: one that gets no answer marks the server out of reach,
 * and from then on the health check is asked until it answers again.
 */
const PROBE_EVERY_MS = 10_000;
const HEALTH = "/api/v1/health/";

let reachable = true;
/** When the server last answered anything on this page: 0 before the first answer. */
let lastAnswer = 0;
let probe: number | null = null;
/** How many times the device said its network went: see `sentNow`. */
let networkLosses = 0;
const listeners = new Set<() => void>();

/** The gateway in front of the server answers these when it cannot reach it. */
export function isGatewayFailure(status: number): boolean {
  return status === 502 || status === 503 || status === 504;
}

export function isReachable(): boolean {
  return reachable;
}

export function onReachChange(listener: () => void): () => void {
  listeners.add(listener);
  return () => {
    listeners.delete(listener);
  };
}

function set(next: boolean): void {
  if (reachable === next) {
    return;
  }
  reachable = next;
  if (next) {
    stopProbing();
  } else {
    probe = window.setInterval(() => void ask(), PROBE_EVERY_MS);
  }
  for (const listener of [...listeners]) {
    listener();
  }
}

function stopProbing(): void {
  if (probe !== null) {
    window.clearInterval(probe);
    probe = null;
  }
}

/**
 * Taken before a request is sent, and given back with its answer. An answer on its way when
 * the device lost its network can still arrive a moment after: it says the server was there
 * when it was asked, not that it can be reached now.
 */
export function sentNow(): number {
  return networkLosses;
}

/** A request got an answer from the server itself. `sent` is what `sentNow` gave before it went. */
export function markReached(sent: number = networkLosses): void {
  lastAnswer = Date.now();
  if (sent === networkLosses) {
    set(true);
  }
}

export function lastAnswerAt(): number {
  return lastAnswer;
}

/** A request got no answer, or only the gateway's. */
export function markOutOfReach(): void {
  set(false);
}

/** Asks the health check once: the server is back when it answers, whatever it says. */
export async function ask(): Promise<void> {
  const sent = sentNow();
  try {
    const response = await fetch(HEALTH, { cache: "no-store", headers: { Accept: "application/json" } });
    if (!isGatewayFailure(response.status)) {
      markReached(sent);
    }
  } catch {
    // Still out of reach: the next probe asks again.
  }
}

/** The device's own word: losing the network is certain, regaining it is only a reason to ask. */
export function listenToDevice(): () => void {
  const lost = () => {
    networkLosses += 1;
    markOutOfReach();
  };
  const back = () => void ask();
  window.addEventListener("offline", lost);
  window.addEventListener("online", back);
  return () => {
    window.removeEventListener("offline", lost);
    window.removeEventListener("online", back);
  };
}

/** For tests: the server answers again, as for a page freshly opened. */
export function resetReach(): void {
  lastAnswer = 0;
  networkLosses = 0;
  set(true);
}
