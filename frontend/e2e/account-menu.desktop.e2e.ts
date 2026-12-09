import { expect, test } from "@playwright/test";

import { PEOPLE, signIn, text } from "./support/app";

test("on a wide screen the account menu opens under the name, beside the side list, not over it", async ({
  page,
}) => {
  await signIn(page, PEOPLE.registrarIt);
  const name = page.getByRole("button", { name: PEOPLE.registrarIt.name });
  // Measured before it opens: an open menu hides the page behind it from assistive tech.
  const opener = (await name.boundingBox())!;
  await name.click();
  const menu = page.getByRole("dialog", { name: text["accountMenu.title"] });
  await expect(menu).toBeVisible();

  const panel = (await menu.boundingBox())!;
  const side = (await page.locator("aside").boundingBox())!;
  // Under the header, starting on the right as Arabic reads, and clear of the side list.
  expect(panel.y).toBeGreaterThanOrEqual(opener.y + opener.height);
  expect(panel.x + panel.width).toBeLessThanOrEqual(side.x);
  expect(side.x - (panel.x + panel.width)).toBeLessThan(48);
  // The four looks sit in one row, each an icon over its name.
  const radios = menu.getByRole("radio");
  await expect(radios).toHaveCount(4);
  const rows = new Set<number>();
  for (const box of await radios.evaluateAll((nodes) =>
    nodes.map((node) => Math.round((node.closest("label") ?? node).getBoundingClientRect().top)),
  )) {
    rows.add(box);
  }
  expect(rows.size).toBe(1);
});
