/**
 * The dean's account in the browser (FEATURE_DEAN_APPROVAL, on in the e2e server): the dean
 * returns a request for changes, finance changes it, the dean approves the new version, and
 * it is paid with a voucher carrying the decision's number. A rejection is final.
 *
 * It runs after the second factor's file, which sets the dean's up; run alone, it sets it up
 * here. What it pays comes out of the day's box, opened here if no earlier file opened it.
 */
import { randomUUID } from "node:crypto";

import { expect, test } from "@playwright/test";
import type { Page } from "@playwright/test";

import { daySession, fillSignIn, PEOPLE, signIn, signOut, text, violations } from "./support/app";
import { fromBase32, nextCode, rememberedKey, rememberKey } from "./support/totp";

test.describe.configure({ mode: "serial", timeout: 120_000 });

const STAMP = Date.now() % 1_000_000;
const KIND = `ضيافة ${STAMP}`;

/** The first request by its address, and the second. */
let returned = "";
let rejected = "";

/** Signs in, and returns the headers the page itself sends the API with. */
async function signedIn(page: Page, person: (typeof PEOPLE)[keyof typeof PEOPLE]) {
  const profile = page.waitForRequest((request) => request.url().endsWith("/api/v1/auth/me/"));
  await signIn(page, person);
  const authorization = (await profile).headers().authorization ?? "";
  return { Authorization: authorization, "X-Requested-With": "XMLHttpRequest" };
}

/** The dean signs in, setting up the second factor the role asks for if no file did yet. */
async function signInDean(page: Page) {
  await fillSignIn(page, PEOPLE.dean.email);
  const code = page.getByLabel(text["login.otp"]);
  const setup = page.getByText(text["mfa.requiredNotice"]);
  await expect(code.or(setup)).toBeVisible();
  if (await code.isVisible()) {
    const key = rememberedKey(PEOPLE.dean.email);
    expect(key).toBeDefined();
    await code.fill(nextCode(key!));
    await page.getByRole("button", { name: text["login.submit"] }).click();
  } else {
    await page.getByRole("button", { name: text["mfa.start"] }).click();
    const key = fromBase32(await page.getByLabel(text["mfa.secret"]).inputValue());
    rememberKey(PEOPLE.dean.email, key);
    await page.getByLabel(text["mfa.code"]).fill(nextCode(key));
    await page.getByRole("button", { name: text["mfa.confirm"] }).click();
    await page.getByRole("button", { name: text["mfa.recoveryDone"] }).click();
  }
  await expect(page.getByRole("button", { name: text["home.signOut"] })).toBeVisible();
}

async function prepare(page: Page, payee: string, amount: string): Promise<string> {
  await page.goto("/expenses/requests/new");
  await page.getByRole("combobox", { name: text["expenseRequests.type"] }).selectOption({ label: KIND });
  await page.getByRole("textbox", { name: text["expenseRequests.payee"] }).fill(payee);
  await page
    .getByRole("textbox", { name: new RegExp(`^${text["expenseRequests.purpose"]}`) })
    .fill("ضيافة اجتماع مجلس الكلية");
  await page.getByRole("textbox", { name: new RegExp(`^${text["expenseRequests.amount"]}`) }).fill(amount);
  await page.getByRole("button", { name: text["expenseRequests.submit"] }).click();
  await expect(page.getByText(text["expenseRequests.written"])).toBeVisible();
  return new URL(page.url()).pathname;
}

async function decide(page: Page, word: string, submit: string, reason = "") {
  const form = page.getByRole("form", { name: text["deanDecision.title"] });
  await form.getByRole("radio", { name: word }).check();
  if (reason) {
    await form.getByRole("textbox", { name: new RegExp(`^${text["deanDecision.reason"]}`) }).fill(reason);
  }
  await form.getByRole("button", { name: submit }).click();
}

test("finance prepares two requests for the dean", async ({ page }) => {
  await signIn(page, PEOPLE.finance);
  await page.goto("/expenses/types");
  await page.getByRole("textbox", { name: text["expenseTypes.name"] }).fill(KIND);
  await page.getByRole("button", { name: text["expenseTypes.addSubmit"] }).click();
  await expect(page.getByText(text["expenseTypes.added"])).toBeVisible();

  returned = await prepare(page, "مطعم الضيافة", "9000");
  rejected = await prepare(page, "مطعم آخر", "70000");
  await signOut(page);
});

