import type { ReactNode } from "react";
import { Navigate } from "react-router";

import { t } from "../i18n";
import { usePermissions, type Permission } from "../session/useMe";

/** Keeps a page for those allowed to open it. The server enforces the same rule on its data. */
export function Require({ permission, children }: { permission: Permission; children: ReactNode }) {
  const { ready, can } = usePermissions();
  if (!ready) {
    return (
      <p className="m-0 text-muted" role="status">
        {t("common.loading")}
      </p>
    );
  }
  return can(permission) ? <>{children}</> : <Navigate to="/" replace />;
}
