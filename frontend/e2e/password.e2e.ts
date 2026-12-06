import { expect, test } from "@playwright/test";

import { PASSWORD, PEOPLE, text, violations } from "./support/app";

test("the sign-in password can be shown to check it, hidden again, and still signs in", async ({
  page,
}) => {
  await page.goto("/login");
  const field = page.getByLabel(text["login.password"], { exact: true });
  await field.fill("a-typed-word");
  await expect(field).toHaveAttribute("type", "password");

  await page.getByRole("button", { name: text["password.show"] }).click();
  await expect(field).toHaveAttribute("type", "text");
  await expect(field).toHaveValue("a-typed-word");
  // Showing the password is not sending the form: nothing is refused yet.
  await expect(page.getByText(text["field.required"])).toHaveCount(0);
  // The button sits inside the field at its left end, where a password ends, and is big
  // enough for a finger.
  const box = (await field.boundingBox())!;
  const hide = page.getByRole("button", { name: text["password.hide"] });
  const button = (await hide.boundingBox())!;
  expect(button.x).toBeGreaterThanOrEqual(box.x);
  expect(button.x + button.width).toBeLessThan(box.x + box.width / 2);
  expect(button.y).toBeGreaterThanOrEqual(box.y);
  expect(button.y + button.height).toBeLessThanOrEqual(box.y + box.height);
  expect(button.height).toBeGreaterThanOrEqual(32);
  expect(await violations(page)).toEqual([]);
  await hide.click();
  await expect(field).toHaveAttribute("type", "password");

  // Shown or not, the form sends what was typed.
  await page.getByLabel(text["login.email"], { exact: true }).fill(PEOPLE.registrarIt.email);
  await field.fill(PASSWORD);
  await page.getByRole("button", { name: text["login.submit"] }).click();
  await expect(page.getByRole("button", { name: text["home.signOut"] })).toBeVisible();
});
