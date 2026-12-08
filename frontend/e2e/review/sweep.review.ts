/**
 * Review phase 8: every screen a person can reach by following links, in each size and theme.
 *
 * Not part of `make e2e`: it asserts nothing and changes nothing. It walks the links from the
 * home page and the navigation as each seeded person, and for every page writes a picture,
 * what the automated accessibility checks object to, and whether the page scrolls sideways.
 * The answers go to SWEEP_OUT, one line a page in `<size>.jsonl`.
 *
 *   SWEEP_OUT=/tmp/sweep pnpm exec playwright test -c playwright.review.config.ts
 *
 * Run it over a database the regular suite has just been through, so that lists have rows.
 */
import { appendFileSync, mkdirSync } from "node:fs";
import { join } from "node:path";

import { test } from "@playwright/test";
import type { Page } from "@playwright/test";

import { PEOPLE, signIn, violations } from "../support/app";

const OUT = process.env.SWEEP_OUT ?? "sweep-out";
const THEMES = ["light", "dark", "warm"] as const;
const STARTS = [
  "/",
  "/students",
  "/permits",
  "/certificates",
  "/treasury",
  "/receipts",
  "/expenses",
  "/special-cases",
  "/reports",
  "/delegations",
  "/college",
  "/imports",
  "/audit",
  "/accounts",
  "/grants",
  "/security",
];
/** How many pages one person opens of the same route, with different records. */
const PER_ROUTE = 1;
/** Routes already checked in all three themes at this size, by anyone. */
const seenInFull = new Set<string>();

function routeOf(path: string): string {
  return path.replace(/\/\d+(?=\/|$)/g, "/:n").replace(/\?.*$/, "");
}

async function settle(page: Page): Promise<void> {
  await page.waitForLoadState("networkidle").catch(() => undefined);
  await page.waitForTimeout(150);
}

async function links(page: Page): Promise<string[]> {
  return page.evaluate(() =>
    Array.from(document.querySelectorAll("a[href]"))
      .map((a) => a.getAttribute("href") ?? "")
      .filter((href) => href.startsWith("/") && !href.startsWith("/api") && !href.startsWith("//")),
  );
}

for (const [who, person] of Object.entries(PEOPLE)) {
  test(`sweep as ${who}`, async ({ page }, info) => {
    test.setTimeout(45 * 60_000);
    const size = info.project.name;
    const shots = join(OUT, size, who);
    mkdirSync(shots, { recursive: true });
    const log = join(OUT, `${size}.jsonl`);

    // A field changes colour over a moment; a check made in that moment reads a colour that
    // is neither theme's. With reduced motion the change is at once.
    await page.emulateMedia({ reducedMotion: "reduce" });
    await signIn(page, person);

    const queue = [...STARTS];
    const queued = new Set(queue);
    const perRoute = new Map<string, number>();
    let turn = 0;

    while (queue.length > 0) {
      const target = queue.shift() ?? "/";
      const wanted = routeOf(target);
      if ((perRoute.get(wanted) ?? 0) >= PER_ROUTE) {
        continue;
      }
      await page.goto(target);
      await settle(page);
      const landed = new URL(page.url()).pathname;
      const route = routeOf(landed);
      if (landed !== target.replace(/\?.*$/, "")) {
        // Sent elsewhere: no right to the page, or it moved on.
        appendFileSync(log, `${JSON.stringify({ who, target, landed, skipped: true })}\n`);
        perRoute.set(wanted, PER_ROUTE);
        continue;
      }
      perRoute.set(route, (perRoute.get(route) ?? 0) + 1);

      for (const href of await links(page)) {
        const path = href.replace(/#.*$/, "");
        if (!queued.has(path)) {
          queued.add(path);
          queue.push(path);
        }
      }

      const full = !seenInFull.has(route);
      seenInFull.add(route);
      turn += 1;
      const themes = full ? THEMES : [THEMES[turn % THEMES.length] ?? "light"];
      const heading = await page
        .getByRole("heading", { level: 1 })
        .first()
        .textContent({ timeout: 1000 })
        .catch(() => null);

      for (const theme of themes) {
        await page.evaluate((key) => {
          document.documentElement.dataset.theme = key;
        }, theme);
        const objections = await violations(page).catch((error: unknown) => [`axe: ${String(error)}`]);
        const sideways = await page.evaluate(
          () => document.documentElement.scrollWidth - document.documentElement.clientWidth,
        );
        const file = `${route.replace(/^\//, "").replace(/[/:]/g, "_") || "home"}__${theme}.png`;
        await page.screenshot({ path: join(shots, file), fullPage: true });
        appendFileSync(
          log,
          `${JSON.stringify({ who, route, landed, theme, heading, sideways, objections, file })}\n`,
        );
      }
    }
  });
}
