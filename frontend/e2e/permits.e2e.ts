import { expect, test } from "@playwright/test";
import type { Locator, Page } from "@playwright/test";

import { PEOPLE, signIn, signOut, text, violations, visit } from "./support/app";
import { admit } from "./support/students";

const FIRST_TERM = "الفصل الأول 2026-2027";

async function issue(page: Page, enrollment: Locator, amount = "") {
  await enrollment.getByRole("link", { name: text["enrollment.issuePermit"] }).click();
  await expect(page.getByRole("heading", { level: 1, name: text["issue.title"] })).toBeVisible();
  if (amount) {
    await page.getByLabel(new RegExp(text["issue.amount"])).fill(amount);
  }
  await page.getByRole("button", { name: text["issue.submit"] }).click();
}

test("a registrar issues a permit for part of a term, cancels it with a reason, and issues the whole", async ({
  page,
}) => {
  await signIn(page, PEOPLE.registrarIt);
  await admit(page, {
    nameAr: "سارة محمد عثمان",
    nameEn: "Sara Mohamed Osman",
    idNo: "P0100005",
    certificate: "شهادة غير سودانية (دولار)",
  });
  const file = page.url();
  const enrollment = page.getByRole("region", { name: `${text["enrollment.title"]}: علوم الحاسوب` });
  await expect(enrollment.getByText(text["enrollment.noPermits"])).toBeVisible();

  // Not registered in a term: nothing is owed yet, and no permit is issued.
  await enrollment.getByRole("link", { name: text["enrollment.issuePermit"] }).click();
  await expect(page.getByText(text["issue.noTerm"])).toBeVisible();
  await expect(page.getByRole("button", { name: text["issue.submit"] })).toHaveCount(0);

  await page.goto(file);
  await enrollment.getByRole("link", { name: text["enrollment.register"] }).click();
  await page.getByLabel(text["register.term"], { exact: true }).selectOption({ label: FIRST_TERM });
  await page.getByRole("button", { name: text["register.submit"] }).click();
  await expect(page.getByText(text["register.done"])).toBeVisible();

  // The only term owed is chosen already, with what remains of it.
  await enrollment.getByRole("link", { name: text["enrollment.issuePermit"] }).click();
  await expect(page.getByLabel(text["issue.term"], { exact: true })).toHaveValue(/^\d+$/);
  await expect(page.getByText(new RegExp(`^${text["issue.remaining"]}:`))).toContainText(
    "350 دولار",
  );
  expect(await violations(page)).toEqual([]);
  await page.goto(file);

  // Part of the term: the registration fee is covered first, then tuition.
  await issue(page, enrollment, "100");
  await expect(page.getByText(text["permit.issuedDone"])).toBeVisible();
  await expect(page.getByRole("heading", { level: 1, name: /^إذن توريد \d+$/ })).toBeVisible();
  const details = page.getByRole("region", { name: text["permit.details"] });
  await expect(details).toContainText("100 دولار");
  await expect(details).toContainText("سارة محمد عثمان");
  const lines = page.getByRole("region", { name: text["permit.lines"] }).getByRole("listitem");
  await expect(lines).toHaveCount(2);
  await expect(lines.nth(0)).toContainText("رسوم التسجيل");
  await expect(lines.nth(0)).toContainText("50 دولار");
  await expect(lines.nth(1)).toContainText("رسوم الدراسة");
  await expect(lines.nth(1)).toContainText("50 دولار");
  await expect(page.getByText(text["permit.issued"], { exact: true })).toBeVisible();
  expect(await violations(page)).toEqual([]);
  const permit = page.url();

  // One open permit at a time: the second is refused and leads to the first.
  await page.goto(file);
  const listed = enrollment.getByRole("list", { name: text["enrollment.permits"] });
  await expect(listed.getByRole("link")).toHaveCount(1);
  await expect(listed.getByRole("link")).toContainText(text["permit.issued"]);
  await issue(page, enrollment);
  await page.getByRole("link", { name: text["issue.openHeld"] }).click();
  await expect(page).toHaveURL(permit);

  // Cancelled with a reason, and kept to be read.
  await page.getByRole("button", { name: text["permit.cancel"] }).click();
  const dialog = page.getByRole("dialog");
  await dialog.getByRole("button", { name: text["permit.cancel"] }).click();
  await expect(dialog.getByText(text["field.required"])).toBeVisible();
  expect(await violations(page)).toEqual([]);
  await dialog.getByLabel(text["permit.cancelReason"]).fill("المبلغ أقل مما طلب الطالب");
  await dialog.getByRole("button", { name: text["permit.cancel"] }).click();
  await expect(dialog).toHaveCount(0);
  await page.reload();
  await expect(page.getByText(text["permit.cancelled"], { exact: true })).toBeVisible();
  await expect(details).toContainText("المبلغ أقل مما طلب الطالب");
  await expect(details).toContainText(PEOPLE.registrarIt.name);
  await expect(page.getByRole("button", { name: text["permit.cancel"] })).toHaveCount(0);

  // With the first cancelled, a permit for the whole term is issued.
  await page.goto(file);
  await issue(page, enrollment);
  await expect(page.getByText(text["permit.issuedDone"])).toBeVisible();
  await expect(details).toContainText("350 دولار");
  await expect(page).not.toHaveURL(permit);
  await page.goto(file);
  await expect(listed.getByRole("link")).toHaveCount(2);

  // Finance reads permits from its own list, and cancelling them is not its to do.
  await signOut(page);
  await signIn(page, PEOPLE.finance);
  await page.goto("/permits");
  const all = page.getByRole("list", { name: text["permits.list"] });
  await page.getByRole("searchbox", { name: text["permits.search"] }).fill("سارة محمد عثمان");
  await page.getByRole("button", { name: text["common.search"] }).click();
  await expect(all.getByRole("link")).toHaveCount(2);
  expect(await violations(page)).toEqual([]);
  await page.getByLabel(text["permits.state"]).selectOption({ label: text["permit.cancelled"] });
  await expect(all.getByRole("link")).toHaveCount(1);
  await all.getByRole("link").click();
  await expect(page).toHaveURL(permit);
  await expect(details).toContainText("المبلغ أقل مما طلب الطالب");
  await expect(page.getByRole("button", { name: text["permit.cancel"] })).toHaveCount(0);
});

