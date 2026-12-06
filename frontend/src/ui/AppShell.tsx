import * as Dialog from "@radix-ui/react-dialog";
import { useState } from "react";
import { NavLink, Outlet, useLocation } from "react-router";

import { liveDrafts } from "../api/drafts";
import { t, type MessageKey } from "../i18n";
import { useAccount, useSession } from "../session/SessionProvider";
import { SecurityPage } from "../pages/SecurityPage";
import { useMe, usePermissions, type Permission } from "../session/useMe";
import { Button } from "./Button";
import { ConfirmDialog } from "./ConfirmDialog";

interface NavItem {
  to: string;
  label: MessageKey;
  /** Shown when the user holds any of these. Omitted for pages open to everyone. */
  anyOf?: Permission[];
}

// Daily work first: when a phone's bar runs out of places, the last ones move under "more".
const NAV: NavItem[] = [
  { to: "/", label: "nav.home" },
  { to: "/students", label: "nav.students", anyOf: ["students.read"] },
  { to: "/permits", label: "nav.permits", anyOf: ["students.read"] },
  {
    to: "/certificates",
    label: "nav.certificates",
    anyOf: ["students.read", "certificates.decide"],
  },
  { to: "/treasury", label: "nav.treasury", anyOf: ["treasury.read"] },
  { to: "/receipts", label: "nav.receipts", anyOf: ["payments.collect"] },
  { to: "/expenses", label: "nav.expenses", anyOf: ["expenses.spend"] },
  {
    to: "/reports",
    label: "nav.reports",
    anyOf: ["students.read", "certificates.decide", "treasury.read"],
  },
  { to: "/delegations", label: "nav.delegations", anyOf: ["discounts.delegate"] },
  { to: "/college", label: "nav.college", anyOf: ["college.manage"] },
  { to: "/imports", label: "nav.imports", anyOf: ["imports.read"] },
  { to: "/accounts", label: "nav.accounts", anyOf: ["accounts.browse"] },
  { to: "/grants", label: "nav.grants", anyOf: ["grants.request", "grants.decide"] },
  { to: "/security", label: "nav.security" },
];

/** A phone's bottom bar holds this many places and no more. */
const BAR_PLACES = 5;

const PLACE =
  "min-h-14 flex-1 items-center justify-center px-2 text-center text-sm no-underline " +
  "wide:min-h-11 wide:flex-none wide:justify-start wide:rounded-control wide:px-3 wide:text-base";
const LINK =
  `${PLACE} text-muted aria-[current=page]:font-bold aria-[current=page]:text-link ` +
  "wide:text-sidebar-text wide:aria-[current=page]:bg-sidebar-active " +
  "wide:aria-[current=page]:text-on-sidebar-active";

function leadsTo(item: NavItem, pathname: string): boolean {
  return pathname === item.to || pathname.startsWith(`${item.to}/`);
}

/**
 * Bottom bar on a phone, side list on a wide screen. Items depend on the user's
 * permissions. The side list shows them all; the bar shows five places, and when there
 * are more items than places the fifth opens the rest.
 */
export function AppShell() {
  const account = useAccount();
  const { signOut } = useSession();
  const { can } = usePermissions();
  const me = useMe();
  const { pathname } = useLocation();
  const [moreOpen, setMoreOpen] = useState(false);
  const [draftsAtStake, setDraftsAtStake] = useState(false);

  // Signing out deletes what this account left typed on the device: it is said first.
  async function leave() {
    if ((await liveDrafts(account.id)).length > 0) {
      setDraftsAtStake(true);
      return;
    }
    await signOut();
  }
  // A privileged role without a second factor can do nothing else, so nothing else is shown.
  const mustSetUp = Boolean(me.data?.mfa_required && !me.data.mfa_enabled);
  const items = mustSetUp ? [] : NAV.filter((item) => !item.anyOf || item.anyOf.some(can));
  const crowded = items.length > BAR_PLACES;
  const kept = crowded ? items.slice(0, BAR_PLACES - 1) : items;
  const rest = crowded ? items.slice(BAR_PLACES - 1) : [];
  const inRest = rest.some((item) => leadsTo(item, pathname));

  return (
    <div className="min-h-screen bg-canvas text-ink wide:grid wide:grid-cols-[14rem_1fr]">
      <nav
        aria-label={t("nav.label")}
        className="fixed inset-x-0 bottom-0 z-10 flex border-t border-line bg-surface wide:static wide:flex-col wide:gap-1 wide:border-t-0 wide:bg-sidebar wide:p-3"
      >
        {kept.map((item) => (
          <NavLink key={item.to} to={item.to} end={item.to === "/"} className={`flex ${LINK}`}>
            {t(item.label)}
          </NavLink>
        ))}
        {rest.map((item) => (
          <NavLink key={item.to} to={item.to} className={`hidden wide:flex ${LINK}`}>
            {t(item.label)}
          </NavLink>
        ))}
        {rest.length > 0 && (
          <Dialog.Root open={moreOpen} onOpenChange={setMoreOpen}>
            <Dialog.Trigger
              className={`flex cursor-pointer border-0 bg-transparent wide:hidden ${PLACE} ${
                inRest ? "font-bold text-link" : "text-muted"
              }`}
            >
              {t("nav.more")}
            </Dialog.Trigger>
            <Dialog.Portal>
              <Dialog.Overlay className="fixed inset-0 z-20 bg-scrim/60" />
              <Dialog.Content
                dir="rtl"
                aria-describedby={undefined}
                className="fixed inset-x-0 bottom-0 z-30 grid gap-3 rounded-t-control border-t border-line bg-surface-raised p-4 text-ink"
              >
                <Dialog.Title className="m-0 text-lg font-bold text-heading">
                  {t("nav.more")}
                </Dialog.Title>
                <ul className="m-0 grid list-none gap-1 p-0">
                  {rest.map((item) => (
                    <li key={item.to}>
                      <NavLink
                        to={item.to}
                        onClick={() => setMoreOpen(false)}
                        className="flex min-h-11 items-center rounded-control px-3 text-base text-ink no-underline aria-[current=page]:font-bold aria-[current=page]:text-link"
                      >
                        {t(item.label)}
                      </NavLink>
                    </li>
                  ))}
                </ul>
                <Dialog.Close asChild>
                  <Button variant="secondary">{t("common.close")}</Button>
                </Dialog.Close>
              </Dialog.Content>
            </Dialog.Portal>
          </Dialog.Root>
        )}
      </nav>
      <div className="pb-20 wide:pb-0">
        <header className="flex flex-wrap items-center justify-between gap-3 bg-sidebar px-4 py-3 text-sidebar-text">
          <div>
            <p className="m-0 text-lg font-bold text-on-sidebar-active">{t("app.name")}</p>
            <p className="m-0 text-sm">{account.full_name}</p>
          </div>
          <Button variant="secondary" onClick={() => void leave()}>
            {t("home.signOut")}
          </Button>
          <ConfirmDialog
            open={draftsAtStake}
            onOpenChange={setDraftsAtStake}
            title={t("draft.signOutTitle")}
            description={t("draft.signOutWarning")}
            confirmLabel={t("draft.signOutAnyway")}
            danger
            onConfirm={() => void signOut()}
          />
        </header>
        <main className="mx-auto grid max-w-3xl gap-4 p-4">
          {mustSetUp ? <SecurityPage /> : <Outlet />}
        </main>
      </div>
    </div>
  );
}
