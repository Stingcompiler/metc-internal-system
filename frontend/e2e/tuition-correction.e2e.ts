import { expect, test } from "@playwright/test";

import { PEOPLE, signIn, text, violations } from "./support/app";
import { admit } from "./support/students";

const PROGRAM = "علوم الحاسوب";

test("a registrar corrects a typed tuition, and the terms registered after take it", async ({
  page,
}) => {
  await signIn(page, PEOPLE.registrarIt);
  await admit(page, {
    nameAr: "هبة عمر الصديق",
    nameEn: "Hiba Omer Elsiddig",
    idNo: "P0100091",
    certificate: "شهادة سودانية (ج.س)",
  });
  const enrollment = page.getByRole("region", { name: `${text["enrollment.title"]}: ${PROGRAM}` });

  await enrollment.getByRole("link", { name: text["tuitionCorrection.title"] }).click();
  await expect(
    page.getByRole("heading", { level: 1, name: text["tuitionCorrection.title"] }),
  ).toBeVisible();
  await expect(page.getByText(text["tuitionCorrection.charged"])).toBeVisible();
  expect(await violations(page)).toEqual([]);
  await page
    .getByRole("textbox", {
      name: `${text["tuitionCorrection.amount"]} ${text["currency.SDG"]}`,
    })
    .fill("700000");
  await page.getByLabel(text["tuitionCorrection.reason"]).fill("خطأ في كتابة الرسوم عند القبول");
  await page.getByRole("button", { name: text["tuitionCorrection.submit"] }).click();

  await expect(page.getByText(text["tuitionCorrection.done"])).toBeVisible();
  const history = enrollment.getByRole("region", { name: text["tuitionCorrection.history"] });
  await expect(history).toContainText("خطأ في كتابة الرسوم عند القبول");
  await expect(history).toContainText("700,000 ج.س");

  // The term registered after the correction raises its tuition at the corrected amount.
  await enrollment.getByRole("link", { name: text["enrollment.register"] }).click();
  await page
    .getByLabel(text["register.term"], { exact: true })
    .selectOption({ label: "الفصل الأول 2026-2027" });
  await page.getByRole("button", { name: text["register.submit"] }).click();
  await expect(page.getByText(text["register.done"])).toBeVisible();
  // The tuition line itself: the term's total holds the registration share too.
  const term = enrollment.getByRole("region", { name: "الفصل الأول 2026-2027" });
  const tuitionLine = term.getByRole("listitem").filter({ hasText: "رسوم الدراسة" });
  await expect(tuitionLine).toContainText("350,000 ج.س");
  await expect(tuitionLine).not.toContainText("300,000");
  expect(await violations(page)).toEqual([]);
});
