import AxeBuilder from "@axe-core/playwright";
import { expect, test } from "@playwright/test";
import type { Page } from "@playwright/test";

import { PEOPLE, signIn, text } from "./support/app";

const THEMES = [
  { key: "light", label: text["theme.light"] },
  { key: "dark", label: text["theme.dark"] },
  { key: "warm", label: text["theme.warm"] },
] as const;

async function violations(page: Page): Promise<string[]> {
  const results = await new AxeBuilder({ page }).withTags(["wcag2a", "wcag2aa"]).analyze();
  return results.violations.map(
    (violation) => `${violation.id}: ${violation.nodes.map((node) => node.target.join(" ")).join(" | ")}`,
  );
}

test("the sign-in page passes the automated accessibility checks in every theme", async ({
  page,
}) => {
  for (const theme of THEMES) {
    await page.addInitScript((key) => window.localStorage.setItem("metc.theme", key), theme.key);
    await page.goto("/login");
    await expect(page.getByText(text["server.online"])).toBeVisible();
    await expect(page.locator("html")).toHaveAttribute("data-theme", theme.key);

    expect(await violations(page), `sign-in page, ${theme.key} theme`).toEqual([]);
  }
});

test("the home page switches theme at once, keeps it, and stays accessible", async ({ page }) => {
  await signIn(page, PEOPLE.registrarIt);
  await expect(page.getByText("مسجل القسم")).toBeVisible();

  for (const theme of THEMES) {
    await page.getByRole("radio", { name: theme.label, exact: true }).check();
    await expect(page.locator("html")).toHaveAttribute("data-theme", theme.key);

    expect(await violations(page), `home page, ${theme.key} theme`).toEqual([]);
    const overflow = await page.evaluate(
      () => document.documentElement.scrollWidth > document.documentElement.clientWidth,
    );
    expect(overflow, "no horizontal scrolling on a phone").toBe(false);
  }

  // The last choice follows the account: it is still there after a reload.
  await page.reload();
  await expect(page.locator("html")).toHaveAttribute("data-theme", "warm");
  await expect(page.getByRole("radio", { name: text["theme.warm"], exact: true })).toBeChecked();
});
