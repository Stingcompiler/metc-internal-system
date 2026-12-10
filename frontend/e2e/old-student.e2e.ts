import { expect, test } from "@playwright/test";
import type { Page } from "@playwright/test";

import { PEOPLE, signIn, signOut, text, violations, visit } from "./support/app";
import { fillAdmission } from "./support/students";

const PROGRAM = "علوم الحاسوب";

/** A year from before the system: the chief registrar opens it and closes it on a reference. */
async function addPastYear(page: Page, startYear: string) {
  await signIn(page, PEOPLE.chief);
  await page.goto("/college/years/new");
  await page.getByLabel(text["yearNew.startYear"]).fill(startYear);
  for (const currency of ["SDG", "USD"] as const) {
    await page
      .getByRole("textbox", { name: `${text["yearNew.fee"]} ${text[`currency.${currency}`]}` })
      .fill("100");
  }
  await page.getByRole("button", { name: text["yearNew.submit"] }).click();
  await expect(page.getByText(text["year.created"])).toBeVisible();
  await page
    .getByRole("region", { name: text["year.actions"] })
    .getByRole("link", { name: text["close.title"] })
    .click();
  await page.getByLabel(text["close.reference"]).fill("عام اصطناعي سابق للنظام");
  await page.getByRole("button", { name: text["close.submit"] }).click();
  await page.getByRole("dialog").getByRole("button", { name: text["close.submit"] }).click();
  await expect(page.getByText(text["year.closedDone"])).toBeVisible();
  await signOut(page);
}

test("a registrar adds an old student with the terms studied, then registers this year's term", async ({
  page,
}) => {
  await addPastYear(page, "2024");
  await signIn(page, PEOPLE.registrarIt);
  await visit(page, "nav.students");
  await page.getByRole("link", { name: text["old.link"] }).click();
  await expect(page.getByRole("heading", { level: 1, name: text["old.title"] })).toBeVisible();
  expect(await violations(page)).toEqual([]);

  await fillAdmission(page, {
    nameAr: "طالب قديم اصطناعي",
    nameEn: "Synthetic Old Student",
    idNo: "P0100777",
    certificate: "شهادة سودانية (ج.س)",
  });
  // The cohort is the closed year, which a new admission never offers.
  await page
    .getByLabel(text["enrollment.admissionYear"], { exact: true })
    .selectOption({ label: "2024-2025" });
  const past = page.getByRole("group", { name: text["old.terms"] });
  // The open year's terms are not history: they are registered from the file.
  await expect(past.getByRole("checkbox", { name: /2026-2027/ })).toHaveCount(0);

  // Without a past term and a typed tuition nothing is sent.
  await page.getByRole("button", { name: text["old.submit"] }).click();
  await expect(past.getByText(text["old.termsRequired"])).toBeVisible();
  await past.getByRole("checkbox", { name: "2024-2025 · الفصل الأول" }).check();
  await past.getByRole("checkbox", { name: "2024-2025 · الفصل الثاني" }).check();
  await expect(
    past.getByLabel(`${text["old.semester"]}: 2024-2025 · الفصل الثاني`),
  ).toHaveValue("2");
  await page
    .getByRole("textbox", { name: `${text["admit.tuition"]} ${text["currency.SDG"]}` })
    .fill("450000");
  expect(await violations(page)).toEqual([]);
  await page.getByRole("button", { name: text["old.submit"] }).click();

  await expect(page.getByText(text["old.done"])).toBeVisible();
  const enrollment = page.getByRole("region", { name: `${text["enrollment.title"]}: ${PROGRAM}` });
  // The terms from before the system stand on the file and owe nothing.
  for (const term of ["الفصل الأول 2024-2025", "الفصل الثاني 2024-2025"]) {
    await expect(enrollment.getByRole("region", { name: term })).toBeVisible();
  }
  await expect(enrollment.getByText("رسوم الدراسة")).toHaveCount(0);
  expect(await violations(page)).toEqual([]);

  // This year's term follows the last of them, and raises the tuition that was typed.
  await enrollment.getByRole("link", { name: text["enrollment.register"] }).click();
  await page
    .getByLabel(text["register.term"], { exact: true })
    .selectOption({ label: "الفصل الأول 2026-2027" });
  await expect(page.getByLabel(text["register.semester"], { exact: true })).toHaveValue("3");
  await page.getByRole("button", { name: text["register.submit"] }).click();
  await expect(page.getByText(text["register.done"])).toBeVisible();
  const term = enrollment.getByRole("region", { name: "الفصل الأول 2026-2027" });
  await expect(term.getByRole("listitem").filter({ hasText: "رسوم الدراسة" })).toContainText(
    "225,000 ج.س",
  );
  await expect(
    enrollment
      .getByRole("region", { name: "الفصل الأول 2024-2025" })
      .getByRole("listitem")
      .filter({ hasText: "رسوم الدراسة" }),
  ).toHaveCount(0);

  // Sent again, the same person is refused: the file is already open.
  await page.goto("/students/old/new");
  await fillAdmission(page, {
    nameAr: "طالب قديم اصطناعي",
    nameEn: "Synthetic Old Student",
    idNo: "P0100777",
    certificate: "شهادة سودانية (ج.س)",
  });
  await page
    .getByLabel(text["enrollment.admissionYear"], { exact: true })
    .selectOption({ label: "2024-2025" });
  await past.getByRole("checkbox", { name: "2024-2025 · الفصل الأول" }).check();
  await page
    .getByRole("textbox", { name: `${text["admit.tuition"]} ${text["currency.SDG"]}` })
    .fill("450000");
  await page.getByRole("button", { name: text["old.submit"] }).click();
  await expect(page.getByRole("link", { name: text["admit.openExisting"] })).toBeVisible();
});

