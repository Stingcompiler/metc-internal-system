import { NavLink, Outlet } from "react-router";

import { t, type MessageKey } from "../i18n";
import { useAccount, useSession } from "../session/SessionProvider";
import { SecurityPage } from "../pages/SecurityPage";
import { useMe, usePermissions, type Permission } from "../session/useMe";
import { Button } from "./Button";

interface NavItem {
  to: string;
  label: MessageKey;
  /** Shown when the user holds any of these. Omitted for pages open to everyone. */
  anyOf?: Permission[];
}

const NAV: NavItem[] = [
  { to: "/", label: "nav.home" },
  { to: "/accounts", label: "nav.accounts", anyOf: ["accounts.browse"] },
  { to: "/grants", label: "nav.grants", anyOf: ["grants.request", "grants.decide"] },
  { to: "/college", label: "nav.college", anyOf: ["college.manage"] },
  { to: "/security", label: "nav.security" },
];

const ITEM =
  "flex min-h-14 flex-1 items-center justify-center px-2 text-sm text-muted no-underline " +
  "aria-[current=page]:font-bold aria-[current=page]:text-link " +
  "wide:min-h-11 wide:flex-none wide:justify-start wide:rounded-control wide:px-3 wide:text-base " +
  "wide:text-sidebar-text wide:aria-[current=page]:bg-sidebar-active " +
  "wide:aria-[current=page]:text-on-sidebar-active";

/** Bottom bar on a phone, side list on a wide screen. Items depend on the user's permissions. */
export function AppShell() {
  const account = useAccount();
  const { signOut } = useSession();
  const { can } = usePermissions();
  const me = useMe();
  // A privileged role without a second factor can do nothing else, so nothing else is shown.
  const mustSetUp = Boolean(me.data?.mfa_required && !me.data.mfa_enabled);
  const items = mustSetUp ? [] : NAV.filter((item) => !item.anyOf || item.anyOf.some(can));

  return (
    <div className="min-h-screen bg-canvas text-ink wide:grid wide:grid-cols-[14rem_1fr]">
      <nav
        aria-label={t("nav.label")}
        className="fixed inset-x-0 bottom-0 z-10 flex border-t border-line bg-surface wide:static wide:flex-col wide:gap-1 wide:border-t-0 wide:bg-sidebar wide:p-3"
      >
        {items.map((item) => (
          <NavLink key={item.to} to={item.to} end={item.to === "/"} className={ITEM}>
            {t(item.label)}
          </NavLink>
        ))}
      </nav>
      <div className="pb-20 wide:pb-0">
        <header className="flex flex-wrap items-center justify-between gap-3 bg-sidebar px-4 py-3 text-sidebar-text">
          <div>
            <p className="m-0 text-lg font-bold text-on-sidebar-active">{t("app.name")}</p>
            <p className="m-0 text-sm">{account.full_name}</p>
          </div>
          <Button variant="secondary" onClick={() => void signOut()}>
            {t("home.signOut")}
          </Button>
        </header>
        <main className="mx-auto grid max-w-3xl gap-4 p-4">
          {mustSetUp ? <SecurityPage /> : <Outlet />}
        </main>
      </div>
    </div>
  );
}
