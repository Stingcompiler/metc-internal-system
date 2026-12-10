import { expect, test } from "@playwright/test";
import type { Page } from "@playwright/test";

import { PEOPLE, signIn, signOut, text, violations } from "./support/app";
import { admit } from "./support/students";

const FROM = "علوم الحاسوب";
const TO = "هندسة البرمجيات";

/** An amount field is named by its label and its currency together. */
function amount(page: Page, label: string, currency: "SDG" | "USD") {
  return page.getByRole("textbox", { name: `${label} ${text[`currency.${currency}`]}` });
}

/** A second program in the department, priced for the cohort at 400,000 a year. */
async function addProgram(page: Page) {
  await signIn(page, PEOPLE.chief);
  await page.goto("/college/programs/new");
  await page.getByLabel(text["programs.department"]).selectOption({ label: "تقانة المعلومات" });
  await page.getByLabel(text["programNew.name"]).fill(TO);
  await page.getByLabel(text["programNew.degree"]).selectOption("bachelor");
  await page.getByLabel(text["programNew.lastSemester"]).fill("٨");
  await page.getByRole("button", { name: text["programNew.submit"] }).click();
  await expect(page.getByText(text["program.created"])).toBeVisible();
  await page.getByLabel(text["tariff.cohort"], { exact: true }).selectOption({ label: "2026-2027" });
  await amount(page, text["tariff.amount"], "SDG").fill("400000");
  await amount(page, text["tariff.amount"], "USD").fill("400");
  await page.getByRole("button", { name: text["tariff.submit"] }).click();
  await expect(page.getByText(text["tariff.saved"])).toBeVisible();
  await signOut(page);
}

test("a registrar transfers a student to another program, and the file links both enrollments", async ({
  page,
}) => {
  await addProgram(page);
  await signIn(page, PEOPLE.registrarIt);
  await admit(page, {
    nameAr: "سارة محمد إبراهيم",
    nameEn: "Sara Mohamed Ibrahim",
    idNo: "P0100061",
    certificate: "شهادة سودانية (ج.س)",
  });
  const old = page.getByRole("region", { name: `${text["enrollment.title"]}: ${FROM}` });
  await old.getByRole("link", { name: text["enrollment.register"] }).click();
  await page
    .getByLabel(text["register.term"], { exact: true })
    .selectOption({ label: "الفصل الأول 2026-2027" });
  await page.getByRole("button", { name: text["register.submit"] }).click();
  await expect(page.getByText(text["register.done"])).toBeVisible();

  await old.getByRole("link", { name: text["decisions.transfer"] }).click();
  await expect(page.getByRole("heading", { level: 1, name: text["transfer.title"] })).toBeVisible();
  await page.getByLabel(text["transfer.program"]).selectOption({ label: `${TO} · تقانة المعلومات` });
  // The tuition starts from the new program's price for the cohort, in the pounds fixed at
  // admission, and the registrar types the student's own (2026-12-10).
  const tuition = amount(page, text["transfer.tuition"], "SDG");
  await expect(tuition).toHaveValue("400000.00");
  await tuition.fill("500000");
  await expect(page.getByText(text["transfer.money"])).toBeVisible();
  expect(await violations(page)).toEqual([]);
  await page.getByLabel(text["decisions.reason"]).fill("رغبة الطالبة بعد موافقة القسم");
  await page.getByRole("button", { name: text["transfer.submit"] }).click();
  await expect(page.getByText(text["field.required"])).toBeVisible();
  await page.getByLabel(text["decisions.reference"], { exact: true }).fill("قرار تحويل اصطناعي 11");
  await page.getByRole("button", { name: text["transfer.submit"] }).click();

  await expect(page.getByText(text["transfer.done"])).toBeVisible();
  // The old enrollment is transferred, decided at once on its reference, and asks nothing more.
  await expect(old.getByText(text["enrollment.transferred"], { exact: true })).toBeVisible();
  const decision = old.getByRole("article", { name: "تحويل داخلي" });
  await expect(decision.getByText(text["decision.approved"])).toBeVisible();
  await expect(decision).toContainText("قرار تحويل اصطناعي 11");
  for (const key of ["decisions.transfer", "decisions.withdraw", "decisions.freeze"] as const) {
    await expect(old.getByRole("link", { name: text[key] })).toHaveCount(0);
  }
  // Each enrollment names the other, and the new one studies the same term at the typed tuition.
  const fresh = page.getByRole("region", { name: `${text["enrollment.title"]}: ${TO}` });
  await expect(old.getByRole("link", { name: TO })).toHaveAttribute("href", /#enrollment-\d+$/);
  await expect(fresh.getByRole("link", { name: FROM })).toHaveAttribute("href", /#enrollment-\d+$/);
  await expect(fresh).toContainText("تحويل");
  await expect(fresh.getByRole("heading", { name: "الفصل الأول 2026-2027" })).toBeVisible();
  await expect(fresh).toContainText("250,000 ج.س");
  expect(await violations(page)).toEqual([]);
});
