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
  await expect(pounds).toContainText(`${text["cash.expected"]}: 0 ج.س`);
  await pounds.getByRole("textbox", { name: new RegExp(text["cash.counted"]) }).fill("2500");
  await dollars.getByRole("textbox", { name: new RegExp(text["cash.counted"]) }).fill("0");
  await expect(pounds).toContainText(`${text["cash.difference"]}: 2,500 ج.س`);

  // A difference is not sent without its reason.
  await page.getByRole("button", { name: text["cash.openBox"] }).click();
  await expect(pounds.getByText(text["cash.explainRequired"])).toBeVisible();
  expect(await violations(page)).toEqual([]);
  await pounds.getByLabel(text["cash.explanation"]).fill("فكّة أودعها المدير المالي");
  await page.getByRole("button", { name: text["cash.openBox"] }).click();

  await expect(page.getByText(text["cash.openedDone"])).toBeVisible();
  const held = page.getByRole("region", { name: "ج.س" });
  await expect(held).toContainText("فكّة أودعها المدير المالي");
  await expect(held).toContainText(`${text["cash.expectedNow"]}2,500 ج.س`);
  await expect(page.getByText(text["cash.noMovements"])).toBeVisible();
  expect(await violations(page)).toEqual([]);

  // Held by the server: the box is open today, and a second opening is not offered.
  await page.goto("/treasury");
  await expect(today.getByText(text["cash.open"], { exact: true })).toBeVisible();
  await expect(today.getByRole("link", { name: text["cash.openBox"] })).toHaveCount(0);

  // Finance's cash count holds the day among those that differed, the difference with its reason.
  await page.goto("/reports");
  const count = page.getByRole("region", { name: text["reports.cashCounts"] });
  await count.getByLabel(text["reports.differencesOnly"]).check();
  await expect(count.getByLabel(text["reports.filters"])).toContainText(text["reports.differencesOnly"]);
  const days = count.getByRole("table", { name: text["reports.cashCounts"] });
  await expect(days.getByRole("row")).toHaveCount(2);
  const counted = days.getByRole("row").nth(1);
  await expect(counted).toContainText(`${text["cash.difference"]}: 2,500 ج.س · فكّة أودعها المدير المالي`);
  await expect(counted).toContainText(text["reports.stillOpen"]);
  expect(await violations(page)).toEqual([]);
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
    "300,000 ج.س",
  );
  await expect(lines).toHaveCount(2);
  await expect(lines.nth(0)).toContainText("50,000 ج.س");
  await expect(lines.nth(1)).toContainText("250,000 ج.س");
  // Collecting is not the registry's.
  await expect(page.getByRole("link", { name: text["permit.collect"] })).toHaveCount(0);

  const counter = await desk(browser, PEOPLE.accountant);
  await counter.goto(permit);
  await counter.getByRole("link", { name: text["permit.collect"] }).click();
  const cash = counter.getByRole("textbox", { name: new RegExp(text["collect.cash"]) });
  await cash.fill("250000");
  await counter.getByRole("button", { name: text["collect.submit"] }).click();
  await expect(counter.getByText(text["collect.short"])).toBeVisible();
  expect(await violations(counter)).toEqual([]);
  await cash.fill("٣٠٠٬٠٠٠");
  await counter.getByRole("button", { name: text["collect.submit"] }).click();

  await expect(counter.getByText(text["receipt.collectedDone"])).toBeVisible();
  const details = counter.getByRole("region", { name: text["receipt.details"] });
  await expect(details).toContainText("300,000 ج.س");
  await expect(details).toContainText(PEOPLE.accountant.name);
  const paid = counter.getByRole("region", { name: text["receipt.allocations"] });
  await expect(paid.getByRole("listitem")).toHaveCount(2);
  // The first term is paid; the second, raised with it, is still owed.
  await expect(paid).toContainText(`${text["receipt.remainingNow"]}: 300,000 ج.س`);
  expect(await violations(counter)).toEqual([]);

  // The cash is in today's box: what was counted at opening and the receipt.
  await details.locator('a[href^="/treasury/sessions/"]').click();
  const pounds = counter.getByRole("region", { name: "ج.س" });
  await expect(pounds).toContainText(`${text["cash.in"]}300,000 ج.س`);
  await expect(pounds).toContainText(`${text["cash.expectedNow"]}302,500 ج.س`);
  await expect(counter.getByRole("list", { name: text["cash.ledger"] })).toContainText(
    PEOPLE.accountant.name,
  );

  // The day's collection counts it under the accountant, and opens the receipt behind it.
  await counter.goto("/reports");
  const collection = counter.getByRole("region", { name: text["reports.collection"], exact: true });
  await expect(collection.getByLabel(text["reports.filters"])).toBeVisible();
  const byCollector = collection.getByRole("table", { name: text["reports.byCollector"] });
  await expect(byCollector).toContainText(PEOPLE.accountant.name);
  await expect(
    collection.getByRole("table", { name: text["reports.byMethod"] }),
  ).toContainText(text["reports.cash"]);
  expect(await violations(counter)).toEqual([]);
  await byCollector.getByRole("link", { name: new RegExp(`^${PEOPLE.accountant.name}: `) }).click();
  await expect(
    counter.getByRole("heading", { level: 1, name: text["reports.collectedBehind"] }),
  ).toBeVisible();
  const receiptRow = counter.getByRole("row", { name: /هبة عثمان الحسن/ });
  await expect(receiptRow).toContainText("300,000 ج.س");
  await expect(receiptRow).toContainText(PEOPLE.accountant.name);
  expect(await violations(counter)).toEqual([]);

  // The receipts report of a period: today's by default, then the week that holds today.
  await counter.goto("/reports");
  await counter
    .getByRole("navigation", { name: text["reports.separate"] })
    .getByRole("link", { name: text["receiptsReport.title"] })
    .click();
  await expect(
    counter.getByRole("heading", { level: 1, name: text["receiptsReport.title"] }),
  ).toBeVisible();
  const listed = counter.getByRole("table", { name: text["receiptsReport.list"] });
  const collectedRow = listed.getByRole("row", { name: /هبة عثمان الحسن/ });
  await expect(collectedRow).toContainText("300,000 ج.س");
  await expect(collectedRow).toContainText(PEOPLE.accountant.name);
  await expect(counter.getByRole("table", { name: text["receiptsReport.totals"] })).toContainText(
    "300,000 ج.س",
  );
  expect(await violations(counter)).toEqual([]);
  await counter.getByRole("combobox", { name: text["period.label"] }).selectOption("week");
  await expect(counter.getByRole("button", { name: text["period.before.week"] })).toBeVisible();
  await expect(collectedRow).toBeVisible();
  // The week before it holds no receipt, and coming back to this one does.
  await counter.getByRole("button", { name: text["period.before.week"] }).click();
  await expect(counter.getByText(text["receiptsReport.none"])).toBeVisible();
  await expect(listed).toHaveCount(0);
  await counter.getByRole("button", { name: text["period.after.week"] }).click();
  await expect(collectedRow).toBeVisible();
  // Narrowed to transfers, the cash receipt is not in it.
  await counter.getByRole("combobox", { name: text["reports.method"] }).selectOption("bank");
  await expect(counter.getByText(text["receiptsReport.methodNote"])).toBeVisible();
  await expect(collectedRow).toHaveCount(0);

  // Compared by year and department, the business department's year opens its receipts.
  await counter.goto("/reports");
  const comparison = counter.getByRole("region", { name: text["reports.comparison"] });
  await expect(
    comparison.getByRole("figure", { name: `${text["reports.comparisonInBase"]} ج.س` }),
  ).toContainText("2026-2027");
  expect(await violations(counter)).toEqual([]);
  await comparison
    .getByRole("table", { name: `${text["reports.comparisonIn"]} ج.س` })
    .getByRole("link", { name: /^إدارة الأعمال · 2026-2027: / })
    .click();
  await expect(
    counter.getByRole("heading", { level: 1, name: text["reports.collectedBehind"] }),
  ).toBeVisible();
  await expect(counter.getByLabel(text["reports.filters"])).toHaveText(
    `${text["reports.year"]}: 2026-2027`,
  );
  await expect(counter.getByRole("row", { name: /هبة عثمان الحسن/ })).toContainText("300,000 ج.س");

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

