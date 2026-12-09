import { expect, test } from "@playwright/test";
import type { Page } from "@playwright/test";

import { nav, PEOPLE, signIn, text, violations, visit } from "./support/app";

/** An amount field is named by its label and its currency together. */
function amount(page: Page, label: string, currency: "SDG" | "USD") {
  return page.getByRole("textbox", { name: `${label} ${text[`currency.${currency}`]}` });
}

test("the chief registrar opens a year and prices a program for its cohort", async ({ page }) => {
  await signIn(page, PEOPLE.chief);
  await visit(page, "nav.college");
  await expect(page.getByRole("link", { name: /2026-2027/ })).toContainText("100,000 ج.س");
  expect(await violations(page)).toEqual([]);

  // A fee that does not halve to the cent is refused by the server, in words.
  await page.getByRole("link", { name: text["years.new"] }).click();
  await page.getByLabel(text["yearNew.startYear"]).fill("٢٠٢٧");
  await amount(page, text["yearNew.fee"], "SDG").fill("120000.01");
  await amount(page, text["yearNew.fee"], "USD").fill("١٢٠");
  await page.getByRole("button", { name: text["yearNew.submit"] }).click();
  await expect(page.getByRole("alert")).toContainText("تُقسم على فصلين بالتساوي");
  expect(await violations(page)).toEqual([]);

  // Corrected, in Arabic-Indic digits with a thousands separator.
  await amount(page, text["yearNew.fee"], "SDG").fill("١٢٠٬٠٠٠");
  await page.getByLabel(text["yearNew.firstStart"]).fill("2027-09-01");
  await page.getByRole("button", { name: text["yearNew.submit"] }).click();
  await expect(page.getByText(text["year.created"])).toBeVisible();
  await expect(page.getByRole("heading", { level: 1, name: "2027-2028" })).toBeVisible();
  await expect(page.getByText("120,000 ج.س")).toBeVisible();
  await expect(page.getByText("120 دولار")).toBeVisible();
  await expect(page.getByText("1 سبتمبر 2027").first()).toBeVisible();
  expect(await violations(page)).toEqual([]);
  // The word about opening belongs to the moment after it: a reload does not repeat it.
  await page.reload();
  await expect(page.getByRole("heading", { level: 1, name: "2027-2028" })).toBeVisible();
  await expect(page.getByText(text["year.created"])).toHaveCount(0);

  // The same year cannot be opened twice; the refusal leads to the one that exists.
  await visit(page, "nav.college");
  await page.getByRole("link", { name: text["years.new"] }).click();
  await page.getByLabel(text["yearNew.startYear"]).fill("2027");
  await amount(page, text["yearNew.fee"], "SDG").fill("2");
  await amount(page, text["yearNew.fee"], "USD").fill("2");
  await page.getByRole("button", { name: text["yearNew.submit"] }).click();
  await page.getByRole("link", { name: text["yearNew.openExisting"] }).click();
  await expect(page.getByText("120,000 ج.س")).toBeVisible();

  // The cutoff of the first term is chosen; until then it was the start of the term.
  await page.getByRole("link", { name: `${text["year.setDates"]}: الفصل الأول` }).click();
  await expect(page.getByLabel(text["year.start"])).toHaveValue("2027-09-01");
  await page.getByLabel(text["year.cutoff"]).fill("2027-10-15");
  await page.getByRole("button", { name: text["termDates.submit"] }).click();
  await expect(page.getByText("15 أكتوبر 2027")).toBeVisible();

  // The flat withdrawal fee: none yet, then one before the cutoff and one after, in both currencies.
  const withdrawal = page.getByRole("region", { name: text["withdrawalFee.heading"] });
  await expect(withdrawal.getByText(text["withdrawalFee.none"])).toBeVisible();
  await withdrawal.getByRole("link", { name: text["withdrawalFee.change"] }).click();
  await amount(page, text["withdrawalFee.before"], "SDG").fill("٢٠٬٠٠٠");
  await amount(page, text["withdrawalFee.before"], "USD").fill("20");
  await amount(page, text["withdrawalFee.after"], "SDG").fill("50000");
  expect(await violations(page)).toEqual([]);
  await page.getByRole("button", { name: text["withdrawalFee.submit"] }).click();
  // One amount missing: nothing is sent, and the field says so.
  await expect(page.getByText(text["field.required"])).toBeVisible();
  await amount(page, text["withdrawalFee.after"], "USD").fill("٥٠");
  await page.getByRole("button", { name: text["withdrawalFee.submit"] }).click();
  await expect(page.getByText(text["withdrawalFee.saved"])).toBeVisible();
  await expect(withdrawal).toContainText("20,000 ج.س");
  await expect(withdrawal).toContainText("50 دولار");
  await page.reload();
  await expect(withdrawal).toContainText("50,000 ج.س");
  await expect(withdrawal).toContainText("20 دولار");

  // The seeded program without a tariff gets one for the new cohort.
  await visit(page, "nav.college");
  await page.getByRole("link", { name: text["years.programs"] }).click();
  await page.getByLabel(text["programs.department"]).selectOption({ label: "الهندسة الكهربائية" });
  await page.getByRole("link", { name: /الهندسة الكهربائية/ }).click();
  await expect(page.getByText(text["program.noTariff"])).toBeVisible();
  await page
    .getByLabel(text["tariff.cohort"], { exact: true })
    .selectOption({ label: "2027-2028" });
  await amount(page, text["tariff.amount"], "SDG").fill("٧٠٠٠٠٠");
  await amount(page, text["tariff.amount"], "USD").fill("700.5");
  await page.getByRole("button", { name: text["tariff.submit"] }).click();
  await expect(page.getByText(text["tariff.saved"])).toBeVisible();
  const tariffs = page.getByRole("region", { name: text["program.tariffs"] });
  await expect(tariffs).toContainText("700,000 ج.س");
  await expect(tariffs).toContainText("700.50 دولار");
  expect(await violations(page)).toEqual([]);

  // What was saved is what the server holds, not only what the screen kept.
  await page.reload();
  await expect(tariffs).toContainText("700.50 دولار");
});

