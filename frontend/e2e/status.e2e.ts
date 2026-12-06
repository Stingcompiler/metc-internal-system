import { expect, test } from "@playwright/test";
import type { Page } from "@playwright/test";

import { PEOPLE, signIn, signOut, text, violations, visit } from "./support/app";
import { admit } from "./support/students";

const FIRST_TERM = "الفصل الأول 2026-2027";

/**
 * The first term began in September, so what a request asks for is known from its start,
 * and the year has its withdrawal fee.
 */
async function startFirstTerm(page: Page) {
  await signIn(page, PEOPLE.chief);
  await page.goto("/college");
  await page.getByRole("link", { name: /2026-2027/ }).click();
  await page.getByRole("link", { name: `${text["year.setDates"]}: الفصل الأول` }).click();
  await page.getByLabel(text["year.start"]).fill("2026-09-01");
  await page.getByRole("button", { name: text["termDates.submit"] }).click();
  await expect(page.getByText("1 سبتمبر 2026").first()).toBeVisible();
  const fee = page.getByRole("region", { name: text["withdrawalFee.heading"] });
  await fee.getByRole("link", { name: text["withdrawalFee.change"] }).click();
  for (const [label, sdg, usd] of [
    [text["withdrawalFee.before"], "20000", "20"],
    [text["withdrawalFee.after"], "30000", "30"],
  ] as const) {
    await page.getByRole("textbox", { name: `${label} ${text["currency.SDG"]}` }).fill(sdg);
    await page.getByRole("textbox", { name: `${label} ${text["currency.USD"]}` }).fill(usd);
  }
  await page.getByRole("button", { name: text["withdrawalFee.submit"] }).click();
  await expect(page.getByText(text["withdrawalFee.saved"])).toBeVisible();
  await signOut(page);
}

