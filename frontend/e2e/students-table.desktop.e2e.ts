import { expect, test } from "@playwright/test";

import { PEOPLE, signIn, text } from "./support/app";
import { admit } from "./support/students";

test("on a wide screen the students are a table, each name leading to the file", async ({ page }) => {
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
  // No sideways scrolling: the table fits the page beside the side list.
  const scrolls = await page.evaluate(
    () => document.documentElement.scrollWidth > document.documentElement.clientWidth,
  );
  expect(scrolls).toBe(false);

  await row.getByRole("link", { name: "نهى الصادق الطيب" }).click();
  await expect(page.getByRole("heading", { level: 1, name: "نهى الصادق الطيب" })).toBeVisible();
});
