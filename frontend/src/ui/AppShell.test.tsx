import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it } from "vitest";

import { t } from "../i18n";
import { ADMIN, renderApp, serverFor } from "../test/app";
import { json } from "../test/server";

// The chief registrar reaches six pages: one more than a phone's bar has places for.
const CHIEF = [
  "accounts.browse",
  "grants.request",
  "grants.decide",
  "college.manage",
  "students.read",
  "students.write",
];

function bar() {
  return screen.findByRole("navigation", { name: t("nav.label") });
}

describe("a bar with more pages than places", () => {
  it("keeps four in the bar and moves the rest under «more»", async () => {
    serverFor(CHIEF);
    renderApp("/");

    const nav = await bar();
    const more = await within(nav).findByRole("button", { name: t("nav.more") });
    const names = within(nav)
      .getAllByRole("link")
      .map((link) => link.textContent);
    // Daily work comes first; the side list of a wide screen shows all eleven in this order.
    expect(names).toEqual(
      (
        [
          "nav.home",
          "nav.students",
          "nav.permits",
          "nav.certificates",
          "nav.special",
          "nav.reports",
          "nav.college",
          "nav.rosters",
          "nav.accounts",
          "nav.grants",
          "nav.security",
        ] as const
      ).map(t),
    );
    for (const kept of ["nav.home", "nav.students", "nav.permits", "nav.certificates"] as const) {
      expect(within(nav).getByRole("link", { name: t(kept) })).not.toHaveClass("hidden");
    }
    for (const moved of [
      "nav.special",
      "nav.reports",
      "nav.college",
      "nav.rosters",
      "nav.accounts",
      "nav.grants",
      "nav.security",
    ] as const) {
      // Out of the phone's bar, back on a tablet's rail and in a wide screen's side list.
      expect(within(nav).getByRole("link", { name: t(moved) })).toHaveClass("hidden", "tablet:flex");
    }
    // The reverse for the button: from a tablet up there is nothing left to open.
    expect(more).toHaveClass("tablet:hidden");
    expect(more).not.toHaveClass("hidden");
  });

  it("puts finance's daily work in the bar for whoever collects or keeps the cash box", async () => {
    // F-082: the finance manager's bar held the registry's pages and left the cash box
    // and the receipts two presses away.
    serverFor([
      "students.read",
      "payments.collect",
      "treasury.read",
      "treasury.keep",
      "expenses.spend",
      "reports.budget",
      "imports.read",
      "audit.finance",
      "accounts.browse",
      "grants.request",
    ]);
    renderApp("/");

    const nav = await bar();
    await within(nav).findByRole("button", { name: t("nav.more") });
    const names = within(nav)
      .getAllByRole("link")
      .map((link) => link.textContent);
    expect(names.slice(0, 5)).toEqual(
      (["nav.home", "nav.permits", "nav.receipts", "nav.treasury", "nav.expenses"] as const).map(t),
    );
    for (const kept of ["nav.home", "nav.permits", "nav.receipts", "nav.treasury"] as const) {
      expect(within(nav).getByRole("link", { name: t(kept) })).not.toHaveClass("hidden");
    }
    expect(within(nav).getByRole("link", { name: t("nav.students") })).toHaveClass("hidden");
  });

  it("opens the rest from «more» and closes once one is chosen", async () => {
    serverFor(CHIEF);
    const user = userEvent.setup();
    renderApp("/");

    await user.click(await screen.findByRole("button", { name: t("nav.more") }));
    const sheet = await screen.findByRole("dialog", { name: t("nav.more") });
    expect(
      within(sheet)
        .getAllByRole("link")
        .map((link) => link.textContent),
    ).toEqual([
      t("nav.special"),
      t("nav.reports"),
      t("nav.college"),
      t("nav.rosters"),
      t("nav.accounts"),
      t("nav.grants"),
      t("nav.security"),
    ]);

    await user.click(within(sheet).getByRole("link", { name: t("nav.security") }));

    expect(await screen.findByRole("heading", { level: 1, name: t("mfa.title") })).toBeInTheDocument();
    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
  });

  it.each(["/security", "/grants/new"])("marks «more» when the open page is %s", async (route) => {
    serverFor(CHIEF);
    renderApp(route);

    const more = await screen.findByRole("button", { name: t("nav.more") });
    expect(more).toHaveClass("text-link", "font-bold");
    expect(more).not.toHaveClass("text-muted");
  });

  it("leaves «more» unmarked on a page that sits in the bar", async () => {
    serverFor(CHIEF);
    renderApp("/");

    const more = await screen.findByRole("button", { name: t("nav.more") });
    expect(more).toHaveClass("text-muted");
    expect(more).not.toHaveClass("text-link");
  });

  it("closes without going anywhere", async () => {
    serverFor(CHIEF);
    const user = userEvent.setup();
    renderApp("/");

    await user.click(await screen.findByRole("button", { name: t("nav.more") }));
    const sheet = await screen.findByRole("dialog", { name: t("nav.more") });
    await user.click(within(sheet).getByRole("button", { name: t("common.close") }));

    await waitFor(() => expect(screen.queryByRole("dialog")).not.toBeInTheDocument());
    expect(screen.getByRole("heading", { name: t("home.roles") })).toBeInTheDocument();
  });
});

