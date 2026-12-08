import { expect, test } from "@playwright/test";

import { fillSignIn, nav, PEOPLE, signOut, text } from "./support/app";
import { fromBase32, nextCode, rememberKey } from "./support/totp";

test("a privileged role is locked until the second factor is set up, then asks for a code", async ({
  page,
}) => {
  await fillSignIn(page, PEOPLE.dean.email);

  // Nothing but the setup page, whatever address is opened.
  await expect(page.getByText(text["mfa.requiredNotice"])).toBeVisible();
  await expect(nav(page).getByRole("link")).toHaveCount(0);
  await page.goto("/accounts");
  await expect(page.getByText(text["mfa.requiredNotice"])).toBeVisible();

  await page.getByRole("button", { name: text["mfa.start"] }).click();
  await expect(page.getByRole("img", { name: text["mfa.qrAlt"] })).toBeVisible();
  const key = fromBase32(await page.getByLabel(text["mfa.secret"]).inputValue());
  rememberKey(PEOPLE.dean.email, key);

  await page.getByLabel(text["mfa.code"]).fill("000000");
  await page.getByRole("button", { name: text["mfa.confirm"] }).click();
  await expect(page.getByText(/الرمز غير صحيح/)).toBeVisible();

  await page.getByLabel(text["mfa.code"]).fill(nextCode(key));
  await page.getByRole("button", { name: text["mfa.confirm"] }).click();

  const codes = page.getByRole("list", { name: text["mfa.recoveryTitle"] }).getByRole("listitem");
  await expect(codes).toHaveCount(8);
  const recovery = (await codes.first().textContent()) ?? "";
  await expect(nav(page).getByRole("link")).toHaveCount(0);
  await page.getByRole("button", { name: text["mfa.recoveryDone"] }).click();
  await expect(nav(page).getByRole("link", { name: text["nav.home"] })).toBeVisible();
  await expect(page.getByText(text["home.mfaOn"])).toBeVisible();

  // From now on the password alone is not enough.
  await signOut(page);
  await fillSignIn(page, PEOPLE.dean.email);
  const code = page.getByLabel(text["login.otp"]);
  await expect(code).toBeVisible();
  await expect(page.getByRole("alert")).toHaveCount(0);
  await code.fill("000000");
  await page.getByRole("button", { name: text["login.submit"] }).click();
  await expect(page.getByText(/الرمز غير صحيح أو سبق استعماله/)).toBeVisible();
  await code.fill(nextCode(key));
  await page.getByRole("button", { name: text["login.submit"] }).click();
  await expect(page.getByText(PEOPLE.dean.name)).toBeVisible();

  // A recovery code stands in for the phone, once.
  await signOut(page);
  await fillSignIn(page, PEOPLE.dean.email);
  await page.getByLabel(text["login.otp"]).fill(recovery);
  await page.getByRole("button", { name: text["login.submit"] }).click();
  await expect(page.getByText(PEOPLE.dean.name)).toBeVisible();
  await signOut(page);
  await fillSignIn(page, PEOPLE.dean.email);
  await page.getByLabel(text["login.otp"]).fill(recovery);
  await page.getByRole("button", { name: text["login.submit"] }).click();
  await expect(page.getByText(/الرمز غير صحيح أو سبق استعماله/)).toBeVisible();
});
