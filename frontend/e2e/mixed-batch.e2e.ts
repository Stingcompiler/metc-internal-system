import { expect, test } from "@playwright/test";
import type { Locator, Page } from "@playwright/test";

import { PEOPLE, signIn, signOut, text, violations } from "./support/app";
import { fillAdmission } from "./support/students";

// Phase 4's acceptance in the browser: a mixed batch of one cohort through a year and into
// the next, by the screens the offices use. Its two years are its own (2031 and 2032), so
// no other file's students are met, and no other file meets these.
//
// | Student | What happens to them |
// |---|---|
// | حامد | an individual permit before the batch, moved on, then corrected to a repeat |
// | إيمان | a permit in the batch, then named a repeater in the review |
// | عثمان | a permit in the batch, then named suspended in the review |
// | رحاب | admitted late, in the first term only, so left for review |

test.describe.configure({ mode: "serial", timeout: 90_000 });

const YEAR = "2031-2032";
const NEXT = "2032-2033";
const LIST = "كشف نتائج المستوى الأول 2031 الاصطناعي";
const STUDENTS = {
  hamid: { nameAr: "حامد يوسف الأمين", nameEn: "Hamid Yousif Alamin", idNo: "P0310001" },
  iman: { nameAr: "إيمان صالح موسى", nameEn: "Iman Salih Musa", idNo: "P0310002" },
  osman: { nameAr: "عثمان بكري النور", nameEn: "Osman Bakri Alnour", idNo: "P0310003" },
  rehab: { nameAr: "رحاب عمر الطاهر", nameEn: "Rehab Omar Altahir", idNo: "P0310004" },
} as const;
type Who = keyof typeof STUDENTS;

/** Each student's file, as the admission left it. */
const files: Partial<Record<Who, string>> = {};

function amount(page: Page, label: string, currency: "SDG" | "USD") {
  return page.getByRole("textbox", { name: `${label} ${text[`currency.${currency}`]}` });
}

function enrollment(page: Page) {
  return page.getByRole("region", { name: `${text["enrollment.title"]}: علوم الحاسوب` });
}

/** A list under its heading, "title: count", whatever the count. */
function listed(page: Page, title: string) {
  return page.getByRole("list", { name: new RegExp(`^${title}:`) });
}

function row(list: Locator, who: Who) {
  return list.getByRole("listitem").filter({ hasText: STUDENTS[who].nameAr });
}

async function openYear(page: Page, start: string) {
  await page.goto("/college/years/new");
  await page.getByLabel(text["yearNew.startYear"]).fill(start);
  for (const currency of ["SDG", "USD"] as const) {
    await amount(page, text["yearNew.fee"], currency).fill(currency === "SDG" ? "200000" : "200");
  }
  await page.getByRole("button", { name: text["yearNew.submit"] }).click();
  await expect(page.getByText(text["year.created"])).toBeVisible();
}

async function yearAction(page: Page, year: string, action: keyof typeof text) {
  await page.goto("/college");
  await page.getByRole("link", { name: new RegExp(year) }).click();
  await page
    .getByRole("region", { name: text["year.actions"] })
    .getByRole("link", { name: text[action] })
    .click();
}

async function admitAndRegister(page: Page, who: Who) {
  await page.goto("/students/new");
  await fillAdmission(page, { ...STUDENTS[who], certificate: "شهادة سودانية (ج.س)" });
  await page.getByLabel(text["enrollment.admissionYear"], { exact: true }).selectOption({ label: YEAR });
  await page.getByRole("button", { name: text["admit.submit"] }).click();
  await expect(page.getByText(text["student.admitted"])).toBeVisible();
  files[who] = page.url();
  await enrollment(page).getByRole("link", { name: text["enrollment.register"] }).click();
  await page
    .getByLabel(text["register.term"], { exact: true })
    .selectOption({ label: `الفصل الأول ${YEAR}` });
  await page.getByRole("button", { name: text["register.submit"] }).click();
  await expect(page.getByText(text["register.done"])).toBeVisible();
}

test("the year opens priced, and three students register in its first term", async ({ page }) => {
  await signIn(page, PEOPLE.chief);
  await openYear(page, "2031");
  await page.goto("/college");
  await page.getByRole("link", { name: text["years.programs"] }).click();
  await page.getByLabel(text["programs.department"]).selectOption({ label: "تقانة المعلومات" });
  await page.getByRole("link", { name: /علوم الحاسوب/ }).click();
  await page.getByLabel(text["tariff.cohort"], { exact: true }).selectOption({ label: YEAR });
  await amount(page, text["tariff.amount"], "SDG").fill("600000");
  await amount(page, text["tariff.amount"], "USD").fill("600");
  await page.getByRole("button", { name: text["tariff.submit"] }).click();
  await expect(page.getByText(text["tariff.saved"])).toBeVisible();
  await signOut(page);

  await signIn(page, PEOPLE.registrarIt);
  // Hamid last, his permit issued after the others registered: the permits' ids and the
  // registrations' ids then differ, and a link to the wrong one shows.
  for (const who of ["iman", "osman", "hamid"] as const) {
    await admitAndRegister(page, who);
  }
  // One permit before the batch: the batch leaves him out because of it.
  await page.goto(files.hamid!);
  await enrollment(page).getByRole("link", { name: text["enrollment.issuePermit"] }).click();
  await page.getByRole("button", { name: text["issue.submit"] }).click();
  await expect(page.getByText(text["permit.issuedDone"])).toBeVisible();
});