test("an answer lost before the tab is reloaded is still checked on this device, and posts once", async ({
  page,
  browser,
}) => {
  await signIn(page, PEOPLE.registrarBa);
  const permit = await permitFor(page, {
    nameAr: "سارة الطيب حمد",
    nameEn: "Sara Altayeb Hamad",
    idNo: "P0200007",
    certificate: "شهادة سودانية (ج.س)",
  });

  const counter = await desk(browser, PEOPLE.accountant);
  // The collection reaches the server and posts, and the tab is reloaded before its answer.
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
  await counter.reload();

  // Nothing the page held in memory is left; what was sent is read from this device.
  await expect(counter.getByText(text["attempt.lostEarlier"])).toBeVisible();
  await expect(counter.getByRole("list", { name: text["attempt.sent"] })).toContainText(
    text["collect.by.cash"],
  );
  await expect(counter.getByRole("button", { name: text["collect.submit"] })).toHaveCount(0);
  expect(await violations(counter)).toEqual([]);
  await counter.getByRole("button", { name: text["attempt.check"] }).click();

  await expect(counter.getByText(text["receipt.collectedDone"])).toBeVisible();
  expect(dropped).toBe(true);
  await expect(await receiptsOf(counter, "سارة الطيب حمد")).toHaveCount(1);

  // Checked, the attempt is gone: the permit's page says it is collected.
  await counter.goto(`${permit}/collect`);
  await expect(counter.getByText(text["collect.not.collected"])).toBeVisible();
  await counter.context().close();
  await signOut(page);
});

