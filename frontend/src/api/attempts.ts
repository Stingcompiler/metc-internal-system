import { openDB } from "idb";
import type { DBSchema, IDBPDatabase } from "idb";

/**
 * A command that was sent and whose answer never came back, kept on this device so that it
 * can still be checked after the page is reloaded or the app is closed. Sending the same
 * body again, with its attempt key, makes the server answer with what the first one did.
 * Only the attempt is kept, never an answer, and it is dropped once the server answers,
 * and on sign-out.
 */
export interface PendingCommand<Body> {
  /** What the command was about, such as one permit's collection. */
  scope: string;
  /** Who sent it: another account signed in on the same device does not see it. */
  user: number;
  body: Body;
  sentAt: string;
}

interface Schema extends DBSchema {
  pending: { key: string; value: PendingCommand<unknown> };
}

let opened: Promise<IDBPDatabase<Schema>> | null = null;

function database(): Promise<IDBPDatabase<Schema>> {
  opened ??= openDB<Schema>("metc-attempts", 1, {
    upgrade(db) {
      db.createObjectStore("pending", { keyPath: "scope" });
    },
  });
  return opened;
}

/** Where the browser keeps no database, as in some private windows, nothing is kept. */
async function quietly<T>(work: () => Promise<T>, fallback: T): Promise<T> {
  try {
    return await work();
  } catch {
    return fallback;
  }
}

/** Kept before the command is sent: checking it again keeps when it was first sent. */
export function keepPending<Body>(scope: string, user: number, body: Body): Promise<void> {
  return quietly(async () => {
    const store = (await database()).transaction("pending", "readwrite").store;
    const earlier = await store.get(scope);
    const sentAt =
      earlier && earlier.user === user && JSON.stringify(earlier.body) === JSON.stringify(body)
        ? earlier.sentAt
        : new Date().toISOString();
    await store.put({ scope, user, body, sentAt });
  }, undefined);
}

/** The command this account left without an answer here, if any. */
export function readPending<Body>(scope: string, user: number): Promise<PendingCommand<Body> | null> {
  return quietly(async () => {
    const found = await (await database()).get("pending", scope);
    return found && found.user === user ? (found as PendingCommand<Body>) : null;
  }, null);
}

export function dropPending(scope: string): Promise<void> {
  return quietly(async () => (await database()).delete("pending", scope), undefined);
}

/** On sign-out the device stops holding anything of the account. */
export function dropAllPending(): Promise<void> {
  return quietly(async () => (await database()).clear("pending"), undefined);
}

/** Where the page reads a scope's pending command from, for the account signed in. */
export function pendingKey(scope: string, user: number) {
  return ["pending", scope, user] as const;
}

/** Where a permit's collection is kept while its answer is unknown. */
export function collectionScope(permitId: number): string {
  return `collect:${permitId}`;
}