test("a registrar asks a freeze and cancels it, records a withdrawal, brings the student back, and asks one by choice", async ({
  page,
}) => {
  await startFirstTerm(page);
  await signIn(page, PEOPLE.registrarIt);
  await admit(page, {
    nameAr: "هالة عثمان إبراهيم",
    nameEn: "Hala Osman Ibrahim",
    idNo: "P0100031",
    certificate: "شهادة سودانية (ج.س)",
  });
  const file = page.url();
  const enrollment = page.getByRole("region", { name: `${text["enrollment.title"]}: علوم الحاسوب` });
  await enrollment.getByRole("link", { name: text["enrollment.register"] }).click();
  await page.getByLabel(text["register.term"], { exact: true }).selectOption({ label: FIRST_TERM });
  await page.getByRole("button", { name: text["register.submit"] }).click();
  await expect(page.getByText(text["register.done"])).toBeVisible();
  await expect(enrollment.getByText(text["decisions.none"])).toBeVisible();

  // A freeze in the term the student is in: after its start, what the term asks for is owed first.
  await enrollment.getByRole("link", { name: text["decisions.freeze"] }).click();
  await expect(page.getByRole("heading", { level: 1, name: text["freeze.title"] })).toBeVisible();
  await expect(page.getByText(FIRST_TERM)).toBeVisible();
  expect(await violations(page)).toEqual([]);
  await page.getByLabel(text["decisions.reason"]).fill("ظروف أسرية اصطناعية");
  await page.getByRole("button", { name: text["decisions.submit"] }).click();

  await expect(page.getByText(text["decisions.requested"])).toBeVisible();
  await expect(enrollment.getByText(text["enrollment.requestPending"])).toBeVisible();
  const freeze = enrollment.getByRole("article", { name: "تجميد" });
  await expect(freeze.getByText(text["decision.awaiting_payment"])).toBeVisible();
  await expect(freeze).toContainText("بعد الحد الفاصل");
  await expect(enrollment.getByRole("link", { name: text["decisions.withdraw"] })).toHaveCount(0);
  await expect(enrollment.getByRole("link", { name: text["decisions.freeze"] })).toHaveCount(0);
  expect(await violations(page)).toEqual([]);

  // Its permit is collected or cancelled with the request, not on its own.
  await freeze.getByRole("list", { name: text["decisions.permits"] }).getByRole("link").click();
  await expect(page.getByText(text["permit.ofRequest"])).toBeVisible();
  await expect(page.getByRole("button", { name: text["permit.cancel"] })).toHaveCount(0);
  await page.getByRole("link", { name: text["permit.openFile"] }).click();

  // Cancelled on a reason: the request and its permit stay, both cancelled.
  await freeze.getByRole("button", { name: text["decisions.cancel"] }).click();
  const dialog = page.getByRole("dialog");
  await dialog.getByLabel(text["decisions.cancelReason"]).fill("عدل الطالب عن التجميد");
  await dialog.getByRole("button", { name: text["decisions.cancel"] }).click();
  await expect(dialog).toHaveCount(0);
  await expect(freeze.getByText(text["decision.cancelled"])).toHaveCount(2);
  await expect(freeze).toContainText("عدل الطالب عن التجميد");
  await expect(enrollment.getByText(text["enrollment.requestPending"])).toHaveCount(0);

  // A withdrawal on dropout is recorded on its reference and decided at once.
  await enrollment.getByRole("link", { name: text["decisions.withdraw"] }).click();
  // Its own words, not the bank withdrawal's that once shared its keys.
  await expect(page.getByRole("heading", { level: 1, name: "طلب انسحاب" })).toBeVisible();
  await page.getByLabel(text["withdraw.cause"]).selectOption({ label: text["withdraw.cause.dropout"] });
  await page.getByLabel(text["decisions.reason"]).fill("انقطع عن الدراسة");
  await page.getByLabel(text["decisions.reference"], { exact: true }).fill("خطاب القسم الاصطناعي 7");
  expect(await violations(page)).toEqual([]);
  await page.getByRole("button", { name: text["decisions.submit"] }).click();

  await expect(page.getByText(text["decisions.decided"])).toBeVisible();
  await expect(enrollment.getByText(text["enrollment.withdrawn"], { exact: true })).toBeVisible();
  const dropout = enrollment.getByRole("article", { name: "انسحاب" });
  await expect(dropout.getByText(text["decision.approved"])).toBeVisible();
  await expect(dropout).toContainText("خطاب القسم الاصطناعي 7");

  // Back from the withdrawal, active again, and the file says so after a reload.
  await enrollment.getByRole("link", { name: text["decisions.return"] }).click();
  await page.getByLabel(text["decisions.reason"]).fill("عاد إلى الدراسة");
  await page.getByLabel(text["decisions.reference"], { exact: true }).fill("قرار العودة الاصطناعي 2");
  await page.getByRole("button", { name: text["return.submit"] }).click();
  await expect(page.getByText(text["decisions.decided"])).toBeVisible();
  await page.goto(file);
  await expect(enrollment.getByRole("article")).toHaveCount(3);
  await expect(enrollment.getByText(text["enrollment.withdrawn"], { exact: true })).toHaveCount(0);
  await expect(enrollment.getByRole("link", { name: text["decisions.freeze"] })).toBeVisible();
  expect(await violations(page)).toEqual([]);

  // By choice: the year's fee after the cutoff, on a permit, approved when it is collected.
  await enrollment.getByRole("link", { name: text["decisions.withdraw"] }).click();
  await page
    .getByLabel(text["withdraw.cause"])
    .selectOption({ label: text["withdraw.cause.voluntary"] });
  await expect(page.getByLabel(text["withdraw.term"])).toHaveValue(/^\d+$/);
  await page.getByLabel(text["decisions.reason"]).fill("سفر للخارج");
  expect(await violations(page)).toEqual([]);
  await page.getByRole("button", { name: text["decisions.submit"] }).click();
  await expect(page.getByText(text["decisions.requested"])).toBeVisible();
  const voluntary = enrollment.getByRole("article").first();
  await expect(voluntary).toContainText(text["withdraw.cause.voluntary"]);
  await expect(voluntary).toContainText("بعد الحد الفاصل");
  await expect(voluntary.getByText(text["decision.awaiting_payment"])).toBeVisible();
  await expect(
    voluntary.getByRole("list", { name: text["decisions.permits"] }),
  ).toContainText("30,000 ج.س");

  // The registry's report counts the dropout and the return, and opens the dropout by name.
  await visit(page, "nav.reports");
  const changes = page.getByRole("region", { name: text["reports.statusChanges"] });
  await expect(
    changes.getByRole("link", { name: new RegExp(`^علوم الحاسوب · ${text["reports.changes.returned"]}: `) }),
  ).toBeVisible();
  expect(await violations(page)).toEqual([]);
  await changes
    .getByRole("link", { name: new RegExp(`^علوم الحاسوب · ${text["reports.changes.dropout"]}: `) })
    .click();
  await expect(
    page.getByRole("heading", { level: 1, name: text["reports.changesBehind"] }),
  ).toBeVisible();
  await expect(page.getByLabel(text["reports.filters"])).toContainText(text["reports.changes.dropout"]);
  const row = page.getByRole("row", { name: /هالة عثمان إبراهيم/ });
  await expect(row).toContainText("خطاب القسم الاصطناعي 7");
  await expect(row).toContainText("انقطع عن الدراسة");
  expect(await violations(page)).toEqual([]);
  await row.getByRole("link", { name: "هالة عثمان إبراهيم" }).click();
  await expect(page).toHaveURL(file);

  // The withdrawal by choice waits for its fee, and the registry sees it with its permit.
  await visit(page, "nav.reports");
  const awaiting = page.getByRole("region", { name: text["reports.awaiting"] });
  const waiting = awaiting.getByRole("row", { name: /هالة عثمان إبراهيم/ });
  await expect(waiting).toContainText("سفر للخارج");
  await expect(waiting).toContainText("30,000 ج.س");
  await expect(waiting).toContainText(text["permit.issued"]);
  expect(await violations(page)).toEqual([]);
  await waiting.getByRole("link", { name: /^\d+$/ }).click();
  await expect(page).toHaveURL(/\/permits\/\d+$/);
  await expect(page.getByText("30,000 ج.س").first()).toBeVisible();
});
