import { expect, test } from "@playwright/test";

import { PEOPLE, signIn, signOut, text, violations, visit } from "./support/app";
import { admit } from "./support/students";

const PROGRAM = "علوم الحاسوب";
const NAME = "طالب سدّد قبل النظام";
const PAPER = "إيصال ورقي اصطناعي 4471";

test("a registrar records what was paid before the system, and the finance manager approves it with no receipt", async ({
  page,
}) => {
  await signIn(page, PEOPLE.registrarIt);
  await admit(page, {
    nameAr: NAME,
    nameEn: "Paid Before The System",
    idNo: "P0100880",
    certificate: "شهادة سودانية (ج.س)",
  });
  const file = page.url();
  const enrollment = page.getByRole("region", { name: `${text["enrollment.title"]}: ${PROGRAM}` });
  const onFile = enrollment.getByRole("region", { name: text["prior.onFile"] });

  // The term is registered first: the payment covers what the system raised.
  await enrollment.getByRole("link", { name: text["enrollment.register"] }).click();
  await page
    .getByLabel(text["register.term"], { exact: true })
    .selectOption({ label: "الفصل الأول 2026-2027" });
  await page.getByRole("button", { name: text["register.submit"] }).click();
  await expect(page.getByText(text["register.done"])).toBeVisible();

  await onFile.getByRole("link", { name: text["prior.title"] }).click();
  await expect(page.getByRole("heading", { level: 1, name: text["prior.title"] })).toBeVisible();
  expect(await violations(page)).toEqual([]);
  const amount = page.getByRole("textbox", {
    name: `${text["prior.amount"]} ${text["currency.SDG"]}`,
  });
  // More than the year owes is refused by the server, and nothing is recorded.
  await amount.fill("900000");
  await page.getByLabel(text["prior.reference"]).fill(PAPER);
  await page.getByRole("button", { name: text["prior.submit"] }).click();
  await expect(page.getByRole("alert").filter({ hasText: "700000.00" })).toBeVisible();
  // The first term whole: its registration share and its tuition.
  await amount.fill("350000");
  await page.getByRole("button", { name: text["prior.submit"] }).click();

  await expect(page.getByText(text["prior.recorded"])).toBeVisible();
  await expect(onFile).toContainText(text["priorPayment.awaiting"]);
  await expect(onFile).toContainText(PAPER);
  // Recorded, it pays nothing yet, and no second one is offered.
  await expect(onFile.getByRole("link", { name: text["prior.title"] })).toHaveCount(0);
  const term = enrollment.getByRole("region", { name: "الفصل الأول 2026-2027" });
  await expect(term).not.toContainText(text["payment.fully_registered"]);
  expect(await violations(page)).toEqual([]);
  await signOut(page);

  await signIn(page, PEOPLE.finance);
  await page.getByRole("link", { name: text["task.priorPayments"] }).click();
  await expect(
    page.getByRole("heading", { level: 1, name: text["prior.listTitle"] }),
  ).toBeVisible();
  const waiting = page.getByRole("listitem", { name: NAME });
  await expect(waiting).toContainText(PAPER);
  await expect(waiting).toContainText("350,000 ج.س");
  // What the student owes now is beside what the paper says was paid.
  await expect(waiting).toContainText("700,000 ج.س");
  expect(await violations(page)).toEqual([]);
  await waiting.getByRole("button", { name: text["prior.approve"] }).click();
  const dialog = page.getByRole("dialog");
  await expect(dialog).toContainText(text["prior.approveBody"]);
  await dialog.getByRole("button", { name: text["prior.approve"] }).click();
  await expect(page.getByText(text["prior.noneAwaiting"])).toBeVisible();

  // The term is paid on the file, by a document that is no receipt.
  await page.goto(file);
  await expect(onFile).toContainText(text["priorPayment.approved"]);
  await expect(onFile).toContainText(text["prior.notRevenue"]);
  await expect(term).toContainText(text["payment.fully_registered"]);
  expect(await violations(page)).toEqual([]);
  await visit(page, "nav.receipts");
  await page.getByLabel(text["receipts.search"]).fill(NAME);
  await page.getByRole("button", { name: text["common.search"] }).click();
  await expect(page.getByText(text["receipts.noMatch"])).toBeVisible();
});
