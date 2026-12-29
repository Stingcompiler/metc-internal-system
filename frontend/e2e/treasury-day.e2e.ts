/**
 * Phase 5's acceptance in the browser: finance matches the start and end of a trial day
 * in each currency against its receipts and transfers, and a paper receipt is posted
 * without its cash taken twice.
 *
 * The box opens once a day and the tests share one database: the day's box is the one
 * the collection day opened, or, run on its own, one this file opens with nothing in it.
 * What it held then is read here, not assumed. Its last
 * tests close the box, so it runs after every other test that uses it. Before closing it
 * hands out the first paper book, after which a paper comes only from a book, so no file
 * after this one posts a paper.
 *
 * | Step | Pounds | Dollars |
 * |---|---|---|
 * | a permit collected in cash | +300,000 receipt | |
 * | a permit paid in dollars at 2,500 | | +120 receipt |
 * | a paper receipt for a third permit, entered twice | +300,000 receipt, once | |
 * | a deposit into the bank | −200,000 deposit | |
 * | two leaves of the paper book handed out, naming no one | +10,000 paper, held | |
 *
 * The box opened again is then closed with 5,000 pounds over, explained as cash of the
 * paper book, and the leaf found afterwards is posted against that count: no cash comes
 * in again. The file leaves the box open, as it found it.
 *
 * Finance's reconciliation report then holds the new account and the deposit, which no
 * statement of the bank has matched yet.
 */
import { expect, test } from "@playwright/test";
import type { Browser, BrowserContextOptions, Locator, Page } from "@playwright/test";

import { daySession, dollarAt2500, PEOPLE, signIn, signOut, text, violations, visit } from "./support/app";
import { admit } from "./support/students";
import type { Applicant } from "./support/students";

test.describe.configure({ mode: "serial", timeout: 90_000 });

const PROGRAM = "إدارة الأعمال (بكالوريوس)";
const FIRST_TERM = "الفصل الأول 2026-2027";
const BANK = "بنك القبول";
const ACCOUNT = "حساب إيداع اليوم التجريبي";
const PAPER = `PB-${Date.now() % 1_000_000}`;

interface Flow {
  documents: number;
  total: number;
}
interface Figures {
  opening: number;
  in: number;
  out: number;
  expected: number;
  flows: Map<string, Flow>;
}

/** What the day's box held when this file began, in each currency, and where it is. */
let session = "";
const start: Partial<Record<"SDG" | "USD", Figures>> = {};
/** What the box was counted at when it closed, in each currency. */
const closedWith: Partial<Record<"SDG" | "USD", number>> = {};
/** The permit the paper receipt names, by its number. */
let paperPermit = "";
let paperPermitNumber = "";

/**
 * The first number as the screens write it, read back: Western digits with "," for
 * thousands, and Arabic-Indic digits and separators folded too, should a screen still
 * write them.
 */
function read(shown: string): number {
  const latin = shown
    .replace(/[\u0660-\u0669]/g, (digit) => String(digit.charCodeAt(0) - 0x0660))
    .replace(/[\u066c,]/g, "")
    .replace(/\u066b/g, ".");
  const found = /\d+(\.\d+)?/.exec(latin);
  if (!found) {
    throw new Error(`no number in «${shown}»`);
  }
  return Number(found[0]);
}

function value(card: Locator, label: string): Locator {
  return card
    .locator("dt", { hasText: new RegExp(`^${label}$`) })
    .locator("xpath=following-sibling::dd[1]");
}

/** A fact's amount: its first line, before any difference written under it. */
async function fact(card: Locator, label: string): Promise<number> {
  const [first = ""] = (await value(card, label).innerText()).split("\n");
  return read(first);
}

/** The kinds of document that bring cash into the box; every other kind takes it out. */
function bringsIn(name: string): boolean {
  return (
    name === text["cash.flowReceipts"] ||
    name === text["cash.flowPaper"] ||
    name === text["cash.flowWithdrawals"] ||
    name.endsWith(text["cash.in"])
  );
}

function sum(figures: Figures, inward: boolean): number {
  return [...figures.flows.entries()]
    .filter(([name]) => bringsIn(name) === inward)
    .reduce((total, [, row]) => total + row.total, 0);
}

