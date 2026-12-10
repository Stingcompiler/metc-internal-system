import { expect, test } from "@playwright/test";

import { nav, openMore, PEOPLE, signIn, signOut, text, violations, visit } from "./support/app";
import { admit, fillAdmission } from "./support/students";
import type { Applicant } from "./support/students";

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
  // The tuition starts from the program's tariff, in the currency of the certificate; the
  // registrar may type another (2026-12-10).
  await expect(
    page.getByRole("textbox", { name: `${text["admit.tuition"]} ${text["currency.USD"]}` }),
  ).toHaveValue("600.00");
  expect(await violations(page)).toEqual([]);
  await page.getByRole("button", { name: text["admit.submit"] }).click();

  await expect(page.getByText(text["student.admitted"])).toBeVisible();
  await expect(page.getByRole("heading", { level: 1, name: who.nameAr })).toBeVisible();
  await expect(page.getByText(/^IT-\d{5}$/)).toBeVisible();
  const identity = page.getByRole("region", { name: text["student.identity"] });
  // The server keeps numbers in one form: upper case, Western digits.
  await expect(identity).toContainText("P0100001");
  await expect(identity).toContainText("جواز السفر");
  await expect(identity).toContainText("15 مارس 2007");
  await expect(page.getByRole("region", { name: text["student.contact"] })).toContainText(
    "0912345678",
  );
  const enrollment = page.getByRole("region", { name: `${text["enrollment.title"]}: علوم الحاسوب` });
  await expect(enrollment).toContainText("600 دولار");
  await expect(enrollment).toContainText("قبول جديد");
  await expect(enrollment).toContainText(text["statement.empty"]);
  expect(await violations(page)).toEqual([]);

  // What the screen shows is what the server holds.
  const address = page.url();
  await page.reload();
  await expect(page.getByRole("heading", { level: 1, name: who.nameAr })).toBeVisible();
  await expect(enrollment).toContainText("600 دولار");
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

test("a half-typed admission survives a reload on the device, without the id number", async ({
  page,
}) => {
  const who: Applicant = {
    nameAr: "رحاب الصادق محمد",
    nameEn: "Rehab Alsadig Mohamed",
    idNo: "P0800001",
    certificate: "شهادة سودانية (ج.س)",
  };
  await signIn(page, PEOPLE.registrarIt);
  await page.goto("/students/new");
  await fillAdmission(page, who);
  const kept = page.getByRole("note", { name: text["draft.kept"] });
  await expect(kept).toContainText(text["draft.idNotKept"]);
  const number = /\d{4}/.exec((await kept.textContent()) ?? "")?.[0] ?? "";

  // The tab reloads before the form is sent: what was typed comes back, under the same number.
  await page.reload();
  const banner = page.getByText(new RegExp(text["draft.restored"]));
  await expect(banner).toContainText(number);
  await expect(banner).toContainText(text["draft.retypeId"]);
  const label = (key: keyof typeof text) => page.getByLabel(text[key], { exact: true });
  await expect(label("student.nameAr")).toHaveValue(who.nameAr);
  await expect(label("student.certificateDate")).toHaveValue("2025-07-01");
  await expect(label("enrollment.program")).toHaveValue(/\d+/);
  await expect(label("student.idNo")).toHaveValue("");
  expect(await violations(page)).toEqual([]);
  // Nothing the browser keeps for the page holds the number either.
  const stored = await page.evaluate(async () => {
    const request = indexedDB.open("metc-drafts");
    const db = await new Promise<IDBDatabase>((resolve) => (request.onsuccess = () => resolve(request.result)));
    const all = db.transaction("drafts").objectStore("drafts").getAll();
    return new Promise<string>((resolve) => (all.onsuccess = () => resolve(JSON.stringify(all.result))));
  });
  expect(stored).toContain(who.nameEn);
  expect(stored).not.toContain(who.idNo);

  // The id number typed again, the admission goes through and the draft is gone.
  await label("student.idNo").fill(who.idNo);
  await page.getByRole("button", { name: text["admit.submit"] }).click();
  await expect(page.getByRole("heading", { level: 1, name: who.nameAr })).toBeVisible();
  await page.goto("/students/new");
  await expect(label("student.nameAr")).toHaveValue("");
  await expect(page.getByText(new RegExp(text["draft.restored"]))).toHaveCount(0);

  // Signing out with a draft on the device says it will go, and it goes.
  await label("student.nameAr").fill("مسودة لن تُرسل");
  await expect(page.getByRole("note", { name: text["draft.kept"] })).toBeVisible();
  await page.getByRole("button", { name: text["home.signOut"] }).click();
  await expect(page.getByRole("dialog", { name: text["draft.signOutTitle"] })).toBeVisible();
  await page.getByRole("button", { name: text["draft.signOutAnyway"] }).click();
  await expect(page.getByRole("heading", { name: text["login.title"] })).toBeVisible();
  await signIn(page, PEOPLE.registrarIt);
  await page.goto("/students/new");
  await expect(label("student.nameAr")).toHaveValue("");
  await signOut(page);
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
  ).toContainText("600,000 ج.س");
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

  // The finance manager reads every department's files and changes none. Finance's own
  // places come first in its bar (F-082), so the students may be under «more».
  await signIn(page, PEOPLE.finance);
  await visit(page, "nav.students");
  await expect(page.getByRole("link", { name: text["students.new"] })).toHaveCount(0);
  await page.getByRole("searchbox", { name: text["students.search"] }).fill("مجاهد");
  await page.getByRole("button", { name: text["common.search"] }).click();
  await page.getByRole("link", { name: new RegExp(who.nameAr) }).click();
  await expect(page).toHaveURL(address);
  await expect(page.getByRole("heading", { level: 1, name: who.nameAr })).toBeVisible();
  // Who the student is, not their identity or guardian, which stay with the registry (F-081).
  await expect(page.getByText(who.nameEn)).toBeVisible();
  await expect(page.getByText(text["student.identityWithheld"])).toBeVisible();
  await expect(page.getByText(who.idNo)).toHaveCount(0);
  await expect(page.getByRole("region", { name: text["student.contact"] })).toHaveCount(0);
  await page.goto("/students/new");
  await expect(page.getByRole("heading", { name: text["home.roles"] })).toBeVisible();
});

