import { useQueryClient } from "@tanstack/react-query";
import { createContext, useCallback, useContext, useEffect, useMemo, useState } from "react";
import type { ReactNode } from "react";

import { dropAllPending } from "../api/attempts";
import { dropAllDrafts } from "../api/drafts";
import { dropKept, keepAccount, keptAccount } from "../api/kept";
import {
  ApiError,
  api,
  lockStateOf,
  outOfReach,
  renewSession,
  setAccessToken,
  setSessionLockedHandler,
  setSessionLostHandler,
} from "../api/client";
import type { LockState, Schemas, Session } from "../api/client";
import { isReachable, lastAnswerAt, onReachChange } from "../api/reach";
import {
  applyTheme,
  isThemePreference,
  resolveTheme,
  storePreference,
  systemPrefersDark,
} from "../design/theme";
import {
  dropLastSync,
  dropLocked,
  keepLastSync,
  keepLocked,
  lastActivity,
  lockOwed,
  oweLock,
  screenLocked,
  settleLock,
  storedLastSync,
} from "./device";

type Account = Schemas["Account"];

export type SessionState =
  | { status: "loading" }
  | { status: "signed-out" }
  | {
      status: "signed-in";
      user: Account;
      /** Minutes without activity before the screen locks: the college's setting. */
      idleLockMinutes: number;
      /** The screen is locked over the page, which stays as it was underneath. */
      locked: LockState | null;
    }
  /** Opened on a locked session: nothing of the work was on this page to keep. */
  | { status: "locked"; lock: LockState }
  /**
   * Signed in on this device, but the server is out of reach and nothing may be shown:
   * the device kept no account, or the screen is locked and only the server opens it.
   */
  | { status: "offline"; lastSync: number; locked: boolean };

/** The tabs of one browser tell each other when the session locks, opens or ends. */
type TabMessage = { type: "locked" } | { type: "unlocked" } | { type: "signed-out" };
const TABS = "metc.session";

/** The server did not refuse the session: it did not answer, or what came back was not its answer. */
function notRefused(error: unknown): boolean {
  return !(error instanceof ApiError) || outOfReach(error);
}

interface SessionContextValue {
  session: SessionState;
  /** Tries the session again, from the offline page. */
  retry: () => Promise<void>;
  /** Locks the screen in every tab, on the server first. */
  lockNow: () => Promise<void>;
  /** Opens the locked session with the PIN or the password. */
  unlock: (secret: { pin: string } | { password: string }) => Promise<void>;
  /**
   * `otp` is the second-factor code, sent once the server has asked for it. `trustDevice`:
   * the employee said this device is their own.
   */
  signIn: (email: string, password: string, otp?: string, trustDevice?: boolean) => Promise<void>;
  signOut: () => Promise<void>;
}

const SessionContext = createContext<SessionContextValue | null>(null);

/** The theme saved on the account wins over whatever this device remembered. */
function adoptTheme(user: Account): void {
  const preference = user.ui_theme;
  if (isThemePreference(preference)) {
    storePreference(preference);
    applyTheme(resolveTheme(preference, systemPrefersDark()));
  }
}