/** A card adds up: what came in and went out are its documents, and what is expected is
 *  what was counted at opening, plus what came in, less what went out. */
function addsUp(figures: Figures | undefined) {
  expect(figures).toBeDefined();
  if (!figures) {
    return;
  }
  expect(figures.in).toBe(sum(figures, true));
  expect(figures.out).toBe(sum(figures, false));
  expect(figures.expected).toBe(figures.opening + figures.in - figures.out);
}

/** One currency's card on the session page: its figures and what moved by kind. */
async function figures(page: Page, currency: "SDG" | "USD"): Promise<Figures> {
  const card = page.getByRole("region", { name: text[`currency.${currency}`] });
  // The list is read as it stands, so the page must have arrived first.
  await expect(card).toBeVisible();
  const flows = new Map<string, Flow>();
  const rows = card.getByRole("list", { name: text["cash.flows"] }).getByRole("listitem");
  for (const row of await rows.all()) {
    const [name = "", count = "", total = ""] = (await row.innerText()).split("\n").map((part) => part.trim());
    flows.set(name, { documents: read(count), total: read(total) });
  }
  return {
    opening: await fact(card, text["cash.openingCounted"]),
    in: await fact(card, text["cash.in"]),
    out: await fact(card, text["cash.out"]),
    expected: await fact(card, text["cash.expectedNow"]),
    flows,
  };
}

function flow(figures: Figures | undefined, name: string): Flow {
  return figures?.flows.get(name) ?? { documents: 0, total: 0 };
}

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

/** The registrar admits a student, registers the first term and issues a permit for all of
 *  it: 300,000 pounds. The permit's address is returned. */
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

async function collect(counter: Page, permit: string, field: string, amount: string) {
  await counter.goto(permit);
  await counter.getByRole("link", { name: text["permit.collect"] }).click();
  await counter.getByRole("textbox", { name: new RegExp(field) }).fill(amount);
  await counter.getByRole("button", { name: text["collect.submit"] }).click();
  await expect(counter.getByText(text["receipt.collectedDone"])).toBeVisible();
}

async function postPaper(page: Page, number: string) {
  await page.goto("/receipts/paper/new");
  await page.getByRole("textbox", { name: new RegExp(`^${text["paper.number"]}`) }).fill(number);
  await page.getByRole("textbox", { name: new RegExp(`^${text["paper.amount"]}`) }).fill("300000");
  await page.getByRole("textbox", { name: text["paper.writtenPermit"] }).fill(paperPermitNumber);
  await page.getByRole("textbox", { name: text["paper.writtenName"] }).fill("رنا الصادق");
  await page.getByRole("button", { name: text["paper.send"] }).click();
}

test("finance reads what the day's box holds in each currency before the day's work", async ({
  page,
}) => {
  await signIn(page, PEOPLE.finance);
  await daySession(page);
  session = new URL(page.url()).pathname;
  start.SDG = await figures(page, "SDG");
  start.USD = await figures(page, "USD");
  // Each card adds up before anything is done here.
  addsUp(start.SDG);
  addsUp(start.USD);

  // The dollar stands at 2,500 pounds for the payment in dollars below: as the collection
  // day approved it, or approved here when this file runs on its own.
  await dollarAt2500(page);

  // The account the day's cash is deposited into, empty.
  await page.goto("/treasury/banks/new");
  await page.getByRole("textbox", { name: text["banks.bankName"] }).fill(BANK);
  await page.getByRole("textbox", { name: new RegExp(`^${text["banks.accountName"]}`) }).fill(ACCOUNT);
  await page
    .getByRole("textbox", { name: new RegExp(`^${text["banks.number"]}`) })
    .fill(`D${Date.now()}`);
  await page.getByRole("textbox", { name: new RegExp(`^${text["banks.openingBalance"]}`) }).fill("0");
  await page.getByRole("button", { name: text["banks.add"] }).click();
  await expect(page.getByText(text["banks.added"])).toBeVisible();
  await signOut(page);
});