test("on a phone the chief registrar reaches the pages beyond the bar from «more»", async ({
  page,
}) => {
  await signIn(page, PEOPLE.chief);

  // Five places: four pages and the way to the rest.
  await expect(nav(page).getByRole("link")).toHaveCount(4);
  for (const kept of ["nav.home", "nav.students", "nav.permits", "nav.certificates"] as const) {
    await expect(nav(page).getByRole("link", { name: text[kept] })).toBeVisible();
  }
  const sheet = await openMore(page);
  await expect(sheet.getByRole("link")).toHaveText(
    (
      [
        "nav.special",
        "nav.reports",
        "nav.college",
        "nav.rosters",
        "nav.imports",
        "nav.audit",
        "nav.accounts",
        "nav.grants",
        "nav.security",
      ] as const
    ).map((key) => text[key]),
  );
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

test("a registrar registers the student for a term, and the statement shows what it raised", async ({
  page,
}) => {
  const who: Applicant = {
    nameAr: "رزان حسن إدريس",
    nameEn: "Razan Hassan Idris",
    idNo: "P0100003",
    certificate: "شهادة غير سودانية (دولار)",
  };
  await signIn(page, PEOPLE.registrarIt);
  await admit(page, who);
  const enrollment = page.getByRole("region", { name: `${text["enrollment.title"]}: علوم الحاسوب` });
  const term = () => page.getByLabel(text["register.term"], { exact: true });
  const semester = () => page.getByLabel(text["register.semester"], { exact: true });
  const owed = (amount: string) => new RegExp(`${text["statement.net"]}\\s*${amount}`);

  await enrollment.getByRole("link", { name: text["enrollment.register"] }).click();
  await expect(page.getByText(who.nameAr)).toBeVisible();
  expect(await violations(page)).toEqual([]);
  // Nothing chosen: the term is asked for and nothing is sent.
  await page.getByRole("button", { name: text["register.submit"] }).click();
  await expect(term()).toHaveAttribute("aria-invalid", "true");
  expect(await violations(page)).toEqual([]);
  await term().selectOption({ label: "الفصل الأول 2026-2027" });
  // A new student in the first term of the year stands in the first semester.
  await expect(semester()).toHaveValue("1");
  await page.getByRole("button", { name: text["register.submit"] }).click();

  await expect(page.getByText(text["register.done"])).toBeVisible();
  // The plan's example: 100 registration and 600 tuition a year, half of each a term,
  // and the first registration of the year raises both of its terms.
  const first = page.getByRole("region", { name: "الفصل الأول 2026-2027" });
  await expect(first.getByRole("listitem")).toHaveCount(2);
  await expect(first.getByRole("listitem").filter({ hasText: "رسوم التسجيل" })).toContainText(
    owed("50 دولار"),
  );
  await expect(first.getByRole("listitem").nth(1)).toContainText(owed("300 دولار"));
  await expect(first.getByText(text["payment.unregistered"])).toBeVisible();
  const second = page.getByRole("region", { name: "الفصل الثاني 2026-2027" });
  await expect(second).toContainText(text["statement.noRegistration"]);
  await expect(second).toContainText(owed("350 دولار"));
  await expect(enrollment).toContainText(owed("700 دولار"));
  expect(await violations(page)).toEqual([]);

  // Held by the server, not by the screen; and the word about it is not repeated.
  await page.reload();
  await expect(first.getByRole("listitem")).toHaveCount(2);
  await expect(enrollment).toContainText(owed("700 دولار"));
  await expect(page.getByText(text["register.done"])).toHaveCount(0);

  // The first term is no longer offered; the second takes the next semester and raises nothing twice.
  await enrollment.getByRole("link", { name: text["enrollment.register"] }).click();
  await expect(term().getByRole("option", { name: "الفصل الثاني 2026-2027" })).toHaveCount(1);
  await expect(term().getByRole("option", { name: "الفصل الأول 2026-2027" })).toHaveCount(0);
  await term().selectOption({ label: "الفصل الثاني 2026-2027" });
  await expect(semester()).toHaveValue("2");
  await page.getByRole("button", { name: text["register.submit"] }).click();
  await expect(page.getByText(text["register.done"])).toBeVisible();
  await expect(second.getByRole("listitem")).toHaveCount(2);
  await expect(second.getByText(text["payment.unregistered"])).toBeVisible();
  await expect(second).not.toContainText(text["statement.noRegistration"]);
  await expect(enrollment).toContainText(owed("700 دولار"));
});

test("a registrar keeps a file right: contact, a documented correction and the documents", async ({
  page,
}) => {
  const who: Applicant = {
    nameAr: "سارة عثمان بابكر",
    nameEn: "Sara Osman Babikr",
    idNo: "P0100004",
    certificate: "شهادة سودانية (ج.س)",
  };
  await signIn(page, PEOPLE.registrarIt);
  await admit(page, who);
  const file = page.url();
  const contact = page.getByRole("region", { name: text["student.contact"] });
  const identity = page.getByRole("region", { name: text["student.identity"] });
  const enrollment = page.getByRole("region", { name: `${text["enrollment.title"]}: علوم الحاسوب` });

  // The phone changes without ceremony.
  await contact.getByRole("link", { name: text["student.editContact"] }).click();
  await expect(page.getByLabel(text["student.guardianName"], { exact: true })).toHaveValue(
    "ولي أمر اصطناعي",
  );
  expect(await violations(page)).toEqual([]);
  await page.getByLabel(text["student.phone"], { exact: true }).fill("0999000111");
  await page.getByLabel(text["student.guardianAddress"], { exact: true }).fill("أم درمان");
  await page.getByRole("button", { name: text["contact.submit"] }).click();
  await expect(page.getByText(text["common.saved"])).toBeVisible();
  await expect(page).toHaveURL(file);
  await expect(contact).toContainText("0999000111");
  await expect(contact).toContainText("أم درمان");

  // A name changes only with its reason.
  await identity.getByRole("link", { name: text["student.correct"] }).click();
  expect(await violations(page)).toEqual([]);
  await page.getByLabel(text["student.nameEn"], { exact: true }).fill("Sara Osman Babiker");
  await page.getByRole("button", { name: text["correction.submit"] }).click();
  await expect(page.getByLabel(text["correction.reason"], { exact: true })).toHaveAttribute(
    "aria-invalid",
    "true",
  );
  await page.getByLabel(text["correction.reason"], { exact: true }).fill("خطأ إملائي عند القبول");
  await page.getByRole("button", { name: text["correction.submit"] }).click();
  await expect(page.getByText(text["common.saved"])).toBeVisible();
  await expect(identity).toContainText("Sara Osman Babiker");

  // The documents turn out to lack something, and then are completed.
  await enrollment.getByRole("link", { name: text["enrollment.updateDocs"] }).click();
  expect(await violations(page)).toEqual([]);
  await page.getByRole("checkbox", { name: text["enrollment.docsComplete"] }).uncheck();
  await page.getByLabel(text["admit.docsNote"], { exact: true }).fill("أصل الشهادة السودانية");
  await page.getByRole("button", { name: text["docs.submit"] }).click();
  await expect(enrollment.getByText(text["admission.docsPending"])).toBeVisible();
  await expect(enrollment).toContainText("أصل الشهادة السودانية");
  await enrollment.getByRole("link", { name: text["enrollment.updateDocs"] }).click();
  await expect(page.getByLabel(text["admit.docsNote"], { exact: true })).toHaveValue(
    "أصل الشهادة السودانية",
  );
  await page.getByRole("checkbox", { name: text["enrollment.docsComplete"] }).check();
  await page.getByRole("button", { name: text["docs.submit"] }).click();
  await expect(enrollment.getByText(text["admission.docsPending"])).toHaveCount(0);
  await expect(enrollment).toContainText(text["enrollment.docsComplete"]);

  // All of it is what the server holds; finance reads it and is offered no form.
  await page.reload();
  await expect(identity).toContainText("Sara Osman Babiker");
  await expect(contact).toContainText("0999000111");
  await expect(page.getByText(text["common.saved"])).toHaveCount(0);
  await signOut(page);
  await signIn(page, PEOPLE.finance);
  await page.goto(file);
  await expect(identity).toContainText("Sara Osman Babiker");
  await expect(page.getByRole("link", { name: text["student.correct"] })).toHaveCount(0);
  await expect(page.getByRole("link", { name: text["enrollment.register"] })).toHaveCount(0);
  await page.goto(`${file}/correction`);
  await expect(page.getByRole("heading", { name: text["home.roles"] })).toBeVisible();
});
