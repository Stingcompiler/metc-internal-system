import { expect, test } from "@playwright/test";

import { PEOPLE, signIn, text, violations, visit } from "./support/app";
import { admit } from "./support/students";

const TERM = "2026-2027 · الفصل الأول";

test("the registry counts who studies a term, and each number opens the students behind it", async ({
  page,
}) => {
  await signIn(page, PEOPLE.registrarIt);
  await admit(page, {
    nameAr: "رامي حسن التجريبي",
    nameEn: "Rami Hassan Synthetic",
    idNo: "P7700941",
    certificate: "شهادة سودانية (ج.س)",
  });
  const enrollment = page.getByRole("region", { name: `${text["enrollment.title"]}: علوم الحاسوب` });
  await enrollment.getByRole("link", { name: text["enrollment.register"] }).click();
  await page
    .getByLabel(text["register.term"], { exact: true })
    .selectOption({ label: "الفصل الأول 2026-2027" });
  await page.getByRole("button", { name: text["register.submit"] }).click();
  await expect(page.getByText(text["register.done"])).toBeVisible();
  const file = page.url();

  await visit(page, "nav.reports");
  const report = page.getByRole("region", { name: text["reports.students"] });
  await report.getByLabel(text["reports.term"]).selectOption({ label: TERM });
  await expect(report.getByLabel(text["reports.filters"])).toContainText("الفصل الأول 2026-2027");
  // Registered and not paid yet: counted under the first semester as not registered.
  const owing = report.getByRole("link", {
    name: new RegExp(
      `^علوم الحاسوب · ${text["reports.semester"]} ١ · ${text["payment.unregistered"]}: `,
    ),
  });
  await expect(owing).toBeVisible();
  await expect(report).toContainText(text["reports.studentsTotal"]);
  expect(await violations(page)).toEqual([]);

  await owing.click();
  await expect(
    page.getByRole("heading", { level: 1, name: text["reports.registrationsBehind"] }),
  ).toBeVisible();
  await expect(page.getByLabel(text["reports.filters"])).toContainText(
    `${text["reports.registrationStatus"]}: ${text["payment.unregistered"]}`,
  );
  const row = page.getByRole("row", { name: /رامي حسن التجريبي/ });
  await expect(row).toContainText(text["payment.unregistered"]);
  expect(await violations(page)).toEqual([]);
  await row.getByRole("link", { name: "رامي حسن التجريبي" }).click();
  await expect(page).toHaveURL(file);
});