test("two permits are collected at the counter, one in pounds and one in dollars", async ({
  page,
  browser,
}) => {
  await signIn(page, PEOPLE.registrarBa);
  const inPounds = await permitFor(page, {
    nameAr: "وداد حسن الطيب",
    nameEn: "Widad Hassan Altayeb",
    idNo: "P0500001",
    certificate: "شهادة سودانية (ج.س)",
  });
  const inDollars = await permitFor(page, {
    nameAr: "ياسر عمر النعيم",
    nameEn: "Yasir Omar Alnaeem",
    idNo: "P0500002",
    certificate: "شهادة سودانية (ج.س)",
  });
  paperPermit = await permitFor(page, {
    nameAr: "رنا الصادق محمد",
    nameEn: "Rana Alsadig Mohamed",
    idNo: "P0500003",
    certificate: "شهادة سودانية (ج.س)",
  });
  const heading = await page.getByRole("heading", { level: 1 }).innerText();
  paperPermitNumber = heading.replace(/[^0-9]/g, "");
  expect(paperPermitNumber).not.toBe("");
  await signOut(page);

  const counter = await desk(browser, PEOPLE.accountant);
  await collect(counter, inPounds, text["collect.cash"], "300000");
  // 300,000 pounds are 120 dollars at the approved rate. The rate comes late, as on a slow
  // line: a press before it arrives was once dropped without a word.
  await counter.route("**/payments/permits/*/quote/**", async (route) => {
    await new Promise((resolve) => setTimeout(resolve, 800));
    await route.continue();
  });
  await collect(counter, inDollars, text["collect.cashOther"], "120");
  await counter.context().close();
});

test("a paper receipt collects its permit, and entered again it takes no more cash", async ({
  page,
}) => {
  await signIn(page, PEOPLE.accountant);
  await postPaper(page, PAPER);
  await expect(page.getByText(text["paper.postedAllocated"])).toBeVisible();
  await expect(page.getByRole("heading", { level: 1 })).toContainText(PAPER);
  await expect(page.getByText(text["paper.allocated"])).toBeVisible();
  expect(await violations(page)).toEqual([]);
  const posted = new URL(page.url()).pathname;

  // The same paper, typed again at another time: refused, and it leads to the first.
  await postPaper(page, PAPER.toLowerCase());
  await expect(page.getByText(/رُحّل من قبل/)).toBeVisible();
  expect(await violations(page)).toEqual([]);
  await page.getByRole("link", { name: text["paper.openPosted"] }).click();
  await expect(page).toHaveURL(posted);

  // The permit it named is collected, by the receipt the paper became.
  await page.goto(paperPermit);
  await expect(page.getByText(text["permit.collected"], { exact: true })).toBeVisible();
  await signOut(page);
});

test("cash goes from the box to the bank, and the bank's statement shows it", async ({ page }) => {
  await signIn(page, PEOPLE.finance);
  await page.goto("/treasury/deposits/new");
  await page
    .getByRole("combobox", { name: text["deposit.account"] })
    .selectOption({ label: `${BANK} · ${ACCOUNT} · ج.س` });
  await page.getByRole("textbox", { name: new RegExp(`^${text["deposit.amount"]}`) }).fill("200000");
  await page.getByRole("textbox", { name: text["deposit.reference"] }).fill("DEP-DAY-0001");
  await page.getByRole("button", { name: text["deposit.send"] }).click();
  await expect(page).toHaveURL(session);

  await page.goto("/treasury/banks");
  const account = page.getByRole("region", { name: `${BANK} · ${ACCOUNT}` });
  expect(await fact(account, text["banks.balance"])).toBe(200000);
  await account.getByRole("link", { name: text["banks.statement"] }).click();
  const lines = page.getByRole("list", { name: text["bankStatement.lines"] }).getByRole("listitem");
  await expect(lines).toHaveCount(1);
  await expect(lines.first()).toContainText("DEP-DAY-0001");
  await expect(lines.first()).toContainText("200,000 ج.س");

  // The reconciliation report: the account as the ledger holds it, never matched, and the
  // deposit among what the bank has not matched yet, from the day's box.
  await visit(page, "nav.reports");
  const report = page.getByRole("region", { name: text["reports.transfers"] });
  const line = report
    .getByRole("table", { name: text["reports.bankAccounts"] })
    .getByRole("row")
    .filter({ hasText: ACCOUNT });
  await expect(line).toHaveText(`${BANK} · ${ACCOUNT}ج.س200,000 ج.س${text["reports.neverReconciled"]}1`);
  expect(await violations(page)).toEqual([]);
  await report
    .getByRole("link", {
      name: new RegExp(`^إيداع من الخزينة في البنك · ج\\.س · ${text["reports.unreconciledCount"]}: `),
    })
    .click();
  await expect(page.getByRole("heading", { level: 1, name: text["reports.transfersBehind"] })).toBeVisible();
  const deposit = page
    .getByRole("table", { name: text["reports.transfersBehind"] })
    .getByRole("row")
    .filter({ hasText: "DEP-DAY-0001" });
  await expect(deposit).toContainText(`${BANK} · ${ACCOUNT}`);
  await expect(deposit).toContainText("200,000 ج.س");
  await expect(deposit).toContainText(text["transfer.pending"]);
  expect(await violations(page)).toEqual([]);
  await deposit.getByRole("link", { name: text["banks.fromBox"] }).click();
  await expect(page).toHaveURL(session);
  await signOut(page);
});

