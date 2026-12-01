import type { ReactNode } from "react";
import { Navigate } from "react-router";

import { t } from "../i18n";
import { usePermissions, type Permission } from "../session/useMe";

interface RequireProps {
  /** The page opens when the user holds any of these. */
  anyOf: Permission[];
  children: ReactNode;
}

/** Keeps a page for those allowed to open it. The server enforces the same rule on its data. */
export function Require({ anyOf, children }: RequireProps) {
  const { ready, can } = usePermissions();
  if (!ready) {
    return (
      <p className="m-0 text-muted" role="status">
        {t("common.loading")}
      </p>
    );
  }
  return anyOf.some(can) ? <>{children}</> : <Navigate to="/" replace />;
}
