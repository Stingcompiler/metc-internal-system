import { expect, test } from "@playwright/test";
import type { Page } from "@playwright/test";

import { PEOPLE, signIn, signOut, text, violations, visit } from "./support/app";
import { admit } from "./support/students";

// Moving the year on touches every student of its first term, so this file runs last
// (files run in name order, one worker): no later test expects a student in the first term.

const FIRST_TERM = "الفصل الأول 2026-2027";

async function openYear(page: Page, name: string) {
  await visit(page, "nav.college");
  await page.getByRole("link", { name: new RegExp(name) }).click();
  await expect(page.getByRole("heading", { level: 1, name })).toBeVisible();
}

test("the chief registrar moves the first term's students on, after seeing who and why", async ({
  page,
}) => {
  // A registrar admits a student and registers them in the first term.
  await signIn(page, PEOPLE.registrarIt);
  await admit(page, {
    nameAr: "طالب الترحيل الاصطناعي",
    nameEn: "Synthetic Promotion Student",
    idNo: "P9100001",
    certificate: "شهادة سودانية (ج.س)",
  });
  await page
    .getByRole("region", { name: `${text["enrollment.title"]}: علوم الحاسوب` })
    .getByRole("link", { name: text["enrollment.register"] })
    .click();
  await page.getByLabel(text["register.term"], { exact: true }).selectOption({ label: FIRST_TERM });
  await page.getByRole("button", { name: text["register.submit"] }).click();
  await expect(page.getByText(text["register.done"])).toBeVisible();
  await signOut(page);

  await signIn(page, PEOPLE.chief);
  await openYear(page, "2026-2027");
  await page
    .getByRole("region", { name: text["year.actions"] })
    .getByRole("link", { name: text["promotion.title"] })
    .click();

  // The preview names the student and where they go; nothing has moved yet.
  const moves = page.getByRole("list", { name: new RegExp(`^${text["promotion.moves"]}`) });
  const student = moves.getByRole("listitem").filter({ hasText: "طالب الترحيل الاصطناعي" });
  await expect(student).toContainText(`${text["promotion.to"]} 2`);
  expect(await violations(page)).toEqual([]);

  await page.getByRole("button", { name: text["promotion.submit"] }).click();
  const dialog = page.getByRole("dialog");
  await expect(dialog).toContainText(text["promotion.confirm"]);
  await dialog.getByRole("button", { name: text["promotion.submit"] }).click();

  await expect(page.getByText(text["promotion.done"])).toBeVisible();
  const moved = page.getByRole("list", { name: new RegExp(`^${text["promotion.moved"]}`) });
  await expect(moved).toContainText("طالب الترحيل الاصطناعي");
  expect(await violations(page)).toEqual([]);

  // What the server holds: moved once, and found moved on a second look.
  await page.reload();
  await expect(page.getByText(text["promotion.nothing"])).toBeVisible();
  await expect(
    page.getByRole("list", { name: new RegExp(`^${text["promotion.moves"]}`) }),
  ).toHaveCount(0);

  // The registry's report counts the move in its year, and the number opens the student.
  await visit(page, "nav.reports");
  const report = page.getByRole("region", { name: text["reports.moves"] });
  await report.getByLabel(text["reports.year"]).selectOption({ label: "2026-2027" });
  await expect(report.getByLabel(text["reports.filters"])).toContainText("2026-2027");
  const within = report.getByRole("link", {
    name: new RegExp(`^علوم الحاسوب · ${text["reports.moves.within"]}: `),
  });
  await expect(within).toBeVisible();
  expect(await violations(page)).toEqual([]);
  await within.click();
  await expect(
    page.getByRole("heading", { level: 1, name: text["reports.registrationsBehind"] }),
  ).toBeVisible();
  await expect(page.getByLabel(text["reports.filters"])).toContainText(
    text["reports.moves.within"],
  );
  await expect(page.getByRole("row", { name: /طالب الترحيل الاصطناعي/ })).toBeVisible();
  expect(await violations(page)).toEqual([]);
});

test("the chief registrar closes a year on a written reference, for good", async ({ page }) => {
  await signIn(page, PEOPLE.chief);

  // A year of its own, with no permit in it, so nothing stops the close.
  await page.goto("/college/years/new");
  await page.getByLabel(text["yearNew.startYear"]).fill("2029");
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
  await expect(
    page.getByRole("heading", { level: 2, name: new RegExp(`^${text["close.openPermits"]}`) }),
  ).toContainText("0");
  expect(await violations(page)).toEqual([]);

  // The reference is asked for before anything is confirmed.
  await page.getByRole("button", { name: text["close.submit"] }).click();
  await expect(page.getByRole("dialog")).toHaveCount(0);
  await page.getByLabel(text["close.reference"]).fill("محضر مجلس الكلية الاصطناعي 3");
  await page.getByRole("button", { name: text["close.submit"] }).click();
  const dialog = page.getByRole("dialog");
  await expect(dialog).toContainText(text["close.confirm"]);
  await dialog.getByRole("button", { name: text["close.submit"] }).click();

  await expect(page.getByText(text["year.closedDone"])).toBeVisible();
  await expect(page.getByText("محضر مجلس الكلية الاصطناعي 3")).toBeVisible();
  await expect(page.getByRole("region", { name: text["year.actions"] })).toHaveCount(0);
  expect(await violations(page)).toEqual([]);

  // Closed for good: the server says so after a reload, and offers nothing to do in it.
  await page.reload();
  await expect(page.getByText(text["year.closed"]).first()).toBeVisible();
  await expect(page.getByText(text["year.closedDone"])).toHaveCount(0);
  await expect(page.getByRole("link", { name: text["year.changeFee"] })).toHaveCount(0);
});