/** A paper naming no student the system knows: its cash is in the box, held. */
async function heldPaper(page: Page, number: string) {
  await page.goto("/receipts/paper/new");
  await page.getByRole("textbox", { name: new RegExp(`^${text["paper.number"]}`) }).fill(number);
  await page.getByRole("textbox", { name: new RegExp(`^${text["paper.amount"]}`) }).fill("5000");
  await page.getByRole("textbox", { name: text["paper.writtenName"] }).fill("دافع من دفتر الطوارئ");
  await page.getByRole("button", { name: text["paper.send"] }).click();
}

/** Counts the open box at what its ledger expects in each currency, and asks to close it. */
async function closeEven(page: Page) {
  await daySession(page);
  const held = { "ج.س": await figures(page, "SDG"), دولار: await figures(page, "USD") };
  await page.getByRole("link", { name: text["cash.closeBox"] }).click();
  for (const [currency, figure] of Object.entries(held)) {
    const group = page.getByRole("group", { name: currency });
    await group
      .getByRole("textbox", { name: new RegExp(text["cash.counted"]) })
      .fill(String(figure.expected));
    await expect(group).toContainText(`${text["cash.difference"]}: 0 ${currency}`);
  }
  await page.getByRole("button", { name: text["cash.closeBox"] }).click();
}

