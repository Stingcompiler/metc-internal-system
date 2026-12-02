/**
 * One working day at the business department, the acceptance of phase 3: the registrar
 * and the accountant carry the plan's example from two accounts of their own.
 *
 * The box opens once a day and the tests share one database, so they run in order and
 * each builds on the box the first one opened.
 */
import { expect, test } from "@playwright/test";
import type { Browser, BrowserContextOptions, Page } from "@playwright/test";

import { PEOPLE, signIn, signOut, text, violations } from "./support/app";
import { admit } from "./support/students";
import type { Applicant } from "./support/students";

test.describe.configure({ mode: "serial" });

const PROGRAM = "إدارة الأعمال (بكالوريوس)";
const FIRST_TERM = "الفصل الأول 2026-2027";

/** A second person at another desk: their own browser, signed in as themselves. */
async function desk(browser: Browser, person: (typeof PEOPLE)[keyof typeof PEOPLE]) {
  const { baseURL, locale, timezoneId, viewport, userAgent, isMobile, hasTouch } =
    test.info().project.use;
  const options: BrowserContextOptions = {
    baseURL,
    locale,
    timezoneId,
    viewport,
    userAgent,
    isMobile,
    hasTouch,
  };
  const context = await browser.newContext(options);
  const page = await context.newPage();
  await signIn(page, person);
  return page;
}

/** The registrar admits a student to business administration, registers the first term
 *  and issues a permit for all of it; the permit's address is returned. */
async function permitFor(page: Page, who: Applicant): Promise<string> {
  await admit(page, { ...who, program: PROGRAM });
  const enrollment = page.getByRole("region", {
    name: `${text["enrollment.title"]}: إدارة الأعمال`,
  });
  await enrollment.getByRole("link", { name: text["enrollment.register"] }).click();
  await page.getByLabel(text["register.term"], { exact: true }).selectOption({ label: FIRST_TERM });
  await page.getByRole("button", { name: text["register.submit"] }).click();
  await expect(page.getByText(text["register.done"])).toBeVisible();
  await enrollment.getByRole("link", { name: text["enrollment.issuePermit"] }).click();
  await page.getByRole("button", { name: text["issue.submit"] }).click();
  await expect(page.getByText(text["permit.issuedDone"])).toBeVisible();
  return new URL(page.url()).pathname;
}

async function openCollect(page: Page, permit: string) {
  await page.goto(permit);
  await page.getByRole("link", { name: text["permit.collect"] }).click();
  await page
    .getByRole("textbox", { name: new RegExp(text["collect.cash"]) })
    .fill("300000");
}

/** How many receipts the student's name finds: one permit, one receipt. */
async function receiptsOf(page: Page, name: string) {
  await page.goto("/receipts");
  await page.getByRole("searchbox", { name: text["receipts.search"] }).fill(name);
  await page.getByRole("button", { name: text["common.search"] }).click();
  return page.getByRole("list", { name: text["receipts.list"] }).getByRole("link");
}

