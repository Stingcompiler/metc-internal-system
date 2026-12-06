import { expect, test } from "@playwright/test";

import { PEOPLE, signIn, text, violations } from "./support/app";

test("a registrar's home page starts with their tasks, and the first one opens the admission form", async ({
  page,
}) => {
  await signIn(page, PEOPLE.registrarIt);

  const tasks = page.getByRole("region", { name: text["home.tasks"] });
  await expect(tasks.getByRole("link")).toHaveText([
    text["task.admit"],
    text["task.findStudent"],
    text["task.certificate"],
  ]);
  // The tasks come before the account's details, at the top of the page.
  const first = (await tasks.boundingBox())!;
  const roles = (await page.getByRole("heading", { name: text["home.roles"] }).boundingBox())!;
  expect(first.y).toBeLessThan(roles.y);
  expect(await violations(page)).toEqual([]);

  await tasks.getByRole("link", { name: text["task.admit"] }).click();
  await expect(page).toHaveURL(/\/students\/new$/);
  await expect(page.getByRole("heading", { level: 1, name: text["admit.title"] })).toBeVisible();
});
