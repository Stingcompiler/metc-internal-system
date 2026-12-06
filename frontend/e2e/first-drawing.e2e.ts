import { expect, test } from "@playwright/test";

import { PEOPLE, signIn, text, violations } from "./support/app";

test("the home page and the bar are drawn when the account's permissions arrive, and nothing moves after", async ({
  page,
}) => {
  // The answer about the account is held, as on a slow line, until the test lets it go.
  let arrive!: () => void;
  const held = new Promise<void>((resolve) => {
    arrive = resolve;
  });
  await page.route("**/api/v1/auth/me/", async (route) => {
    await held;
    await route.continue();
  });
  await signIn(page, PEOPLE.registrarIt);

  const bar = page.getByRole("navigation", { name: text["nav.label"] });
  const roles = page.getByRole("heading", { name: text["home.roles"] });
  // Signed in, and nothing is drawn that would move when the tasks and the places are put in.
  await expect(roles).toHaveCount(0);
  await expect(bar.getByRole("link")).toHaveCount(0);
  await expect(page.getByRole("main").getByRole("status")).toHaveText(text["common.loading"]);
  expect(await violations(page)).toEqual([]);

  arrive();
  await expect(roles).toBeVisible();
  const home = bar.getByRole("link", { name: text["nav.home"] });
  const first = { roles: await roles.boundingBox(), home: await home.boundingBox() };
  await expect(page.getByRole("region", { name: text["home.tasks"] })).toBeVisible();
  await expect(bar.getByRole("link", { name: text["nav.students"] })).toBeVisible();
  await expect(page.getByRole("heading", { name: text["home.departments"] })).toBeVisible();
  // Where the roles and the first place were first drawn is where they stay.
  expect(await roles.boundingBox()).toEqual(first.roles);
  expect(await home.boundingBox()).toEqual(first.home);
});
