import { Navigate, Route, Routes } from "react-router";

import { t } from "./i18n";
import { AccountDetailPage } from "./pages/AccountDetailPage";
import { AccountNewPage } from "./pages/AccountNewPage";
import { AccountsPage } from "./pages/AccountsPage";
import { GrantNewPage } from "./pages/GrantNewPage";
import { GrantsPage } from "./pages/GrantsPage";
import { HomePage } from "./pages/HomePage";
import { LoginPage } from "./pages/LoginPage";
import { SecurityPage } from "./pages/SecurityPage";
import { SetPasswordPage } from "./pages/SetPasswordPage";
import { useSession } from "./session/SessionProvider";
import { AppShell } from "./ui/AppShell";
import { Require } from "./ui/Require";

export function App() {
  const { session } = useSession();

  if (session.status === "loading") {
    return (
      <div className="grid min-h-screen place-items-center bg-canvas text-muted" role="status">
        {t("session.loading")}
      </div>
    );
  }

  const signedIn = session.status === "signed-in";
  return (
    <Routes>
      <Route path="/login" element={signedIn ? <Navigate to="/" replace /> : <LoginPage />} />
      <Route path="/set-password" element={<SetPasswordPage />} />
      <Route element={signedIn ? <AppShell /> : <Navigate to="/login" replace />}>
        <Route path="/" element={<HomePage />} />
        <Route path="/security" element={<SecurityPage />} />
        <Route
          path="/accounts"
          element={
            <Require anyOf={["accounts.browse"]}>
              <AccountsPage />
            </Require>
          }
        />
        <Route
          path="/accounts/new"
          element={
            <Require anyOf={["accounts.manage"]}>
              <AccountNewPage />
            </Require>
          }
        />
        <Route
          path="/accounts/:id"
          element={
            <Require anyOf={["accounts.browse"]}>
              <AccountDetailPage />
            </Require>
          }
        />
        <Route
          path="/grants"
          element={
            <Require anyOf={["grants.request", "grants.decide"]}>
              <GrantsPage />
            </Require>
          }
        />
        <Route
          path="/grants/new"
          element={
            <Require anyOf={["grants.request"]}>
              <GrantNewPage />
            </Require>
          }
        />
      </Route>
      <Route path="*" element={<Navigate to="/" replace />} />
    </Routes>
  );
}
