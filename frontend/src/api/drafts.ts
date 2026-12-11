import { openDB } from "idb";
import type { DBSchema, IDBPDatabase } from "idb";

/**
 * A form being filled, kept on this device so that a reload, a closed tab or a lost
 * connection does not lose it (plan §11: a limited draft, with a local number and an expiry).
 * It is sent by the employee, never on its own; the server checks it then as any other.
 * What the form leaves out of the draft, such as an identity document's number, is never
 * kept. A draft lives for a day from when it was started, and goes at sign-out.
 */
export interface Draft<Values> {
  /** Which form, such as an admission. */
  scope: string;
  /** Whose: another account signed in on the device does not see it. */
  user: number;
  /** A local number to tell drafts apart; the official number comes when the server takes it. */
  number: string;
  values: Values;
  startedAt: string;
  savedAt: string;
  expiresAt: string;
}

export const DRAFT_HOURS = 24;

interface Schema extends DBSchema {
  drafts: { key: string; value: Draft<unknown> };
}

let opened: Promise<IDBPDatabase<Schema>> | null = null;

function database(): Promise<IDBPDatabase<Schema>> {
  opened ??= openDB<Schema>("metc-drafts", 1, {
    upgrade(db) {
      db.createObjectStore("drafts", { keyPath: "scope" });
    },
  });
  return opened;
}

async function quietly<T>(work: () => Promise<T>, fallback: T): Promise<T> {
  try {
    return await work();
  } catch {
    return fallback;
  }
}

function localNumber(): string {
  const [random = 0] = crypto.getRandomValues(new Uint32Array(1));
  return String(1000 + (random % 9000));
}

function live(draft: Draft<unknown> | undefined, user: number, now: Date): boolean {
  return draft !== undefined && draft.user === user && Date.parse(draft.expiresAt) > now.getTime();
}

/**
 * Saves the form as it stands. A draft keeps its number and its day from when it was
 * started. Returns null where the device keeps nothing, so the page can warn before a loss.
 */
export function keepDraft<Values>(
  scope: string,
  user: number,
  values: Values,
): Promise<Draft<Values> | null> {
  return quietly(async () => {
    const store = (await database()).transaction("drafts", "readwrite").store;
    const now = new Date();
    const earlier = await store.get(scope);
    const started = live(earlier, user, now) && earlier ? earlier : null;
    const startedAt = started?.startedAt ?? now.toISOString();
    const draft: Draft<Values> = {
      scope,
      user,
      number: started?.number ?? localNumber(),
      values,
      startedAt,
      savedAt: now.toISOString(),
      expiresAt:
        started?.expiresAt ??
        new Date(now.getTime() + DRAFT_HOURS * 60 * 60 * 1000).toISOString(),
    };
    await store.put(draft);
    return draft;
  }, null);
}

/** This account's draft of the form, unless its day is over; an expired one is removed. */
export function readDraft<Values>(scope: string, user: number): Promise<Draft<Values> | null> {
  return quietly(async () => {
    const db = await database();
    const found = await db.get("drafts", scope);
    if (found && Date.parse(found.expiresAt) <= Date.now()) {
      await db.delete("drafts", scope);
      return null;
    }
    return live(found, user, new Date()) ? (found as Draft<Values>) : null;
  }, null);
}

export function dropDraft(scope: string): Promise<void> {
  return quietly(async () => (await database()).delete("drafts", scope), undefined);
}

/** The drafts this account would lose by signing out now. */
export function liveDrafts(user: number): Promise<Draft<unknown>[]> {
  return quietly(async () => {
    const now = new Date();
    return (await (await database()).getAll("drafts")).filter((draft) => live(draft, user, now));
  }, []);
}

/** At sign-out the device stops holding anything typed by the account. */
export function dropAllDrafts(): Promise<void> {
  return quietly(async () => (await database()).clear("drafts"), undefined);
}

export function draftKey(scope: string, user: number) {
  return ["draft", scope, user] as const;
}

/** The drafts this account has on the device, for the list that leads back to each. */
export function draftsKey(user: number) {
  return ["drafts", user] as const;
}

export const ADMISSION_DRAFT = "admission";
/** An old student's file, kept apart from a new admission's draft. */
export const OLD_STUDENT_DRAFT = "old-student";

/** A list of students with what was chosen for it: one on the device at a time. */
export const ROSTER_DRAFT = "roster";
/**
 * What a list's draft holds: the choices, and the file as it was picked. The server reads
 * the file when the employee sends it, and until then no line of it is checked.
 */
export interface RosterValues {
  kind: "new" | "old";
  department: string;
  programId: string;
  year: string;
  start: string;
  certificateId: string;
  tuition: string;
  tuitionTyped: boolean;
  file: { name: string; type: string; bytes: ArrayBuffer };
  /** Sent once with no answer: the server may hold the list already. */
  unanswered: boolean;
}

const REGISTRATION_DRAFT = "registration:";
/** A term's registration prepared for an enrollment: one draft for each enrollment. */
export function registrationDraft(enrollmentId: number): string {
  return `${REGISTRATION_DRAFT}${enrollmentId}`;
}
export function isRegistrationDraft(draft: Draft<unknown>): draft is Draft<RegistrationValues> {
  return draft.scope.startsWith(REGISTRATION_DRAFT);
}
/**
 * What a registration draft holds: the two choices, and enough of whose they are to list
 * the draft and lead back to its form. Nothing is charged until the server takes it.
 */
export interface RegistrationValues {
  student: { id: number; name: string; number: string };
  enrollmentId: number;
  termId: string;
  termLabel: string;
  semester: string;
}
