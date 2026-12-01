import { expect, test } from "@playwright/test";

import { nav, PEOPLE, signIn, text } from "./support/app";

test("a role is requested by one person, approved by another, and reaches the employee", async ({
  page,
  browser,
}) => {
  // The administrator prepares the request and cannot approve it.
  await signIn(page, PEOPLE.admin);
  await nav(page).getByRole("link", { name: text["nav.grants"] }).click();
  await page.getByRole("link", { name: text["grants.new"] }).click();
  await page.getByLabel(text["grantNew.employeeSearch"]).fill("جديد بلا دور");
  await page.getByRole("button", { name: new RegExp(PEOPLE.newcomer.name) }).click();
  await page.getByLabel(text["grantNew.role"]).selectOption("accountant");
  await page.getByLabel(text["grantNew.department"]).selectOption({ label: "تقانة المعلومات" });
  await page.getByLabel(text["grantNew.reason"]).fill("تكليف في الاختبار الشامل");
  await page.getByRole("button", { name: text["grantNew.submit"] }).click();

  await expect(page.getByText(text["grants.created"])).toBeVisible();
  const mine = page.getByRole("listitem").filter({ hasText: PEOPLE.newcomer.name });
  await expect(mine).toContainText("موظف الحسابات");
  await expect(mine.getByRole("button", { name: text["grants.cancel"] })).toBeVisible();
  await expect(mine.getByRole("button", { name: text["grants.approve"] })).toHaveCount(0);

  // The approver decides.
  const second = await browser.newContext();
  const approver = await second.newPage();
  await signIn(approver, PEOPLE.approver);
  await nav(approver).getByRole("link", { name: text["nav.grants"] }).click();
  const pending = approver.getByRole("listitem").filter({ hasText: PEOPLE.newcomer.name });
  await pending.getByRole("button", { name: text["grants.approve"] }).click();
  const dialog = approver.getByRole("dialog", { name: text["approveDialog.title"] });
  await expect(dialog).toContainText("موظف الحسابات");
  await expect(dialog).toContainText("تقانة المعلومات");
  await dialog.getByRole("button", { name: text["approveDialog.confirm"] }).click();
  await expect(approver.getByText(text["grants.none"])).toBeVisible();
  await second.close();

  // The employee now holds the role, limited to that department.
  const third = await browser.newContext();
  const employee = await third.newPage();
  await signIn(employee, PEOPLE.newcomer);
  await expect(employee.getByText("موظف الحسابات")).toBeVisible();
  await expect(employee.getByText("تقانة المعلومات").first()).toBeVisible();
  await expect(employee.getByText("إدارة الأعمال")).toHaveCount(0);
  await third.close();
});
