import { expect, test, type Locator } from "@playwright/test";

import { PEOPLE, signIn, text } from "./support/app";

const style = (locator: Locator, property: string) =>
  locator.evaluate((node, name) => getComputedStyle(node).getPropertyValue(name), property);

test("a filter is a framed box with its arrow inside it, not words on the page", async ({ page }) => {
  await signIn(page, PEOPLE.registrarIt);
  await page.goto("/certificates");

  const filter = page.getByRole("combobox", { name: text["certificates.shown"] });
  await expect(filter).toBeVisible();
  expect(await style(filter, "border-top-width")).toBe("1px");
  expect(await style(filter, "background-color")).not.toBe("rgba(0, 0, 0, 0)");
  // The page narrows the field; the arrow stays at the box's own far end.
  const box = (await filter.boundingBox())!;
  const arrow = (await filter.locator("xpath=following-sibling::*[name()='svg']").boundingBox())!;
  expect(arrow.x).toBeGreaterThanOrEqual(box.x);
  expect(arrow.x + arrow.width).toBeLessThanOrEqual(box.x + box.width);
  expect(box.width).toBeLessThanOrEqual(320);
});

test("a link that starts a task is framed like a button; a link to read is underlined", async ({ page }) => {
  await page.goto("/login");
  const toRead = page.getByRole("link", { name: text["login.setPasswordLink"] });
  expect(await style(toRead, "text-decoration-line")).toBe("underline");

  // A registrar has not turned the second factor on: home offers to.
  await signIn(page, PEOPLE.registrarIt);
  const task = page.getByRole("link", { name: text["home.mfaManage"] });
  await expect(task).toBeVisible();
  expect(await style(task, "border-top-width")).toBe("1px");
  expect(await style(task, "text-decoration-line")).toBe("none");
  expect((await task.boundingBox())!.height).toBeGreaterThanOrEqual(44);
});
