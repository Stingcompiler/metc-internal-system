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
 * Run it from the same checkout, without emptying `test-results/`: the second-factor codes
 * follow the steps the suite left there.
 *
 * SWEEP_EXTRA names a file of paths, one a line, to open besides what the links reach: pages
 * that need a record in a state the first record of a list is not in. With
 * SWEEP_ONLY_EXTRA=1 those paths are opened alone.
 */
import { appendFileSync, mkdirSync, readFileSync } from "node:fs";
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
const EXTRA = process.env.SWEEP_EXTRA
  ? readFileSync(process.env.SWEEP_EXTRA, "utf8")
      .split("\n")
      .map((line) => line.trim())
      .filter((line) => line.startsWith("/"))
  : [];
/** SWEEP_ONLY_EXTRA=1 opens the named paths alone and follows no link. */
const ONLY_EXTRA = process.env.SWEEP_ONLY_EXTRA === "1";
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

/**
 * What a keyboard cannot reach or reaches out of order: a control taken out of the tab order,
 * a tab order forced by a positive number, a thing that is clicked but is not a control.
 * A reading of the page, not a session at a keyboard.
 */
async function keyboard(page: Page): Promise<string[]> {
  return page.evaluate(() => {
    const found: string[] = [];
    const name = (el: Element) =>
      `${el.tagName.toLowerCase()}${el.id ? `#${el.id}` : ""} «${(el.textContent ?? "").trim().slice(0, 30)}»`;
    for (const el of document.querySelectorAll<HTMLElement>(
      "a[href], button, input, select, textarea, [role=button], [role=link], [role=radio], [role=checkbox]",
    )) {
      const style = getComputedStyle(el);
      const hidden =
        style.display === "none" ||
        style.visibility === "hidden" ||
        el.closest("[hidden], [inert], [aria-hidden=true]") !== null ||
        el.getClientRects().length === 0;
      const off = (el as HTMLButtonElement).disabled || el.getAttribute("type") === "hidden";
      if (hidden || off) {
        continue;
      }
      if (el.tabIndex > 0) {
        found.push(`forced order: ${name(el)}`);
      }
      // One of a group of radios is reached, and the arrows move among them.
      if (el.tabIndex < 0 && el.getAttribute("role") !== "radio" && el.getAttribute("type") !== "radio") {
        found.push(`out of the tab order: ${name(el)}`);
      }
    }
    for (const el of document.querySelectorAll<HTMLElement>("div[onclick], span[onclick], li[onclick]")) {
      found.push(`clicked but not a control: ${name(el)}`);
    }
    return found;
  });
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

    const queue = ONLY_EXTRA ? [...EXTRA] : [...STARTS, ...EXTRA];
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

      for (const href of ONLY_EXTRA ? [] : await links(page)) {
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

      const unreachable = await keyboard(page);
      for (const theme of themes) {
        await page.evaluate(async (key) => {
          document.documentElement.dataset.theme = key;
          // Two frames, so that no colour is read between one theme and the next.
          await new Promise((done) => requestAnimationFrame(() => requestAnimationFrame(done)));
        }, theme);
        const objections = await violations(page).catch((error: unknown) => [`axe: ${String(error)}`]);
        const sideways = await page.evaluate(
          () => document.documentElement.scrollWidth - document.documentElement.clientWidth,
        );
        const file = `${route.replace(/^\//, "").replace(/[/:]/g, "_") || "home"}__${theme}.png`;
        await page.screenshot({ path: join(shots, file), fullPage: true });
        appendFileSync(
          log,
          `${JSON.stringify({ who, route, landed, theme, heading, sideways, objections, unreachable, file })}\n`,
        );
      }
    }
  });
}

test("sweep of the pages before sign-in", async ({ page }, info) => {
  const size = info.project.name;
  const shots = join(OUT, size, "nobody");
  mkdirSync(shots, { recursive: true });
  await page.emulateMedia({ reducedMotion: "reduce" });

  // The second has no link in it here: the page says so, and that is the page pictured.
  for (const target of ["/login", "/set-password"]) {
    await page.goto(target);
    await settle(page);
    const landed = new URL(page.url()).pathname;
    const heading = await page
      .getByRole("heading", { level: 1 })
      .first()
      .textContent({ timeout: 1000 })
      .catch(() => null);
    const unreachable = await keyboard(page);
    for (const theme of THEMES) {
      await page.evaluate(async (key) => {
        document.documentElement.dataset.theme = key;
        await new Promise((done) => requestAnimationFrame(() => requestAnimationFrame(done)));
      }, theme);
      const objections = await violations(page).catch((error: unknown) => [`axe: ${String(error)}`]);
      const sideways = await page.evaluate(
        () => document.documentElement.scrollWidth - document.documentElement.clientWidth,
      );
      const file = `${target.slice(1)}__${theme}.png`;
      await page.screenshot({ path: join(shots, file), fullPage: true });
      appendFileSync(
        join(OUT, `${size}.jsonl`),
        `${JSON.stringify({ who: "nobody", route: target, landed, theme, heading, sideways, objections, unreachable, file })}\n`,
      );
    }
  }
});
