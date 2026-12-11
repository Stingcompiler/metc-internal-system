import { expect, test } from "@playwright/test";

import { fillSignIn, nav, PEOPLE, signIn, signOut, text } from "./support/app";

test("a wrong password is refused with a clear message", async ({ page }) => {
  await fillSignIn(page, PEOPLE.registrarIt.email, "not-the-password");

  await expect(page.getByRole("alert")).toHaveText("البريد أو كلمة المرور غير صحيحة.");
  await expect(page.getByRole("heading", { name: text["login.title"] })).toBeVisible();
  await expect(page.getByRole("button", { name: text["login.submit"] })).toBeEnabled();
});

test("a department registrar sees their role and only their department", async ({ page }) => {
  await signIn(page, PEOPLE.registrarIt);

  await expect(page.getByText("مسجل القسم")).toBeVisible();
  await expect(page.getByText("تقانة المعلومات").first()).toBeVisible();
  await expect(page.getByText("إدارة الأعمال")).toHaveCount(0);
  await expect(nav(page).getByRole("link", { name: text["nav.accounts"] })).toHaveCount(0);
  await expect(nav(page).getByRole("link", { name: text["nav.grants"] })).toHaveCount(0);

  // The pages themselves are closed too, not only hidden from the menu.
  await page.goto("/accounts");
  await expect(page.getByRole("heading", { name: text["home.roles"] })).toBeVisible();
});

test("the session survives a reload and ends at sign-out", async ({ page }) => {
  await signIn(page, PEOPLE.registrarIt);

  await page.reload();
  await expect(page.getByText(PEOPLE.registrarIt.name)).toBeVisible();

  await signOut(page);
  await page.reload();
  await expect(page.getByRole("heading", { name: text["login.title"] })).toBeVisible();
});

test("another department cannot be reached by calling the API directly", async ({ page }) => {
  const profile = page.waitForRequest((request) => request.url().endsWith("/api/v1/auth/me/"));
  await signIn(page, PEOPLE.registrarIt);
  const authorization = (await profile).headers().authorization ?? "";
  expect(authorization).toMatch(/^Bearer /);
  const headers = { Authorization: authorization };

  const listed = await page.request.get("/api/v1/college/departments/", { headers });
  const mine = (await listed.json()) as { id: number; code: string }[];
  expect(mine.map((department) => department.code)).toEqual(["IT"]);

  // The seed creates three departments; the two others answer as if they did not exist.
  const outcomes: Record<number, number> = {};
  for (const id of [1, 2, 3, 4, 5, 6]) {
    const response = await page.request.get(`/api/v1/college/departments/${id}/`, { headers });
    outcomes[id] = response.status();
  }
  const reachable = Object.entries(outcomes).filter(([, status]) => status === 200);
  expect(reachable).toHaveLength(1);
  expect(Number(reachable[0]?.[0])).toBe(mine[0]?.id);
  expect(Object.values(outcomes).filter((status) => status === 404)).toHaveLength(5);

  const anonymous = await page.request.get("/api/v1/college/departments/");
  expect(anonymous.status()).toBe(401);
});

test("a renewal whose response is lost does not end the session", async ({ page }) => {
  await signIn(page, PEOPLE.registrarIt);

  // The server exchanges the token, but the answer never reaches the browser:
  // the request goes through, the connection drops, and the browser is left
  // with the cookie it had before. (Playwright would otherwise keep the new
  // cookie from the forwarded request, so the old one is put back.)
  const held = await page.context().cookies();
  expect(held.some((cookie) => cookie.name === "metc_refresh")).toBe(true);
  await page.route(
    "**/api/v1/auth/refresh/",
    async (route) => {
      const exchanged = await route.fetch();
      expect(exchanged.status()).toBe(200);
      await page.context().addCookies(held);
      await route.abort("connectionreset");
    },
    { times: 1 },
  );
  await page.reload();
  // No answer is not a refusal: the account was signed in here, so the app says the server
  // is out of reach rather than asking for a password (plan §11, 11.1). Its screen was not
  // locked, so it reads on from what this device read (developer's decision of 2026-12-11).
  await expect(
    page.getByRole("status").filter({ hasText: text["connection.offline"] }),
  ).toBeVisible();
  await expect(page.getByRole("button", { name: text["home.signOut"] })).toBeVisible();
  await expect(page.getByRole("heading", { name: text["login.title"] })).toHaveCount(0);
  const still = await page.context().cookies();
  expect(still.find((cookie) => cookie.name === "metc_refresh")?.value).toBe(
    held.find((cookie) => cookie.name === "metc_refresh")?.value,
  );

  // The browser still holds the cookie the server just replaced. It is accepted once more.
  await page.reload();
  await expect(page.getByText(PEOPLE.registrarIt.name)).toBeVisible();
  await expect(page.getByText("مسجل القسم")).toBeVisible();
});