test("a paper book holds the close by hand until each leaf used is posted or voided and the book matched", async ({
  page,
}) => {
  const BOOK = "DF-0001 – DF-0005";
  const book = page.getByRole("region", { name: BOOK });

  // The finance manager hands the first book to the collector. Until now none was.
  await signIn(page, PEOPLE.finance);
  await page.goto("/treasury");
  await page.getByRole("link", { name: text["paperBook.title"] }).click();
  await expect(page.getByText(text["paperBook.none"])).toBeVisible();
  const handOut = page.getByRole("region", { name: text["paperBook.handOut"] });
  await handOut
    .getByRole("combobox", { name: new RegExp(`^${text["paperBook.holder"]}`) })
    .selectOption({ label: PEOPLE.accountant.name });
  await handOut.getByRole("textbox", { name: new RegExp(`^${text["paperBook.first"]}`) }).fill("DF-0001");
  await handOut.getByRole("textbox", { name: new RegExp(`^${text["paperBook.last"]}`) }).fill("DF-0005");
  await handOut.getByRole("button", { name: text["paperBook.handOutSubmit"] }).click();
  await expect(handOut.getByText(text["paperBook.handedOut"])).toBeVisible();
  await expect(book).toContainText(PEOPLE.accountant.name);
  await expect(book.getByText(text["paperBook.unmatched"])).toBeVisible();
  expect(await violations(page)).toEqual([]);
  await signOut(page);

  // From now a paper comes from a book. The collector uses the first and third leaves;
  // the second is torn out and never entered.
  await signIn(page, PEOPLE.accountant);
  await heldPaper(page, "ZZ-0001");
  await expect(page.getByText(/ليس في دفتر طوارئ مسلَّم/)).toBeVisible();
  await heldPaper(page, "DF-0001");
  await expect(page.getByRole("heading", { level: 1 })).toContainText("DF-0001");
  await heldPaper(page, "DF-0003");
  await expect(page.getByRole("heading", { level: 1 })).toContainText("DF-0003");
  await signOut(page);

  // The box is counted at exactly what the ledger expects, and still does not close: the
  // page names the book and its holder before the count, and the server refuses the close.
  await signIn(page, PEOPLE.finance);
  await closeEven(page);
  await expect(page.getByText(/يرحّل كل محصّل أوراق دفتره ثم يطابقه/)).toBeVisible();
  await expect(page.getByText(new RegExp(`^${text["cash.closeWaitsOnBooks"]}`))).toContainText(
    `${BOOK} (${PEOPLE.accountant.name})`,
  );
  expect(await violations(page)).toEqual([]);
  await signOut(page);

  // The holder cannot match over the missing leaf. It is recorded void with its reason,
  // and then the book matches for the open box.
  await signIn(page, PEOPLE.accountant);
  await page.goto("/treasury/paper-books");
  await expect(book.getByText(new RegExp(text["paperBook.missing"]))).toContainText("DF-0002");
  await book.getByRole("button", { name: text["paperBook.match"] }).click();
  let dialog = page.getByRole("dialog");
  await expect(dialog.getByRole("textbox", { name: new RegExp(`^${text["paperBook.lastUsed"]}`) })).toHaveValue(
    "DF-0003",
  );
  await dialog.getByRole("button", { name: text["paperBook.match"] }).click();
  await expect(dialog.getByText(/لم تُرحَّل ولم تُسجَّل ملغاة: DF-0002/)).toBeVisible();
  expect(await violations(page)).toEqual([]);
  await page.keyboard.press("Escape");
  await expect(dialog).toBeHidden();

  await book.getByRole("button", { name: text["paperBook.void"] }).click();
  dialog = page.getByRole("dialog");
  await dialog.getByRole("textbox", { name: new RegExp(`^${text["paperBook.voidPaper"]}`) }).fill("DF-0002");
  await dialog.getByRole("textbox", { name: new RegExp(`^${text["paperBook.voidReason"]}`) }).fill("تمزقت الورقة قبل استعمالها");
  await dialog.getByRole("button", { name: text["paperBook.void"] }).click();
  await expect(dialog).toBeHidden();
  await expect(book.getByText(new RegExp(text["paperBook.missing"]))).toBeHidden();

  await book.getByRole("button", { name: text["paperBook.match"] }).click();
  dialog = page.getByRole("dialog");
  await dialog.getByRole("button", { name: text["paperBook.match"] }).click();
  await expect(dialog).toBeHidden();
  await expect(book.getByText(text["paperBook.matched"])).toBeVisible();
  // A void leaf is not posted afterwards.
  await heldPaper(page, "DF-0002");
  await expect(page.getByText(/مسجَّلة ملغاة في دفترها/)).toBeVisible();
  await signOut(page);

});

