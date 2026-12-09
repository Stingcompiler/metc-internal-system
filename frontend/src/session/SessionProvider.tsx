import { useQueryClient } from "@tanstack/react-query";
import { createContext, useCallback, useContext, useEffect, useMemo, useState } from "react";
import type { ReactNode } from "react";

import { dropAllPending } from "../api/attempts";
import { dropAllDrafts } from "../api/drafts";
import { ApiError, api, renewSession, setAccessToken, setSessionLostHandler } from "../api/client";
import type { Schemas, Session } from "../api/client";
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
  | { status: "signed-in"; user: Account }
  /** Signed in on this device, but the server is out of reach: the session waits for it. */
  | { status: "offline"; lastSync: number };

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
  /** `otp` is the second-factor code, sent once the server has asked for it. */
  signIn: (email: string, password: string, otp?: string) => Promise<void>;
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
    setSession({ status: "signed-in", user: opened.user });
  }, []);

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
        const lastSync = storedLastSync();
        if (outOfReach(error) && lastSync !== null) {
          setSession({ status: "offline", lastSync });
        } else {
          // The server answered and refused: whoever was signed in here is not any more.
          localStorage.removeItem(LAST_SYNC);
          setSession({ status: "signed-out" });
        }
      }
    },
    [open],
  );

  useEffect(() => {
    let cancelled = false;
    // A page reload loses the in-memory token; the refresh cookie brings the session back.
    void resume(() => cancelled);
    setSessionLostHandler(close);
    return () => {
      cancelled = true;
      setSessionLostHandler(null);
    };
  }, [resume, close]);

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
    async (email: string, password: string, otp?: string) => {
      const opened = await api<Session>("/auth/login/", {
        method: "POST",
        body: otp ? { email, password, otp } : { email, password },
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
  }, [close]);

  const retry = useCallback(() => resume(), [resume]);
  const value = useMemo(() => ({ session, retry, signIn, signOut }), [session, retry, signIn, signOut]);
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