test("a transfer pays a permit into its account, the rest is credit, and its reference is taken once", async ({
  page,
  browser,
}) => {
  // The finance manager adds the account the transfer comes into, empty.
  const manager = await desk(browser, PEOPLE.finance);
  const number = `E2E${Date.now()}`;
  await manager.goto("/treasury/banks/new");
  await manager.getByRole("textbox", { name: text["banks.bankName"] }).fill("بنك تجريبي");
  await manager.getByRole("textbox", { name: new RegExp(`^${text["banks.accountName"]}`) }).fill(
    "حساب رسوم الطلاب",
  );
  await manager.getByRole("textbox", { name: new RegExp(`^${text["banks.number"]}`) }).fill(number);
  await manager
    .getByRole("textbox", { name: new RegExp(`^${text["banks.openingBalance"]}`) })
    .fill("0");
  await manager.getByRole("button", { name: text["banks.add"] }).click();
  await expect(manager.getByText(text["banks.added"])).toBeVisible();
  await manager.context().close();

  await signIn(page, PEOPLE.registrarBa);
  const first = await permitFor(page, {
    nameAr: "هالة عبد المنعم",
    nameEn: "Hala Abdelmoneim",
    idNo: "P0200004",
    certificate: "شهادة سودانية (ج.س)",
  });
  const second = await permitFor(page, {
    nameAr: "معتز عبد المنعم",
    nameEn: "Moataz Abdelmoneim",
    idNo: "P0200005",
    certificate: "شهادة سودانية (ج.س)",
  });

  const counter = await desk(browser, PEOPLE.accountant);
  async function byTransfer(permit: string, amount: string) {
    await counter.goto(permit);
    await counter.getByRole("link", { name: text["permit.collect"] }).click();
    await counter.getByRole("radio", { name: text["collect.by.bank"] }).check();
    await counter
      .getByRole("combobox", { name: text["collect.account"] })
      .selectOption({ label: `بنك تجريبي · حساب رسوم الطلاب · ${number}` });
    await counter
      .getByRole("textbox", { name: new RegExp(text["collect.transfer"]) })
      .fill(amount);
    await counter.getByRole("textbox", { name: text["collect.reference"] }).fill("ft-e2e-0001");
  }

  // The student sent 350,000 for a permit of 300,000: 50,000 stays as credit.
  await byTransfer(first, "350000");
  await expect(counter.getByRole("status")).toContainText("50,000 ج.س");
  expect(await violations(counter)).toEqual([]);
  await counter.getByRole("button", { name: text["collect.submit"] }).click();
  await expect(counter.getByText(text["receipt.collectedDone"])).toBeVisible();
  const parts = counter.getByRole("region", { name: text["receipt.parts"] });
  await expect(parts).toContainText(`${text["receipt.reference"]} FT-E2E-0001`);
  await expect(parts).toContainText(`${text["receipt.credited"]}: 50,000 ج.س`);
  const taken = new URL(counter.url()).pathname;

  // The same transfer brought for another student is refused, and leads to its receipt.
  await byTransfer(second, "300000");
  await counter.getByRole("button", { name: text["collect.submit"] }).click();
  await counter.getByRole("link", { name: text["collect.openReceipt"] }).click();
  await expect(counter).toHaveURL(taken);

  // The credit is the college's debt to the student, in the report of balances held.
  await counter.goto("/reports");
  const credits = counter.getByRole("region", { name: text["reports.credits"] });
  await credits.getByRole("link", { name: /^نشط · ج\.س: / }).click();
  await expect(
    counter.getByRole("heading", { level: 1, name: text["reports.creditsBehind"] }),
  ).toBeVisible();
  const holder = counter.getByRole("row").filter({ hasText: "هالة عبد المنعم" });
  await expect(holder).toContainText("50,000 ج.س");
  expect(await violations(counter)).toEqual([]);

  // The student whose transfer was refused still owes the term, among the active debtors.
  await counter.goto("/reports");
  const arrears = counter.getByRole("region", { name: text["reports.arrears"] });
  await arrears.getByLabel(text["reports.standing"]).selectOption("active");
  await expect(arrears.getByLabel(text["reports.filters"])).toContainText(
    `${text["reports.standing"]}: ${text["reports.activeStanding"]}`,
  );
  await arrears.getByRole("link", { name: new RegExp(`^${text["reports.total"]} · ج\\.س: `) }).click();
  await expect(
    counter.getByRole("heading", { level: 1, name: text["reports.arrearsBehind"] }),
  ).toBeVisible();
  const debtor = counter.getByRole("row").filter({ hasText: "معتز عبد المنعم" });
  await expect(debtor).toContainText("300,000 ج.س");
  expect(await violations(counter)).toEqual([]);
  await counter.context().close();
  await signOut(page);
});

