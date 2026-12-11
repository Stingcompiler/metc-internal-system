/**
 * Phase 8: the app installs and opens without a connection, and keeps no answer of the
 * server on the device (plan §11). The service worker holds the built interface alone.
 */
import { readFileSync, writeFileSync } from "node:fs";
import { fileURLToPath } from "node:url";

import { expect, test } from "@playwright/test";
import type { Page } from "@playwright/test";

import { PEOPLE, signIn, signOut, text, unlockWithPassword, violations } from "./support/app";

const tokens = readFileSync(new URL("../src/design/tokens.css", import.meta.url), "utf8");
/** The built service worker, as the preview server reads it from the disk at each request. */
const worker = fileURLToPath(new URL("../dist/sw.js", import.meta.url));
const navy = /--brand-navy:\s*(#[0-9a-f]{6})/i.exec(tokens)?.[1];

/** Waits for the service worker to take the page, as it does on the second load. */
async function controlled(page: Page) {
  await page.evaluate(() => navigator.serviceWorker.ready);
  await page.reload();
  await expect.poll(() => page.evaluate(() => Boolean(navigator.serviceWorker.controller))).toBe(true);
}

test("the manifest names the app in Arabic, right to left, with its icons", async ({ page }) => {
  await page.goto("/login");
  const href = await page.locator('link[rel="manifest"]').getAttribute("href");
  expect(href).not.toBeNull();
  const manifest = await (await page.request.get(href ?? "")).json();

  expect(manifest).toMatchObject({
    name: text["app.name"],
    short_name: text["app.shortName"],
    lang: "ar",
    dir: "rtl",
    display: "standalone",
    start_url: "/",
    theme_color: navy,
  });
  const icons = manifest.icons as { src: string; sizes: string; purpose?: string }[];
  expect(icons.map((icon) => icon.sizes)).toEqual(
    expect.arrayContaining(["192x192", "512x512"]),
  );
  expect(icons.some((icon) => icon.purpose === "maskable")).toBe(true);
  for (const icon of icons) {
    const served = await page.request.get(`/${icon.src}`);
    expect(served.ok(), icon.src).toBe(true);
  }
});

test("the interface opens without a connection, and no answer of the server is kept", async ({
  page,
  context,
}) => {
  await signIn(page, PEOPLE.registrarBa);
  await controlled(page);
  await page.goto("/students");
  await expect(page.getByRole("heading", { level: 1 })).toBeVisible();

  const kept = await page.evaluate(async () => {
    const urls: string[] = [];
    for (const name of await caches.keys()) {
      const cache = await caches.open(name);
      urls.push(...(await cache.keys()).map((request) => new URL(request.url).pathname));
    }
    return urls;
  });
  expect(kept).toContain("/index.html");
  expect(kept.filter((path) => path.startsWith("/api/"))).toEqual([]);

  // The connection goes: the page says so and since when what it shows was read.
  await context.setOffline(true);
  const notice = page.getByRole("status").filter({ hasText: text["connection.offline"] });
  await expect(notice).toBeVisible();
  await expect(notice).toContainText(`${text["connection.lastSync"]}: `);
  expect(await violations(page)).toEqual([]);

  // Opened again without a connection, the interface comes from the device. The session
  // cannot be renewed, but it was not ended: the app says it is offline, since when, and
  // that the employee is still signed in, rather than asking for a password (plan §11, 11.1).
  await page.reload();
  await expect(page.getByRole("heading", { name: text["offline.title"] })).toBeVisible();
  await expect(page.getByText(text["offline.signedIn"])).toBeVisible();
  const since = page.getByText(new RegExp(`^${text["connection.lastSync"]}: `));
  await expect(since).toBeVisible();
  await expect(since).not.toContainText(text["connection.never"]);
  await expect(page.getByRole("heading", { name: text["login.title"] })).toHaveCount(0);
  expect(await violations(page)).toEqual([]);

  // Back online, the notice goes, and opening the app renews the session that was never
  // ended: the account is back without signing in, its permissions read again.
  await context.setOffline(false);
  await expect(notice).toHaveCount(0);
  // Without a reload: the app notices the connection and takes the employee back in.
  await expect(page.getByRole("button", { name: text["home.signOut"] })).toBeVisible();
  await page.goto("/students");
  await expect(page.getByRole("button", { name: text["home.signOut"] })).toBeVisible();
  await signOut(page);
});

test("a newer version waits for the employee to choose it, then takes the page", async ({
  page,
}) => {
  await signIn(page, PEOPLE.registrarBa);
  await controlled(page);
  const notice = page.getByRole("status").filter({ hasText: text["update.ready"] });
  await expect(notice).toHaveCount(0);
  const waiting = () =>
    page.evaluate(async () => Boolean((await navigator.serviceWorker.getRegistration())?.waiting));

  // A later build is put on the server: the same worker, a line longer.
  const built = readFileSync(worker, "utf8");
  writeFileSync(worker, `${built}\n// a later build\n`);
  try {
    await page.evaluate(async () => (await navigator.serviceWorker.getRegistration())?.update());

    // It is fetched and held back: the page in front of the employee does not change under them.
    await expect(notice).toBeVisible();
    expect(await waiting()).toBe(true);
    expect(await violations(page)).toEqual([]);

    await notice.getByRole("button", { name: text["update.apply"] }).click();
    await expect(notice).toHaveCount(0);
    await expect.poll(waiting).toBe(false);
    await expect(page.getByRole("button", { name: text["home.signOut"] })).toBeVisible();
  } finally {
    writeFileSync(worker, built);
  }
  await signOut(page);
});

test("a draft left on the device is gone once its day is over", async ({ page }) => {
  await page.clock.install();
  await signIn(page, PEOPLE.registrarBa);
  await page.goto("/students/new");
  const name = page.getByLabel(text["student.nameAr"], { exact: true });
  await name.fill("مسودة تنقضي مهلتها");
  await expect(page.getByRole("note", { name: text["draft.kept"] })).toBeVisible();

  // Within the day it comes back, once the screen that locked meanwhile is opened.
  await page.clock.fastForward("23:00:00");
  await page.reload();
  await unlockWithPassword(page);
  await expect(page.getByText(new RegExp(text["draft.restored"]))).toBeVisible();
  await expect(name).toHaveValue("مسودة تنقضي مهلتها");

  // A day and an hour after it was started, the device no longer shows it.
  await page.clock.fastForward("02:00:00");
  await page.reload();
  await unlockWithPassword(page);
  await expect(name).toHaveValue("");
  await expect(page.getByText(new RegExp(text["draft.restored"]))).toHaveCount(0);
  await signOut(page);
});

test("a server out of reach is an outage though the device keeps its network, and the app returns by itself", async ({
  page,
  context,
}) => {
  await signIn(page, PEOPLE.registrarBa);
  await page.goto("/students");
  await expect(page.getByRole("heading", { level: 1 })).toBeVisible();
  const notice = page.getByRole("status").filter({ hasText: text["connection.offline"] });
  await expect(notice).toHaveCount(0);

  // The line to the internet is cut beyond the college's Wi-Fi: the device still says it
  // is online, and only the requests themselves find out.
  await context.route("**/api/v1/**", (route) => route.abort("internetdisconnected"));
  await page.getByRole("searchbox", { name: text["students.search"] }).fill("no answer comes");
  await page.getByRole("button", { name: text["common.search"] }).click();
  await expect(notice).toBeVisible();
  expect(await page.evaluate(() => navigator.onLine)).toBe(true);
  // The read waits for the server: it is not shown as a failure of the page.
  await expect(page.getByText(text["error.network"])).toHaveCount(0);

  // Opened again in that state, the app knows the session was not ended.
  await page.reload();
  await expect(page.getByRole("heading", { name: text["offline.title"] })).toBeVisible();
  await expect(page.getByText(text["offline.signedIn"])).toBeVisible();

  // The line is back. No event of the device says so: the app finds out by asking the
  // server, and takes the employee back in without a reload or a button.
  await context.unroute("**/api/v1/**");
  await expect(page.getByRole("button", { name: text["home.signOut"] })).toBeVisible({ timeout: 25_000 });
  await expect(page.getByRole("heading", { name: text["offline.title"] })).toHaveCount(0);
  await expect(notice).toHaveCount(0);
  await signOut(page);
});
