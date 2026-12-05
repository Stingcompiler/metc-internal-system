import { expect, test } from "@playwright/test";

import { PEOPLE, signIn, signOut, text, violations, visit } from "./support/app";
import { admit } from "./support/students";

// The second test grants again what the first one withdrew.
test.describe.configure({ mode: "serial" });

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

test("a registrar reduces a term's tuition within the delegation, once and for a reason", async ({
  page,
}) => {
  await signIn(page, PEOPLE.academic);
  await visit(page, "nav.delegations");
  const form = page.getByRole("form", { name: text["delegations.grant"] });
  await form
    .getByLabel(text["delegations.registrar"])
    .selectOption({ label: `${PEOPLE.registrarIt.name} · تقانة المعلومات` });
  await form.getByLabel(text["delegations.ceiling"]).fill("30");
  await form.getByLabel(text["delegations.to"]).fill("2099-01-31");
  await form.getByLabel(text["delegations.reference"]).fill("قرار اصطناعي للتخفيض");
  await form.getByRole("button", { name: text["delegations.submit"] }).click();
  await expect(form.getByRole("status")).toBeVisible();
  await signOut(page);

  await signIn(page, PEOPLE.registrarIt);
  await admit(page, {
    nameAr: "سلمى عثمان التجريبية",
    nameEn: "Salma Osman Synthetic",
    idNo: "P7700931",
    certificate: "شهادة سودانية (ج.س)",
  });
  const enrollment = page.getByRole("region", { name: `${text["enrollment.title"]}: علوم الحاسوب` });
  await enrollment.getByRole("link", { name: text["enrollment.register"] }).click();
  await page
    .getByLabel(text["register.term"], { exact: true })
    .selectOption({ label: "الفصل الأول 2026-2027" });
  await page.getByRole("button", { name: text["register.submit"] }).click();
  await expect(page.getByText(text["register.done"])).toBeVisible();

  const term = enrollment.getByRole("region", { name: /الفصل الأول/ });
  await term.getByRole("button", { name: text["discount.action"] }).click();
  const dialog = page.getByRole("dialog", { name: new RegExp(text["discount.title"]) });
  await expect(dialog).toContainText(`${text["discount.ceiling"]} ٣٠٪`);
  await dialog.getByLabel(text["discount.percent"]).fill("٤٠");
  await dialog.getByLabel(text["discount.reason"]).fill("تفوّق أكاديمي (اختبار)");
  await dialog.getByRole("button", { name: text["discount.confirm"] }).click();
  await expect(dialog.getByText(`${text["discount.aboveCeiling"]} ٣٠٪`)).toBeVisible();
  await dialog.getByLabel(text["discount.percent"]).fill("٢٥");
  await expect(dialog.getByRole("status")).toContainText(text["discount.netAfter"]);
  expect(await violations(page)).toEqual([]);
  await dialog.getByRole("button", { name: text["discount.confirm"] }).click();

  await expect(term.getByText(text["discount.done"])).toBeVisible();
  await expect(term).toContainText(`${text["statement.discount"]} ٢٥٪`);
  await expect(term).toContainText("تفوّق أكاديمي (اختبار)");
  await expect(term.getByRole("button", { name: text["discount.action"] })).toHaveCount(0);
  // Read again, the item stays reduced and is not offered a second time.
  await page.reload();
  const again = page
    .getByRole("region", { name: `${text["enrollment.title"]}: علوم الحاسوب` })
    .getByRole("region", { name: /الفصل الأول/ });
  await expect(again).toContainText(`${text["statement.discount"]} ٢٥٪`);
  await expect(again.getByRole("button", { name: text["discount.action"] })).toHaveCount(0);

  // The report counts it under the delegation.
  await page.goto("/reports");
  const report = page.getByRole("region", { name: text["reports.delegations"] });
  await expect(
    report.getByRole("link", { name: `${PEOPLE.registrarIt.name} · ${text["reports.discountCount"]}: ١` }),
  ).toBeVisible();
});
