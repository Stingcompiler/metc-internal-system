import { expect, test } from "@playwright/test";

import { PEOPLE, signIn, text, violations } from "./support/app";

const THEMES = [
  { key: "light", label: text["theme.light"] },
  { key: "dark", label: text["theme.dark"] },
  { key: "warm", label: text["theme.warm"] },
] as const;

test("the sign-in page passes the automated accessibility checks in every theme", async ({
  page,
}) => {
  for (const theme of THEMES) {
    await page.addInitScript((key) => window.localStorage.setItem("metc.theme", key), theme.key);
    await page.goto("/login");
    await expect(page.getByLabel(text["login.email"], { exact: true })).toBeVisible();
    await expect(page.locator("html")).toHaveAttribute("data-theme", theme.key);

    expect(await violations(page), `sign-in page, ${theme.key} theme`).toEqual([]);
  }
});

test("the account menu switches theme at once, keeps it, and stays accessible", async ({ page }) => {
  await signIn(page, PEOPLE.registrarIt);
  await expect(page.getByText("مسجل القسم")).toBeVisible();
  const name = page.getByRole("button", { name: PEOPLE.registrarIt.name });
  const menu = page.getByRole("dialog", { name: text["accountMenu.title"] });

  for (const theme of THEMES) {
    await name.click();
    await menu.getByRole("radio", { name: theme.label, exact: true }).check();
    await expect(page.locator("html")).toHaveAttribute("data-theme", theme.key);
    // The browser's own parts of a field (a date's calendar) follow the theme's lightness.
    expect(
      await page.evaluate(() => getComputedStyle(document.documentElement).colorScheme),
      `${theme.key} theme`,
    ).toBe(theme.key === "dark" ? "dark" : "light");
    expect(await violations(page), `account menu, ${theme.key} theme`).toEqual([]);

    await menu.getByRole("button", { name: text["common.close"] }).click();
    await expect(menu).toHaveCount(0);
    expect(await violations(page), `home page, ${theme.key} theme`).toEqual([]);
    const overflow = await page.evaluate(
      () => document.documentElement.scrollWidth > document.documentElement.clientWidth,
    );
    expect(overflow, "no horizontal scrolling on a phone").toBe(false);
  }

  // The last choice follows the account: it is still there after a reload.
  await page.reload();
  await expect(page.locator("html")).toHaveAttribute("data-theme", "warm");
  await name.click();
  await expect(menu.getByRole("radio", { name: text["theme.warm"], exact: true })).toBeChecked();
});
