import type { Schemas } from "../api/client";
import { StatusBadge } from "./StatusBadge";

export function AccountBadges({ account }: { account: Schemas["StaffAccount"] }) {
  return (
    <span className="flex flex-wrap gap-1">
      <StatusBadge status={account.is_active ? "account.active" : "account.inactive"} />
      {!account.has_password && <StatusBadge status="account.noPassword" />}
      {account.mfa_enabled && <StatusBadge status="account.mfaOn" />}
    </span>
  );
}
