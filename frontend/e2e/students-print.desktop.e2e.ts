import { expect, test } from "@playwright/test";

import { PEOPLE, signIn, text } from "./support/app";
import { admit } from "./support/students";

test("the student list prints across an A4 sheet, the whole width its own, the totals once", async ({ page }) => {
  await signIn(page, PEOPLE.registrarIt);
  // The end-to-end seed opens no file: one is admitted first.
  await admit(page, {
    nameAr: "رحاب عثمان الأمين",
    nameEn: "Rehab Osman Alamin",
    idNo: "P0900411",
    certificate: "شهادة سودانية (ج.س)",
  });
  await page.goto("/students");
  // Narrowed to this student alone: the other files of the run stay off the sheet.
  await page.getByLabel(text["students.search"]).fill("رحاب عثمان الأمين");
  await page.getByRole("button", { name: text["common.search"] }).click();
  await expect(page.getByRole("status").filter({ hasText: text["students.count"] })).toContainText("1");
  await page.getByRole("link", { name: text["students.print"] }).click();
  await expect(page).toHaveURL(/\/students\/print\?q=/);
  await expect(page.getByRole("heading", { name: text["print.studentsTitle"] })).toBeVisible();
  const table = page.getByRole("table");
  await expect(table.getByRole("row").filter({ hasText: "رحاب عثمان الأمين" })).toBeVisible();
  await expect(table.getByRole("rowheader", { name: text["print.totalOwed"] }).first()).toBeVisible();
  // A footer prints on every sheet: the totals are the last rows instead.
  await expect(table.locator("tfoot")).toHaveCount(0);

  await page.emulateMedia({ media: "print" });
  // The menus' column and the header give their width to the list.
  await expect(page.locator("aside")).toBeHidden();
  await expect(page.locator("header")).toBeHidden();
  const width = await table.evaluate((element) => element.getBoundingClientRect().width);
  expect(width).toBeGreaterThan(1100);

  // Every sheet across, and no empty one before the list: one row fits on one.
  const pdf = (await page.pdf({ preferCSSPageSize: true })).toString("latin1");
  const sheets = [...pdf.matchAll(/\/MediaBox\s*\[\s*0 0 ([\d.]+) ([\d.]+)\s*\]/g)];
  expect(sheets.length).toBeGreaterThan(0);
  for (const [, across, down] of sheets) {
    expect(Number(across)).toBeGreaterThan(Number(down));
  }
  expect(pdf.match(/\/Type\s*\/Page(?!s)/g)).toHaveLength(1);
});
