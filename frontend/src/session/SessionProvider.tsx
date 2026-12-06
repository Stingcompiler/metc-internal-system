import { useQueryClient } from "@tanstack/react-query";
import { createContext, useCallback, useContext, useEffect, useMemo, useState } from "react";
import type { ReactNode } from "react";

import { dropAllPending } from "../api/attempts";
import { dropAllDrafts } from "../api/drafts";
import { api, renewSession, setAccessToken, setSessionLostHandler } from "../api/client";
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
  | { status: "signed-in"; user: Account };

interface SessionContextValue {
  session: SessionState;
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
    setSession({ status: "signed-out" });
  }, [queryClient]);

  useEffect(() => {
    let cancelled = false;
    // A page reload loses the in-memory token; the refresh cookie brings the session back.
    renewSession()
      .then((renewed) => {
        if (!cancelled) {
          open(renewed);
        }
      })
      .catch(() => {
        if (!cancelled) {
          setSession({ status: "signed-out" });
        }
      });
    setSessionLostHandler(close);
    return () => {
      cancelled = true;
      setSessionLostHandler(null);
    };
  }, [open, close]);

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

  const value = useMemo(() => ({ session, signIn, signOut }), [session, signIn, signOut]);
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