test("a permit for part of a term is an instalment, and finance finds it among the dates due", async ({
  page,
}) => {
  const name = "هالة يوسف الأمين";
  await signIn(page, PEOPLE.registrarIt);
  await admit(page, {
    nameAr: name,
    nameEn: "Hala Yousif Alamin",
    idNo: `P79${String(Date.now() % 1_000_000).padStart(6, "0")}`,
    certificate: "شهادة غير سودانية (دولار)",
  });
  const enrollment = page.getByRole("region", { name: `${text["enrollment.title"]}: علوم الحاسوب` });
  await enrollment.getByRole("link", { name: text["enrollment.register"] }).click();
  await page.getByLabel(text["register.term"], { exact: true }).selectOption({ label: FIRST_TERM });
  await page.getByRole("button", { name: text["register.submit"] }).click();
  await expect(page.getByText(text["register.done"])).toBeVisible();
  // 120 of the term's 350, by the week the form gives.
  await issue(page, enrollment, "120");
  await expect(page.getByText(text["permit.issuedDone"])).toBeVisible();
  const permit = new URL(page.url()).pathname;
  await signOut(page);

  await signIn(page, PEOPLE.finance);
  await visit(page, "nav.reports");
  const report = page.getByRole("region", { name: text["reports.instalments"] });
  await report
    .getByRole("link", {
      name: new RegExp(`^يحل خلال سبعة أيام · دولار · ${text["reports.instalmentsCount"]}: `),
    })
    .click();
  await expect(page.getByRole("heading", { level: 1, name: text["reports.duePermitsBehind"] })).toBeVisible();
  const row = page
    .getByRole("table", { name: text["reports.duePermitsBehind"] })
    .getByRole("row")
    .filter({ hasText: name });
  await expect(row).toContainText("120 دولار");
  await expect(row).toContainText("350 دولار");
  expect(await violations(page)).toEqual([]);
  await row.getByRole("rowheader").getByRole("link").click();
  await expect(page).toHaveURL(permit);
  await signOut(page);
});