test("the day's end matches its start, receipts and deposits in each currency, and it closes even", async ({
  page,
}) => {
  await signIn(page, PEOPLE.finance);
  await page.goto(session);
  const pounds = await figures(page, "SDG");
  const dollars = await figures(page, "USD");
  const before = { SDG: start.SDG, USD: start.USD };

  // Pounds: two receipts of 300,000 (the counter's and the paper's), one deposit of 200,000.
  const receipts = text["cash.flowReceipts"];
  const deposits = text["cash.flowDeposits"];
  expect(flow(pounds, receipts)).toEqual({
    documents: flow(before.SDG, receipts).documents + 2,
    total: flow(before.SDG, receipts).total + 600000,
  });
  expect(flow(pounds, deposits)).toEqual({
    documents: flow(before.SDG, deposits).documents + 1,
    total: flow(before.SDG, deposits).total + 200000,
  });
  // The paper that became a receipt is counted in it and not apart from it. The two leaves
  // of the book that named no one are held: their cash is in the box as paper.
  const paper = text["cash.flowPaper"];
  expect(flow(pounds, paper)).toEqual({
    documents: flow(before.SDG, paper).documents + 2,
    total: flow(before.SDG, paper).total + 10000,
  });
  expect(pounds.expected).toBe((before.SDG?.expected ?? 0) + 300000 + 300000 - 200000 + 10000);
  // Dollars: one receipt of 120.
  expect(flow(dollars, receipts)).toEqual({
    documents: flow(before.USD, receipts).documents + 1,
    total: flow(before.USD, receipts).total + 120,
  });
  expect(dollars.expected).toBe((before.USD?.expected ?? 0) + 120);
  // Each card still adds up, from the same opening count.
  addsUp(pounds);
  addsUp(dollars);
  expect(pounds.opening).toBe(before.SDG?.opening);
  expect(dollars.opening).toBe(before.USD?.opening);

  // The box is counted at what the ledger expects in each currency, and closes even: the
  // paper book was matched for it, so nothing holds the close now.
  await page.getByRole("link", { name: text["cash.closeBox"] }).click();
  for (const [currency, held] of [
    ["ج.س", pounds],
    ["دولار", dollars],
  ] as const) {
    const group = page.getByRole("group", { name: currency });
    await group
      .getByRole("textbox", { name: new RegExp(text["cash.counted"]) })
      .fill(String(held.expected));
    await expect(group).toContainText(`${text["cash.difference"]}: 0 ${currency}`);
  }
  expect(await violations(page)).toEqual([]);
  await page.getByRole("button", { name: text["cash.closeBox"] }).click();
  await expect(page.getByText(text["cash.closedDone"])).toBeVisible();
  for (const [currency, held] of [
    ["SDG", pounds],
    ["USD", dollars],
  ] as const) {
    const card = page.getByRole("region", { name: text[`currency.${currency}`] });
    expect(await fact(card, text["cash.closingCounted"])).toBe(held.expected);
    await expect(value(card, text["cash.closingCounted"])).not.toContainText(
      text["cash.difference"],
    );
  }

  // A closed box takes no paper, not even the next leaf of the book: it was counted
  // without it.
  await signOut(page);
  await signIn(page, PEOPLE.accountant);
  await postPaper(page, "DF-0004");
  await expect(page.getByText(/أُقفلت الخزينة التي كانت مفتوحة يوم/)).toBeVisible();
  await signOut(page);
  closedWith.SDG = pounds.expected;
  closedWith.USD = dollars.expected;
});

test("the box closed today opens again the same day, expecting what it closed with", async ({
  page,
}) => {
  await signIn(page, PEOPLE.finance);
  await page.goto("/treasury");
  const now = page.getByRole("region", { name: text["cash.box"] });
  await expect(now.getByText(text["cash.closedNow"])).toBeVisible();
  await now.getByRole("link", { name: text["cash.openBox"] }).click();

  // What it closed with a moment ago is what it should hold now, in each currency.
  for (const [currency, code] of [
    ["ج.س", "SDG"],
    ["دولار", "USD"],
  ] as const) {
    const group = page.getByRole("group", { name: currency });
    await expect(group).toContainText(
      new RegExp(`${text["cash.expected"]}: ${(closedWith[code] ?? -1).toLocaleString("en-US")} `),
    );
    await group
      .getByRole("textbox", { name: new RegExp(text["cash.counted"]) })
      .fill(String(closedWith[code]));
    await expect(group).toContainText(`${text["cash.difference"]}: 0 ${currency}`);
  }
  await page.getByRole("button", { name: text["cash.openBox"] }).click();

  // A second session of the same day, not the closed one opened again.
  await expect(page.getByText(text["cash.openedDone"])).toBeVisible();
  await expect(page).toHaveURL(/\/treasury\/sessions\/\d+$/);
  const fresh = new URL(page.url()).pathname;
  expect(fresh).not.toBe(session);
  // It says when it closes on its own, and the day's list holds both.
  await expect(
    page.getByRole("region", { name: text["cash.details"] }).getByText(text["cash.closesAt"]),
  ).toBeVisible();
  expect(await violations(page)).toEqual([]);
  await page.goto("/treasury");
  await expect(now.getByText(text["cash.closesAt"])).toBeVisible();
  const listed = page.getByRole("list", { name: text["cash.sessions"] }).getByRole("link");
  await expect(listed.nth(0)).toHaveAttribute("href", fresh);
  await expect(listed.nth(1)).toHaveAttribute("href", session);
  await signOut(page);
});

