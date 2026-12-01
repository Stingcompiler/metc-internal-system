import { Navigate, Route, Routes } from "react-router";

import { t } from "./i18n";
import { HomePage } from "./pages/HomePage";
import { LoginPage } from "./pages/LoginPage";
import { SetPasswordPage } from "./pages/SetPasswordPage";
import { useSession } from "./session/SessionProvider";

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
      <Route
        path="/"
        element={signedIn ? <HomePage user={session.user} /> : <Navigate to="/login" replace />}
      />
      <Route path="*" element={<Navigate to="/" replace />} />
    </Routes>
  );
}