test("the dean finds what waits for a decision and returns one for changes, with why", async ({
  page,
}) => {
  await signInDean(page);
  await page.getByRole("link", { name: text["task.deanDecides"] }).click();
  await expect(page.getByRole("list", { name: text["expenseRequests.list"] })).toBeVisible();
  await expect(page.getByRole("link", { name: text["expenseRequests.new"] })).toHaveCount(0);

  await page.goto(returned);
  await decide(page, text["deanDecision.returned"], text["deanDecision.submitReturned"]);
  await expect(page.getByText(text["deanDecision.reasonRequired"])).toBeVisible();
  await decide(page, text["deanDecision.returned"], text["deanDecision.submitReturned"], "اكتبوا عدد الحضور");
  await expect(page.getByText(/أعاد العميد الطلب للتعديل: اكتبوا عدد الحضور/)).toBeVisible();
  await expect(page.getByRole("link", { name: text["expenseRequests.change"] })).toHaveCount(0);
  expect(await violations(page)).toEqual([]);
  await signOut(page);
});

test("finance cannot decide in the dean's place, and changes the returned request", async ({
  page,
}) => {
  const headers = await signedIn(page, PEOPLE.finance);
  const refused = await page.request.post(`/api/v1${returned}/decision/`, {
    headers,
    data: { version: 1, decision: "approved", attempt_key: randomUUID() },
  });
  expect(refused.status()).toBe(403);
  expect(((await refused.json()) as { code: string }).code).toBe("ROLE_REQUIRED");

  await page.goto(returned);
  await expect(page.getByText(/أعاد العميد الطلب للتعديل: اكتبوا عدد الحضور/)).toBeVisible();
  await page.getByRole("link", { name: text["expenseRequests.change"] }).click();
  await page
    .getByRole("textbox", { name: new RegExp(`^${text["expenseRequests.purpose"]}`) })
    .fill("ضيافة اجتماع مجلس الكلية، ثلاثون حاضراً");
  await page.getByRole("button", { name: text["expenseRequests.changeSubmit"] }).click();
  await expect(page.getByText(text["expenseRequests.changed"])).toBeVisible();
  await expect(page.getByRole("heading", { name: text["expenseRequest.awaiting_approval"] })).toBeVisible();
  await signOut(page);
});

test("the dean approves the new version, and rejects the other for good", async ({ page }) => {
  // The dean has no part in the box: the pages never ask the server for it.
  const treasury: string[] = [];
  page.on("request", (sent) => {
    if (sent.url().includes("/api/v1/treasury/")) {
      treasury.push(sent.url());
    }
  });
  await signInDean(page);
  await page.goto(returned);
  await decide(page, text["deanDecision.approved"], text["deanDecision.submitApproved"]);
  const history = page.getByRole("region", { name: text["deanDecision.history"] });
  await expect(history.getByText(/^DA-\d{5}$/)).toBeVisible();
  await expect(page.getByText(text["expenseRequests.waitsForPayment"])).toBeVisible();
  await expect(page.getByRole("button", { name: text["expenseRequests.paySubmit"] })).toHaveCount(0);
  await expect(page.getByRole("link", { name: text["expenseRequests.change"] })).toHaveCount(0);
  expect(treasury).toEqual([]);

  await page.goto(rejected);
  await page
    .getByRole("form", { name: text["deanDecision.title"] })
    .getByRole("radio", { name: text["deanDecision.rejected"] })
    .check();
  await expect(page.getByText(text["deanDecision.rejectFinal"])).toBeVisible();
  await decide(page, text["deanDecision.rejected"], text["deanDecision.submitRejected"], "خارج الميزانية");
  await expect(page.getByText(text["deanDecision.rejectedNotice"])).toBeVisible();
  await signOut(page);
});

test("the approved request is paid with the decision's number, and the rejected one stays closed", async ({
  page,
}) => {
  const headers = await signedIn(page, PEOPLE.finance);
  await page.goto(returned);
  const reference = (await page
    .getByRole("region", { name: text["deanDecision.history"] })
    .getByText(/^DA-\d{5}$/)
    .innerText()).trim();

  await daySession(page);
  await page.goto(returned);
  await page.getByRole("button", { name: text["expenseRequests.paySubmit"] }).click();
  await expect(page.getByText(text["expenseVouchers.paid"])).toBeVisible();
  await expect(page.getByText(reference)).toBeVisible();

  await page.goto(rejected);
  await expect(page.getByText(text["deanDecision.rejectedNotice"])).toBeVisible();
  await expect(page.getByRole("link", { name: text["expenseRequests.change"] })).toHaveCount(0);
  const changed = await page.request.post(`/api/v1${rejected}/cancel/`, {
    headers,
    data: { reason: "إغلاق", attempt_key: randomUUID() },
  });
  expect(changed.status()).toBe(409);
  expect(((await changed.json()) as { code: string }).code).toBe("EXPENSE_REQUEST_CLOSED");
  await signOut(page);
});
