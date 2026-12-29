import { openDB } from "idb";
import type { DBSchema, IDBPDatabase } from "idb";

import { isReachable, onReachChange } from "./reach";

/**
 * What this device read from the server, kept so that an outage does not blank the pages
 * (plan §11: "a very limited copy of what was allowed on the device", read with an explicit
 * mark that it is old). Developer's decision of 2026-12-11: reading and preparing work
 * continue without a connection, each device on its own.
 *
 * - Only answers this device actually read, and only of the kinds in `KEPT`: students,
 *   their files, statements and permits, and the college's lists the pages need around
 *   them. Reports, the treasury, accounts, grants and the audit trail are never kept.
 * - An identity document's number is taken out before an answer is kept (plan §11).
 * - What a clerk typed to search is never kept: an answer is kept under its address, and
 *   the address of a search carries the words typed, a name or a number among them.
 * - Kept for one account: another account on the device neither sees nor inherits them.
 * - An answer lives twelve hours from when it was read, and is removed from the device
 *   then, not only hidden. Everything goes at sign-out.
 */
export const KEPT_HOURS = 12;
const MAX_ANSWERS = 400;
const TRIM_EVERY = 25;

const KEPT: RegExp[] = [
  /^\/auth\/me\/$/,
  /^\/college\//,
  /^\/students\//,
  /^\/fees\/enrollments\/\d+\/statement\//,
  /^\/fees\/owed\//,
  /^\/permits\/(?!batches\/)/,
  /^\/payments\/permits\/\d+\/quote\//,
  /^\/treasury\/(currencies|rates)\//,
];

/** The parameters that carry what was typed into a search box. */
const TYPED = ["q", "search"];

function carriesTypedText(path: string): boolean {
  const query = path.split("?")[1];
  if (!query) {
    return false;
  }
  const params = new URLSearchParams(query);
  return TYPED.some((name) => params.has(name));
}

/** Whether a read of this address may be kept on the device. */
export function isKept(path: string): boolean {
  return KEPT.some((kind) => kind.test(path)) && !carriesTypedText(path);
}

interface Answer {
  path: string;
  user: number;
  readAt: number;
  body: unknown;
}

export interface KeptAccount<Account> {
  user: Account;
  idleLockMinutes: number;
}

interface AccountRecord {
  key: "account";
  id: number;
  user: unknown;
  idleLockMinutes: number;
}

interface Schema extends DBSchema {
  answers: { key: string; value: Answer; indexes: { readAt: number } };
  account: { key: string; value: AccountRecord };
}

let opened: Promise<IDBPDatabase<Schema>> | null = null;

function database(): Promise<IDBPDatabase<Schema>> {
  opened ??= openDB<Schema>("metc-kept", 1, {
    upgrade(db) {
      db.createObjectStore("answers", { keyPath: "path" }).createIndex("readAt", "readAt");
      db.createObjectStore("account", { keyPath: "key" });
    },
  });
  return opened;
}

/** A device that keeps nothing (private browsing, a full disk) still works: it just reads less. */
async function quietly<T>(work: () => Promise<T>, fallback: T): Promise<T> {
  try {
    return await work();
  } catch {
    return fallback;
  }
}

/** Whose answers are kept and shown: the account signed in on this page. */
let owner: number | null = null;
let writes = 0;

/** Which addresses were answered from the device since the server last answered, and when each was read. */
const shown = new Map<string, number>();
const listeners = new Set<() => void>();

function tell(): void {
  for (const listener of [...listeners]) {
    listener();
  }
}

// The server is back: what the pages read next is its own answer again.
onReachChange(() => {
  if (isReachable() && shown.size > 0) {
    shown.clear();
    tell();
  }
});

export function onShownChange(listener: () => void): () => void {
  listeners.add(listener);
  return () => {
    listeners.delete(listener);
  };
}

/** When the oldest answer now shown from the device was read, or null when none is. */
export function oldestShown(): number | null {
  return shown.size === 0 ? null : Math.min(...shown.values());
}

function withoutIdentityNumber(value: unknown): unknown {
  if (Array.isArray(value)) {
    return value.map(withoutIdentityNumber);
  }
  if (value !== null && typeof value === "object") {
    return Object.fromEntries(
      Object.entries(value).map(([key, inner]) => [
        key,
        key === "id_document_no" ? "" : withoutIdentityNumber(inner),
      ]),
    );
  }
  return value;
}

