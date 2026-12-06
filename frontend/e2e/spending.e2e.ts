/**
 * Phase 6's acceptance in the browser: nothing is paid without the paper approval's
 * reference. An expense request waits until finance writes the reference the dean signed,
 * and is paid from the day's box with a voucher carrying it. Cash drawn from the bank into
 * the box is refused without its own approval reference, and recorded with it.
 *
 * The refusals are asked of the server as well as the pages: a clerk who skips the page
 * and calls the API is refused the same way.
 *
 * It uses the day's box the collection day opened, and runs before the treasury day,
 * whose last test closes it. What the box held is read here, not assumed.
 */
import { randomUUID } from "node:crypto";

import { expect, test } from "@playwright/test";
import type { Locator, Page } from "@playwright/test";

import { PEOPLE, signIn, signOut, text, violations } from "./support/app";

test.describe.configure({ mode: "serial", timeout: 90_000 });

const STAMP = Date.now() % 1_000_000;
const KIND = `صيانة المولد ${STAMP}`;
const BANK = "بنك الصرف";
const ACCOUNT = `حساب التشغيل ${STAMP}`;
const CHEQUE = `شيك ${STAMP}`;
const APPROVAL = `ع/${STAMP}/40`;

/** The request, by its address, once prepared. */
let request = "";
/** The day's box, by its address. */
let session = "";

/** Signs in, and returns the headers the page itself sends the API with. */
async function signedIn(page: Page, person: (typeof PEOPLE)[keyof typeof PEOPLE]) {
  const profile = page.waitForRequest((request) => request.url().endsWith("/api/v1/auth/me/"));
  await signIn(page, person);
  const authorization = (await profile).headers().authorization ?? "";
  expect(authorization).toMatch(/^Bearer /);
  return { Authorization: authorization, "X-Requested-With": "XMLHttpRequest" };
}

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

/** What the day's box expects to hold in pounds now. */
async function expected(page: Page): Promise<number> {
  await page.goto(session);
  const card = page.getByRole("region", { name: text["currency.SDG"] });
  await expect(card).toBeVisible();
  const [first = ""] = (await value(card, text["cash.expectedNow"]).innerText()).split("\n");
  return read(first);
}

test("finance keeps a kind of expense and an account to draw cash from", async ({ page }) => {
  await signIn(page, PEOPLE.finance);
  await page.goto("/treasury");
  await page
    .getByRole("region", { name: text["cash.box"] })
    .getByRole("link", { name: text["cash.openSession"] })
    .click();
  await expect(page).toHaveURL(/\/treasury\/sessions\/\d+$/);
  session = new URL(page.url()).pathname;

  await page.goto("/expenses/types");
  await page.getByRole("textbox", { name: text["expenseTypes.name"] }).fill(KIND);
  await page.getByRole("button", { name: text["expenseTypes.addSubmit"] }).click();
  await expect(page.getByText(text["expenseTypes.added"])).toBeVisible();

  await page.goto("/treasury/banks/new");
  await page.getByRole("textbox", { name: text["banks.bankName"] }).fill(BANK);
  await page.getByRole("textbox", { name: new RegExp(`^${text["banks.accountName"]}`) }).fill(ACCOUNT);
  await page
    .getByRole("textbox", { name: new RegExp(`^${text["banks.number"]}`) })
    .fill(`W${Date.now()}`);
  await page.getByRole("textbox", { name: new RegExp(`^${text["banks.openingBalance"]}`) }).fill("50000");
  await page.getByRole("textbox", { name: text["banks.reference"] }).fill(`كشف ${STAMP}`);
  await page.getByRole("button", { name: text["banks.add"] }).click();
  await expect(page.getByText(text["banks.added"])).toBeVisible();
  await signOut(page);
});

test("a request waits for its paper approval, and is not paid before it", async ({ page }) => {
  const headers = await signedIn(page, PEOPLE.accountant);
  await page.goto("/expenses/requests/new");
  await page
    .getByRole("combobox", { name: text["expenseRequests.type"] })
    .selectOption({ label: KIND });
  await page.getByRole("textbox", { name: text["expenseRequests.payee"] }).fill("ورشة النيل للمولدات");
  await page
    .getByRole("textbox", { name: new RegExp(`^${text["expenseRequests.purpose"]}`) })
    .fill("تغيير زيت المولد وفلاتره");
  await page
    .getByRole("textbox", { name: new RegExp(`^${text["expenseRequests.amount"]}`) })
    .fill("12000");
  await page.getByRole("button", { name: text["expenseRequests.submit"] }).click();
  await expect(page.getByText(text["expenseRequests.written"])).toBeVisible();
  request = new URL(page.url()).pathname;

  // No approval written: nothing to pay, here or anywhere.
  await expect(page.getByRole("form", { name: text["expenseRequests.pay"] })).toHaveCount(0);
  await expect(page.getByRole("button", { name: text["expenseRequests.paySubmit"] })).toHaveCount(0);
  expect(await violations(page)).toEqual([]);

  // Nor by calling the API past the page.
  const refused = await page.request.post(`/api/v1${request}/pay/`, {
    headers,
    data: { version: 1, note: "", attempt_key: randomUUID() },
  });
  expect(refused.status()).toBe(409);
  expect(((await refused.json()) as { code: string }).code).toBe("APPROVAL_REQUIRED");
  await page.goto(request);
  await expect(page.getByRole("region", { name: text["expenseRequests.details"] })).toBeVisible();
  await expect(page.getByRole("heading", { name: text["expenseRequest.paid"] })).toHaveCount(0);
  await expect(page.getByText(text["expenseRequests.approvalByManager"])).toBeVisible();
  await signOut(page);
});

