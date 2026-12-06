import { expect, test } from "@playwright/test";
import type { Page } from "@playwright/test";

import { PEOPLE, signIn, signOut, text, violations } from "./support/app";
import { fillAdmission } from "./support/students";

const YEAR = "2030-2031";
const STUDENT = "منصور عبد الرحيم آدم";

/** An amount field is named by its label and its currency together. */
function amount(page: Page, label: string, currency: "SDG" | "USD") {
  return page.getByRole("textbox", { name: `${label} ${text[`currency.${currency}`]}` });
}

/** A year of its own, with computer science priced for its cohort. */
async function openPricedYear(page: Page) {
  await signIn(page, PEOPLE.chief);
  await page.goto("/college/years/new");
  await page.getByLabel(text["yearNew.startYear"]).fill("2030");
  for (const currency of ["SDG", "USD"] as const) {
    await amount(page, text["yearNew.fee"], currency).fill("100");
  }
  await page.getByRole("button", { name: text["yearNew.submit"] }).click();
  await expect(page.getByText(text["year.created"])).toBeVisible();
  await page.goto("/college");
  await page.getByRole("link", { name: text["years.programs"] }).click();
  await page.getByLabel(text["programs.department"]).selectOption({ label: "تقانة المعلومات" });
  await page.getByRole("link", { name: /علوم الحاسوب/ }).click();
  await page.getByLabel(text["tariff.cohort"], { exact: true }).selectOption({ label: YEAR });
  await amount(page, text["tariff.amount"], "SDG").fill("600000");
  await amount(page, text["tariff.amount"], "USD").fill("600");
  await page.getByRole("button", { name: text["tariff.submit"] }).click();
  await expect(page.getByText(text["tariff.saved"])).toBeVisible();
  await signOut(page);
}

test("the close suspends a student who paid nothing of the year, and the registrar lifts it", async ({
  page,
}) => {
  await openPricedYear(page);

  // Admitted in the year's cohort and registered in both its terms, paying nothing.
  await signIn(page, PEOPLE.registrarIt);
  await page.goto("/students/new");
  await fillAdmission(page, {
    nameAr: STUDENT,
    nameEn: "Mansour Abdelrahim Adam",
    idNo: "P0100047",
    certificate: "شهادة سودانية (ج.س)",
  });
  await page.getByLabel(text["enrollment.admissionYear"], { exact: true }).selectOption({ label: YEAR });
  await page.getByRole("button", { name: text["admit.submit"] }).click();
  await expect(page.getByText(text["student.admitted"])).toBeVisible();
  const file = page.url();
  const enrollment = page.getByRole("region", { name: `${text["enrollment.title"]}: علوم الحاسوب` });
  for (const half of ["الفصل الأول", "الفصل الثاني"]) {
    await enrollment.getByRole("link", { name: text["enrollment.register"] }).click();
    await page
      .getByLabel(text["register.term"], { exact: true })
      .selectOption({ label: `${half} ${YEAR}` });
    await page.getByRole("button", { name: text["register.submit"] }).click();
    await expect(page.getByText(text["register.done"])).toBeVisible();
  }
  await signOut(page);

  // The close names them before, warns of it, and suspends them on its reference.
  await signIn(page, PEOPLE.chief);
  await page.goto("/college");
  await page.getByRole("link", { name: new RegExp(YEAR) }).click();
  await page
    .getByRole("region", { name: text["year.actions"] })
    .getByRole("link", { name: text["close.title"] })
    .click();
  const listed = page.getByRole("list", { name: `${text["close.toSuspend"]}: 1` });
  await expect(listed).toContainText(STUDENT);
  expect(await violations(page)).toEqual([]);
  await page.getByLabel(text["close.reference"]).fill("محضر إقفال اصطناعي 2030");
  await page.getByRole("button", { name: text["close.submit"] }).click();
  const dialog = page.getByRole("dialog");
  await expect(dialog).toContainText(text["close.confirmSuspend"]);
  await dialog.getByRole("button", { name: text["close.submit"] }).click();
  await expect(page.getByText(text["year.closedDone"])).toBeVisible();
  await expect(page.getByText(text["year.closedSuspended"])).toBeVisible();
  await signOut(page);

  // In the file: suspended, on the close's reference, with nothing but the lift or a withdrawal.
  await signIn(page, PEOPLE.registrarIt);
  await page.goto(file);
  await expect(
    enrollment.getByText(text["enrollment.financially_suspended"], { exact: true }),
  ).toBeVisible();
  const suspension = enrollment.getByRole("article", { name: "إيقاف مالي" });
  await expect(suspension).toContainText("محضر إقفال اصطناعي 2030");
  await expect(enrollment.getByRole("link", { name: text["enrollment.register"] })).toHaveCount(0);
  await expect(enrollment.getByRole("link", { name: text["enrollment.issuePermit"] })).toHaveCount(0);
  await expect(enrollment.getByRole("link", { name: text["decisions.freeze"] })).toHaveCount(0);
  expect(await violations(page)).toEqual([]);

  // Lifted on a reference: active again, and the decisions say both.
  await enrollment.getByRole("link", { name: text["decisions.unsuspend"] }).click();
  await expect(page.getByRole("heading", { level: 1, name: text["unsuspend.title"] })).toBeVisible();
  await page.getByLabel(text["decisions.reason"]).fill("تعهد بالسداد");
  await page.getByRole("button", { name: text["unsuspend.submit"] }).click();
  await expect(page.getByText(text["field.required"])).toBeVisible();
  await page.getByLabel(text["decisions.reference"], { exact: true }).fill("قرار المسجل الاصطناعي 5");
  expect(await violations(page)).toEqual([]);
  await page.getByRole("button", { name: text["unsuspend.submit"] }).click();

  await expect(page.getByText(text["decisions.decided"])).toBeVisible();
  await expect(
    enrollment.getByText(text["enrollment.financially_suspended"], { exact: true }),
  ).toHaveCount(0);
  await expect(enrollment.getByRole("article", { name: "رفع الإيقاف المالي" })).toContainText(
    "قرار المسجل الاصطناعي 5",
  );
  await expect(enrollment.getByRole("link", { name: text["decisions.freeze"] })).toBeVisible();
});
