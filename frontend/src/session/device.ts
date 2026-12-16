/**
 * The few plain facts this device remembers about the session, in the browser's own
 * storage so that every tab shares them and a page opened again finds them. Times and a
 * flag only: nothing of the college's data, which lives in `api/kept.ts`.
 */
const LAST_ACTIVITY = "metc.lastActivity";
const LAST_SYNC = "metc.lastSync";
const LOCK_OWED = "metc.lockOwed";
const LOCKED = "metc.locked";

function stored(key: string): number {
  const value = Number(localStorage.getItem(key));
  return Number.isFinite(value) && value > 0 ? value : 0;
}

/** When anything was last done in any tab of this browser. */
export function lastActivity(): number {
  return stored(LAST_ACTIVITY);
}

export function touch(): void {
  localStorage.setItem(LAST_ACTIVITY, String(Date.now()));
}

/** When this device last heard from the server, kept while an account is signed in on it. */
export function storedLastSync(): number | null {
  return stored(LAST_SYNC) || null;
}

export function keepLastSync(at: number): void {
  if (at > stored(LAST_SYNC)) {
    localStorage.setItem(LAST_SYNC, String(at));
  }
}

export function dropLastSync(): void {
  localStorage.removeItem(LAST_SYNC);
}

/**
 * The screen locked while the server was out of reach, so the server was never told. The
 * device owes it that lock: nothing of the account is shown here until the server has
 * taken it and been asked how it opens (developer's decision of 2026-12-11: a screen
 * locked during an outage stays locked until the connection returns).
 */
export function lockOwed(): boolean {
  return localStorage.getItem(LOCK_OWED) === "1";
}

export function oweLock(): void {
  localStorage.setItem(LOCK_OWED, "1");
}

export function settleLock(): void {
  localStorage.removeItem(LOCK_OWED);
}

/**
 * The screen is locked, whether or not the server was told. A page opened again while the
 * server is out of reach shows nothing of the account until the server opens the lock.
 */
export function screenLocked(): boolean {
  return localStorage.getItem(LOCKED) === "1" || lockOwed();
}

export function keepLocked(): void {
  localStorage.setItem(LOCKED, "1");
}

export function dropLocked(): void {
  localStorage.removeItem(LOCKED);
}
