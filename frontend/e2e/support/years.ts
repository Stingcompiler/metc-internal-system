import { expect } from "@playwright/test";
import type { Page } from "@playwright/test";

import { PEOPLE, signIn, signOut, text } from "./app";

/** A year from before the system: the chief registrar opens it and closes it on a reference. */
export async function addPastYear(page: Page, startYear: string) {
  await signIn(page, PEOPLE.chief);
  await page.goto("/college/years/new");
  await page.getByLabel(text["yearNew.startYear"]).fill(startYear);
  for (const currency of ["SDG", "USD"] as const) {
    await page
      .getByRole("textbox", { name: `${text["yearNew.fee"]} ${text[`currency.${currency}`]}` })
      .fill("100");
  }
  await page.getByRole("button", { name: text["yearNew.submit"] }).click();
  await expect(page.getByText(text["year.created"])).toBeVisible();
  await page
    .getByRole("region", { name: text["year.actions"] })
    .getByRole("link", { name: text["close.title"] })
    .click();
  await page.getByLabel(text["close.reference"]).fill("عام اصطناعي سابق للنظام");
  await page.getByRole("button", { name: text["close.submit"] }).click();
  await page.getByRole("dialog").getByRole("button", { name: text["close.submit"] }).click();
  await expect(page.getByText(text["year.closedDone"])).toBeVisible();
  await signOut(page);
}