describe("the places' icons", () => {
  it("draws one beside each name, the «more» button's included, and hides it from a screen reader", async () => {
    serverFor(CHIEF);
    renderApp("/");

    const nav = await bar();
    const more = await within(nav).findByRole("button", { name: t("nav.more") });
    const places = [...within(nav).getAllByRole("link"), more];
    expect(places).toHaveLength(12);
    for (const place of places) {
      const icons = place.querySelectorAll("svg");
      expect(icons).toHaveLength(1);
      expect(icons[0]).toHaveAttribute("aria-hidden", "true");
      // The name is still written: the icon helps, it never stands in for the word.
      expect(place.textContent).not.toBe("");
    }
  });

  it("draws them in «more» too, with the name still written", async () => {
    serverFor(CHIEF);
    const user = userEvent.setup();
    renderApp("/");

    await user.click(await screen.findByRole("button", { name: t("nav.more") }));
    const sheet = await screen.findByRole("dialog", { name: t("nav.more") });
    for (const link of within(sheet).getAllByRole("link")) {
      expect(link.querySelector("svg")).toHaveAttribute("aria-hidden", "true");
      expect(link.textContent).not.toBe("");
    }
  });
});

describe("the account in the header", () => {
  it("names who is signed in and signs out from a button that says so", async () => {
    serverFor(CHIEF);
    renderApp("/");

    const header = await screen.findByRole("banner");
    // On a phone the shield sits beside the short name, so it is not cut off.
    expect(within(header).getByText(t("app.shortName"))).toBeInTheDocument();
    expect(header.querySelector("[data-shield]")).toHaveAttribute("aria-hidden", "true");
    const out = within(header).getByRole("button", { name: t("home.signOut") });
    expect(out.querySelector("svg")).toHaveAttribute("aria-hidden", "true");
  });
});

describe("the account menu", () => {
  it("opens from the employee's name with the look of the interface and the account's security", async () => {
    serverFor(CHIEF);
    const user = userEvent.setup();
    renderApp("/");

    const header = await screen.findByRole("banner");
    const name = within(header).getByRole("button", { name: ADMIN.full_name });
    expect(name).toHaveAttribute("aria-expanded", "false");
    expect(name).toHaveAttribute("aria-haspopup", "dialog");
    await user.click(name);

    const menu = await screen.findByRole("dialog", { name: t("accountMenu.title") });
    expect(within(menu).getByText(ADMIN.email)).toBeInTheDocument();
    for (const key of ["theme.system", "theme.light", "theme.dark", "theme.warm"] as const) {
      expect(within(menu).getByRole("radio", { name: t(key) })).toBeInTheDocument();
    }
    expect(within(menu).getByRole("link", { name: t("nav.security") })).toHaveAttribute(
      "href",
      "/security",
    );
  });

  it("closes with Escape and gives the focus back to the name", async () => {
    serverFor(CHIEF);
    const user = userEvent.setup();
    renderApp("/");

    const name = await screen.findByRole("button", { name: ADMIN.full_name });
    await user.click(name);
    await screen.findByRole("dialog", { name: t("accountMenu.title") });
    await user.keyboard("{Escape}");
    await waitFor(() => expect(screen.queryByRole("dialog")).not.toBeInTheDocument());
    expect(name).toHaveFocus();
  });

  it("closes on the way to the account's security", async () => {
    serverFor(CHIEF);
    const user = userEvent.setup();
    renderApp("/");

    await user.click(await screen.findByRole("button", { name: ADMIN.full_name }));
    const menu = await screen.findByRole("dialog", { name: t("accountMenu.title") });
    await user.click(within(menu).getByRole("link", { name: t("nav.security") }));
    await waitFor(() => expect(screen.queryByRole("dialog")).not.toBeInTheDocument());
  });

  it("leaves the look of the interface off the home page", async () => {
    serverFor(CHIEF);
    renderApp("/");

    await screen.findByRole("button", { name: ADMIN.full_name });
    expect(screen.queryByRole("radio", { name: t("theme.dark") })).not.toBeInTheDocument();
    expect(screen.queryByText(t("theme.label"))).not.toBeInTheDocument();
  });
});

