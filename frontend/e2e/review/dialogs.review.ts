/**
 * Review phase 8: what opens over a page, which the picture sweep never opened: the «more»
 * list of a phone, the account menu, and every dialog a button opens without a form having
 * to be filled first.
 *
 * Not part of `make e2e`: it asserts nothing. Nothing is written: every request that is not
 * a reading is cut before it leaves the browser, so a button that would have saved something
 * saves nothing. One line an opening goes to SWEEP_OUT in `dialogs-<size>.jsonl`, with a
 * picture in each theme.
 *
 *   SWEEP_OUT=/tmp/dialogs pnpm exec playwright test -c playwright.review.config.ts dialogs
 *
 * Run it as the picture sweep is run: over the database the suite left, from its checkout.
 * A dialog behind a form that must be valid first is not reached here.
 */
import { appendFileSync, mkdirSync } from "node:fs";
import { join } from "node:path";

import { test } from "@playwright/test";
import type { Page } from "@playwright/test";

import { PEOPLE, signIn, violations } from "../support/app";

const OUT = process.env.SWEEP_OUT ?? "sweep-out";
const WHO = ["finance", "chief", "registrarIt", "academic", "admin"] as const;
const THEMES = ["light", "dark", "warm"] as const;
const STARTS = ["/", "/students", "/permits", "/certificates", "/treasury", "/receipts", "/expenses"];
const MORE = ["/special-cases", "/reports", "/delegations", "/college", "/imports", "/audit", "/accounts", "/grants"];
/** Pages of one route opened, with different records. */
const PER_ROUTE = 1;
/** Buttons tried on one page. */
const PER_PAGE = 12;

function routeOf(path: string): string {
  return path.replace(/\/\d+(?=\/|$)/g, "/:n").replace(/\?.*$/, "");
}

async function settle(page: Page): Promise<void> {
  await page.waitForLoadState("networkidle").catch(() => undefined);
  await page.waitForTimeout(150);
}

interface Opened {
  kind: string;
  title: string | null;
  focusInside: boolean;
}

/** What is open over the page now, if anything. */
async function opened(page: Page): Promise<Opened | null> {
  return page.evaluate(() => {
    const over = document.querySelector<HTMLElement>("[role=dialog], [role=alertdialog], [role=menu]");
    if (!over || over.getClientRects().length === 0) {
      return null;
    }
    const heading = over.querySelector("h1, h2, h3");
    return {
      kind: over.getAttribute("role") ?? "",
      title: (heading?.textContent ?? over.getAttribute("aria-label") ?? "").trim().slice(0, 60) || null,
      focusInside: over.contains(document.activeElement),
    };
  });
}

async function picture(
  page: Page,
  log: string,
  shots: string,
  name: string,
  about: Record<string, unknown>,
): Promise<void> {
  const what = await opened(page);
  for (const theme of THEMES) {
    await page.evaluate(async (key) => {
      document.documentElement.dataset.theme = key;
      await new Promise((done) => requestAnimationFrame(() => requestAnimationFrame(done)));
    }, theme);
    const objections = await violations(page).catch((error: unknown) => [`axe: ${String(error)}`]);
    const sideways = await page.evaluate(
      () => document.documentElement.scrollWidth - document.documentElement.clientWidth,
    );
    const file = `${name}__${theme}.png`;
    await page.screenshot({ path: join(shots, file) });
    appendFileSync(log, `${JSON.stringify({ ...about, ...what, theme, sideways, objections, file })}\n`);
  }
  await page.evaluate(() => {
    document.documentElement.dataset.theme = "light";
  });
}

for (const who of WHO) {
  test(`dialogs as ${who}`, async ({ page }, info) => {
    test.setTimeout(40 * 60_000);
    const size = info.project.name;
    const shots = join(OUT, `dialogs-${size}`, who);
    mkdirSync(shots, { recursive: true });
    const log = join(OUT, `dialogs-${size}.jsonl`);
    let shot = 0;

    await page.emulateMedia({ reducedMotion: "reduce" });
    await signIn(page, PEOPLE[who]);

    // From here on nothing is written: a saving request is cut, a reading goes through.
    await page.route("**/api/v1/**", async (route) => {
      const request = route.request();
      if (request.method() === "GET" || request.url().includes("/auth/refresh/")) {
        await route.continue();
      } else {
        await route.abort();
      }
    });

    // The two that are on every page.
    await page.goto("/");
    await settle(page);
    for (const label of ["المزيد", PEOPLE[who].name]) {
      const button = page.getByRole("button", { name: label }).first();
      if (!(await button.isVisible().catch(() => false))) {
        appendFileSync(log, `${JSON.stringify({ who, page: "/", button: label, absent: true })}\n`);
        continue;
      }
      await button.click();
      await page.waitForTimeout(200);
      shot += 1;
      await picture(page, log, shots, `${String(shot).padStart(3, "0")}_shell`, { who, page: "/", button: label });
      await page.keyboard.press("Escape");
      const closed = (await opened(page)) === null;
      appendFileSync(log, `${JSON.stringify({ who, page: "/", button: label, closedByEscape: closed })}\n`);
    }

    const queue = [...STARTS, ...MORE];
    const queued = new Set(queue);
    const perRoute = new Map<string, number>();
    while (queue.length > 0) {
      const target = queue.shift() ?? "/";
      if ((perRoute.get(routeOf(target)) ?? 0) >= PER_ROUTE) {
        continue;
      }
      await page.goto(target);
      await settle(page);
      const landed = new URL(page.url()).pathname;
      if (landed !== target) {
        perRoute.set(routeOf(target), PER_ROUTE);
        continue;
      }
      const route = routeOf(landed);
      perRoute.set(route, (perRoute.get(route) ?? 0) + 1);

      const hrefs = await page.evaluate(() =>
        Array.from(document.querySelectorAll("main a[href]"))
          .map((a) => (a.getAttribute("href") ?? "").replace(/[#?].*$/, ""))
          .filter((href) => href.startsWith("/") && !href.startsWith("/api")),
      );
      for (const href of hrefs) {
        if (!queued.has(href)) {
          queued.add(href);
          queue.push(href);
        }
      }

      const count = Math.min(await page.locator("main button:visible:enabled").count(), PER_PAGE);
      for (let index = 0; index < count; index += 1) {
        const button = page.locator("main button:visible:enabled").nth(index);
        const label = ((await button.textContent().catch(() => "")) ?? "").trim().slice(0, 40);
        if (!label) {
          continue;
        }
        await button.click({ timeout: 2000 }).catch(() => undefined);
        await page.waitForTimeout(250);
        if ((await opened(page)) !== null) {
          shot += 1;
          const name = `${String(shot).padStart(3, "0")}_${route.replace(/^\//, "").replace(/[/:]/g, "_") || "home"}`;
          await picture(page, log, shots, name, { who, page: route, button: label });
          await page.keyboard.press("Escape");
          await page.waitForTimeout(150);
          const closed = (await opened(page)) === null;
          appendFileSync(log, `${JSON.stringify({ who, page: route, button: label, closedByEscape: closed })}\n`);
        }
        // The click may have changed the page, or moved off it: start each button from the same page.
        if (new URL(page.url()).pathname !== landed || (await opened(page)) !== null) {
          await page.goto(landed);
          await settle(page);
        }
      }
    }
  });
}