test("dollars pay a permit in pounds at the approved rate, and the rest goes back in pounds", async ({
  page,
  browser,
}) => {
  // The finance manager approves the dollar at 2,500 pounds.
  const manager = await desk(browser, PEOPLE.finance);
  await manager.goto("/treasury/rates");
  await manager
    .getByRole("textbox", { name: new RegExp(text["rates.newRateFor"]) })
    .fill("2500");
  await manager.getByRole("button", { name: text["rates.set"] }).click();
  const dialog = manager.getByRole("dialog");
  await dialog.getByRole("button", { name: text["rates.set"] }).click();
  await expect(dialog).toBeHidden();
  await manager.context().close();

  await signIn(page, PEOPLE.registrarBa);
  const permit = await permitFor(page, {
    nameAr: "سامية عبد الرحيم",
    nameEn: "Samia Abdelrahim",
    idNo: "P0200006",
    certificate: "شهادة سودانية (ج.س)",
  });

  const counter = await desk(browser, PEOPLE.accountant);
  await counter.goto(permit);
  await counter.getByRole("link", { name: text["permit.collect"] }).click();
  await counter.getByRole("textbox", { name: new RegExp(text["collect.cashOther"]) }).fill("121");
  // The permit's 300,000 pounds are 120 dollars: the 121st goes back as 2,500 pounds.
  await expect(counter.getByRole("note", { name: text["collect.rate"] })).toContainText(
    "120 دولار",
  );
  await expect(counter.getByRole("status")).toContainText(
    `${text["collect.change"]}: 2,500 ج.س`,
  );
  expect(await violations(counter)).toEqual([]);
  await counter.getByRole("button", { name: text["collect.submit"] }).click();
  await expect(counter.getByText(text["receipt.collectedDone"])).toBeVisible();
  const parts = counter.getByRole("region", { name: text["receipt.parts"] });
  await expect(parts).toContainText("121 دولار");
  await expect(parts).toContainText(`${text["receipt.change"]}: 2,500 ج.س`);
  await counter.context().close();
  await signOut(page);
});

test("a paper receipt naming no one is held, and finance's report of what is not settled holds it", async ({
  page,
}) => {
  // Its cash is in the box, held until the student is known; the report gives its age and
  // who posted it.
  await signIn(page, PEOPLE.accountant);
  await page.goto("/receipts/paper/new");
  await page.getByRole("textbox", { name: new RegExp(`^${text["paper.number"]}`) }).fill("PH-0001");
  await page.getByRole("textbox", { name: new RegExp(`^${text["paper.amount"]}`) }).fill("5000");
  await page.getByRole("textbox", { name: text["paper.writtenName"] }).fill("دافع لا يعرفه النظام");
  await page.getByRole("button", { name: text["paper.send"] }).click();
  await expect(page.getByRole("heading", { level: 1 })).toContainText("PH-0001");
  await page.goto("/reports");
  const unsettled = page.getByRole("region", { name: text["reports.unsettled"] });
  const totals = unsettled.getByRole("table", { name: text["reports.unsettledTotals"] });
  await expect(totals.getByRole("row")).toHaveCount(2);
  await expect(totals.getByRole("row").nth(1)).toContainText(`${text["paper.held"]}ج.س15,000 ج.س`);
  const paper = unsettled.getByRole("table", { name: text["reports.unsettled"] }).getByRole("row").nth(1);
  await expect(paper).toContainText("PH-0001");
  await expect(paper).toContainText("دافع لا يعرفه النظام");
  await expect(paper).toContainText(text["paper.reasonStudentUnknown"]);
  await expect(paper).toContainText(PEOPLE.accountant.name);
  expect(await violations(page)).toEqual([]);
  await signOut(page);
});

