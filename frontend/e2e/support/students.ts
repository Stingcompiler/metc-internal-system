import { expect } from "@playwright/test";
import type { Page } from "@playwright/test";

import { text } from "./app";

export interface Applicant {
  nameAr: string;
  nameEn: string;
  idNo: string;
  certificate: "شهادة سودانية (ج.س)" | "شهادة غير سودانية (دولار)";
  /** As the program list shows it; a registrar of the IT department admits to computer science. */
  program?: string;
}

/** The admission form as a registrar fills it for a new student. */
export async function fillAdmission(page: Page, who: Applicant) {
  const label = (key: keyof typeof text) => page.getByLabel(text[key], { exact: true });
  await label("enrollment.program").selectOption({ label: who.program ?? "علوم الحاسوب (بكالوريوس)" });
  // Another test may have opened a second year, so the cohort is always chosen.
  await label("enrollment.admissionYear").selectOption({ label: "2026-2027" });
  await label("student.certificateType").selectOption({ label: who.certificate });
  await label("student.certificateDate").fill("2025-07-01");
  await label("student.nameAr").fill(who.nameAr);
  await label("student.nameEn").fill(who.nameEn);
  await label("student.birthDate").fill("2007-03-15");
  await label("student.nationality").fill("سودانية");
  await label("student.idKind").selectOption("passport");
  await label("student.idNo").fill(who.idNo);
  await label("student.phone").fill("٠٩١٢٣٤٥٦٧٨");
  await label("student.guardianName").fill("ولي أمر اصطناعي");
  await label("student.guardianPhone").fill("0912000000");
}

export async function admit(page: Page, who: Applicant) {
  await page.goto("/students/new");
  await fillAdmission(page, who);
  await page.getByRole("button", { name: text["admit.submit"] }).click();
  await expect(page.getByText(text["student.admitted"])).toBeVisible();
}
