import { expect, test } from "@playwright/test";

import { nav, PEOPLE, signIn, text } from "./support/app";

test("on a wide screen the navigation sits on the right and opens the accounts page", async ({
  page,
}) => {
  await signIn(page, PEOPLE.approver);

  const box = await nav(page).boundingBox();
  const width = page.viewportSize()?.width ?? 0;
  expect(box).not.toBeNull();
  expect(Math.round((box?.x ?? 0) + (box?.width ?? 0))).toBe(width);
  expect(Math.round(box?.width ?? 0)).toBe(224);

  await nav(page).getByRole("link", { name: text["nav.accounts"] }).click();
  await expect(page.getByRole("heading", { name: text["accounts.title"] })).toBeVisible();
  await expect(nav(page).getByRole("link", { name: text["nav.accounts"] })).toHaveAttribute(
    "aria-current",
    "page",
  );
  // An approver browses accounts but does not create them.
  await expect(page.getByRole("link", { name: text["accounts.new"] })).toHaveCount(0);
  await expect(page.getByText(PEOPLE.admin.name)).toBeVisible();
});

test("on a wide screen every page has its own place and nothing hides under «more»", async ({
  page,
}) => {
  await signIn(page, PEOPLE.chief);

  await expect(nav(page).getByRole("link")).toHaveText(
    (
      [
        "nav.home",
        "nav.students",
        "nav.permits",
        "nav.certificates",
        "nav.reports",
        "nav.college",
        "nav.imports",
        "nav.accounts",
        "nav.grants",
        "nav.security",
      ] as const
    ).map((key) => text[key]),
  );
  await expect(nav(page).getByRole("button", { name: text["nav.more"] })).toHaveCount(0);
});
