import { expect, test } from "@playwright/test";

import { PEOPLE, signIn, signOut, text, violations, visit } from "./support/app";

test("academic affairs delegates a registrar to reduce tuition, then withdraws it for a reason", async ({
  page,
}) => {
  await signIn(page, PEOPLE.academic);
  await visit(page, "nav.delegations");
  await expect(page.getByRole("heading", { level: 1, name: text["delegations.title"] })).toBeVisible();

  const form = page.getByRole("form", { name: text["delegations.grant"] });
  await form
    .getByLabel(text["delegations.registrar"])
    .selectOption({ label: `${PEOPLE.registrarIt.name} · تقانة المعلومات` });
  await form.getByLabel(text["delegations.ceiling"]).fill("١٢٫٥");
  await form.getByLabel(text["delegations.to"]).fill("2099-01-31");
  await form.getByLabel(text["delegations.reference"]).fill("قرار اصطناعي للاختبار");
  await form.getByRole("button", { name: text["delegations.submit"] }).click();
  await expect(
    form.getByText(`${text["delegations.granted"]}${PEOPLE.registrarIt.name} ${text["delegations.upTo"]} ١٢٫٥٪`),
  ).toBeVisible();

  const row = page.getByRole("listitem", { name: `${PEOPLE.registrarIt.name} · ١٢٫٥٪` });
  await expect(row).toContainText(text["delegation.in_force"]);
  await expect(row).toContainText("قرار اصطناعي للاختبار");
  expect(await violations(page)).toEqual([]);

  // The same registrar cannot hold two delegations over the same days.
  await form
    .getByLabel(text["delegations.registrar"])
    .selectOption({ label: `${PEOPLE.registrarIt.name} · تقانة المعلومات` });
  await form.getByLabel(text["delegations.ceiling"]).fill("20");
  await form.getByLabel(text["delegations.to"]).fill("2099-01-31");
  await form.getByLabel(text["delegations.reference"]).fill("قرار ثانٍ");
  await form.getByRole("button", { name: text["delegations.submit"] }).click();
  await expect(form.getByRole("alert").filter({ hasText: "يُسحب أولاً" })).toBeVisible();

  await row.getByRole("button", { name: text["delegations.revoke"] }).click();
  await row.getByLabel(text["delegations.revokeReason"]).fill("انتهى الغرض (اختبار)");
  await row.getByRole("button", { name: text["delegations.revokeSubmit"] }).click();
  await expect(row).toContainText(text["delegation.revoked"]);
  await expect(row).toContainText("انتهى الغرض (اختبار)");
  await expect(row.getByRole("button", { name: text["delegations.revoke"] })).toHaveCount(0);
  await signOut(page);

  // The registrar reads the delegation in the reports, and has no page to grant one.
  await signIn(page, PEOPLE.registrarIt);
  await page.goto("/reports");
  const report = page.getByRole("region", { name: text["reports.delegations"] });
  await expect(report.getByRole("rowheader", { name: PEOPLE.registrarIt.name })).toBeVisible();
  await page.goto("/delegations");
  await expect(page.getByRole("heading", { level: 1, name: text["delegations.title"] })).toHaveCount(0);
});
