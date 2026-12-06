/**
 * Phase 7's acceptance: one certificate request from its opening to its delivery, tracked
 * by every office, each finding it behind the numbers of its own reports. The registrar
 * opens the request and sends it to finance; finance reviews what the student owes, and its
 * clearance report counts the review. Academic affairs finds it among the requests awaiting
 * its decision and finds it eligible; the registrar asks for the fee; finance collects the
 * fee by transfer and confirms it; the registrar records the printing and the delivery. The
 * registry's tracking report, academic affairs' decisions and finance's certificate fees
 * each count it and open it, and its tracking names every office that took a step.
 *
 * The kind is new to this run, so the counts are this test's alone.
 */
import { expect, test } from "@playwright/test";
import type { Page } from "@playwright/test";

import { PEOPLE, signIn, signOut, text, violations, visit } from "./support/app";
import { admit } from "./support/students";

test.describe.configure({ mode: "serial", timeout: 90_000 });

const STAMP = Date.now() % 1_000_000;
const KIND = `كشف درجات ${STAMP}`;
const NAME = "سلمى عوض التجريبية";

/** The request, by its address, once opened. */
let request = "";

test("the chief registrar keeps a kind of certificate", async ({ page }) => {
  await signIn(page, PEOPLE.chief);
  await page.goto("/college/certificate-kinds");
  await page.getByRole("textbox", { name: new RegExp(`^${text["certificateKinds.name"]}`) }).fill(KIND);
  await page.getByRole("button", { name: text["certificateKinds.addSubmit"] }).click();
  await expect(page.getByText(text["certificateKinds.added"])).toBeVisible();

  // Its fee for the open year, without which no fee permit is issued.
  await visit(page, "nav.college");
  await page.getByRole("link", { name: /2026-2027/ }).click();
  await page
    .getByRole("region", { name: text["certificateFee.heading"] })
    .getByRole("link", { name: `${text["certificateFee.change"]}: ${KIND}` })
    .click();
  await page.getByRole("textbox", { name: `${text["certificateFee.amount"]} ${text["currency.SDG"]}` }).fill("25000");
  await page.getByRole("textbox", { name: `${text["certificateFee.amount"]} ${text["currency.USD"]}` }).fill("25");
  await page.getByRole("button", { name: text["certificateFee.submit"] }).click();
  await expect(page.getByText(text["certificateFee.saved"])).toBeVisible();
  await signOut(page);
});

test("the registrar opens a request for a student and sends it to finance", async ({ page }) => {
  await signIn(page, PEOPLE.registrarIt);
  await admit(page, {
    nameAr: NAME,
    nameEn: "Salma Awad Synthetic",
    idNo: `P78${String(STAMP).padStart(6, "0")}`,
    certificate: "شهادة سودانية (ج.س)",
  });
  await page.getByRole("link", { name: text["certificates.new"] }).click();
  await page.getByLabel(text["certificates.kind"], { exact: true }).selectOption({ label: KIND });
  await page.getByRole("button", { name: text["certificates.submit"] }).click();
  await expect(page.getByText(text["certificates.written"])).toBeVisible();
  await expect(page).toHaveURL(/\/certificates\/\d+$/);
  request = new URL(page.url()).pathname;

  await page.getByRole("button", { name: text["certificates.referFinanceSubmit"] }).click();
  await expect(page.getByText(text["certificate.finance_review"]).first()).toBeVisible();
  await expect(page.getByRole("button", { name: text["certificates.referFinanceSubmit"] })).toHaveCount(0);
  await signOut(page);
});

test("finance finds nothing owed, and its clearance report counts the review and opens it", async ({
  page,
}) => {
  await signIn(page, PEOPLE.finance);
  await page.goto(request);
  await page.getByRole("button", { name: text["certificates.reviewSubmit"] }).click();
  await expect(page.getByText(text["certificate.cleared"]).first()).toBeVisible();

  await visit(page, "nav.reports");
  const report = page.getByRole("region", { name: text["reports.clearance"] });
  const reviews = report.getByRole("table", { name: text["reports.clearanceReviews"] });
  const line = reviews.getByRole("row").filter({ hasText: KIND });
  await expect(line).toHaveText(`${KIND} · ج.س١٠٠ ج.س`);
  expect(await violations(page)).toEqual([]);

  await line.getByRole("link", { name: `${KIND} · ج.س · ${text["reports.clearedCount"]}: ١` }).click();
  await expect(
    page.getByRole("heading", { level: 1, name: text["reports.clearanceReviewsBehind"] }),
  ).toBeVisible();
  await expect(page.getByRole("status")).toHaveText(`${text["reports.count"]}: ١`);
  const row = page.getByRole("table", { name: text["reports.clearanceReviewsBehind"] }).getByRole("row").nth(1);
  await expect(row).toContainText(NAME);
  await expect(row).toContainText(PEOPLE.finance.name);
  await row.getByRole("rowheader").getByRole("link").click();
  await expect(page).toHaveURL(request);
  expect(await violations(page)).toEqual([]);
  await signOut(page);
});

