import { expect, test } from "@playwright/test";

import { PEOPLE, signIn, text, violations } from "./support/app";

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
