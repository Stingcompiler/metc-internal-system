/**
 * Phase 8: the app installs and opens without a connection, and keeps no answer of the
 * server on the device (plan §11). The service worker holds the built interface alone.
 */
import { readFileSync } from "node:fs";

import { expect, test } from "@playwright/test";
import type { Page } from "@playwright/test";

import { PEOPLE, signIn, signOut, text, violations } from "./support/app";

const tokens = readFileSync(new URL("../src/design/tokens.css", import.meta.url), "utf8");
const primary = /--primary:\s*(#[0-9a-f]{6})/i.exec(tokens)?.[1];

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
    theme_color: primary,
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
  // cannot be renewed, so it opens on the sign-in page, which says the server is out of reach.
  await page.reload();
  await expect(page.getByRole("heading", { name: text["login.title"] })).toBeVisible();
  await expect(page.getByText(text["server.offline"])).toBeVisible();

  // Back online, the notice goes, and opening the app renews the session that was never
  // ended: the account is back without signing in, its permissions read again.
  await context.setOffline(false);
  await expect(notice).toHaveCount(0);
  await page.goto("/students");
  await expect(page.getByRole("button", { name: text["home.signOut"] })).toBeVisible();
  await signOut(page);
});
