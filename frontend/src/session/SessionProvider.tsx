import { useQueryClient } from "@tanstack/react-query";
import { createContext, useCallback, useContext, useEffect, useMemo, useState } from "react";
import type { ReactNode } from "react";

import { dropAllPending } from "../api/attempts";
import { dropAllDrafts } from "../api/drafts";
import {
  ApiError,
  api,
  lockStateOf,
  renewSession,
  setAccessToken,
  setSessionLockedHandler,
  setSessionLostHandler,
} from "../api/client";
import type { LockState, Schemas, Session } from "../api/client";
import {
  applyTheme,
  isThemePreference,
  resolveTheme,
  storePreference,
  systemPrefersDark,
} from "../design/theme";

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
  /** Signed in on this device, but the server is out of reach: the session waits for it. */
  | { status: "offline"; lastSync: number };

/** The tabs of one browser tell each other when the session locks, opens or ends. */
type TabMessage = { type: "locked" } | { type: "unlocked" } | { type: "signed-out" };
const TABS = "metc.session";

/**
 * When this device last read anything from the server, kept while an account is signed in
 * on it. A time alone: no answer of the server is kept (plan §11), but an app opened again
 * without a connection can still say since when it has not heard from the server.
 */
const LAST_SYNC = "metc.lastSync";

/** No answer from the server: the device has no connection, or the gateway cannot reach it. */
function outOfReach(error: unknown): boolean {
  if (!(error instanceof ApiError)) {
    return true;
  }
  return error.status === 0 || error.status === 502 || error.status === 503 || error.status === 504;
}

function storedLastSync(): number | null {
  const value = Number(localStorage.getItem(LAST_SYNC));
  return Number.isFinite(value) && value > 0 ? value : null;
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
    localStorage.removeItem(LAST_SYNC);
    setSession({ status: "signed-out" });
  }, [queryClient]);

  /**
   * Brings back the session the refresh cookie holds. The server refusing it ends the
   * session; the server out of reach does not, when an account was signed in here.
   */
  const resume = useCallback(
    async (isCancelled: () => boolean = () => false) => {
      try {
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
        } else if (outOfReach(error) && lastSync !== null) {
          setSession({ status: "offline", lastSync });
        } else {
          // The server answered and refused: whoever was signed in here is not any more.
          localStorage.removeItem(LAST_SYNC);
          setSession({ status: "signed-out" });
        }
      }
    },
    [open, markLocked],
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
      // Out of reach: the screen still locks here, and the token is dropped with it.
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

  // Offline, the session is tried again as soon as the device says the connection is back.
  useEffect(() => {
    if (session.status !== "offline") {
      return;
    }
    const back = () => void resume();
    window.addEventListener("online", back);
    return () => window.removeEventListener("online", back);
  }, [session.status, resume]);

  // Signed in, the time of the newest answer is kept, for an app opened again offline.
  useEffect(() => {
    if (session.status !== "signed-in") {
      return;
    }
    const cache = queryClient.getQueryCache();
    const keep = () => {
      const newest = cache.getAll().reduce((latest, query) => Math.max(latest, query.state.dataUpdatedAt), 0);
      if (newest > (storedLastSync() ?? 0)) {
        localStorage.setItem(LAST_SYNC, String(newest));
      }
    };
    keep();
    return cache.subscribe(keep);
  }, [session.status, queryClient]);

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
    // Nor does it keep the account's unanswered commands or drafts for whoever comes next.
    await Promise.all([dropAllPending(), dropAllDrafts()]);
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
