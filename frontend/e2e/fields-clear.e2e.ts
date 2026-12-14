import { expect, test } from "@playwright/test";

import { PEOPLE, signIn, text } from "./support/app";

/*
 * On a phone the bar of places is fixed at the foot of the screen. A field reached by Tab,
 * or by the keyboard's "Next", is brought into view by the browser: it must stop above the
 * bar, label and all, never under its buttons.
 */
test("every field of the admission form, reached by Tab on a phone, stands clear of the bar", async ({
  page,
}) => {
  await signIn(page, PEOPLE.registrarIt);
  await page.goto("/students/new");
  await expect(page.getByRole("heading", { level: 1, name: text["admit.title"] })).toBeVisible();
  const bar = page.getByRole("navigation", { name: text["nav.label"] });
  const barTop = (await bar.boundingBox())!.y;

  const submit = page.getByRole("button", { name: text["admit.submit"] });
  await page.locator("main").getByRole("combobox").first().focus();
  let reached = 0;
  for (let step = 0; step < 60; step++) {
    const where = await page.evaluate(() => {
      const el = document.activeElement as HTMLElement;
      const box = el.getBoundingClientRect();
      const field = ["INPUT", "SELECT", "TEXTAREA"].includes(el.tagName);
      return { field, bottom: box.bottom, top: box.top, name: el.id || el.tagName };
    });
    if (where.field) {
      reached++;
      expect(where.bottom, `${where.name} under the bar`).toBeLessThanOrEqual(barTop);
      expect(where.top, `${where.name} above the screen`).toBeGreaterThanOrEqual(0);
    }
    if (await submit.evaluate((el) => el === document.activeElement)) break;
    await page.keyboard.press("Tab");
  }
  // The form has well over a screen of fields: the walk went through them.
  expect(reached).toBeGreaterThan(12);
});
