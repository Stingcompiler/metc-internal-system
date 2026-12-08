/**
 * Review phase 8: the same pages under what the plan's section 8 names and the first sweep
 * left out: a very long name, a very large amount, a slow connection, a list with nothing
 * in it, and a server that fails.
 *
 * Not part of `make e2e`: it asserts nothing and writes nothing. The database is not
 * touched: what the server answers to a reading is changed on its way to the page.
 * One line a page and a case goes to SWEEP_OUT in `strain-<size>.jsonl`, with a picture.
 *
 *   SWEEP_OUT=/tmp/strain pnpm exec playwright test -c playwright.review.config.ts strain
 *
 * Run it as the picture sweep is run: over the database the suite left, from its checkout.
 */
import { appendFileSync, mkdirSync } from "node:fs";
import { join } from "node:path";

import { test } from "@playwright/test";
import type { Page, Route } from "@playwright/test";

import { PEOPLE, signIn, violations } from "../support/app";

const OUT = process.env.SWEEP_OUT ?? "sweep-out";
const WHO = ["finance", "chief"] as const;
const ALL = ["long", "empty", "error", "slow"] as const;
type Case = (typeof ALL)[number];
/** STRAIN_CASES=long,slow runs those alone. */
const CASES = ALL.filter((how) => !process.env.STRAIN_CASES || process.env.STRAIN_CASES.split(",").includes(how));

const PAGES = [
  "/",
  "/students",
  "/permits",
  "/certificates",
  "/treasury",
  "/receipts",
  "/expenses",
  "/special-cases",
  "/reports",
  "/college",
  "/imports",
  "/audit",
  "/accounts",
  "/grants",
];

const LONG_NAME =
  "عبدالرحمن عبدالعزيز عبداللطيف محمدأحمد عبدالوهاب إبراهيم الطيب عبدالقادر المصطفى عبدالحميد الصديق";
const LARGE = "999999999999.99";
const MONEY = /^-?\d+\.\d{2}$/;
const ARABIC = /[؀-ۿ]/;

/** Every name made long and every amount made large, wherever they are in the answer. */
function stretched(value: unknown, key = ""): unknown {
  if (Array.isArray(value)) {
    return value.map((item) => stretched(item, key));
  }
  if (value !== null && typeof value === "object") {
    return Object.fromEntries(
      Object.entries(value as Record<string, unknown>).map(([name, inner]) => [name, stretched(inner, name)]),
    );
  }
  if (typeof value === "string") {
    if (MONEY.test(value)) {
      return LARGE;
    }
    if (/name(_ar)?$/.test(key) && ARABIC.test(value)) {
      return LONG_NAME;
    }
  }
  return value;
}

/** Every list emptied, whether the answer is the list or a page of one. */
function emptied(value: unknown): unknown {
  if (Array.isArray(value)) {
    return [];
  }
  if (value !== null && typeof value === "object") {
    const body = value as Record<string, unknown>;
    if (Array.isArray(body.results)) {
      return { ...body, count: 0, next: null, previous: null, results: [] };
    }
    return Object.fromEntries(Object.entries(body).map(([name, inner]) => [name, emptied(inner)]));
  }
  return value;
}

async function answer(route: Route, how: Case): Promise<void> {
  const request = route.request();
  // Who is signed in and what they may do stays true: the case is about the page's data.
  if (request.method() !== "GET" || request.url().includes("/auth/")) {
    await route.continue();
    return;
  }
  if (how === "error") {
    await route.fulfill({
      status: 500,
      contentType: "application/json",
      body: JSON.stringify({ code: "SERVER_ERROR", message: "خطأ اصطناعي من أداة المراجعة." }),
    });
    return;
  }
  if (how === "slow") {
    await new Promise((done) => setTimeout(done, 2500));
    await route.continue();
    return;
  }
  const response = await route.fetch();
  if (!(response.headers()["content-type"] ?? "").includes("json")) {
    await route.fulfill({ response });
    return;
  }
  const body: unknown = await response.json();
  await route.fulfill({ response, json: how === "long" ? stretched(body) : emptied(body) });
}

async function reading(page: Page) {
  return page.evaluate(() => ({
    sideways: document.documentElement.scrollWidth - document.documentElement.clientWidth,
    heading: document.querySelector("h1")?.textContent?.trim() ?? null,
    // What the page says when it has nothing or cannot read: an alert, a status, or neither.
    alerts: Array.from(document.querySelectorAll("[role=alert]")).map((el) => (el.textContent ?? "").trim().slice(0, 80)),
    statuses: Array.from(document.querySelectorAll("[role=status]")).map((el) => (el.textContent ?? "").trim().slice(0, 80)),
    busy: document.querySelectorAll("[aria-busy=true]").length,
    words: (document.querySelector("main")?.textContent ?? "").trim().length,
  }));
}

for (const who of WHO) {
  test(`strain as ${who}`, async ({ page }, info) => {
    test.setTimeout(30 * 60_000);
    const size = info.project.name;
    const shots = join(OUT, `strain-${size}`, who);
    mkdirSync(shots, { recursive: true });
    const log = join(OUT, `strain-${size}.jsonl`);
    const thrown: string[] = [];
    page.on("pageerror", (error) => thrown.push(String(error).slice(0, 160)));

    await page.emulateMedia({ reducedMotion: "reduce" });
    await signIn(page, PEOPLE[who]);

    // A student's file besides the lists: the page where a long name and a large sum meet.
    await page.goto("/students");
    await page.waitForLoadState("networkidle").catch(() => undefined);
    const file = await page.evaluate(
      () =>
        Array.from(document.querySelectorAll("a[href]"))
          .map((a) => a.getAttribute("href") ?? "")
          .find((href) => /^\/students\/\d+$/.test(href)) ?? null,
    );
    const pages = file ? [...PAGES, file] : PAGES;

    for (const how of CASES) {
      await page.route("**/api/v1/**", (route) => answer(route, how));
      for (const target of pages) {
        thrown.length = 0;
        await page.goto(target);
        const name = `${target.replace(/^\//, "").replace(/\//g, "_") || "home"}__${how}`;
        let waiting: Awaited<ReturnType<typeof reading>> | null = null;
        if (how === "slow") {
          // What the employee sees while the answer is on its way.
          await page.waitForTimeout(800);
          waiting = await reading(page);
          await page.screenshot({ path: join(shots, `${name}__waiting.png`), fullPage: true });
        }
        await page.waitForLoadState("networkidle").catch(() => undefined);
        await page.waitForTimeout(150);
        const landed = new URL(page.url()).pathname;
        const seen = await reading(page);
        const objections = await violations(page).catch((error: unknown) => [`axe: ${String(error)}`]);
        await page.screenshot({ path: join(shots, `${name}.png`), fullPage: true });
        appendFileSync(
          log,
          `${JSON.stringify({ who, how, target, landed, ...seen, waiting, objections, thrown: [...thrown] })}\n`,
        );
      }
      await page.unroute("**/api/v1/**");
    }
  });
}
