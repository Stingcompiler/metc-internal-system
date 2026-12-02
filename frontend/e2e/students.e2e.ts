import { expect, test } from "@playwright/test";
import type { Page } from "@playwright/test";

import { nav, openMore, PEOPLE, signIn, signOut, text, violations } from "./support/app";

interface Applicant {
  nameAr: string;
  nameEn: string;
  idNo: string;
  certificate: "شهادة سودانية (ج.س)" | "شهادة غير سودانية (دولار)";
}

/** The admission form as a registrar of the IT department fills it for a new student. */
async function fillAdmission(page: Page, who: Applicant) {
  const label = (key: keyof typeof text) => page.getByLabel(text[key], { exact: true });
  await label("enrollment.program").selectOption({ label: "علوم الحاسوب (بكالوريوس)" });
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

async function admit(page: Page, who: Applicant) {
  await page.goto("/students/new");
  await fillAdmission(page, who);
  await page.getByRole("button", { name: text["admit.submit"] }).click();
  await expect(page.getByText(text["student.admitted"])).toBeVisible();
}

test("a registrar admits a student, and the file shows the currency and tuition it fixed", async ({
  page,
}) => {
  const who: Applicant = {
    nameAr: "إسراء عبد الله الأمين",
    nameEn: "Israa Abdallah Alamin",
    idNo: "p0100001",
    certificate: "شهادة غير سودانية (دولار)",
  };
  await signIn(page, PEOPLE.registrarIt);
  await nav(page).getByRole("link", { name: text["nav.students"] }).click();
  await expect(page.getByRole("heading", { level: 1, name: text["students.title"] })).toBeVisible();
  expect(await violations(page)).toEqual([]);

  await page.getByRole("link", { name: text["students.new"] }).click();
  // The registrar has one department and is not asked for it.
  await expect(page.getByLabel(text["programs.department"])).toHaveCount(0);

  // Nothing typed: every missing field is named and nothing is sent.
  await page.getByRole("button", { name: text["admit.submit"] }).click();
  await expect(page.getByText(text["form.fix"])).toBeVisible();
  expect(await violations(page)).toEqual([]);

  await fillAdmission(page, who);
  // The tuition is shown before anything is saved, in the currency of the certificate.
  await expect(page.getByText(text["admit.tuitionFixed"])).toContainText("٦٠٠ دولار");
  expect(await violations(page)).toEqual([]);
  await page.getByRole("button", { name: text["admit.submit"] }).click();

  await expect(page.getByText(text["student.admitted"])).toBeVisible();
  await expect(page.getByRole("heading", { level: 1, name: who.nameAr })).toBeVisible();
  await expect(page.getByText(/^IT-\d{5}$/)).toBeVisible();
  const identity = page.getByRole("region", { name: text["student.identity"] });
  // The server keeps numbers in one form: upper case, Western digits.
  await expect(identity).toContainText("P0100001");
  await expect(identity).toContainText("جواز السفر");
  await expect(identity).toContainText("١٥ مارس ٢٠٠٧");
  await expect(page.getByRole("region", { name: text["student.contact"] })).toContainText(
    "0912345678",
  );
  const enrollment = page.getByRole("region", { name: `${text["enrollment.title"]}: علوم الحاسوب` });
  await expect(enrollment).toContainText("٦٠٠ دولار");
  await expect(enrollment).toContainText("قبول جديد");
  await expect(enrollment).toContainText(text["statement.empty"]);
  expect(await violations(page)).toEqual([]);

  // What the screen shows is what the server holds.
  const address = page.url();
  await page.reload();
  await expect(page.getByRole("heading", { level: 1, name: who.nameAr })).toBeVisible();
  await expect(enrollment).toContainText("٦٠٠ دولار");
  await expect(page.getByText(text["student.admitted"])).toHaveCount(0);

  // The same passport cannot open a second file; the refusal leads to the first.
  await page.goto("/students/new");
  await fillAdmission(page, { ...who, nameAr: "اسم آخر", nameEn: "Another Name" });
  await page.getByRole("button", { name: text["admit.submit"] }).click();
  await expect(page.getByRole("alert")).toContainText(who.nameAr);
  await page.getByRole("link", { name: text["admit.openExisting"] }).click();
  await expect(page).toHaveURL(address);

  // Found by name however the hamza was typed, and by the number the system gave.
  await nav(page).getByRole("link", { name: text["nav.students"] }).click();
  await page.getByRole("searchbox", { name: text["students.search"] }).fill("اسراء الامين");
  await page.getByRole("button", { name: text["common.search"] }).click();
  const list = page.getByRole("list", { name: text["students.list"] });
  await expect(list.getByRole("listitem")).toHaveCount(1);
  await expect(list).toContainText(who.nameAr);
  await expect(list).toContainText("علوم الحاسوب");
  await page.getByRole("searchbox", { name: text["students.search"] }).fill("لا أحد بهذا الاسم");
  await page.getByRole("button", { name: text["common.search"] }).click();
  await expect(page.getByText(text["students.noMatch"])).toBeVisible();
});

test("a file is seen by its department and by finance, and by no other department", async ({
  page,
}) => {
  const who: Applicant = {
    nameAr: "مجاهد الطيب صالح",
    nameEn: "Mujahid Altayeb Salih",
    idNo: "P0100002",
    certificate: "شهادة سودانية (ج.س)",
  };
  await signIn(page, PEOPLE.registrarIt);
  await admit(page, who);
  const address = page.url();
  await expect(
    page.getByRole("region", { name: `${text["enrollment.title"]}: علوم الحاسوب` }),
  ).toContainText("٦٠٠٬٠٠٠ ج.س");
  await signOut(page);

  // The registrar of another department neither finds the file nor opens it by its address.
  await signIn(page, PEOPLE.registrarBa);
  await nav(page).getByRole("link", { name: text["nav.students"] }).click();
  await page.getByRole("searchbox", { name: text["students.search"] }).fill("مجاهد");
  await page.getByRole("button", { name: text["common.search"] }).click();
  await expect(page.getByText(text["students.noMatch"])).toBeVisible();
  await page.goto(address);
  await expect(page.getByText(text["student.notFound"])).toBeVisible();
  await expect(page.getByText(who.nameAr)).toHaveCount(0);
  await signOut(page);

  // The finance manager reads every department's files and changes none.
  await signIn(page, PEOPLE.finance);
  await nav(page).getByRole("link", { name: text["nav.students"] }).click();
  await expect(page.getByRole("link", { name: text["students.new"] })).toHaveCount(0);
  await page.getByRole("searchbox", { name: text["students.search"] }).fill("مجاهد");
  await page.getByRole("button", { name: text["common.search"] }).click();
  await page.getByRole("link", { name: new RegExp(who.nameAr) }).click();
  await expect(page).toHaveURL(address);
  await expect(page.getByRole("heading", { level: 1, name: who.nameAr })).toBeVisible();
  await page.goto("/students/new");
  await expect(page.getByRole("heading", { name: text["home.roles"] })).toBeVisible();
});

test("on a phone the chief registrar reaches the pages beyond the bar from «more»", async ({
  page,
}) => {
  await signIn(page, PEOPLE.chief);

  // Five places: four pages and the way to the rest.
  await expect(nav(page).getByRole("link")).toHaveCount(4);
  for (const kept of ["nav.home", "nav.students", "nav.college", "nav.accounts"] as const) {
    await expect(nav(page).getByRole("link", { name: text[kept] })).toBeVisible();
  }
  const sheet = await openMore(page);
  await expect(sheet.getByRole("link")).toHaveText([text["nav.grants"], text["nav.security"]]);
  expect(await violations(page)).toEqual([]);

  await sheet.getByRole("link", { name: text["nav.grants"] }).click();
  await expect(page.getByRole("heading", { level: 1, name: text["grants.title"] })).toBeVisible();
  await expect(page.getByRole("dialog")).toHaveCount(0);

  // Escape closes the sheet and leaves the page where it was.
  await openMore(page);
  await page.keyboard.press("Escape");
  await expect(page.getByRole("dialog")).toHaveCount(0);
  await expect(page.getByRole("heading", { level: 1, name: text["grants.title"] })).toBeVisible();
});