test("a new program is added and the same one is refused the second time", async ({ page }) => {
  await signIn(page, PEOPLE.chief);
  await page.goto("/college/programs/new");
  const fill = async () => {
    await page.getByLabel(text["programs.department"]).selectOption({ label: "إدارة الأعمال" });
    await page.getByLabel(text["programNew.name"]).fill("المحاسبة");
    await page.getByLabel(text["programNew.degree"]).selectOption("diploma");
    await page.getByLabel(text["programNew.lastSemester"]).fill("٦");
    await page.getByRole("button", { name: text["programNew.submit"] }).click();
  };

  expect(await violations(page)).toEqual([]);
  await fill();
  await expect(page.getByText(text["program.created"])).toBeVisible();
  await expect(page.getByRole("heading", { level: 1, name: "المحاسبة" })).toBeVisible();

  await page.goto("/college/programs/new");
  await fill();
  await page.getByRole("link", { name: text["programNew.openExisting"] }).click();
  await expect(page.getByRole("heading", { level: 1, name: "المحاسبة" })).toBeVisible();
});

test("the chief registrar adds a department, a program under it, and then its code is fixed", async ({
  page,
}) => {
  await signIn(page, PEOPLE.chief);
  await visit(page, "nav.college");
  await page.getByRole("link", { name: text["departments.title"] }).click();
  await expect(page.getByRole("heading", { level: 1, name: text["departments.title"] })).toBeVisible();
  expect(await violations(page)).toEqual([]);

  const code = page.getByRole("textbox", { name: new RegExp(text["departments.code"]) });
  const name = page.getByRole("textbox", { name: new RegExp(text["departments.name"]) });
  // A code another department holds is refused by the server, under the field.
  await code.fill("it");
  await name.fill("التمريض");
  await page.getByRole("button", { name: text["departments.addSubmit"] }).click();
  await expect(page.getByText("الرمز IT لقسم «تقانة المعلومات» من قبل.")).toBeVisible();

  await code.fill("nur");
  await page.getByRole("button", { name: text["departments.addSubmit"] }).click();
  await expect(page.getByText(`${text["departments.added"]} «التمريض (NUR)»`)).toBeVisible();

  await page.getByRole("link", { name: text["programNew.title"] }).click();
  // The departments page has its own fields named with «القسم»: wait for the program form.
  await expect(page.getByRole("heading", { level: 1, name: text["programNew.title"] })).toBeVisible();
  await page.getByLabel(text["programs.department"]).selectOption({ label: "التمريض" });
  await page.getByLabel(text["programNew.name"]).fill("التمريض العام");
  await page.getByLabel(text["programNew.degree"]).selectOption("diploma");
  await page.getByLabel(text["programNew.lastSemester"]).fill("6");
  await page.getByRole("button", { name: text["programNew.submit"] }).click();
  await expect(page.getByRole("heading", { level: 1, name: "التمريض العام" })).toBeVisible();

  // With a program in it the code is in its students' numbers: only the name is offered.
  await page.goto("/college/departments");
  const row = page.getByRole("listitem").filter({ hasText: "(NUR)" });
  await expect(row).toContainText(`${text["departments.programCount"]}: 1`);
  await row.getByRole("button", { name: text["departments.edit"] }).click();
  await expect(row.getByRole("textbox", { name: new RegExp(text["departments.newCode"]) })).toHaveCount(0);
  await row.getByRole("button", { name: text["common.cancel"] }).click();

  // Stopped, it leaves the department choices of a new program.
  await row.getByRole("button", { name: text["departments.stop"] }).click();
  await expect(row.getByText(text["department.inactive"])).toBeVisible();
  expect(await violations(page)).toEqual([]);
  await page.goto("/college/programs/new");
  await expect(page.getByLabel(text["programs.department"]).locator("option", { hasText: "التمريض" })).toHaveCount(0);
});

test("a department registrar is not offered the college directory and cannot open it", async ({
  page,
}) => {
  await signIn(page, PEOPLE.registrarIt);

  await expect(nav(page).getByRole("link", { name: text["nav.college"] })).toHaveCount(0);
  await page.goto("/college/years/new");
  await expect(page.getByRole("heading", { name: text["home.roles"] })).toBeVisible();
});