test("credit a paper brought is held until the finance manager releases it, and the replacement takes it once", async ({
  page,
  browser,
}) => {
  // The review of 2026-12-29, finding 02: a permit issued while the paper's money was still
  // under review asked for less than was due, as if finance had already decided.
  test.setTimeout(120_000);
  await signIn(page, PEOPLE.registrarBa);
  await admit(page, {
    nameAr: "ريم الطيب حامد",
    nameEn: "Reem Altayeb Hamid",
    idNo: "P0200021",
    certificate: "شهادة سودانية (ج.س)",
    program: PROGRAM,
  });
  const enrollment = page.getByRole("region", {
    name: `${text["enrollment.title"]}: إدارة الأعمال`,
  });
  await enrollment.getByRole("link", { name: text["enrollment.register"] }).click();
  await page.getByLabel(text["register.term"], { exact: true }).selectOption({ label: FIRST_TERM });
  await page.getByRole("button", { name: text["register.submit"] }).click();
  await expect(page.getByText(text["register.done"])).toBeVisible();
  const file = new URL(page.url()).pathname;
  const written = await page.getByText(new RegExp(`${text["student.systemNo"]}: `)).first().textContent();
  const systemNo = /[A-Z]+-\d+/.exec(written ?? "")?.[0] ?? "";
  expect(systemNo).not.toBe("");

  // The paper names the student and no permit: its cash is in the box, and its amount is
  // the student's credit, held.
  const counter = await desk(browser, PEOPLE.accountant);
  await counter.goto("/receipts/paper/new");
  await counter.getByRole("textbox", { name: new RegExp(`^${text["paper.number"]}`) }).fill("PC-0001");
  await counter.getByRole("textbox", { name: new RegExp(`^${text["paper.amount"]}`) }).fill("100000");
  await counter.getByRole("textbox", { name: text["paper.writtenStudentNo"] }).fill(systemNo);
  await counter.getByRole("button", { name: text["paper.send"] }).click();
  await expect(counter.getByText(text["paper.postedCredited"])).toBeVisible();
  const held = counter.getByRole("region", { name: text["paper.review"] });
  await expect(held).toContainText(text["paper.reviewPending"]);
  // Deciding it is not the collector's.
  await expect(held.getByRole("button")).toHaveCount(0);
  expect(await violations(counter)).toEqual([]);
  await counter.context().close();

  // Before the decision the permit asks for all that is due, and the file says why.
  await page.goto(file);
  await expect(enrollment).toContainText(text["statement.creditHeld"]);
  await enrollment.getByRole("link", { name: text["enrollment.issuePermit"] }).click();
  await page.getByRole("button", { name: text["issue.submit"] }).click();
  await expect(page.getByText(text["permit.issuedDone"])).toBeVisible();
  const details = page.getByRole("region", { name: text["permit.details"] });
  await expect(details).toContainText("300,000 ج.س");
  const original = page.url();

  // The finance manager reaches it from their tasks and releases it, with a reason.
  const finance = await desk(browser, PEOPLE.finance);
  await finance.getByRole("link", { name: text["task.paperCredit"] }).click();
  await finance.getByRole("link", { name: /PC-0001/ }).click();
  const review = finance.getByRole("region", { name: text["paper.review"] });
  await review.getByRole("button", { name: text["paper.release"] }).click();
  const decision = finance.getByRole("dialog");
  await expect(decision).toContainText(text["paper.releaseBody"]);
  await decision.getByLabel(text["paper.decisionNote"]).fill("طابقت كعب الدفتر والطالب");
  expect(await violations(finance)).toEqual([]);
  await decision.getByRole("button", { name: text["paper.release"] }).click();
  await expect(review).toContainText(text["paper.reviewReleased"]);
  await expect(review).toContainText("طابقت كعب الدفتر والطالب");
  await expect(review.getByRole("button")).toHaveCount(0);
  expect(await violations(finance)).toEqual([]);
  await finance.context().close();

  // Released, the credit is taken once by the replacement, and the first permit is kept.
  await page.reload();
  await page.getByRole("button", { name: text["permit.replace"] }).click();
  const dialog = page.getByRole("dialog");
  await dialog.getByLabel(text["permit.replaceReason"]).fill("أجازت المالية رصيد الطالب");
  await dialog.getByRole("button", { name: text["permit.replace"] }).click();
  await expect(page.getByText(text["permit.replacedDone"])).toBeVisible();
  await expect(page).not.toHaveURL(original);
  await expect(details).toContainText("200,000 ج.س");
  await page.goto(original);
  await expect(page.getByText(text["permit.replaced"], { exact: true })).toBeVisible();
  await expect(details).toContainText("300,000 ج.س");
  await signOut(page);
});
