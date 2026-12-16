import * as Dialog from "@radix-ui/react-dialog";
import {
  Award,
  ChartColumn,
  Ellipsis,
  FileSpreadsheet,
  FileText,
  HandCoins,
  House,
  KeyRound,
  ListPlus,
  LockKeyhole,
  LogOut,
  Receipt,
  School,
  ScrollText,
  UserCheck,
  UserCog,
  UserX,
  Users,
  Vault,
  type LucideIcon,
} from "lucide-react";

import { useQueryClient } from "@tanstack/react-query";
import { useEffect, useState } from "react";
import { NavLink, Outlet, useLocation } from "react-router";

import { liveDrafts } from "../api/drafts";
import { readFormLists } from "../api/readAhead";
import { t, type MessageKey } from "../i18n";
import { useAccount, useSession } from "../session/SessionProvider";
import { SecurityPage } from "../pages/SecurityPage";
import { useMe, usePermissions, type Permission } from "../session/useMe";
import { AccountMenu } from "./AccountMenu";
import { ThemeToggle } from "./ThemeToggle";
import { Button } from "./Button";
import { ConfirmDialog } from "./ConfirmDialog";
import { useOnline } from "./ConnectionNotice";
import { Shield } from "./Shield";

interface NavItem {
  to: string;
  label: MessageKey;
  /** Drawn beside the label, never instead of it. */
  icon: LucideIcon;
  /** Shown when the user holds any of these. Omitted for pages open to everyone. */
  anyOf?: Permission[];
}

// Daily work first: when a phone's bar runs out of places, the last ones move under "more".
const NAV: NavItem[] = [
  { to: "/", label: "nav.home", icon: House },
  { to: "/students", label: "nav.students", icon: Users, anyOf: ["students.read"] },
  { to: "/permits", label: "nav.permits", icon: FileText, anyOf: ["students.read"] },
  {
    to: "/certificates",
    label: "nav.certificates",
    icon: Award,
    anyOf: ["students.read", "certificates.decide"],
  },
  { to: "/treasury", label: "nav.treasury", icon: Vault, anyOf: ["treasury.read"] },
  { to: "/receipts", label: "nav.receipts", icon: Receipt, anyOf: ["payments.collect"] },
  {
    to: "/expenses",
    label: "nav.expenses",
    icon: HandCoins,
    anyOf: ["expenses.spend", "expenses.decide"],
  },
  { to: "/special-cases", label: "nav.special", icon: UserX, anyOf: ["students.write"] },
  {
    to: "/reports",
    label: "nav.reports",
    icon: ChartColumn,
    anyOf: ["students.read", "certificates.decide", "treasury.read"],
  },
  {
    to: "/delegations",
    label: "nav.delegations",
    icon: UserCheck,
    anyOf: ["discounts.delegate"],
  },
  { to: "/college", label: "nav.college", icon: School, anyOf: ["college.manage"] },
  { to: "/rosters", label: "nav.rosters", icon: ListPlus, anyOf: ["students.write"] },
  { to: "/imports", label: "nav.imports", icon: FileSpreadsheet, anyOf: ["imports.read"] },
  { to: "/audit", label: "nav.audit", icon: ScrollText, anyOf: ["audit.registry", "audit.finance", "audit.access"] },
  { to: "/accounts", label: "nav.accounts", icon: UserCog, anyOf: ["accounts.browse"] },
  {
    to: "/grants",
    label: "nav.grants",
    icon: KeyRound,
    anyOf: ["grants.request", "grants.decide"],
  },
  { to: "/security", label: "nav.security", icon: LockKeyhole },
];

/** A phone's bottom bar holds this many places and no more. */
const BAR_PLACES = 5;

// Finance's daily work: a permit is collected from «permits», then the receipts and the
// cash box. For whoever collects or keeps the box and writes no student file, these come
// first, so the phone's bar is theirs and not the registry's (F-082).
const FINANCE_FIRST = ["/", "/permits", "/receipts", "/treasury", "/expenses"];

function financeFirst(items: NavItem[]): NavItem[] {
  const rank = (item: NavItem) => {
    const at = FINANCE_FIRST.indexOf(item.to);
    return at === -1 ? FINANCE_FIRST.length : at;
  };
  return [...items].sort((a, b) => rank(a) - rank(b));
}

