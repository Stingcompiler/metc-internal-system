import { expect, test } from "@playwright/test";

import { nav, PEOPLE, signIn, text, violations } from "./support/app";

test("on a tablet every place sits on a rail at the right, its icon over its name, and nothing hides under «more»", async ({
  page,
}) => {
  await signIn(page, PEOPLE.chief);

  const rail = (await nav(page).boundingBox())!;
  const screenSize = page.viewportSize()!;
  // A narrow rail on the right as Arabic reads, beside the page rather than under it.
  expect(Math.round(rail.x + rail.width)).toBe(screenSize.width);
  expect(rail.width).toBeLessThan(120);
  const main = (await page.getByRole("main").boundingBox())!;
  expect(main.x + main.width).toBeLessThanOrEqual(rail.x + 1);

  await expect(nav(page).getByRole("link")).toHaveText(
    (
      [
        "nav.home",
        "nav.students",
        "nav.permits",
        "nav.certificates",
        "nav.special",
        "nav.reports",
        "nav.college",
        "nav.rosters",
        "nav.imports",
        "nav.audit",
        "nav.accounts",
        "nav.grants",
        "nav.security",
      ] as const
    ).map((key) => text[key]),
  );
  await expect(nav(page).getByRole("button", { name: text["nav.more"] })).toHaveCount(0);

  const accounts = nav(page).getByRole("link", { name: text["nav.accounts"] });
  const icon = (await accounts.locator("svg").boundingBox())!;
  const name = (await accounts.getByText(text["nav.accounts"]).boundingBox())!;
  expect(name.y).toBeGreaterThanOrEqual(icon.y + icon.height);

  await accounts.click();
  await expect(page.getByRole("heading", { name: text["accounts.title"] })).toBeVisible();
  await expect(accounts).toHaveAttribute("aria-current", "page");
  expect(await violations(page)).toEqual([]);
});

test("on a tablet the sign-in form sits in the middle of the space under the college's name", async ({
  page,
}) => {
  await page.goto("/login");
  const screenSize = page.viewportSize()!;
  const band = (await page.getByRole("banner").boundingBox())!;
  const form = (await page.locator("form").boundingBox())!;
  // The name is a band across the top, not a side panel.
  expect(Math.round(band.width)).toBe(screenSize.width);
  expect(form.y).toBeGreaterThan(band.y + band.height);
  // The form is in the middle of the width, and well down the page rather than at its top.
  expect(Math.abs(form.x + form.width / 2 - screenSize.width / 2)).toBeLessThan(4);
  expect(form.y - (band.y + band.height)).toBeGreaterThan(150);
  expect(await violations(page)).toEqual([]);
});
