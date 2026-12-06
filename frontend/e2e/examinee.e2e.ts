import { expect, test } from "@playwright/test";
import type { Page } from "@playwright/test";

import { PEOPLE, signIn, signOut, text, violations } from "./support/app";
import { admit } from "./support/students";

const YEAR = "2026-2027";
const FIRST_TERM = `الفصل الأول ${YEAR}`;

/** An amount field is named by its label and its currency together. */
function amount(page: Page, label: string, currency: "SDG" | "USD") {
  return page.getByRole("textbox", { name: `${label} ${text[`currency.${currency}`]}` });
}

test("a registrar marks an external examinee, issues the exam permit alone, and ends the status", async ({
  page,
}) => {
  // The chief registrar sets the year's exam fee from its page.
  await signIn(page, PEOPLE.chief);
  await page.goto("/college");
  await page.getByRole("link", { name: new RegExp(YEAR) }).click();
  await page
    .getByRole("region", { name: text["examFee.heading"] })
    .getByRole("link", { name: text["examFee.change"] })
    .click();
  await amount(page, text["examFee.amount"], "SDG").fill("30000");
  await amount(page, text["examFee.amount"], "USD").fill("30");
  expect(await violations(page)).toEqual([]);
  await page.getByRole("button", { name: text["examFee.submit"] }).click();
  await expect(page.getByText(text["examFee.saved"])).toBeVisible();
  await expect(page.getByRole("region", { name: text["examFee.heading"] })).toContainText(
    "30,000 ج.س",
  );
  await signOut(page);

  // A new student of the year's cohort sits its exams from outside.
  await signIn(page, PEOPLE.registrarIt);
  await admit(page, {
    nameAr: "حامد يوسف الأمين",
    nameEn: "Hamid Yousif Alamin",
    idNo: "P0100051",
    certificate: "شهادة سودانية (ج.س)",
  });
  const file = page.url();
  const enrollment = page.getByRole("region", { name: `${text["enrollment.title"]}: علوم الحاسوب` });
  await enrollment.getByRole("link", { name: text["examinee.mark"] }).click();
  await expect(page.getByRole("heading", { level: 1, name: text["examineeMark.title"] })).toBeVisible();
  await page.getByLabel(text["examineeMark.year"], { exact: true }).selectOption({ label: YEAR });
  await page.getByLabel(text["decisions.reason"]).fill("يجلس لامتحان مادتين رسب فيهما");
  await page.getByRole("button", { name: text["examineeMark.submit"] }).click();
  await expect(page.getByText(text["field.required"])).toBeVisible();
  await page.getByLabel(text["decisions.reference"], { exact: true }).fill("طلب اصطناعي 51");
  expect(await violations(page)).toEqual([]);
  await page.getByRole("button", { name: text["examineeMark.submit"] }).click();

  await expect(page.getByText(text["examineeMark.done"])).toBeVisible();
  await expect(enrollment.getByText(text["enrollment.externalExaminee"], { exact: true })).toBeVisible();
  const row = enrollment.getByRole("article", { name: `${text["examinee.inYear"]} ${YEAR}` });
  await expect(row).toContainText("طلب اصطناعي 51");
  expect(await violations(page)).toEqual([]);

  // The year's terms are not offered for study while the status stands.
  await enrollment.getByRole("link", { name: text["enrollment.register"] }).click();
  // Once the years are read: no term left at all, or only the terms of other years.
  await expect(
    page.getByText(text["register.noTerm"]).or(page.getByLabel(text["register.term"], { exact: true })),
  ).toBeVisible();
  await expect(page.getByRole("option", { name: FIRST_TERM })).toHaveCount(0);
  await page.goto(file);

  // The exam permit is for the term's exam fee and nothing else.
  await row.getByRole("link", { name: text["examinee.issuePermit"] }).click();
  await expect(page.getByRole("heading", { level: 1, name: text["examPermit.title"] })).toBeVisible();
  await page.getByLabel(text["issue.term"], { exact: true }).selectOption({ label: FIRST_TERM });
  await expect(page.getByText(`${text["examPermit.fee"]}:`)).toContainText("30,000 ج.س");
  expect(await violations(page)).toEqual([]);
  await page.getByRole("button", { name: text["issue.submit"] }).click();

  await expect(page.getByText(text["permit.issuedDone"])).toBeVisible();
  const lines = page.getByRole("region", { name: text["permit.lines"] });
  await expect(lines.getByRole("listitem")).toHaveCount(1);
  await expect(lines).toContainText(`رسوم الامتحانات · ${FIRST_TERM}`);
  await expect(lines).toContainText("30,000 ج.س");

  // Ended before the close, on a reason: the row stays, and the badge goes.
  await page.goto(file);
  await row.getByRole("button", { name: text["examinee.end"] }).click();
  const dialog = page.getByRole("dialog");
  await dialog.getByLabel(text["examinee.endReason"]).fill("عدل عن الامتحان من الخارج");
  await dialog.getByRole("button", { name: text["examinee.end"] }).click();
  await expect(dialog).toHaveCount(0);
  await expect(row).toContainText("عدل عن الامتحان من الخارج");
  await expect(row.getByRole("button")).toHaveCount(0);
  await expect(
    enrollment.getByText(text["enrollment.externalExaminee"], { exact: true }),
  ).toHaveCount(0);
});
