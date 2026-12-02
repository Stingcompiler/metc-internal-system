import { expect, test } from "@playwright/test";

import { PEOPLE, signIn, signOut, text, violations } from "./support/app";
import { admit } from "./support/students";

test("the finance manager opens the box with what is counted, and a difference stays with its reason", async ({
  page,
}) => {
  await signIn(page, PEOPLE.finance);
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
  await expect(page.getByText(text["cash.open"], { exact: true })).toBeVisible();
  const held = page.getByRole("region", { name: "ج.س" });
  await expect(held).toContainText("فكّة أودعها المدير المالي");
  await expect(held).toContainText(`${text["cash.expectedNow"]}٢٬٥٠٠ ج.س`);
  await expect(page.getByText(text["cash.noMovements"])).toBeVisible();
  expect(await violations(page)).toEqual([]);

  // Held by the server: the box is open today, and a second opening is not offered.
  await page.goto("/treasury");
  await expect(today.getByText(text["cash.open"], { exact: true })).toBeVisible();
  await expect(today).toContainText("٢٬٥٠٠ ج.س");
  await expect(today.getByRole("link", { name: text["cash.openBox"] })).toHaveCount(0);
});

test("the finance manager collects a permit the registrar issued, into the open box", async ({
  page,
}) => {
  await signIn(page, PEOPLE.registrarIt);
  await admit(page, {
    nameAr: "أمل يوسف الطيب",
    nameEn: "Amal Yousif Altayeb",
    idNo: "P0100006",
    certificate: "شهادة غير سودانية (دولار)",
  });
  const enrollment = page.getByRole("region", { name: `${text["enrollment.title"]}: علوم الحاسوب` });
  await enrollment.getByRole("link", { name: text["enrollment.register"] }).click();
  await page
    .getByLabel(text["register.term"], { exact: true })
    .selectOption({ label: "الفصل الأول 2026-2027" });
  await page.getByRole("button", { name: text["register.submit"] }).click();
  await expect(page.getByText(text["register.done"])).toBeVisible();
  await enrollment.getByRole("link", { name: text["enrollment.issuePermit"] }).click();
  await page.getByRole("button", { name: text["issue.submit"] }).click();
  await expect(page.getByText(text["permit.issuedDone"])).toBeVisible();
  const permit = page.url();
  await signOut(page);

  await signIn(page, PEOPLE.finance);
  await page.goto(permit);
  await page.getByRole("link", { name: text["permit.collect"] }).click();
  const cash = page.getByRole("textbox", { name: new RegExp(text["collect.cash"]) });
  // Part of the permit is not taken.
  await cash.fill("300");
  await page.getByRole("button", { name: text["collect.submit"] }).click();
  await expect(page.getByText(text["collect.wholeOnly"])).toBeVisible();
  expect(await violations(page)).toEqual([]);
  await cash.fill("350");
  await page.getByRole("button", { name: text["collect.submit"] }).click();

  await expect(page.getByText(text["receipt.collectedDone"])).toBeVisible();
  await expect(page.getByRole("heading", { level: 1, name: /^إيصال \d+$/ })).toBeVisible();
  const paid = page.getByRole("region", { name: text["receipt.allocations"] });
  await expect(paid.getByRole("listitem")).toHaveCount(2);
  // The first term is paid; the second, raised with it, is still owed.
  await expect(paid).toContainText(`${text["receipt.remainingNow"]}: ٣٥٠ دولار`);
  expect(await violations(page)).toEqual([]);
  const receipt = page.url();

  // The cash is in today's box, against this receipt.
  await page
    .getByRole("region", { name: text["receipt.details"] })
    .locator('a[href^="/treasury/sessions/"]')
    .click();
  await expect(page.getByRole("region", { name: "دولار" })).toContainText(
    `${text["cash.in"]}٣٥٠ دولار`,
  );
  await expect(page.getByRole("list", { name: text["cash.ledger"] })).toContainText("٣٥٠ دولار");

  // The permit is collected once, and leads to its receipt.
  await page.goto(permit);
  await expect(page.getByText(text["permit.collected"], { exact: true })).toBeVisible();
  await expect(page.getByRole("link", { name: text["permit.collect"] })).toHaveCount(0);
  await page.getByRole("link", { name: /^إيصال \d+$/ }).click();
  await expect(page).toHaveURL(receipt);
});
