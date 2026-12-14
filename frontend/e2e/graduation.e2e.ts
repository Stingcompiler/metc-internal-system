import { expect, test } from "@playwright/test";
import type { Page } from "@playwright/test";

import { PEOPLE, signIn, signOut, text, violations, visit } from "./support/app";
import { admit } from "./support/students";

const PROGRAM = "شبكات الحاسوب";

/** An amount field is named by its label and its currency together. */
function amount(page: Page, label: string, currency: "SDG" | "USD") {
  return page.getByRole("textbox", { name: `${label} ${text[`currency.${currency}`]}` });
}

/** A two-semester program, priced for the cohort, so one year takes a student to its end. */
async function addShortProgram(page: Page) {
  await signIn(page, PEOPLE.chief);
  await page.goto("/college/programs/new");
  await page.getByLabel(text["programs.department"]).selectOption({ label: "تقانة المعلومات" });
  await page.getByLabel(text["programNew.name"]).fill(PROGRAM);
  await page.getByLabel(text["programNew.degree"]).selectOption("diploma");
  await page.getByLabel(text["programNew.lastSemester"]).fill("٢");
  await page.getByRole("button", { name: text["programNew.submit"] }).click();
  await expect(page.getByText(text["program.created"])).toBeVisible();
  await page.getByLabel(text["tariff.cohort"], { exact: true }).selectOption({ label: "2026-2027" });
  await amount(page, text["tariff.amount"], "SDG").fill("400000");
  await amount(page, text["tariff.amount"], "USD").fill("400");
  await page.getByRole("button", { name: text["tariff.submit"] }).click();
  await expect(page.getByText(text["tariff.saved"])).toBeVisible();
  await signOut(page);
}

async function register(page: Page, term: string) {
  const enrollment = page.getByRole("region", { name: `${text["enrollment.title"]}: ${PROGRAM}` });
  await enrollment.getByRole("link", { name: text["enrollment.register"] }).click();
  await page.getByLabel(text["register.term"], { exact: true }).selectOption({ label: term });
  await page.getByRole("button", { name: text["register.submit"] }).click();
  await expect(page.getByText(text["register.done"])).toBeVisible();
}

test("a registrar documents the graduation of a student who owes, and the debt is still issued", async ({
  page,
}) => {
  await addShortProgram(page);
  await signIn(page, PEOPLE.registrarIt);
  await admit(page, {
    nameAr: "ياسر الطيب حسن",
    nameEn: "Yasir Altayeb Hassan",
    idNo: "P0100045",
    certificate: "شهادة سودانية (ج.س)",
    program: `${PROGRAM} (دبلوم)`,
  });
  const file = page.url();
  const enrollment = page.getByRole("region", { name: `${text["enrollment.title"]}: ${PROGRAM}` });

  // In the first semester, graduation is not yet theirs to document.
  await register(page, "الفصل الأول 2026-2027");
  await enrollment.getByRole("link", { name: text["decisions.graduate"] }).click();
  await expect(page.getByRole("heading", { level: 1, name: text["graduate.title"] })).toBeVisible();
  await expect(page.getByText(text["graduate.notLast"])).toBeVisible();
  await expect(page.getByRole("button", { name: text["graduate.submit"] })).toHaveCount(0);
  await page.goto(file);

  // In the last semester, it is documented on its reference and decided at once.
  await register(page, "الفصل الثاني 2026-2027");
  await enrollment.getByRole("link", { name: text["decisions.graduate"] }).click();
  // The form says the term it documents; the file left behind says it too, so wait for the form.
  await expect(page.getByRole("heading", { level: 1, name: text["graduate.title"] })).toBeVisible();
  await expect(page.getByText("الفصل الثاني 2026-2027")).toBeVisible();
  await expect(page.getByText(text["graduate.debt"])).toBeVisible();
  expect(await violations(page)).toEqual([]);
  await page.getByLabel(text["decisions.reason"]).fill("أكمل متطلبات البرنامج");
  await page.getByRole("button", { name: text["graduate.submit"] }).click();
  await expect(page.getByText(text["field.required"])).toBeVisible();
  await page.getByLabel(text["decisions.reference"], { exact: true }).fill("قرار التخرج الاصطناعي 4");
  await page.getByRole("button", { name: text["graduate.submit"] }).click();

  await expect(page.getByText(text["decisions.decided"])).toBeVisible();
  await expect(enrollment.getByText(text["enrollment.graduated"], { exact: true })).toBeVisible();
  const graduation = enrollment.getByRole("article", { name: "تخرج" });
  await expect(graduation.getByText(text["decision.approved"])).toBeVisible();
  await expect(graduation).toContainText("قرار التخرج الاصطناعي 4");
  // Nothing more is asked of a graduate, and no new term is registered.
  for (const key of ["decisions.graduate", "decisions.withdraw", "decisions.freeze"] as const) {
    await expect(enrollment.getByRole("link", { name: text[key] })).toHaveCount(0);
  }
  await expect(enrollment.getByRole("link", { name: text["enrollment.register"] })).toHaveCount(0);
  expect(await violations(page)).toEqual([]);

  // What they owe is still issued on a permit of its own.
  await enrollment.getByRole("link", { name: text["enrollment.issuePermit"] }).click();
  await expect(page.getByRole("heading", { level: 1, name: text["issue.title"] })).toBeVisible();
  // Both terms of the year are owed, and a permit is for one of them.
  await page
    .getByLabel(text["issue.term"], { exact: true })
    .selectOption({ label: "الفصل الثاني 2026-2027" });
  await page.getByRole("button", { name: text["issue.submit"] }).click();
  await expect(page.getByText(text["permit.issuedDone"])).toBeVisible();
  await expect(page.getByRole("heading", { level: 1, name: /^إذن توريد \d+$/ })).toBeVisible();

  // The registry counts them among the year's graduates who still owe, and opens them.
  await visit(page, "nav.reports");
  const report = page.getByRole("region", { name: text["reports.graduates"] });
  await report.getByLabel(text["reports.year"]).selectOption({ label: "2026-2027" });
  await expect(
    report.getByRole("link", { name: `${PROGRAM} · ${text["reports.graduated"]}: 1` }),
  ).toBeVisible();
  expect(await violations(page)).toEqual([]);
  await report.getByRole("link", { name: `${PROGRAM} · ${text["reports.stillOwing"]}: 1` }).click();
  await expect(
    page.getByRole("heading", { level: 1, name: text["reports.graduatesBehind"] }),
  ).toBeVisible();
  await expect(page.getByLabel(text["reports.filters"])).toContainText(text["reports.stillOwing"]);
  const row = page.getByRole("row", { name: /ياسر الطيب حسن/ });
  await expect(row).toContainText("قرار التخرج الاصطناعي 4");
  await expect(row).toContainText("الفصل الثاني 2026-2027");
  await expect(row).toContainText(text["currency.SDG"]);
  expect(await violations(page)).toEqual([]);
  await row.getByRole("link", { name: "ياسر الطيب حسن" }).click();
  await expect(page).toHaveURL(file);
});
