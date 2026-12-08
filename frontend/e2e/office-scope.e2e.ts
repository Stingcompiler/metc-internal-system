import { expect, test } from "@playwright/test";

import { PEOPLE, signIn, text, visit } from "./support/app";

test("the chief registrar finds the registry's accounts and nobody else's", async ({ page }) => {
  await signIn(page, PEOPLE.chief);
  await visit(page, "nav.accounts");

  const search = page.getByLabel(text["accounts.search"]);
  await search.fill(PEOPLE.registrarIt.name);
  await expect(page.getByRole("link", { name: PEOPLE.registrarIt.name })).toBeVisible();

  for (const outsider of [PEOPLE.finance, PEOPLE.accountant, PEOPLE.admin, PEOPLE.approver]) {
    await search.fill(outsider.email);
    await expect(page.getByText(text["accounts.none"])).toBeVisible();
  }

  // Whoever has no role yet can still be found, to be asked a role for.
  // The seed's fifty-five accounts hold no role (backend/apps/access/seed.py).
  await search.fill("موظف اصطناعي");
  await expect(page.getByText(`${text["accounts.count"]}: 55`)).toBeVisible();
});

test("the chief registrar reads what the registry office did", async ({ page }) => {
  await signIn(page, PEOPLE.chief);
  await visit(page, "nav.audit");

  await expect(page.getByRole("heading", { name: text["audit.title"] })).toBeVisible();
  await expect(page.getByText(text["audit.count"])).toBeVisible();
  await expect(page.getByRole("main").getByRole("listitem").first()).toBeVisible();

  for (const outsider of [PEOPLE.finance, PEOPLE.accountant, PEOPLE.admin]) {
    await page.getByLabel(text["audit.search"]).fill(outsider.name);
    await expect(page.getByText(text["audit.none"])).toBeVisible();
  }
});

test("a registrar is not offered the audit trail and is turned back from its address", async ({
  page,
}) => {
  await signIn(page, PEOPLE.registrarIt);

  await page.goto("/audit");

  await expect(page.getByRole("heading", { name: text["audit.title"] })).toHaveCount(0);
  await expect(page.getByRole("link", { name: text["nav.audit"] })).toHaveCount(0);
});

test("the finance manager reads what the finance office did, and not the registry's", async ({
  page,
}) => {
  await signIn(page, PEOPLE.finance);
  await visit(page, "nav.audit");

  await expect(page.getByRole("heading", { name: text["audit.financeTitle"] })).toBeVisible();
  await expect(page.getByText(text["audit.count"])).toBeVisible();

  for (const outsider of [PEOPLE.chief, PEOPLE.registrarIt, PEOPLE.admin]) {
    await page.getByLabel(text["audit.search"]).fill(outsider.name);
    await expect(page.getByText(text["audit.none"])).toBeVisible();
  }
});

test("the administrator reads what happened to accounts and roles", async ({ page }) => {
  await signIn(page, PEOPLE.admin);
  // Something of the administrator's own to read: on a fresh database nothing has happened
  // to any account yet, and what other files leave is not this file's to count on.
  const name = "حساب أُنشئ ليُقرأ في السجل";
  await visit(page, "nav.accounts");
  await page.getByRole("link", { name: text["accounts.new"] }).click();
  await page.getByLabel(text["accountNew.fullName"]).fill(name);
  await page.getByLabel(text["login.email"]).fill(`audit.${Date.now()}@demo.metc`);
  await page.getByRole("button", { name: text["accountNew.submit"] }).click();
  await expect(page.getByText(text["accountDetail.created"])).toBeVisible();

  await visit(page, "nav.audit");

  await expect(page.getByRole("heading", { name: text["audit.accessTitle"] })).toBeVisible();
  await expect(
    page.getByRole("main").getByRole("listitem").filter({ hasText: name }).first(),
  ).toBeVisible();
});

test("the special cases page gathers the frozen apart from the ordinary list", async ({ page }) => {
  await signIn(page, PEOPLE.chief);
  await visit(page, "nav.special");

  await expect(page.getByRole("heading", { name: text["special.title"] })).toBeVisible();
  const cases = page.getByRole("group", { name: text["special.which"] });
  await expect(cases.getByRole("button", { name: text["enrollment.frozen"] })).toHaveAttribute(
    "aria-pressed",
    "true",
  );
  await expect(page.getByText(text["students.count"])).toBeVisible();
  // Nobody on this page is in the ordinary state.
  await expect(page.getByRole("main").getByText(text["enrollment.active"])).toHaveCount(0);

  await cases.getByRole("button", { name: text["enrollment.withdrawn"] }).click();
  await expect(cases.getByRole("button", { name: text["enrollment.withdrawn"] })).toHaveAttribute(
    "aria-pressed",
    "true",
  );
  await expect(page.getByRole("main").getByText(text["enrollment.frozen"])).toHaveCount(1);
});
