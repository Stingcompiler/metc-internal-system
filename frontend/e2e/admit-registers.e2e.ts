import { expect, test } from "@playwright/test";

import { PEOPLE, signIn, text, violations } from "./support/app";
import { fillAdmission } from "./support/students";

const PROGRAM = "علوم الحاسوب";

test("a registrar chooses the term and the semester on the admission form, and the file opens registered with what it owes", async ({
  page,
}) => {
  await signIn(page, PEOPLE.registrarIt);
  await page.goto("/students/new");
  await fillAdmission(page, {
    nameAr: "طالبة قُيّدت عند قبولها",
    nameEn: "Registered On Admission",
    idNo: "P0100991",
    certificate: "شهادة سودانية (ج.س)",
  });

  const term = page.getByLabel(text["register.term"], { exact: true });
  // Registering is the registrar's choice: nothing is chosen for them.
  await expect(term).toHaveValue("");
  await expect(page.getByLabel(text["register.semester"], { exact: true })).toHaveCount(0);
  await term.selectOption({ label: "الفصل الأول 2026-2027" });
  const semester = page.getByLabel(text["register.semester"], { exact: true });
  // A new admission starts at the first semester, and the registrar may choose another.
  await expect(semester).toHaveValue("1");
  expect(await violations(page)).toEqual([]);
  await page.getByRole("button", { name: text["admit.submit"] }).click();

  await expect(page.getByText(text["student.admitted"])).toBeVisible();
  await expect(page.getByText(text["register.done"])).toBeVisible();
  const enrollment = page.getByRole("region", { name: `${text["enrollment.title"]}: ${PROGRAM}` });
  const first = enrollment.getByRole("region", { name: "الفصل الأول 2026-2027" });
  // The file opens registered, owing the term's registration share and its tuition.
  await expect(first).toContainText(`${text["statement.semester"]} 1`);
  await expect(first).toContainText("350,000 ج.س");
  // The first term of the year raises its second as well.
  await expect(enrollment.getByRole("region", { name: "الفصل الثاني 2026-2027" })).toContainText(
    "350,000 ج.س",
  );
  expect(await violations(page)).toEqual([]);
});