/** The registry's tracking report, for this run's kind alone. */
async function tracking(page: Page) {
  await visit(page, "nav.reports");
  const report = page.getByRole("region", { name: text["reports.certificates"], exact: true });
  await report.getByLabel(text["certificates.kind"], { exact: true }).selectOption({ label: KIND });
  await expect(report.getByLabel(text["reports.filters"])).toContainText(KIND);
  return report;
}

/** From a list of requests, this run's one. */
async function openFromList(page: Page) {
  await page.getByRole("link", { name: new RegExp(NAME) }).click();
  await expect(page).toHaveURL(request);
}

test("the registrar sends it to academic affairs, and the registry's tracking report opens it there", async ({
  page,
}) => {
  await signIn(page, PEOPLE.registrarIt);
  await page.goto(request);
  await page.getByRole("button", { name: text["certificates.referAcademicSubmit"] }).click();
  await expect(page.getByText(text["certificate.academic_review"]).first()).toBeVisible();

  const report = await tracking(page);
  expect(await violations(page)).toEqual([]);
  await report.getByRole("link", { name: `${text["certificate.academic_review"]}: ١` }).click();
  // The number opens what it counted: that status, of this kind alone.
  await expect(page).toHaveURL(/[?&]status=academic_review&kind=\d+/);
  const found = page.getByRole("listitem").filter({ hasText: NAME });
  await expect(found).toContainText(`${text["certificates.waitsOn"]}: الشؤون العلمية`);
  await openFromList(page);
  await signOut(page);
});

test("academic affairs finds it awaiting its decision, finds it eligible, and its decisions report opens it", async ({
  page,
}) => {
  await signIn(page, PEOPLE.academic);
  await visit(page, "nav.reports");
  await page.getByRole("link", { name: text["reports.awaitingMyDecision"] }).click();
  await openFromList(page);
  await page.getByLabel(text["certificates.outcome"]).selectOption("eligible");
  await page.getByRole("button", { name: text["certificates.decideSubmit"] }).click();
  await expect(page.getByText(text["certificate.eligible"]).first()).toBeVisible();
  // Its account statement stays with finance and the registry: no link to the student's file.
  await expect(page.getByRole("main").locator('a[href^="/students/"]')).toHaveCount(0);

  await visit(page, "nav.reports");
  const decisions = page.getByRole("region", { name: text["reports.decisions"] });
  await decisions.getByLabel(text["certificates.kind"], { exact: true }).selectOption({ label: KIND });
  await expect(decisions.getByLabel(text["reports.filters"])).toContainText(KIND);
  expect(await violations(page)).toEqual([]);
  await decisions
    .getByRole("link", { name: new RegExp(`^${KIND} · .+ · ${text["certificates.outcome.eligible"]}: ١$`) })
    .click();
  await openFromList(page);
  await signOut(page);
});

test("the registrar asks for the certificate's fee", async ({ page }) => {
  await signIn(page, PEOPLE.registrarIt);
  await page.goto(request);
  await page.getByLabel(text["certificates.feeTerm"]).selectOption({ index: 1 });
  await page.getByRole("button", { name: text["certificates.feeSubmit"] }).click();
  await expect(page.getByText(text["certificate.fee_due"]).first()).toBeVisible();
  const fee = page.getByRole("region", { name: text["certificates.feeFacts"] });
  await expect(fee).toContainText("٢٥٬٠٠٠ ج.س");
  // The registry, unlike academic affairs, reaches the student's file from the request.
  await expect(page.getByRole("main").locator('a[href^="/students/"]').first()).toBeVisible();
  // Collecting it is finance's.
  await expect(page.getByRole("button", { name: text["certificates.confirmSubmit"] })).toHaveCount(0);
  await signOut(page);
});

