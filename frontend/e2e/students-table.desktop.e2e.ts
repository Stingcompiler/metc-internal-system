import { expect, test } from "@playwright/test";

import { PEOPLE, signIn, text } from "./support/app";
import { admit } from "./support/students";

test("on a wide screen the students are a table, narrowed by what is owed, each name leading to the file", async ({ page }) => {
  await signIn(page, PEOPLE.registrarIt);
  // The end-to-end seed opens no file: one is admitted first.
  await admit(page, {
    nameAr: "نهى الصادق الطيب",
    nameEn: "Noha Alsadig Altayeb",
    idNo: "P0900001",
    certificate: "شهادة سودانية (ج.س)",
  });
  await page.goto("/students");

  const table = page.getByRole("table", { name: text["students.list"] });
  await expect(table).toBeVisible();
  await expect(page.getByRole("list", { name: text["students.list"] })).toHaveCount(0);
  await expect(table.getByRole("columnheader", { name: text["students.col.owed"] })).toBeVisible();
  const row = table.getByRole("row").filter({ hasText: "نهى الصادق الطيب" });
  await expect(row).toContainText("علوم الحاسوب");
  await expect(row).toContainText("2026-2027");
  // A program and a status read on one line, never broken across two.
  const oneLine = (cell: Element) => getComputedStyle(cell).whiteSpace === "nowrap";
  expect(await row.getByRole("cell", { name: "علوم الحاسوب" }).evaluate(oneLine)).toBe(true);
  const badges = row.locator("[data-tone]");
  await expect(badges.first()).toBeVisible();
  expect(await badges.evaluateAll((all) => all.every((badge) => getComputedStyle(badge).whiteSpace === "nowrap"))).toBe(true);
  // No sideways scrolling, of the page or of the table in its box: it fits beside the side list.
  const scrolls = await page.evaluate(
    () => document.documentElement.scrollWidth > document.documentElement.clientWidth,
  );
  expect(scrolls).toBe(false);
  const box = page.getByRole("group", { name: text["students.list"] });
  expect(await box.evaluate((el) => el.scrollWidth <= el.clientWidth)).toBe(true);
  // Narrower, beside the same side list, eight columns would not fit: the students are cards.
  await page.setViewportSize({ width: 1279, height: 800 });
  await expect(page.getByRole("list", { name: text["students.list"] })).toBeVisible();
  await expect(table).toHaveCount(0);
  await page.setViewportSize({ width: 1280, height: 800 });
  await expect(table).toBeVisible();

  // Found alone, whatever other files the run left: admitted and never registered, she owes
  // nothing, so the list's sum says so and no one on it owes.
  await page.getByRole("searchbox", { name: text["students.search"] }).fill("نهى الصادق الطيب");
  await page.getByRole("button", { name: text["common.search"] }).click();
  await expect(table.getByRole("rowheader")).toHaveCount(1);
  await expect(page.getByText(text["filters.nothingOwed"])).toBeVisible();
  const filters = page.getByRole("region", { name: text["filters.title"] });
  const owed = filters.getByRole("group", { name: text["filters.owed"] });
  await owed.getByRole("button", { name: text["filters.owes"] }).click();
  await expect(page.getByText(text["students.noMatch"])).toBeVisible();
  await owed.getByRole("button", { name: text["filters.owesNothing"] }).click();
  await expect(row).toBeVisible();
  // Ordered by what is owed, the same student is still there, read where that is known.
  await filters
    .getByRole("group", { name: text["filters.order"] })
    .getByRole("button", { name: text["filters.byOwed"] })
    .click();
  await expect(row).toBeVisible();
  await page.getByRole("button", { name: text["filters.clear"] }).click();
  await expect(owed.getByRole("button", { name: text["filters.all"] })).toHaveAttribute("aria-pressed", "true");

  await row.getByRole("link", { name: "نهى الصادق الطيب" }).click();
  await expect(page.getByRole("heading", { level: 1, name: "نهى الصادق الطيب" })).toBeVisible();
});