export function SessionProvider({ children }: { children: ReactNode }) {
  const queryClient = useQueryClient();
  const [session, setSession] = useState<SessionState>({ status: "loading" });

  const open = useCallback((opened: Session) => {
    setAccessToken(opened.access);
    adoptTheme(opened.user);
    // The server opened the session: whatever lock the device owed it is behind us.
    settleLock();
    dropLocked();
    // Whose pages this device may show when the server is out of reach (`api/kept.ts`).
    void keepAccount(opened.user, opened.idle_lock_minutes);
    setSession({
      status: "signed-in",
      user: opened.user,
      idleLockMinutes: opened.idle_lock_minutes,
      locked: null,
    });
  }, []);

  /** The lock goes over the page that is open, or alone when no page was. */
  const markLocked = useCallback((lock: LockState) => {
    setAccessToken(null);
    keepLocked();
    setSession((current) =>
      current.status === "signed-in" ? { ...current, locked: lock } : { status: "locked", lock },
    );
  }, []);

  const [tabs] = useState(() =>
    typeof BroadcastChannel === "undefined" ? null : new BroadcastChannel(TABS),
  );
  const tell = useCallback((message: TabMessage) => tabs?.postMessage(message), [tabs]);

  const close = useCallback(() => {
    setAccessToken(null);
    queryClient.clear();
    dropLastSync();
    settleLock();
    dropLocked();
    // Whoever was signed in is not any more: nothing of theirs stays to be read here, and
    // no draft of theirs is left for the next account to read or write over (decision of
    // 2026-12-16, L1-005). Their unanswered commands stay: each is theirs alone, and it is
    // what stops a collection whose answer was lost from being taken twice.
    void dropKept();
    void dropAllDrafts();
    setSession({ status: "signed-out" });
  }, [queryClient]);

  /** A lock the server was never told of is given to it before anything else is asked. */
  const deliverLock = useCallback(async () => {
    if (!lockOwed()) {
      return;
    }
    await api<void>("/auth/lock/", { method: "POST", auth: false, sameSite: true });
    settleLock();
  }, []);

  /**
   * Brings back the session the refresh cookie holds. The server refusing it ends the
   * session; the server out of reach does not, when an account was signed in here.
   */
  const resume = useCallback(
    async (isCancelled: () => boolean = () => false) => {
      try {
        await deliverLock();
        const renewed = await renewSession();
        if (!isCancelled()) {
          open(renewed);
        }
      } catch (error) {
        if (isCancelled()) {
          return;
        }
        const lock = lockStateOf(error);
        const lastSync = storedLastSync();
        if (lock) {
          markLocked(lock);
        } else if (notRefused(error) && lastSync !== null) {
          // Out of reach. The account kept on the device reads on from its copies, unless
          // the screen is locked or was left idle past the college's minutes: the server
          // alone opens a lock, so then nothing is shown until it answers.
          const kept = screenLocked() ? null : await keptAccount<Account>();
          if (isCancelled()) {
            return;
          }
          const idle = kept ? Date.now() - lastActivity() >= kept.idleLockMinutes * 60_000 : true;
          if (kept && !idle) {
            adoptTheme(kept.user);
            setSession({
              status: "signed-in",
              user: kept.user,
              idleLockMinutes: kept.idleLockMinutes,
              locked: null,
            });
          } else {
            setSession({ status: "offline", lastSync, locked: screenLocked() || kept !== null });
          }
        } else {
          // The server answered and refused: whoever was signed in here is not any more.
          close();
        }
      }
    },
    [open, markLocked, deliverLock, close],
  );

  useEffect(() => {
    let cancelled = false;
    // A page reload loses the in-memory token; the refresh cookie brings the session back.
    void resume(() => cancelled);
    setSessionLostHandler(close);
    setSessionLockedHandler(markLocked);
    return () => {
      cancelled = true;
      setSessionLostHandler(null);
      setSessionLockedHandler(null);
    };
  }, [resume, close, markLocked]);

  // What another tab did to the session, this tab follows.
  useEffect(() => {
    if (!tabs) {
      return;
    }
    tabs.onmessage = (event: MessageEvent<TabMessage>) => {
      if (event.data.type === "signed-out") {
        close();
      } else {
        // Locked or opened there: the server says which, and with what.
        void resume();
      }
    };
    return () => {
      tabs.onmessage = null;
    };
  }, [tabs, close, resume]);

  const lockNow = useCallback(async () => {
    try {
      await api<void>("/auth/lock/", { method: "POST", auth: false, sameSite: true });
    } catch {
      // Out of reach: the screen still locks here, and the token is dropped with it. The
      // server is told as soon as it answers, before the session is asked for again.
      oweLock();
    }
    setAccessToken(null);
    try {
      await renewSession();
    } catch (error) {
      const lock = lockStateOf(error);
      if (lock) {
        markLocked(lock);
        tell({ type: "locked" });
        return;
      }
    }
    // The server could not say how it opens: the password always does.
    markLocked({
      full_name: session.status === "signed-in" ? session.user.full_name : "",
      email: session.status === "signed-in" ? session.user.email : "",
      pin_available: false,
      pin_length: null,
    });
  }, [markLocked, tell, session]);

  const unlock = useCallback(
    async (secret: { pin: string } | { password: string }) => {
      const opened = await api<Session>("/auth/unlock/", {
        method: "POST",
        body: secret,
        auth: false,
        sameSite: true,
      });
      open(opened);
      tell({ type: "unlocked" });
      // What the pages showed may have changed while the screen was locked.
      await queryClient.invalidateQueries();
    },
    [open, tell, queryClient],
  );

  // Offline, the session is tried again as soon as the server answers anything.
  useEffect(() => {
    if (session.status !== "offline") {
      return;
    }
    return onReachChange(() => {
      if (isReachable()) {
        void resume();
      }
    });
  }, [session.status, resume]);

  // Signed in, the time the server last answered is kept, for an app opened again offline.
  // The pages' reads are what moves it: one answered from the device's copy does not.
  useEffect(() => {
    if (session.status !== "signed-in") {
      return;
    }
    const keep = () => keepLastSync(lastAnswerAt());
    keep();
    return queryClient.getQueryCache().subscribe(keep);
  }, [session.status, queryClient]);

  // Locked while out of reach, the screen shows the password alone, since the server
  // could not say how it opens. When it answers, it is given the lock and asked.
  const lockedHere =
    session.status === "locked" || (session.status === "signed-in" && session.locked !== null);
  useEffect(() => {
    if (!lockedHere) {
      return;
    }
    return onReachChange(() => {
      if (!isReachable()) {
        return;
      }
      void (async () => {
        try {
          await deliverLock();
          open(await renewSession());
        } catch (error) {
          const lock = lockStateOf(error);
          if (lock) {
            markLocked(lock);
          }
        }
      })();
    });
  }, [lockedHere, deliverLock, open, markLocked]);

  const signIn = useCallback(
    async (email: string, password: string, otp?: string, trustDevice = false) => {
      const opened = await api<Session>("/auth/login/", {
        method: "POST",
        body: { email, password, ...(otp ? { otp } : {}), trust_device: trustDevice },
        auth: false,
      });
      open(opened);
    },
    [open],
  );

  const signOut = useCallback(async () => {
    try {
      await api<void>("/auth/logout/", { method: "POST", auth: false, sameSite: true });
    } catch {
      // The server could not be reached. The refresh cookie expires on its own;
      // what matters here is that this device stops acting as signed in.
    }
    // Nor does it keep the account's unanswered commands, drafts or read pages for whoever
    // comes next.
    await Promise.all([dropAllPending(), dropAllDrafts(), dropKept()]);
    close();
    tell({ type: "signed-out" });
  }, [close, tell]);

  const retry = useCallback(() => resume(), [resume]);
  const value = useMemo(
    () => ({ session, retry, lockNow, unlock, signIn, signOut }),
    [session, retry, lockNow, unlock, signIn, signOut],
  );
  return <SessionContext.Provider value={value}>{children}</SessionContext.Provider>;
}

/** The signed-in account. Only for pages rendered inside the signed-in shell. */
export function useAccount(): Account {
  const { session } = useSession();
  if (session.status !== "signed-in") {
    throw new Error("useAccount needs a signed-in session");
  }
  return session.user;
}

export function useSession(): SessionContextValue {
  const value = useContext(SessionContext);
  if (!value) {
    throw new Error("useSession must be used inside SessionProvider");
  }
  return value;
}
