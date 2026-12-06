import { expect, test } from "@playwright/test";

import { fillSignIn, nav, PEOPLE, signIn, text, violations } from "./support/app";

test("an account goes from creation to first sign-in without anyone knowing its password", async ({
  page,
  browser,
}) => {
  const email = `clerk.${Date.now()}@demo.metc`;
  const password = "a-brand-new-passphrase-9";

  await signIn(page, PEOPLE.admin);
  await nav(page).getByRole("link", { name: text["nav.accounts"] }).click();
  await page.getByRole("link", { name: text["accounts.new"] }).click();
  await page.getByLabel(text["accountNew.fullName"]).fill("موظف أُنشئ في الاختبار الشامل");
  await page.getByLabel(text["login.email"]).fill(email);
  await page.getByRole("button", { name: text["accountNew.submit"] }).click();

  await expect(page.getByText(text["accountDetail.created"])).toBeVisible();
  await expect(page.getByText(text["account.noPassword"])).toBeVisible();

  await page.getByRole("button", { name: text["accountDetail.issueCode"] }).click();
  const dialog = page.getByRole("dialog", { name: text["codeDialog.title"] });
  const link = await dialog.getByLabel(text["codeDialog.link"]).inputValue();
  expect(link).toContain("/set-password#");
  expect(link.split("#")[0]).not.toContain("code");
  await dialog.getByRole("button", { name: text["common.close"] }).click();

  // The employee opens the link on their own device.
  const theirs = await browser.newContext();
  const employee = await theirs.newPage();
  await employee.goto(link);
  await expect(employee.getByLabel(text["login.email"])).toHaveValue(email);
  await employee.getByLabel(text["setPassword.password"]).fill(password);
  await employee.getByLabel(text["setPassword.confirm"]).fill(password);
  await employee.getByRole("button", { name: text["setPassword.submit"] }).click();
  await expect(employee.getByText(text["login.passwordSaved"])).toBeVisible();

  await fillSignIn(employee, email, password);
  await expect(employee.getByText("موظف أُنشئ في الاختبار الشامل")).toBeVisible();
  await expect(employee.getByText(text["home.noRoles"])).toBeVisible();

  // The link works once.
  const again = await theirs.newPage();
  await again.goto(link);
  await again.getByLabel(text["setPassword.password"]).fill("another-passphrase-77");
  await again.getByLabel(text["setPassword.confirm"]).fill("another-passphrase-77");
  await again.getByRole("button", { name: text["setPassword.submit"] }).click();
  await expect(again.getByRole("alert")).toContainText("الرمز غير صحيح أو انتهت صلاحيته");
  await theirs.close();
});

test("every account can be reached from the list, a page at a time", async ({ page }) => {
  await signIn(page, PEOPLE.admin);
  await nav(page).getByRole("link", { name: text["nav.accounts"] }).click();

  // The seed creates fifty-five of these, five more than a page holds
  // (backend/apps/access/seed.py). No other test creates a matching name.
  await page.getByLabel(text["accounts.search"]).fill("موظف اصطناعي");
  await expect(page.getByText(`${text["accounts.count"]}: 55`)).toBeVisible();

  const heading = page.getByRole("heading", { name: text["accounts.title"] });
  const pager = page.getByRole("navigation", { name: text["pager.label"] });
  const next = pager.getByRole("button", { name: text["pager.next"] });
  const previous = pager.getByRole("button", { name: text["pager.previous"] });
  const rows = page.getByRole("listitem");

  await expect(pager.getByRole("status")).toHaveText("صفحة 1 من 2");
  await expect(previous).toBeDisabled();
  await expect(rows).toHaveCount(50);
  const firstPage = await rows.locator("bdi").allTextContents();

  await next.click();
  await expect(pager.getByRole("status")).toHaveText("صفحة 2 من 2");
  await expect(rows).toHaveCount(5);
  await expect(next).toBeDisabled();
  // The reader is back at the top of the list, not left where its end used to be.
  await expect(heading).toBeFocused();
  await expect(heading).toBeInViewport();
  const secondPage = await rows.locator("bdi").allTextContents();

  expect(new Set([...firstPage, ...secondPage]).size, "each account on exactly one page").toBe(55);
  expect(await violations(page), "accounts list with its pager").toEqual([]);

  await previous.click();
  await expect(rows).toHaveCount(50);
  expect(await rows.locator("bdi").allTextContents()).toEqual(firstPage);
});
