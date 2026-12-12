import { expect, test } from "@playwright/test";

import { overflow, text } from "./support/app";

/**
 * An Edge older than version 99 (2022) reads none of the stylesheet's cascade layers, where
 * the layout lives, and drew the sign-in page as one shield filling the window. The college
 * found it on a lab computer. Such a browser is played here: no CSSLayerBlockRule, and every
 * @layer block dropped from the stylesheet, as it drops them.
 */
function withoutLayers(css: string): string {
  let kept = "";
  let at = 0;
  while (at < css.length) {
    if (css.startsWith("@layer", at)) {
      const brace = css.indexOf("{", at);
      const semicolon = css.indexOf(";", at);
      if (semicolon !== -1 && (brace === -1 || semicolon < brace)) {
        at = semicolon + 1;
        continue;
      }
      let depth = 0;
      let end = brace;
      for (; end < css.length; end += 1) {
        if (css[end] === "{") depth += 1;
        else if (css[end] === "}" && (depth -= 1) === 0) break;
      }
      at = end + 1;
      continue;
    }
    kept += css[at];
    at += 1;
  }
  return kept;
}

test("a browser without cascade layers is told to update, in a notice that fits", async ({
  page,
}) => {
  await page.setViewportSize({ width: 1600, height: 757 });
  await page.addInitScript(() => {
    delete (window as { CSSLayerBlockRule?: unknown }).CSSLayerBlockRule;
  });
  await page.route("**/*.css", async (route) => {
    const response = await route.fetch();
    await route.fulfill({ response, body: withoutLayers(await response.text()) });
  });

  await page.goto("/login");

  const notice = page.getByRole("alert");
  await expect(notice).toContainText(text["oldBrowser.title"]);
  await expect(notice).toContainText("edge://settings/help");
  await expect(page.getByRole("button", { name: text["login.submit"] })).toHaveCount(0);
  await expect(page.locator("[data-shield]")).toHaveCount(0);
  expect(await overflow(page)).toEqual([]);
  const box = await notice.boundingBox();
  expect(box?.height ?? 0).toBeLessThan(757);
});

test("a stylesheet that never arrives leaves the shield its own size", async ({ page }) => {
  await page.setViewportSize({ width: 1600, height: 757 });
  await page.route("**/*.css", (route) => route.abort());

  await page.goto("/login");

  await expect(page.getByRole("button", { name: text["login.submit"] })).toBeVisible();
  const box = await page.locator("[data-shield]").boundingBox();
  expect(box?.width ?? Infinity).toBeLessThanOrEqual(188);
  expect(box?.height ?? Infinity).toBeLessThanOrEqual(208);
});

test("a current browser is not shown the notice", async ({ page }) => {
  await page.goto("/login");

  await expect(page.getByRole("button", { name: text["login.submit"] })).toBeVisible();
  await expect(page.getByText(text["oldBrowser.title"])).toHaveCount(0);
});
