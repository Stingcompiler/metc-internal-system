/**
 * Review phase 6 (F-063): what each page with a print button gives on A4, which no test had
 * looked at. The page is put in print mode, as the browser does when the employee presses
 * «طباعة», and printed to a PDF on A4 with the margins of styles.css.
 *
 * Not part of `make e2e`: it asserts nothing and writes nothing. One line a page goes to
 * SWEEP_OUT in `print.jsonl`, with the PDF beside it. Over the database the suite left:
 *
 *   SWEEP_OUT=/tmp/print pnpm exec playwright test -c playwright.review.config.ts print --project desktop
 *
 * What is measured: whatever spills past the printable width of A4 (180 mm at 15 mm margins),
 * anything to press or navigate that still shows, the page count, and whether the heading
 * and the amounts are on the paper. A real printer is not here: the paper itself is not seen.
 */
import { appendFileSync, mkdirSync } from "node:fs";
import { join } from "node:path";

import { test } from "@playwright/test";
import type { Page } from "@playwright/test";

import { PEOPLE, signIn } from "../support/app";

const OUT = process.env.SWEEP_OUT ?? "sweep-out";
/** 210 mm less two margins of 15 mm, in CSS pixels at 96 per inch. */
const PRINTABLE_PX = Math.floor((180 / 25.4) * 96);

async function firstLink(page: Page, from: string, pattern: RegExp): Promise<string | null> {
  await page.goto(from);
  await page.waitForLoadState("networkidle").catch(() => undefined);
  const hrefs = await page.evaluate(() =>
    Array.from(document.querySelectorAll("a[href]")).map((a) => a.getAttribute("href") ?? ""),
  );
  return hrefs.find((href) => pattern.test(href)) ?? null;
}

async function onPaper(page: Page, target: string, name: string, log: string): Promise<void> {
  await page.emulateMedia({ media: "screen" });
  await page.goto(target);
  await page.waitForLoadState("networkidle").catch(() => undefined);
  await page.setViewportSize({ width: PRINTABLE_PX, height: 1100 });
  await page.emulateMedia({ media: "print" });
  const seen = await page.evaluate((width) => {
    const visible = (el: Element) => (el as HTMLElement).getClientRects().length > 0;
    const spill = Array.from(document.querySelectorAll("main *"))
      .filter((el) => visible(el) && el.getBoundingClientRect().right > width + 1)
      .map((el) => `${el.tagName.toLowerCase()}${el.className ? `.${String(el.className).split(" ")[0]}` : ""}`)
      .slice(0, 8);
    return {
      landed: location.pathname,
      heading: document.querySelector("h1")?.textContent?.trim() ?? null,
      wide: document.documentElement.scrollWidth - document.documentElement.clientWidth,
      spill,
      pressable: Array.from(document.querySelectorAll("button, nav, input, select"))
        .filter(visible)
        .map((el) => (el.textContent ?? el.getAttribute("aria-label") ?? el.tagName).trim().slice(0, 30)),
      amounts: (document.querySelector("main")?.textContent ?? "").match(/\d[\d,]*(?:\.\d{2})?\s*(?:ج\.س|\$|دولار)/g)?.length ?? 0,
    };
  }, PRINTABLE_PX);
  const file = `${name}.pdf`;
  const pdf = await page.pdf({ path: join(OUT, "print", file), format: "A4", preferCSSPageSize: true });
  const pages = (pdf.toString("latin1").match(/\/Type\s*\/Page[^s]/g) ?? []).length;
  appendFileSync(log, `${JSON.stringify({ target, ...seen, pages, file })}\n`);
}

test("printed pages on A4", async ({ page }) => {
  test.setTimeout(20 * 60_000);
  mkdirSync(join(OUT, "print"), { recursive: true });
  const log = join(OUT, "print.jsonl");

  await signIn(page, PEOPLE.finance);
  const receipt = await firstLink(page, "/receipts", /^\/receipts\/\d+$/);
  const student = await firstLink(page, "/students", /^\/students\/\d+$/);
  const targets: [string, string][] = [["/reports", "reports"]];
  if (receipt) targets.push([receipt, "receipt"]);
  if (student) targets.push([student, "student"]);
  // Every page a report's number opens, each once.
  await page.goto("/reports");
  await page.waitForLoadState("networkidle").catch(() => undefined);
  const behind = await page.evaluate(() =>
    Array.from(new Set(Array.from(document.querySelectorAll("a[href^='/reports/']")).map((a) => a.getAttribute("href") ?? ""))),
  );
  for (const href of behind) {
    targets.push([href, href.replace(/^\//, "").replace(/[/?=&]/g, "_")]);
  }
  for (const [target, name] of targets) {
    await onPaper(page, target, name, log);
  }
});
