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

test("every task on the registrar's home opens a page that works, with no error on it", async ({
  page,
}) => {
  // The walkthrough of 2026-12-13: «طلب شهادة لطالب» opened the form on student 0 and an error.
  await signIn(page, PEOPLE.registrarIt);
  const tasks = page.getByRole("region", { name: text["home.tasks"] });
  await expect(tasks.getByRole("link").first()).toBeVisible();
  const names = await tasks.getByRole("link").allTextContents();
  expect(names.length).toBeGreaterThan(2);

  for (const name of names) {
    await page.goto("/");
    await tasks.getByRole("link", { name }).click();
    await expect(page.getByRole("main").getByRole("heading", { level: 1 })).toBeVisible();
    await page.waitForLoadState("networkidle");
    await expect(page.getByRole("main").getByRole("alert")).toHaveCount(0);
  }

  await page.goto("/");
  await tasks.getByRole("link", { name: text["task.certificate"] }).click();
  await expect(page.getByText(text["certificates.pickStudent"])).toBeVisible();
  await page.getByRole("link", { name: text["certificates.findStudent"] }).click();
  await expect(page.getByRole("heading", { level: 1, name: text["students.title"] })).toBeVisible();
});
