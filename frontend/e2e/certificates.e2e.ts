/**
 * A certificate request through the registry and finance, as each office reads it in its
 * reports: the registrar opens the request and sends it to finance, finance reviews what
 * the student owes, and finance's clearance report counts the review under the request's
 * kind and opens it.
 *
 * The kind is new to this run, so the counts are this test's alone.
 */
import { expect, test } from "@playwright/test";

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