test("the accountant opens the box with what is counted, and a difference stays with its reason", async ({
  page,
}) => {
  await signIn(page, PEOPLE.accountant);
  await page.goto("/treasury");
  const today = page.getByRole("region", { name: text["cash.box"] });
  // Nothing was ever counted in the synthetic college, so the box opens expecting nothing.
  await expect(today.getByText(text["cash.closedNow"])).toBeVisible();
  expect(await violations(page)).toEqual([]);

  await today.getByRole("link", { name: text["cash.openBox"] }).click();
  const pounds = page.getByRole("group", { name: "ج.س" });
  const dollars = page.getByRole("group", { name: "دولار" });
  await expect(pounds).toContainText(`${text["cash.expected"]}: ٠ ج.س`);
  await pounds.getByRole("textbox", { name: new RegExp(text["cash.counted"]) }).fill("2500");
  await dollars.getByRole("textbox", { name: new RegExp(text["cash.counted"]) }).fill("0");
  await expect(pounds).toContainText(`${text["cash.difference"]}: ٢٬٥٠٠ ج.س`);

  // A difference is not sent without its reason.
  await page.getByRole("button", { name: text["cash.openBox"] }).click();
  await expect(pounds.getByText(text["cash.explainRequired"])).toBeVisible();
  expect(await violations(page)).toEqual([]);
  await pounds.getByLabel(text["cash.explanation"]).fill("فكّة أودعها المدير المالي");
  await page.getByRole("button", { name: text["cash.openBox"] }).click();

  await expect(page.getByText(text["cash.openedDone"])).toBeVisible();
  const held = page.getByRole("region", { name: "ج.س" });
  await expect(held).toContainText("فكّة أودعها المدير المالي");
  await expect(held).toContainText(`${text["cash.expectedNow"]}٢٬٥٠٠ ج.س`);
  await expect(page.getByText(text["cash.noMovements"])).toBeVisible();
  expect(await violations(page)).toEqual([]);

  // Held by the server: the box is open today, and a second opening is not offered.
  await page.goto("/treasury");
  await expect(today.getByText(text["cash.open"], { exact: true })).toBeVisible();
  await expect(today.getByRole("link", { name: text["cash.openBox"] })).toHaveCount(0);
});

test("the registrar issues a permit and the accountant collects it: the receipt shows what remains", async ({
  page,
  browser,
}) => {
  await signIn(page, PEOPLE.registrarBa);
  const permit = await permitFor(page, {
    nameAr: "هبة عثمان الحسن",
    nameEn: "Hiba Osman Alhassan",
    idNo: "P0200001",
    certificate: "شهادة سودانية (ج.س)",
  });
  // The plan's tariff: 500,000 a year and 100,000 to register, half of each a term.
  const lines = page.getByRole("region", { name: text["permit.lines"] }).getByRole("listitem");
  await expect(page.getByRole("region", { name: text["permit.details"] })).toContainText(
    "٣٠٠٬٠٠٠ ج.س",
  );
  await expect(lines).toHaveCount(2);
  await expect(lines.nth(0)).toContainText("٥٠٬٠٠٠ ج.س");
  await expect(lines.nth(1)).toContainText("٢٥٠٬٠٠٠ ج.س");
  // Collecting is not the registry's.
  await expect(page.getByRole("link", { name: text["permit.collect"] })).toHaveCount(0);

  const counter = await desk(browser, PEOPLE.accountant);
  await counter.goto(permit);
  await counter.getByRole("link", { name: text["permit.collect"] }).click();
  const cash = counter.getByRole("textbox", { name: new RegExp(text["collect.cash"]) });
  await cash.fill("250000");
  await counter.getByRole("button", { name: text["collect.submit"] }).click();
  await expect(counter.getByText(text["collect.wholeOnly"])).toBeVisible();
  expect(await violations(counter)).toEqual([]);
  await cash.fill("٣٠٠٬٠٠٠");
  await counter.getByRole("button", { name: text["collect.submit"] }).click();

  await expect(counter.getByText(text["receipt.collectedDone"])).toBeVisible();
  const details = counter.getByRole("region", { name: text["receipt.details"] });
  await expect(details).toContainText("٣٠٠٬٠٠٠ ج.س");
  await expect(details).toContainText(PEOPLE.accountant.name);
  const paid = counter.getByRole("region", { name: text["receipt.allocations"] });
  await expect(paid.getByRole("listitem")).toHaveCount(2);
  // The first term is paid; the second, raised with it, is still owed.
  await expect(paid).toContainText(`${text["receipt.remainingNow"]}: ٣٠٠٬٠٠٠ ج.س`);
  expect(await violations(counter)).toEqual([]);

  // The cash is in today's box: what was counted at opening and the receipt.
  await details.locator('a[href^="/treasury/sessions/"]').click();
  const pounds = counter.getByRole("region", { name: "ج.س" });
  await expect(pounds).toContainText(`${text["cash.in"]}٣٠٠٬٠٠٠ ج.س`);
  await expect(pounds).toContainText(`${text["cash.expectedNow"]}٣٠٢٬٥٠٠ ج.س`);
  await expect(counter.getByRole("list", { name: text["cash.ledger"] })).toContainText(
    PEOPLE.accountant.name,
  );

  // The registrar sees the permit collected and the term paid, from the registry's side.
  await page.reload();
  await expect(page.getByText(text["permit.collected"], { exact: true })).toBeVisible();
  await page
    .getByRole("region", { name: text["permit.details"] })
    .getByRole("link", { name: "هبة عثمان الحسن" })
    .click();
  const first = page.getByRole("region", { name: FIRST_TERM });
  await expect(first.getByText(text["payment.fully_registered"])).toBeVisible();
  await counter.context().close();
});