// A place is an icon over its name on a phone's bar and on a tablet's rail, and a row
// with the icon first in a wide screen's list.
const PLACE =
  "relative min-h-14 min-w-0 flex-1 flex-col items-center justify-center gap-1 px-1 " +
  "text-center text-xs leading-tight no-underline " +
  "tablet:min-h-16 tablet:flex-none tablet:rounded-control tablet:py-2 " +
  "wide:min-h-11 wide:flex-row wide:justify-start wide:gap-3 wide:px-3 wide:py-0 " +
  "wide:text-start wide:text-base";
// The page open now: bold and in the link colour on a phone; on the rail and the list
// the raised background with the accent bar on its leading edge.
const LINK =
  `${PLACE} text-muted aria-[current=page]:font-bold aria-[current=page]:text-link ` +
  "tablet:text-sidebar-text tablet:hover:bg-sidebar-active/60 " +
  "tablet:aria-[current=page]:bg-sidebar-active tablet:aria-[current=page]:text-on-sidebar-active " +
  "tablet:aria-[current=page]:before:absolute tablet:aria-[current=page]:before:inset-y-2 " +
  "tablet:aria-[current=page]:before:start-0 tablet:aria-[current=page]:before:w-1 " +
  "tablet:aria-[current=page]:before:rounded-pill tablet:aria-[current=page]:before:bg-accent";
const ICON = "size-6 shrink-0 wide:size-5";

function Place({ item }: { item: NavItem }) {
  const Icon = item.icon;
  return (
    <>
      <Icon aria-hidden className={ICON} strokeWidth={1.75} />
      <span className="max-w-full truncate tablet:overflow-visible tablet:whitespace-normal">
        {t(item.label)}
      </span>
    </>
  );
}

function leadsTo(item: NavItem, pathname: string): boolean {
  return pathname === item.to || pathname.startsWith(`${item.to}/`);
}