test("finance collects the fee by transfer, confirms it, and its certificate fees report opens it", async ({
  page,
}) => {
  await signIn(page, PEOPLE.finance);
  const number = `E2EC${STAMP}`;
  await page.goto("/treasury/banks/new");
  await page.getByRole("textbox", { name: text["banks.bankName"] }).fill("بنك تجريبي");
  await page.getByRole("textbox", { name: new RegExp(`^${text["banks.accountName"]}`) }).fill("حساب الشهادات");
  await page.getByRole("textbox", { name: new RegExp(`^${text["banks.number"]}`) }).fill(number);
  await page.getByRole("textbox", { name: new RegExp(`^${text["banks.openingBalance"]}`) }).fill("0");
  await page.getByRole("button", { name: text["banks.add"] }).click();
  await expect(page.getByText(text["banks.added"])).toBeVisible();

  await page.goto(request);
  await page.getByRole("region", { name: text["certificates.feeFacts"] }).locator('a[href^="/permits/"]').click();
  await page.getByRole("link", { name: text["permit.collect"] }).click();
  await page.getByRole("radio", { name: text["collect.by.bank"] }).check();
  await page
    .getByRole("combobox", { name: text["collect.account"] })
    .selectOption({ label: `بنك تجريبي · حساب الشهادات · ${number}` });
  await page.getByRole("textbox", { name: new RegExp(text["collect.transfer"]) }).fill("25000");
  await page.getByRole("textbox", { name: text["collect.reference"] }).fill(`ft-cert-${STAMP}`);
  await page.getByRole("button", { name: text["collect.submit"] }).click();
  await expect(page.getByText(text["receipt.collectedDone"])).toBeVisible();

  await page.goto(request);
  await page.getByRole("button", { name: text["certificates.confirmSubmit"] }).click();
  await expect(page.getByText(text["certificate.ready_to_print"]).first()).toBeVisible();

  await visit(page, "nav.reports");
  const fees = page
    .getByRole("region", { name: text["reports.clearance"] })
    .getByRole("table", { name: text["reports.certificateFees"] });
  const line = fees.getByRole("row").filter({ hasText: KIND });
  await expect(line).toContainText(`${text["reports.feeConfirmedAmount"]}: ٢٥٬٠٠٠ ج.س`);
  expect(await violations(page)).toEqual([]);
  await line.getByRole("link", { name: `${KIND} · ج.س · ${text["reports.feeConfirmed"]}: ١` }).click();
  const row = page.getByRole("row").filter({ hasText: NAME });
  await expect(row).toContainText("٢٥٬٠٠٠ ج.س");
  await row.getByRole("link").first().click();
  await expect(page).toHaveURL(request);
  await signOut(page);
});

test("the registrar records the printing and the delivery, and every office's step is tracked", async ({
  page,
}) => {
  await signIn(page, PEOPLE.registrarIt);
  await page.goto(request);
  await page.getByRole("button", { name: text["certificates.printSubmit"] }).click();
  await expect(page.getByText(text["certificate.printed"]).first()).toBeVisible();
  await page.getByRole("textbox", { name: new RegExp(`^${text["certificates.receivedBy"]}`) }).fill(NAME);
  await page.getByRole("button", { name: text["certificates.deliverSubmit"] }).click();
  await expect(page.getByText(text["certificate.delivered"]).first()).toBeVisible();

  const steps = page.getByRole("list", { name: text["certificates.tracking"] }).getByRole("listitem");
  for (const [status, office, who] of [
    ["certificate.finance_review", "التسجيل", PEOPLE.registrarIt.name],
    ["certificate.cleared", "المالية", PEOPLE.finance.name],
    ["certificate.academic_review", "التسجيل", PEOPLE.registrarIt.name],
    ["certificate.eligible", "الشؤون العلمية", PEOPLE.academic.name],
    ["certificate.fee_due", "التسجيل", PEOPLE.registrarIt.name],
    ["certificate.ready_to_print", "المالية", PEOPLE.finance.name],
    ["certificate.printed", "التسجيل", PEOPLE.registrarIt.name],
    ["certificate.delivered", "التسجيل", PEOPLE.registrarIt.name],
  ] as const) {
    await expect(steps.filter({ hasText: `${text[status]} · ${office} · ${who}` })).toHaveCount(1);
  }
  expect(await violations(page)).toEqual([]);

  const report = await tracking(page);
  await report.getByRole("link", { name: `${text["certificate.delivered"]}: ١` }).click();
  await openFromList(page);
  await signOut(page);
});