test("a registrar registers an old student's present term from the same form", async ({ page }) => {
  // The closed year is the one the test above added.
  await signIn(page, PEOPLE.registrarIt);
  await page.goto("/students/old/new");
  await fillAdmission(page, {
    nameAr: "طالب قديم مقيَّد اصطناعي",
    nameEn: "Synthetic Old Registered Student",
    idNo: "P0100778",
    certificate: "شهادة سودانية (ج.س)",
  });
  await page
    .getByLabel(text["enrollment.admissionYear"], { exact: true })
    .selectOption({ label: "2024-2025" });
  const past = page.getByRole("group", { name: text["old.terms"] });
  await past.getByRole("checkbox", { name: "2024-2025 · الفصل الأول" }).check();
  await past.getByRole("checkbox", { name: "2024-2025 · الفصل الثاني" }).check();
  await page
    .getByRole("textbox", { name: `${text["admit.tuition"]} ${text["currency.SDG"]}` })
    .fill("300000");

  // The present term is of the open year, and its semester follows the last past one.
  const now = page.getByRole("group", { name: text["admit.register"] });
  await expect(now.getByText(text["old.registerHint"])).toBeVisible();
  await now
    .getByLabel(text["register.term"], { exact: true })
    .selectOption({ label: "الفصل الأول 2026-2027" });
  await expect(now.getByLabel(text["register.semester"], { exact: true })).toHaveValue("3");
  expect(await violations(page)).toEqual([]);
  await page.getByRole("button", { name: text["old.submit"] }).click();

  // The file opens registered: the present term owes the typed tuition, the past ones nothing.
  await expect(page.getByText(text["old.doneRegistered"])).toBeVisible();
  const enrollment = page.getByRole("region", { name: `${text["enrollment.title"]}: ${PROGRAM}` });
  await expect(
    enrollment
      .getByRole("region", { name: "الفصل الأول 2026-2027" })
      .getByRole("listitem")
      .filter({ hasText: "رسوم الدراسة" }),
  ).toContainText("150,000 ج.س");
  await expect(
    enrollment
      .getByRole("region", { name: "الفصل الأول 2024-2025" })
      .getByRole("listitem")
      .filter({ hasText: "رسوم الدراسة" }),
  ).toHaveCount(0);
  expect(await violations(page)).toEqual([]);
});