/**
 * Bottom bar on a phone, a rail of icons over names on a tablet, a side list on a wide
 * screen. Items depend on the user's permissions, and are drawn with the page once those
 * are known. The rail and the list show them all; the bar shows five places, and when there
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
  const queryClient = useQueryClient();
  const online = useOnline();
  // Whoever opens files has the forms' lists read when the server answers, at sign-in and
  // again after an outage, so that a form never opened on this device is ready when the
  // line goes and its lists are no older than the last time the server was there.
  const prepares = can("students.write");
  useEffect(() => {
    if (!(online && prepares)) {
      return;
    }
    let gone = false;
    void readFormLists(queryClient, account.id, () => gone);
    return () => {
      gone = true;
    };
  }, [online, prepares, queryClient, account.id]);

  // Signing out deletes what this account left typed on the device: it is said first.
  async function leave() {
    if ((await liveDrafts(account.id)).length > 0) {
      setDraftsAtStake(true);
      return;
    }
    await signOut();
  }
  // What the account may do decides the places and the page. Until the answer is here neither
  // is drawn: a place or a card drawn early moves when the rest is put in beside or above it.
  const known = !me.isPending;
  // A privileged role without a second factor can do nothing else, so nothing else is shown.
  const mustSetUp = Boolean(me.data?.mfa_required && !me.data.mfa_enabled);
  const allowed =
    !known || mustSetUp ? [] : NAV.filter((item) => !item.anyOf || item.anyOf.some(can));
  const inFinance = (can("payments.collect") || can("treasury.keep")) && !can("students.write");
  const items = inFinance ? financeFirst(allowed) : allowed;
  const crowded = items.length > BAR_PLACES;
  const kept = crowded ? items.slice(0, BAR_PLACES - 1) : items;
  const rest = crowded ? items.slice(BAR_PLACES - 1) : [];
  const inRest = rest.some((item) => leadsTo(item, pathname));

  return (
    <div data-shell className="min-h-screen bg-canvas text-ink tablet:grid tablet:grid-cols-[6.5rem_1fr] wide:grid-cols-[14rem_1fr]">
      <aside className="tablet:sticky tablet:top-0 tablet:flex tablet:h-screen tablet:flex-col tablet:overflow-y-auto tablet:bg-sidebar">
        <div className="hidden items-center justify-center gap-3 border-b border-sidebar-active px-4 py-4 tablet:flex wide:justify-start">
          <Shield className="h-11 w-auto shrink-0" />
          <span className="hidden text-sm font-bold leading-snug text-on-sidebar-active wide:inline">
            {t("app.name")}
          </span>
        </div>
        <nav
          aria-label={t("nav.label")}
          className="fixed inset-x-0 bottom-0 z-10 flex border-t border-line bg-surface tablet:static tablet:flex-col tablet:gap-1 tablet:border-t-0 tablet:bg-sidebar tablet:p-2 wide:p-3"
        >
          {kept.map((item) => (
            <NavLink key={item.to} to={item.to} end={item.to === "/"} className={`flex ${LINK}`}>
              <Place item={item} />
            </NavLink>
          ))}
          {rest.map((item) => (
            <NavLink key={item.to} to={item.to} className={`hidden tablet:flex ${LINK}`}>
              <Place item={item} />
            </NavLink>
          ))}
          {rest.length > 0 && (
            <Dialog.Root open={moreOpen} onOpenChange={setMoreOpen}>
              <Dialog.Trigger
                className={`flex cursor-pointer border-0 bg-transparent tablet:hidden ${PLACE} ${
                  inRest ? "font-bold text-link" : "text-muted"
                }`}
              >
                <Ellipsis aria-hidden className={ICON} strokeWidth={1.75} />
                <span>{t("nav.more")}</span>
              </Dialog.Trigger>
              <Dialog.Portal>
                <Dialog.Overlay className="fixed inset-0 z-20 bg-scrim/60" />
                <Dialog.Content
                  dir="rtl"
                  aria-describedby={undefined}
                  className="fixed inset-x-0 bottom-0 z-30 grid gap-3 rounded-t-card border-t border-line bg-surface-raised p-4 text-ink card-raised"
                >
                  <Dialog.Title className="m-0 text-lg font-bold text-heading">
                    {t("nav.more")}
                  </Dialog.Title>
                  <ul className="m-0 grid list-none grid-cols-3 gap-2 p-0">
                    {rest.map((item) => {
                      const Icon = item.icon;
                      return (
                        <li key={item.to}>
                          <NavLink
                            to={item.to}
                            onClick={() => setMoreOpen(false)}
                            className="flex min-h-20 flex-col items-center justify-center gap-2 card [--card-p:0.5rem] text-center text-sm text-ink no-underline aria-[current=page]:border-link aria-[current=page]:font-bold aria-[current=page]:text-link"
                          >
                            <Icon aria-hidden className="size-6" strokeWidth={1.75} />
                            <span>{t(item.label)}</span>
                          </NavLink>
                        </li>
                      );
                    })}
                  </ul>
                  <Dialog.Close asChild>
                    <Button variant="secondary">{t("common.close")}</Button>
                  </Dialog.Close>
                </Dialog.Content>
              </Dialog.Portal>
            </Dialog.Root>
          )}
        </nav>
      </aside>
      <div className="min-w-0 pb-20 tablet:pb-0">
        <header className="flex items-center justify-between gap-3 bg-sidebar px-4 py-2 text-sidebar-text tablet:border-b tablet:border-line tablet:bg-surface tablet:px-6 tablet:py-3 tablet:h-16 tablet:py-0 tablet:text-ink wide:px-8">
          <div className="flex min-w-0 items-center gap-3">
            <Shield className="h-9 w-auto shrink-0 tablet:hidden" />
            <div className="min-w-0">
              <p className="m-0 truncate text-base font-bold text-on-sidebar-active tablet:hidden">
                {t("app.shortName")}
              </p>
              <AccountMenu />
            </div>
          </div>
          <div className="flex shrink-0 items-center gap-2">
          <ThemeToggle />
          {/* On a phone, the icon alone: the name of the account gets the room (D-3). The
              word stays for screen readers, and appears again from the tablet up. */}
          <Button
            variant="secondary"
            className="shrink-0 max-tablet:px-3"
            title={t("home.signOut")}
            onClick={() => void leave()}
          >
            <LogOut aria-hidden className="size-5 -scale-x-100" strokeWidth={1.75} />
            <span className="max-tablet:sr-only">{t("home.signOut")}</span>
          </Button>
          </div>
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
        <main className="mx-auto grid w-full max-w-[1600px] content-start gap-4 p-4 tablet:p-6 wide:gap-5 wide:px-8 wide:py-6">
          {!known ? (
            <p className="m-0 text-muted" role="status">
              {t("common.loading")}
            </p>
          ) : mustSetUp ? (
            <SecurityPage />
          ) : (
            <Outlet />
          )}
        </main>
      </div>
    </div>
  );
}