test("two collectors confirm the same permit at once, and one receipt is posted", async ({
  page,
  browser,
}) => {
  await signIn(page, PEOPLE.registrarBa);
  const permit = await permitFor(page, {
    nameAr: "نزار صلاح الدين",
    nameEn: "Nizar Salah Aldeen",
    idNo: "P0200002",
    certificate: "شهادة سودانية (ج.س)",
  });

  const accountant = await desk(browser, PEOPLE.accountant);
  const manager = await desk(browser, PEOPLE.finance);
  await openCollect(accountant, permit);
  await openCollect(manager, permit);
  await Promise.all(
    [accountant, manager].map((desk) =>
      desk.getByRole("button", { name: text["collect.submit"] }).click(),
    ),
  );

  // One of them posts the receipt; the other is told so and led to it.
  const posted = (desk: Page) => desk.getByText(text["receipt.collectedDone"]);
  const refused = (desk: Page) => desk.getByRole("link", { name: text["collect.openReceipt"] });
  await expect(posted(accountant).or(refused(accountant))).toBeVisible();
  await expect(posted(manager).or(refused(manager))).toBeVisible();
  const accountantPosted = await posted(accountant).count();
  const managerPosted = await posted(manager).count();
  expect(accountantPosted + managerPosted).toBe(1);
  const lost = accountantPosted === 1 ? manager : accountant;
  await refused(lost).click();
  await expect(lost.getByRole("heading", { level: 1, name: /^إيصال \d+$/ })).toBeVisible();

  await expect(await receiptsOf(accountant, "نزار صلاح الدين")).toHaveCount(1);
  await accountant.context().close();
  await manager.context().close();
});

test("an answer lost on the way back is checked, and the receipt is not posted twice", async ({
  page,
  browser,
}) => {
  await signIn(page, PEOPLE.registrarBa);
  const permit = await permitFor(page, {
    nameAr: "رنا عبد الرحيم",
    nameEn: "Rana Abdelrahim",
    idNo: "P0200003",
    certificate: "شهادة سودانية (ج.س)",
  });

  const counter = await desk(browser, PEOPLE.accountant);
  // The first collection reaches the server and posts; its answer never comes back.
  let dropped = false;
  await counter.route("**/payments/receipts/", async (route) => {
    if (route.request().method() === "POST" && !dropped) {
      dropped = true;
      await route.fetch();
      await route.abort("connectionreset");
      return;
    }
    await route.continue();
  });
  await openCollect(counter, permit);
  await counter.getByRole("button", { name: text["collect.submit"] }).click();

  await expect(counter.getByText(text["attempt.lost"])).toBeVisible();
  await expect(counter.getByRole("button", { name: text["collect.submit"] })).toHaveCount(0);
  expect(await violations(counter)).toEqual([]);
  await counter.getByRole("button", { name: text["attempt.check"] }).click();

  // The server answers with the receipt the first one posted.
  await expect(counter.getByText(text["receipt.collectedDone"])).toBeVisible();
  expect(dropped).toBe(true);
  await expect(await receiptsOf(counter, "رنا عبد الرحيم")).toHaveCount(1);
  await counter.context().close();

  // Nothing else changed for the registry: the permit is collected once.
  await page.goto(permit);
  await expect(page.getByText(text["permit.collected"], { exact: true })).toBeVisible();
  await signOut(page);
});