test("a permit for both terms is issued from the first, and replaced by an instalment that keeps it on record", async ({
  page,
}) => {
  const name = "ريم عبد الله حسن";
  await signIn(page, PEOPLE.registrarIt);
  await admit(page, {
    nameAr: name,
    nameEn: "Reem Abdalla Hassan",
    idNo: `P78${String(Date.now() % 1_000_000).padStart(6, "0")}`,
    certificate: "شهادة غير سودانية (دولار)",
  });
  const file = page.url();
  const enrollment = page.getByRole("region", { name: `${text["enrollment.title"]}: علوم الحاسوب` });
  await enrollment.getByRole("link", { name: text["enrollment.register"] }).click();
  await page.getByLabel(text["register.term"], { exact: true }).selectOption({ label: FIRST_TERM });
  await page.getByRole("button", { name: text["register.submit"] }).click();
  await expect(page.getByText(text["register.done"])).toBeVisible();

  // From the first term, the second can come with it: one permit for the two.
  await enrollment.getByRole("link", { name: text["enrollment.issuePermit"] }).click();
  await page.getByRole("checkbox", { name: text["issue.advance"] }).check();
  await expect(page.getByText(new RegExp(`^${text["issue.remainingAhead"]}:`))).toContainText(
    "350 دولار",
  );
  expect(await violations(page)).toEqual([]);
  await page.getByRole("button", { name: text["issue.submit"] }).click();
  await expect(page.getByText(text["permit.issuedDone"])).toBeVisible();
  const details = page.getByRole("region", { name: text["permit.details"] });
  await expect(details).toContainText("700 دولار");
  const lines = page.getByRole("region", { name: text["permit.lines"] }).getByRole("listitem");
  await expect(lines).toHaveCount(4);
  await expect(lines.nth(0)).toContainText("الفصل الأول");
  await expect(lines.nth(3)).toContainText("الفصل الثاني");
  const original = page.url();

  // The student will pay it in two: the registrar replaces it by the first instalment.
  await page.getByRole("button", { name: text["permit.replace"] }).click();
  const dialog = page.getByRole("dialog");
  await dialog.getByLabel(text["permit.replaceReason"]).fill("السداد على قسطين");
  await dialog.getByLabel(new RegExp(text["issue.amount"])).fill("400");
  expect(await violations(page)).toEqual([]);
  await dialog.getByRole("button", { name: text["permit.replace"] }).click();
  await expect(page.getByText(text["permit.replacedDone"])).toBeVisible();
  await expect(page).not.toHaveURL(original);
  await expect(details).toContainText("400 دولار");
  const replacement = page.url();
  await details.getByRole("link", { name: /^\d+$/ }).click();
  await expect(page).toHaveURL(original);
  await expect(page.getByText(text["permit.replaced"], { exact: true })).toBeVisible();
  await expect(details).toContainText("السداد على قسطين");
  await expect(page.getByRole("button", { name: text["permit.replace"] })).toHaveCount(0);
  await page.getByRole("link", { name: new RegExp(`^${text["permit.replacement"]}`) }).click();
  await expect(page).toHaveURL(replacement);
  await page.goto(file);
  await expect(enrollment.getByRole("list", { name: text["enrollment.permits"] }).getByRole("link")).toHaveCount(2);
  await signOut(page);

  // Finance collects the replacement, not the original.
  await signIn(page, PEOPLE.finance);
  await page.goto(new URL(original).pathname);
  await expect(page.getByRole("link", { name: text["permit.collect"] })).toHaveCount(0);
  await page.goto(new URL(replacement).pathname);
  await expect(page.getByRole("link", { name: text["permit.collect"] })).toBeVisible();
  await signOut(page);
});