test("the batch shows who gets a permit and who is left out, then does just that", async ({
  page,
}) => {
  await signIn(page, PEOPLE.chief);
  await yearAction(page, YEAR, "batch.title");
  await expect(page.getByText(text["batch.none"])).toBeVisible();
  await page.getByLabel(text["batch.semester"], { exact: true }).selectOption("1");

  // The preview: the whole term owed by each, and the reason for who is left out.
  const toIssue = listed(page, text["batch.toIssue"]);
  await expect(toIssue.getByRole("listitem")).toHaveCount(2);
  for (const who of ["iman", "osman"] as const) {
    await expect(row(toIssue, who)).toContainText("400,000 ج.س");
  }
  const left = listed(page, text["batch.excluded"]);
  await expect(left.getByRole("listitem")).toHaveCount(1);
  await expect(row(left, "hamid")).toContainText(/للطالب إذن قائم رقم \d+\./);
  expect(await violations(page)).toEqual([]);

  await page.getByRole("button", { name: text["batch.submit"] }).click();
  const dialog = page.getByRole("dialog");
  await expect(dialog).toContainText(text["batch.confirm"]);
  await dialog.getByRole("button", { name: text["batch.submit"] }).click();

  // The report: what the preview said, now done.
  await expect(page.getByText(text["batch.issuedDone"])).toBeVisible();
  const issued = listed(page, text["batch.issuedRows"]);
  await expect(issued.getByRole("listitem")).toHaveCount(2);
  await expect(row(listed(page, text["batch.excluded"]), "hamid")).toBeVisible();
  expect(await violations(page)).toEqual([]);
  await row(issued, "iman").getByRole("link", { name: new RegExp(text["permit.title"]) }).click();
  const details = page.getByRole("region", { name: text["permit.details"] });
  await expect(details).toContainText(STUDENTS.iman.nameAr);
  await expect(details).toContainText("400,000 ج.س");

  // A second batch of the semester is not offered: the report is.
  await yearAction(page, YEAR, "batch.title");
  await page.getByLabel(text["batch.semester"], { exact: true }).selectOption("1");
  await expect(page.getByText(text["batch.exists"])).toBeVisible();
  await expect(page.getByRole("button", { name: text["batch.submit"] })).toHaveCount(0);
  expect(await violations(page)).toEqual([]);

  // The registry's permits report counts the year's three permits, all open, and the one
  // the batch left out, which opens with the batch's own note.
  await page.goto("/reports");
  const permits = page.getByRole("region", { name: text["reports.permits"] });
  await permits.getByLabel(text["reports.year"]).selectOption({ label: YEAR });
  await expect(
    permits.getByRole("link", { name: `علوم الحاسوب · ${text["permit.issued"]}: 3` }),
  ).toBeVisible();
  expect(await violations(page)).toEqual([]);
  await permits.getByRole("link", { name: "له إذن قائم أو منتهٍ لم يُلغَ: 1" }).click();
  await expect(
    page.getByRole("heading", { level: 1, name: text["reports.excludedBehind"] }),
  ).toBeVisible();
  const leftOut = page.getByRole("table", { name: text["reports.excludedBehind"] });
  await expect(leftOut.getByRole("row")).toHaveCount(2);
  await expect(leftOut).toContainText(STUDENTS.hamid.nameAr);
  await expect(leftOut).toContainText(/للطالب إذن قائم رقم \d+\./);
  expect(await violations(page)).toEqual([]);
});

test("the year moves on within itself, and one more student registers late", async ({ page }) => {
  await signIn(page, PEOPLE.chief);
  await yearAction(page, YEAR, "promotion.title");
  const moves = listed(page, text["promotion.moves"]);
  await expect(moves.getByRole("listitem")).toHaveCount(3);
  await page.getByRole("button", { name: text["promotion.submit"] }).click();
  await page.getByRole("dialog").getByRole("button", { name: text["promotion.submit"] }).click();
  await expect(page.getByText(text["promotion.done"])).toBeVisible();
  await expect(listed(page, text["promotion.moved"]).getByRole("listitem")).toHaveCount(3);
  await signOut(page);

  // Admitted after the move: she studies the first term only.
  await signIn(page, PEOPLE.registrarIt);
  await admitAndRegister(page, "rehab");
});