/**
 * The account signed in on this page, kept so that the app opened again without a
 * connection knows whose pages to show. Another account's answers go first.
 */
export function keepAccount<Account extends { id: number }>(
  user: Account,
  idleLockMinutes: number,
): Promise<void> {
  owner = user.id;
  return quietly(async () => {
    // One transaction: a page asking for the account right after never finds it half-kept.
    const work = (await database()).transaction(["account", "answers"], "readwrite");
    const earlier = await work.objectStore("account").get("account");
    if (earlier && earlier.id !== user.id) {
      await work.objectStore("answers").clear();
    }
    await work.objectStore("account").put({ key: "account", id: user.id, user, idleLockMinutes });
    await work.done;
    await sweep(await database(), Date.now());
  }, undefined);
}

/** The account kept on this device, and from now on the one whose answers are shown. */
export function keptAccount<Account>(): Promise<KeptAccount<Account> | null> {
  return quietly(async () => {
    const db = await database();
    const record = await db.get("account", "account");
    if (!record) {
      return null;
    }
    owner = record.id;
    await sweep(db, Date.now());
    return { user: record.user as Account, idleLockMinutes: record.idleLockMinutes };
  }, null);
}

/** Whose answers are kept now: asked when a read is sent, so its answer goes to them alone. */
export function keptOwner(): number | null {
  return owner;
}

/**
 * Keeps the server's answer to a read, in place of the earlier one. `askedBy` is whose
 * read it was: an answer that arrives after another account signed in is not theirs.
 */
export function keepAnswer(
  path: string,
  body: unknown,
  now = Date.now(),
  askedBy: number | null = owner,
): Promise<void> {
  if (shown.delete(path)) {
    tell();
  }
  const user = owner;
  if (user === null || askedBy !== user) {
    return Promise.resolve();
  }
  return quietly(async () => {
    const db = await database();
    await db.put("answers", { path, user, readAt: now, body: withoutIdentityNumber(body) });
    writes += 1;
    if (writes % TRIM_EVERY === 0) {
      await trim(db, now);
    }
  }, undefined);
}

/**
 * Removes what is too old to show, and what is no longer kept at all: an address kept
 * before searches stopped being kept still carries what was typed. Run when a session
 * starts on the device, so nothing waits for the next writes to be cleared away.
 */
async function sweep(db: IDBPDatabase<Schema>, now: number): Promise<void> {
  const store = db.transaction("answers", "readwrite").store;
  const expired = IDBKeyRange.upperBound(now - KEPT_HOURS * 3_600_000);
  for (const key of await store.index("readAt").getAllKeys(expired)) {
    await store.delete(key);
  }
  for (const key of await store.getAllKeys()) {
    if (!isKept(key)) {
      await store.delete(key);
    }
  }
}

/** Drops what is too old to show, and the oldest beyond what a device should hold. */
async function trim(db: IDBPDatabase<Schema>, now: number): Promise<void> {
  await sweep(db, now);
  const store = db.transaction("answers", "readwrite").store;
  const extra = (await store.count()) - MAX_ANSWERS;
  if (extra > 0) {
    for (const key of await store.index("readAt").getAllKeys(undefined, extra)) {
      await store.delete(key);
    }
  }
}

/**
 * What this device last read at this address, for the account signed in, if it is not too
 * old to show. Remembered as shown from the device, so the page can say since when.
 */
export function keptAnswer(path: string, now = Date.now()): Promise<{ body: unknown } | null> {
  const user = owner;
  if (user === null) {
    return Promise.resolve(null);
  }
  return quietly(async () => {
    const db = await database();
    const answer = await db.get("answers", path);
    if (!answer || answer.user !== user) {
      return null;
    }
    if (answer.readAt + KEPT_HOURS * 3_600_000 <= now) {
      // Too old to show is too old to hold.
      await db.delete("answers", path);
      return null;
    }
    shown.set(path, answer.readAt);
    tell();
    return { body: answer.body };
  }, null);
}

/** Nothing of the account stays on the device: at sign-out, or when the server ends the session. */
export function dropKept(): Promise<void> {
  owner = null;
  if (shown.size > 0) {
    shown.clear();
    tell();
  }
  return quietly(async () => {
    const db = await database();
    await Promise.all([db.clear("answers"), db.clear("account")]);
  }, undefined);
}

/** For tests: the page forgets whose answers it shows, as one freshly opened does. */
export function forgetOwner(): void {
  owner = null;
  writes = 0;
  shown.clear();
}