describe("a bar with a place for every page", () => {
  it("shows five pages directly and no «more»", async () => {
    // Everything but the student files: exactly five.
    serverFor(CHIEF.filter((permission) => !permission.startsWith("students.")));
    renderApp("/");

    const nav = await bar();
    await within(nav).findByRole("link", { name: t("nav.college") });
    expect(within(nav).getAllByRole("link")).toHaveLength(5);
    for (const link of within(nav).getAllByRole("link")) {
      expect(link).not.toHaveClass("hidden");
    }
    expect(screen.queryByRole("button", { name: t("nav.more") })).not.toBeInTheDocument();
  });

  it("shows nothing but the second-factor setup to someone who still owes it", async () => {
    const server = serverFor(CHIEF, undefined, { mfa_required: true, mfa_enabled: false });
    server.on("GET", "/auth/mfa/", () => json({ enabled: false }));
    renderApp("/");

    const nav = await bar();
    await waitFor(() => expect(within(nav).queryAllByRole("link")).toHaveLength(0));
    expect(screen.queryByRole("button", { name: t("nav.more") })).not.toBeInTheDocument();
  });
});

/** A server whose answer about the account waits until the test lets it go, as on a slow line. */
function slowAccount(me: { mfa_enabled?: boolean; mfa_required?: boolean } = {}) {
  const server = serverFor(CHIEF, undefined, me);
  let arrive!: () => void;
  const held = new Promise<void>((resolve) => {
    arrive = resolve;
  });
  server.on("GET", "/auth/me/", async () => {
    await held;
    return json({
      user: ADMIN,
      roles: [],
      permissions: CHIEF,
      mfa_enabled: false,
      mfa_required: false,
      ...me,
    });
  });
  return { server, arrive };
}

describe("before the account's permissions arrive", () => {
  it("draws no page and no places, then draws the page whole, its tasks above the roles", async () => {
    const { arrive } = slowAccount();
    renderApp("/");

    const nav = await bar();
    await screen.findByRole("button", { name: t("home.signOut") });
    // A place or a card drawn now would move when the rest is put in beside or above it.
    expect(within(nav).queryAllByRole("link")).toHaveLength(0);
    expect(screen.queryByRole("heading", { name: t("home.roles") })).not.toBeInTheDocument();
    expect(screen.getByRole("status")).toHaveTextContent(t("common.loading"));

    arrive();
    await screen.findByRole("heading", { name: t("home.roles") });
    // The tasks are there in the same drawing: nothing is put in above the roles afterwards.
    expect(screen.getByRole("heading", { name: t("home.tasks") })).toBeInTheDocument();
    expect(within(nav).getAllByRole("link").length).toBeGreaterThan(2);
    // The shell's own waiting line is gone. A card of the page may still be waiting for its
    // list, and says so as a status of its own (F-075).
    const waiting = Array.from(screen.getByRole("main").children).filter(
      (child) => child.getAttribute("role") === "status",
    );
    expect(waiting).toHaveLength(0);
  });

  it("shows no page to someone who may yet owe the second factor", async () => {
    const { server, arrive } = slowAccount({ mfa_required: true, mfa_enabled: false });
    server.on("GET", "/auth/mfa/", () => json({ enabled: false }));
    renderApp("/");

    await bar();
    await screen.findByRole("button", { name: t("home.signOut") });
    expect(screen.queryByRole("heading", { name: t("home.roles") })).not.toBeInTheDocument();
    expect(screen.getByRole("status")).toHaveTextContent(t("common.loading"));

    arrive();
    await screen.findByRole("heading", { name: t("mfa.title") });
    expect(screen.queryByRole("heading", { name: t("home.roles") })).not.toBeInTheDocument();
  });
});