test("a leaf found after the box was counted is set against what the count found over, and no cash comes in again", async ({
  page,
}) => {
  const WHY = "نقد ورقة من دفتر الطوارئ لم تُرحَّل";
  const book = page.getByRole("region", { name: "DF-0001 – DF-0005" });

  // The box opened again closes by hand only with its book matched, as the first did.
  await signIn(page, PEOPLE.accountant);
  await page.goto("/treasury/paper-books");
  await book.getByRole("button", { name: text["paperBook.match"] }).click();
  const dialog = page.getByRole("dialog");
  await dialog.getByRole("button", { name: text["paperBook.match"] }).click();
  await expect(dialog).toBeHidden();
  await expect(book.getByText(text["paperBook.matched"])).toBeVisible();
  await signOut(page);

  // It is counted with 5,000 pounds more than the ledger expects: the cash of a leaf
  // nobody entered. The difference is kept with its explanation, and the box closes.
  await signIn(page, PEOPLE.finance);
  await daySession(page);
  const pounds = await figures(page, "SDG");
  const dollars = await figures(page, "USD");
  await page.getByRole("link", { name: text["cash.closeBox"] }).click();
  const inPounds = page.getByRole("group", { name: "ج.س" });
  await inPounds
    .getByRole("textbox", { name: new RegExp(text["cash.counted"]) })
    .fill(String(pounds.expected + 5000));
  await inPounds.getByLabel(text["cash.explanation"]).fill(WHY);
  await page
    .getByRole("group", { name: "دولار" })
    .getByRole("textbox", { name: new RegExp(text["cash.counted"]) })
    .fill(String(dollars.expected));
  await page.getByRole("button", { name: text["cash.closeBox"] }).click();
  await expect(page.getByText(text["cash.closedDone"])).toBeVisible();
  await signOut(page);

  // The leaf turns up. Its day's box was counted, and the count found its cash: it is
  // posted against that count, and the page says so with the count's own explanation.
  await signIn(page, PEOPLE.accountant);
  await heldPaper(page, "DF-0004");
  await expect(page.getByRole("heading", { level: 1 })).toContainText("DF-0004");
  await expect(page.getByText(text["paper.postedAfterCount"])).toBeVisible();
  const counted = page.getByRole("region", { name: text["paper.countedIn"] });
  await expect(counted).toContainText(WHY);
  await expect(counted).toContainText("5,000");
  expect(await violations(page)).toEqual([]);
  // What the count found over is claimed once: the next leaf has no cash to answer for it.
  await heldPaper(page, "DF-0005");
  await expect(page.getByText(/أُقفلت الخزينة التي كانت مفتوحة يوم/)).toBeVisible();
  await signOut(page);

  // The box opens expecting what was counted, the 5,000 in it: the paper moved no cash.
  await signIn(page, PEOPLE.finance);
  await page.goto("/treasury");
  await page
    .getByRole("region", { name: text["cash.box"] })
    .getByRole("link", { name: text["cash.openBox"] })
    .click();
  const opening = page.getByRole("group", { name: "ج.س" });
  await expect(opening).toContainText(
    new RegExp(`${text["cash.expected"]}: ${(pounds.expected + 5000).toLocaleString("en-US")} `),
  );
  await opening
    .getByRole("textbox", { name: new RegExp(text["cash.counted"]) })
    .fill(String(pounds.expected + 5000));
  await page
    .getByRole("group", { name: "دولار" })
    .getByRole("textbox", { name: new RegExp(text["cash.counted"]) })
    .fill(String(dollars.expected));
  await page.getByRole("button", { name: text["cash.openBox"] }).click();
  await expect(page.getByText(text["cash.openedDone"])).toBeVisible();
  await signOut(page);
});
