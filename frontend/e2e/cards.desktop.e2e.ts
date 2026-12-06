import { expect, test } from "@playwright/test";

import { PEOPLE, signIn, text } from "./support/app";

test("a card's title is a header across the whole card under a line, and the card casts a shadow", async ({
  page,
}) => {
  await signIn(page, PEOPLE.chief);

  const card = page.locator("section").filter({ has: page.getByRole("heading", { name: text["home.roles"] }) });
  const heading = card.getByRole("heading", { name: text["home.roles"] });
  const cardBox = (await card.boundingBox())!;
  const headBox = (await heading.boundingBox())!;
  // From one inner edge of the card to the other, at its top.
  expect(Math.round(headBox.x)).toBe(Math.round(cardBox.x + 1));
  expect(Math.round(headBox.width)).toBe(Math.round(cardBox.width - 2));
  expect(Math.round(headBox.y)).toBe(Math.round(cardBox.y + 1));
  expect(await heading.evaluate((node) => getComputedStyle(node).borderBottomWidth)).toBe("1px");
  expect(await card.evaluate((node) => getComputedStyle(node).boxShadow)).not.toBe("none");
});

test("a table sits in a card of its own with a shaded header row", async ({ page }) => {
  await signIn(page, PEOPLE.chief);
  await page.goto("/reports");

  const box = page.getByRole("group").filter({ has: page.locator("table") }).first();
  await expect(box).toBeVisible();
  expect(await box.evaluate((node) => getComputedStyle(node).boxShadow)).not.toBe("none");
  const shade = await box
    .locator("thead tr")
    .first()
    .evaluate((node) => getComputedStyle(node).backgroundColor);
  const canvas = await page.evaluate(() => getComputedStyle(document.body).backgroundColor);
  expect(shade).toBe(canvas);
});
