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
});

test("on a wide screen a form sets short fields two to a row, and the narrow sign-in card keeps one", async ({
  page,
}) => {
  await page.goto("/login");
  const email = await page.getByLabel(text["login.email"], { exact: true }).boundingBox();
  const password = await page.getByLabel(text["login.password"], { exact: true }).boundingBox();
  // The card is too narrow for two: one field under the other, each the card's width.
  expect(email && password).toBeTruthy();
  expect(password!.y).toBeGreaterThan(email!.y + email!.height);
  expect(Math.round(password!.width)).toBe(Math.round(email!.width));

  await signIn(page, PEOPLE.registrarIt);
  await page.goto("/students/new");
  const program = await page.getByLabel(text["enrollment.program"], { exact: true }).boundingBox();
  const year = await page.getByLabel(text["enrollment.admissionYear"], { exact: true }).boundingBox();
  expect(program && year).toBeTruthy();
  // Side by side on one row, the first on the right as Arabic reads.
  expect(Math.round(year!.y)).toBe(Math.round(program!.y));
  expect(program!.x).toBeGreaterThan(year!.x + year!.width);
});

test("on a wide screen the sign-in page gives the college's name one side and the form the middle of the other", async ({
  page,
}) => {
  await page.goto("/login");
  const screenSize = page.viewportSize()!;
  const brand = (await page.getByRole("banner").boundingBox())!;
  const form = (await page.locator("form").boundingBox())!;
  // The name fills its side from top to bottom, on the right as Arabic reads.
  expect(Math.round(brand.x + brand.width)).toBe(screenSize.width);
  expect(brand.height).toBeGreaterThanOrEqual(screenSize.height - 1);
  await expect(page.getByRole("banner")).toContainText(text["app.description"]);
  // The form is in the middle of the rest of the screen, not against its edge.
  expect(form.x + form.width).toBeLessThan(brand.x);
  expect(Math.abs(form.x + form.width / 2 - brand.x / 2)).toBeLessThan(4);
});