test("the approval is refused without its reference, and recorded with it", async ({ page }) => {
  await signIn(page, PEOPLE.finance);
  await page.goto(request);
  const approval = page.getByRole("form", { name: text["expenseRequests.approval"] });
  const reference = approval.getByRole("textbox", { name: text["expenseRequests.reference"] });

  await reference.fill("    ");
  await approval.getByRole("button", { name: text["expenseRequests.approvalSubmit"] }).click();
  await expect(reference).toHaveAccessibleDescription(
    new RegExp(text["expenseRequests.referenceRequired"]),
  );
  await expect(page.getByText(text["expenseRequests.waitsForPayment"])).toHaveCount(0);

  await reference.fill(APPROVAL);
  await approval.getByRole("button", { name: text["expenseRequests.approvalSubmit"] }).click();
  await expect(page.getByText(text["expenseRequests.waitsForPayment"])).toBeVisible();
  await signOut(page);
});

test("the approved request is paid from the box with a voucher carrying its approval", async ({
  page,
}) => {
  await signIn(page, PEOPLE.accountant);
  const before = await expected(page);
  await page.goto(request);
  await page.getByRole("button", { name: text["expenseRequests.paySubmit"] }).click();
  await expect(page.getByText(text["expenseVouchers.paid"])).toBeVisible();
  await expect(page).toHaveURL(/\/expenses\/vouchers\/\d+$/);
  await expect(page.getByText(APPROVAL)).toBeVisible();
  expect(await violations(page)).toEqual([]);

  expect(await expected(page)).toBe(before - 12000);
  const flows = page
    .getByRole("region", { name: text["currency.SDG"] })
    .getByRole("list", { name: text["cash.flows"] });
  await expect(flows.getByText(text["cash.flowExpenses"])).toBeVisible();
  await signOut(page);
});

test("cash drawn from the bank is refused without its approval, and enters the box with it", async ({
  page,
}) => {
  const headers = await signedIn(page, PEOPLE.finance);
  const before = await expected(page);
  await page.goto("/treasury/withdrawals/new");
  await page
    .getByRole("combobox", { name: text["bankWithdraw.account"] })
    .selectOption({ label: `${BANK} · ${ACCOUNT} · ج.س` });
  await expect(page.getByRole("note", { name: text["bankWithdraw.available"] })).toContainText("50,000");
  await page.getByRole("textbox", { name: new RegExp(`^${text["bankWithdraw.amount"]}`) }).fill("30000");
  await page.getByRole("textbox", { name: text["bankWithdraw.reference"] }).fill(CHEQUE);
  const approval = page.getByRole("textbox", { name: text["bankWithdraw.approval"] });
  await approval.fill("   ");
  await page.getByRole("button", { name: text["bankWithdraw.send"] }).click();
  await expect(approval).toHaveAccessibleDescription(new RegExp(text["bankWithdraw.approvalRequired"]));
  await expect(page).toHaveURL("/treasury/withdrawals/new");

  // The server refuses it too, to whoever calls it without the page.
  const account = await page.request.get("/api/v1/treasury/banks/", { headers });
  const drawn = ((await account.json()) as { id: number; account_name: string }[]).find(
    (one) => one.account_name === ACCOUNT,
  );
  expect(drawn).toBeDefined();
  const refused = await page.request.post("/api/v1/treasury/withdrawals/", {
    headers,
    data: {
      bank_account_id: drawn?.id,
      amount: "30000.00",
      reference: CHEQUE,
      approval_reference: "   ",
      attempt_key: randomUUID(),
    },
  });
  expect(((await refused.json()) as { code: string }).code).toBe("APPROVAL_REQUIRED");
  expect(refused.status()).toBe(400);

  await approval.fill(APPROVAL);
  await page.getByRole("button", { name: text["bankWithdraw.send"] }).click();
  await expect(page.getByText(text["cash.withdrawn"])).toBeVisible();
  expect(new URL(page.url()).pathname).toBe(session);
  const row = page
    .getByRole("list", { name: text["cash.withdrawals"] })
    .getByRole("listitem")
    .filter({ hasText: CHEQUE });
  // One withdrawal by that cheque: the one refused left nothing behind.
  await expect(row).toHaveCount(1);
  await expect(row).toContainText(APPROVAL);
  expect(await violations(page)).toEqual([]);

  expect(await expected(page)).toBe(before + 30000);
  await signOut(page);
});

test("the monthly budget counts the voucher under its kind, and opens it", async ({ page }) => {
  await signIn(page, PEOPLE.finance);
  await page.goto("/reports");
  const budget = page.getByRole("region", { name: text["reports.budget"] });
  const spending = budget.getByRole("table", { name: text["reports.spending"] });
  const line = spending.getByRole("row").filter({ hasText: KIND });
  await expect(line).toHaveText(`${KIND}12,000 ج.س12,000 ج.س`);
  expect(await violations(page)).toEqual([]);

  await line.getByRole("link", { name: `${KIND}: 12,000 ج.س` }).click();
  await expect(page.getByRole("heading", { level: 1, name: text["reports.budgetVouchers"] })).toBeVisible();
  await expect(page.getByRole("status")).toHaveText(`${text["reports.count"]}: 1`);
  const voucher = page.getByRole("table", { name: text["reports.budgetVouchers"] }).getByRole("row").nth(1);
  await expect(voucher).toContainText(APPROVAL);
  await expect(voucher).toContainText("ورشة النيل للمولدات");
  expect(await violations(page)).toEqual([]);
  await signOut(page);
});