test("the review names the repeater and the suspended, and the rest move on approved", async ({
  page,
}) => {
  await signIn(page, PEOPLE.chief);
  await openYear(page, "2032");
  await yearAction(page, NEXT, "between.title");

  // The preview: from the second term to the next semester, and why the late one stays.
  const moves = listed(page, text["between.moves"]);
  await expect(moves.getByRole("listitem")).toHaveCount(3);
  await expect(row(moves, "hamid")).toContainText(`${text["between.goOn"]} 3`);
  const stays = listed(page, text["between.excluded"]);
  await expect(row(stays, "rehab")).toContainText(`قُيِّد في الفصل الأول من العام ${YEAR} وحده`);
  expect(await violations(page)).toEqual([]);

  await page.getByRole("radio", { name: new RegExp(text["between.review"]) }).check();
  await page.getByLabel(text["between.reference"], { exact: true }).fill(LIST);
  const choice = (who: Who) =>
    page.getByRole("combobox", { name: `${text["between.choice"]}: ${STUDENTS[who].nameAr}` });
  await choice("iman").selectOption("repeat");
  await choice("osman").selectOption("suspend");
  await expect(page.getByRole("combobox", { name: new RegExp(STUDENTS.rehab.nameAr) })).toHaveCount(0);
  expect(await violations(page)).toEqual([]);

  await page.getByRole("button", { name: text["between.submit"] }).click();
  const dialog = page.getByRole("dialog");
  await expect(dialog).toContainText(text["between.confirmReview"]);
  // One moving, one repeating, one suspended, in that order.
  await expect(dialog.getByRole("definition")).toHaveText(["1", "1", "1"]);
  await dialog.getByRole("button", { name: text["between.submit"] }).click();

  // What the server did with each.
  await expect(page.getByText(text["between.done"])).toBeVisible();
  // The semester, then the decision as the status guide words it.
  await expect(row(listed(page, text["between.moved"]), "hamid")).toContainText([
    `${text["between.registered"]} 3`,
    text["registration.approved"],
  ].join(""));
  await expect(row(listed(page, text["between.repeated"]), "iman")).toContainText([
    `${text["between.registered"]} 1`,
    text["registration.repeat"],
  ].join(""));
  await expect(row(listed(page, text["between.suspended"]), "osman")).toBeVisible();
  await expect(row(listed(page, text["between.excluded"]), "rehab")).toBeVisible();
  expect(await violations(page)).toEqual([]);

  // Read again from the server: no one is left to move, and no one moved twice.
  await page.reload();
  await expect(page.getByText(text["between.nothing"])).toBeVisible();
  await expect(page.getByText(`${text["between.already"]}:`)).toContainText("2");
  await expect(row(listed(page, text["between.excluded"]), "osman")).toContainText(
    "معلَّق أكاديمياً.",
  );
});

test("each file says where the review left the student, and a later review corrects one", async ({
  page,
}) => {
  await signIn(page, PEOPLE.registrarIt);
  const term = (half: string, year: string) =>
    enrollment(page).getByRole("region", { name: `${half} ${year}` });

  // The repeater starts the level again in the next year.
  await page.goto(files.iman!);
  await expect(term("الفصل الأول", NEXT)).toContainText(`الفصل الدراسي 1 · المستوى 1${text["registration.repeat"]}`);

  // The suspended one is not registered next year; the decision is on the last term.
  await page.goto(files.osman!);
  await expect(term("الفصل الثاني", YEAR)).toContainText("معلَّق أكاديمياً");
  await expect(term("الفصل الأول", NEXT)).toHaveCount(0);

  // The one moved on approved is corrected to a repeat on a later list.
  await page.goto(files.hamid!);
  const moved = term("الفصل الأول", NEXT);
  await expect(moved).toContainText("الفصل الدراسي 3 · المستوى 2");
  await moved.getByRole("link", { name: text["registrationCorrection.open"] }).click();
  await expect(
    page.getByRole("heading", { level: 1, name: text["registrationCorrection.title"] }),
  ).toBeVisible();
  await page.getByRole("radio", { name: new RegExp(text["registrationCorrection.repeat"]) }).check();
  await page.getByLabel(text["registrationCorrection.reference"], { exact: true }).fill(LIST);
  await page
    .getByLabel(text["registrationCorrection.reason"], { exact: true })
    .fill("قرار لجنة النتائج بعد الترحيل");
  expect(await violations(page)).toEqual([]);
  await page.getByRole("button", { name: text["registrationCorrection.submit"] }).click();

  await expect(page.getByText(text["registrationCorrection.done"])).toBeVisible();
  await expect(term("الفصل الأول", NEXT)).toContainText(`الفصل الدراسي 1 · المستوى 1${text["registration.repeat"]}`);
  await page.reload();
  await expect(term("الفصل الأول", NEXT)).toContainText(`الفصل الدراسي 1 · المستوى 1${text["registration.repeat"]}`);
});
