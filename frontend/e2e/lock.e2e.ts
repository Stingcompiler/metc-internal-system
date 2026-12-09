/**
 * The screen locks after the college's idle minutes, in every tab, and the server refuses
 * the session until it opens: with the security PIN on a device its owner trusted, or with
 * the password. What was typed on the page is still there after it opens.
 */
import { expect, test } from "@playwright/test";
import type { Page } from "@playwright/test";

import { PASSWORD, PEOPLE, signOut, text, violations } from "./support/app";

const person = PEOPLE.newcomer;
const PIN = "480317";

async function signInTrusting(page: Page, trust: boolean) {
  await page.goto("/login");
  await page.getByLabel(text["login.email"]).fill(person.email);
  await page.getByLabel(text["login.password"], { exact: true }).fill(PASSWORD);
  if (trust) {
    await page.getByLabel(text["login.trustDevice"]).check();
  }
  await page.getByRole("button", { name: text["login.submit"] }).click();
  await expect(page.getByRole("button", { name: text["home.signOut"] })).toBeVisible();
}

const lockScreen = (page: Page) => page.getByRole("dialog", { name: text["lock.title"] });

test("idle too long, every tab locks, and the PIN opens them with the work as it was", async ({
  page,
  context,
}) => {
  await page.clock.install();
  await signInTrusting(page, true);

  // The PIN is chosen with the password, on a device this account now trusts.
  await page.goto("/security");
  await expect(page.getByText(text["pin.thisDeviceTrusted"])).toBeVisible();
  const pinSection = page.getByRole("region", { name: text["pin.title"] });
  await pinSection
    .getByRole("button", { name: new RegExp(`^(${text["pin.save"]}|${text["pin.change"]})$`) })
    .click();
  await page.getByLabel(text["pin.new"]).fill(PIN);
  await page.getByLabel(text["pin.password"], { exact: true }).fill(PASSWORD);
  await pinSection.getByRole("button", { name: text["pin.save"] }).click();
  await expect(page.getByText(text["pin.saved"])).toBeVisible();

  // Something half typed, and a second tab of the same session.
  await pinSection.getByRole("button", { name: text["pin.change"] }).click();
  await page.getByLabel(text["pin.new"]).fill("13");
  const other = await context.newPage();
  await other.goto("/");
  await expect(other.getByRole("button", { name: text["home.signOut"] })).toBeVisible();

  // A minute before the lock, the employee is told; then it comes, to both tabs.
  await page.clock.fastForward("09:05");
  await expect(page.getByRole("alertdialog", { name: text["lock.warningTitle"] })).toBeVisible();
  await page.clock.fastForward("01:00");
  await expect(lockScreen(page)).toBeVisible();
  await expect(lockScreen(other)).toBeVisible();
  await expect(page.getByLabel(text["pin.new"])).toBeHidden();
  expect(await violations(page)).toEqual([]);

  // The server refuses the session, whatever the page does.
  const refused = await page.evaluate(async () => {
    const response = await fetch("/api/v1/auth/refresh/", {
      method: "POST",
      headers: { "X-Requested-With": "XMLHttpRequest" },
    });
    return response.status;
  });
  expect(refused).toBe(423);

  // A wrong PIN is refused and slows the next try; the right one opens it.
  await lockScreen(page).getByLabel(text["lock.pin"]).fill("111222");
  await lockScreen(page).getByRole("button", { name: text["lock.open"] }).click();
  await expect(lockScreen(page).getByText(/غير صحيح/)).toBeVisible();
  await page.waitForTimeout(2_100);
  await lockScreen(page).getByLabel(text["lock.pin"]).fill(PIN);
  await lockScreen(page).getByRole("button", { name: text["lock.open"] }).click();

  await expect(lockScreen(page)).toHaveCount(0);
  await expect(page.getByLabel(text["pin.new"])).toHaveValue("13");
  await expect(lockScreen(other)).toHaveCount(0);
  await expect(other.getByRole("button", { name: text["home.signOut"] })).toBeVisible();
  await other.close();
  await signOut(page);
});

test("on a device nobody trusted, the password opens it, and another employee can sign in", async ({
  page,
}) => {
  await signInTrusting(page, false);

  await page.getByRole("button", { name: person.name }).click();
  await page.getByRole("button", { name: text["lock.now"] }).click();

  await expect(lockScreen(page)).toBeVisible();
  await expect(lockScreen(page).getByLabel(text["lock.password"], { exact: true })).toBeVisible();
  await expect(lockScreen(page).getByRole("button", { name: text["lock.usePin"] })).toHaveCount(0);

  // Reloading does not get past it: the lock is the server's.
  await page.reload();
  await expect(lockScreen(page)).toBeVisible();
  await lockScreen(page).getByLabel(text["lock.password"], { exact: true }).fill(PASSWORD);
  await lockScreen(page).getByRole("button", { name: text["lock.open"] }).click();
  await expect(page.getByRole("button", { name: text["home.signOut"] })).toBeVisible();

  // Locked again, it can be left for someone else.
  await page.getByRole("button", { name: person.name }).click();
  await page.getByRole("button", { name: text["lock.now"] }).click();
  await lockScreen(page).getByRole("button", { name: text["lock.signOut"] }).click();
  await expect(page.getByRole("heading", { name: text["login.title"] })).toBeVisible();
});
