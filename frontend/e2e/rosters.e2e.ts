/**
 * A list of new students in the browser (2026-12-10): the college's Excel file holds a name
 * and a university number. A list with a line in error is refused line by line; the corrected
 * list is posted, and each student has an incomplete file, registered in the first term with
 * what it makes due; the registrar completes one file from its own form; and the same list
 * again opens nothing.
 *
 * A list of old students (2026-12-11) names the year their study began: its files open with
 * the terms of the closed years since behind them and nothing due, registered in no term, and
 * the registrar registers a student from the file in the semester that follows.
 *
 * The files are synthetic, written by `manage.py roster_sample`, with numbers of this run alone.
 */
import { execFileSync } from "node:child_process";
import { mkdtempSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";

import { expect, test } from "@playwright/test";
import type { Page } from "@playwright/test";

import { PEOPLE, signIn, text, violations, visit } from "./support/app";
import { addPastYear } from "./support/years";

test.describe.configure({ mode: "serial", timeout: 120_000 });

const PREFIX = `L${Date.now() % 1_000_000}`;
const OLD = `O${Date.now() % 1_000_000}`;
const PROGRAM = "علوم الحاسوب";
const folder = mkdtempSync(join(tmpdir(), "metc-roster-"));

/** A list of three students, written by the backend's own command. */
function sample(name: string, ...flags: string[]): string {
  const out = join(folder, name);
  const prefix = name.startsWith("old") ? OLD : PREFIX;
  execFileSync(
    "uv",
    ["run", "python", "manage.py", "roster_sample", "--out", out, "--prefix", prefix, ...flags],
    { cwd: "../backend", env: { ...process.env, DJANGO_DEBUG: "1" } },
  );
  return out;
}

async function upload(page: Page, file: string) {
  const label = (key: keyof typeof text) => page.getByLabel(text[key], { exact: true });
  await label("enrollment.program").selectOption({ label: `${PROGRAM} (بكالوريوس)` });
  // Another test may have opened a second year, so the cohort is always chosen.
  await label("enrollment.admissionYear").selectOption({ label: "2026-2027" });
  await label("student.certificateType").selectOption({ label: "شهادة سودانية (ج.س)" });
  // The amount comes from the program's tariff once it is read. It is typed over after it
  // shows, as the employee does: typed while it arrives, the two run together.
  await expect(page.getByText(text["rosters.tuitionFromTariff"])).toBeVisible();
  await label("rosters.tuition").fill("500000");
  await label("rosters.file").setInputFiles(file);
  await page.getByRole("button", { name: text["rosters.send"] }).click();
}

async function search(page: Page, words: string) {
  await page.getByRole("searchbox", { name: text["students.search"] }).fill(words);
  await page.getByRole("button", { name: text["common.search"] }).click();
}

function count(page: Page, key: keyof typeof text) {
  return page
    .getByRole("region", { name: text["rosters.counts"] })
    .getByText(text[key], { exact: true })
    .locator("xpath=..");
}

test("a list with a line in error is refused line by line and posts nothing", async ({ page }) => {
  await signIn(page, PEOPLE.registrarIt);
  await visit(page, "nav.rosters");
  await expect(page.getByRole("heading", { name: text["rosters.title"] })).toBeVisible();
  expect(await violations(page)).toEqual([]);

  await upload(page, sample("broken.xlsx", "--broken"));

  await expect(page.getByText(text["rosters.uploadedProblems"])).toBeVisible();
  await expect(page.getByText(text["rosters.problemsHint"])).toBeVisible();
  const flagged = page.getByRole("table", { name: text["rosters.flagged"] });
  // The headers stand on the third line of the file, so the second student is on line 5.
  await expect(flagged.getByRole("row").nth(1)).toContainText("5");
  await expect(flagged.getByRole("row").nth(1)).toContainText(`${PREFIX}-002`);
  await expect(page.getByRole("button", { name: text["rosters.post"] })).toHaveCount(0);
  expect(await violations(page)).toEqual([]);

  // Nothing was opened for the clean lines of a list that is not posted.
  await page.goto("/students");
  await search(page, `${PREFIX}-001`);
  await expect(page.getByText(text["students.noMatch"])).toBeVisible();
});

test("the corrected list is posted: an incomplete file a student, registered and owing the term", async ({
  page,
}) => {
  await signIn(page, PEOPLE.registrarIt);
  await visit(page, "nav.rosters");
  await upload(page, sample("clean.xlsx"));

  await expect(page.getByText(text["rosters.uploadedReady"])).toBeVisible();
  await expect(count(page, "rosters.count.left")).toContainText("3");
  await expect(page.getByText(text["rosters.nothingFlagged"])).toBeVisible();
  expect(await violations(page)).toEqual([]);

  await page.getByRole("button", { name: text["rosters.post"] }).click();
  await page.getByRole("dialog").getByRole("button", { name: text["rosters.post"] }).click();

  await expect(page.getByText(text["rosters.postedHint"])).toBeVisible();
  await expect(count(page, "rosters.count.opened")).toContainText("3");
  await expect(page.getByRole("button", { name: text["rosters.post"] })).toHaveCount(0);
  expect(await violations(page)).toEqual([]);

  // The student is found by the university number, marked incomplete in the list.
  await page.getByRole("link", { name: text["rosters.openStudents"] }).click();
  await search(page, `${PREFIX}-001`);
  const name = `آمنة الطيب عثمان ${PREFIX}`;
  const link = page.getByRole("link", { name });
  await expect(link).toBeVisible();
  await expect(page.getByText(text["student.incomplete"]).first()).toBeVisible();
  await link.click();

  // The file says what it lacks, and is registered with the first term's charges unpaid.
  await expect(page.getByRole("heading", { name, level: 1 })).toBeVisible();
  await expect(page.getByText(text["incomplete.notice"])).toBeVisible();
  const enrollment = page.getByRole("region", { name: `${text["enrollment.title"]}: ${PROGRAM}` });
  const first = enrollment.getByRole("region", { name: "الفصل الأول 2026-2027" });
  await expect(first).toContainText(`${text["statement.semester"]} 1`);
  // Half the 500,000 typed for the list and half the year's registration fee of 100,000.
  await expect(first).toContainText("300,000 ج.س");
  await expect(page.getByRole("link", { name: text["student.correct"] })).toHaveCount(0);
  expect(await violations(page)).toEqual([]);
});

test("the registrar completes a listed file from one form, and it is then as any other", async ({
  page,
}) => {
  await signIn(page, PEOPLE.registrarIt);
  await page.goto("/students");
  await search(page, `${PREFIX}-001`);
  await page.getByRole("link", { name: `آمنة الطيب عثمان ${PREFIX}` }).click();
  await page.getByRole("link", { name: text["incomplete.complete"] }).click();

  await expect(page.getByRole("heading", { name: text["completion.title"] })).toBeVisible();
  const label = (key: keyof typeof text) => page.getByLabel(text[key], { exact: true });
  await expect(label("student.universityNo")).toHaveValue(`${PREFIX}-001`);
  expect(await violations(page)).toEqual([]);
  // Sent as it stands, the form names what is missing and writes nothing.
  await page.getByRole("button", { name: text["completion.submit"] }).click();
  await expect(label("student.nameEn")).toHaveAttribute("aria-invalid", "true");

  await label("student.nameEn").fill("Amna Altayeb Osman");
  await label("student.birthDate").fill("2007-03-15");
  await label("student.nationality").fill("سودانية");
  await label("student.idKind").selectOption("passport");
  await label("student.idNo").fill(`P${PREFIX}`);
  await label("student.certificateDate").fill("2025-07-01");
  await label("student.phone").fill("0912345678");
  await label("student.guardianName").fill("ولي أمر اصطناعي");
  await label("student.guardianPhone").fill("0912000000");
  await page.getByRole("button", { name: text["completion.submit"] }).click();

  await expect(page.getByText(text["common.saved"])).toBeVisible();
  await expect(page.getByText(text["incomplete.notice"])).toHaveCount(0);
  await expect(page.getByText(text["student.incomplete"])).toHaveCount(0);
  const identity = page.getByRole("region", { name: text["student.identity"] });
  await expect(identity).toContainText("Amna Altayeb Osman");
  await expect(identity).toContainText(`P${PREFIX}`);
  await expect(page.getByRole("link", { name: text["student.correct"] })).toBeVisible();
  expect(await violations(page)).toEqual([]);
});

test("the same list again finds every student on file and opens nothing", async ({ page }) => {
  await signIn(page, PEOPLE.registrarIt);
  await visit(page, "nav.rosters");
  await upload(page, sample("again.xlsx"));

  await expect(count(page, "rosters.count.onFile")).toContainText("3");
  await expect(count(page, "rosters.count.left")).toContainText("0");
  await page.getByRole("button", { name: text["rosters.post"] }).click();
  await page.getByRole("dialog").getByRole("button", { name: text["rosters.post"] }).click();

  await expect(page.getByText(text["rosters.postedHint"])).toBeVisible();
  await expect(count(page, "rosters.count.opened")).toContainText("0");
  const flagged = page.getByRole("table", { name: text["rosters.flagged"] });
  await expect(flagged.getByText(text["rosterRow.on_file"])).toHaveCount(3);
  // Each line leads to the file it found, and the completed one is still complete.
  await flagged.getByRole("row").nth(1).getByRole("link").click();
  await expect(page.getByRole("heading", { name: `آمنة الطيب عثمان ${PREFIX}` })).toBeVisible();
  await expect(page.getByText(text["student.incomplete"])).toHaveCount(0);
});

test("a list of old students opens their files with the terms behind them, registered in none", async ({
  page,
}) => {
  // The year their study began: the chief registrar holds it in the system, closed.
  await addPastYear(page, "2025");
  await signIn(page, PEOPLE.registrarIt);
  await visit(page, "nav.rosters");

  const label = (key: keyof typeof text) => page.getByLabel(text[key], { exact: true });
  await label("rosters.kind").selectOption({ label: text["rosters.kind.old"] });
  await label("enrollment.program").selectOption({ label: `${PROGRAM} (بكالوريوس)` });
  // An old student was admitted in a closed year: the open one is not offered.
  await expect(
    label("enrollment.admissionYear").getByRole("option", { name: "2026-2027" }),
  ).toHaveCount(0);
  await label("enrollment.admissionYear").selectOption({ label: "2025-2026" });
  await expect(label("rosters.studyStart").locator("option:checked")).toHaveText("2025-2026");
  await label("student.certificateType").selectOption({ label: "شهادة سودانية (ج.س)" });
  await label("rosters.tuition").fill("500000");
  await label("rosters.file").setInputFiles(sample("old.xlsx"));
  expect(await violations(page)).toEqual([]);
  await page.getByRole("button", { name: text["rosters.send"] }).click();

  await expect(page.getByText(text["rosters.uploadedReady"])).toBeVisible();
  const about = page.getByRole("region", { name: new RegExp(`^${text["rosters.about"]}`) });
  await expect(about).toContainText(text["rosters.kind.old"]);
  await expect(about.getByText(text["rosters.studyStart"]).locator("xpath=..")).toContainText(
    "2025-2026",
  );
  await expect(page.getByText(text["rosters.readyHint.old"])).toBeVisible();
  expect(await violations(page)).toEqual([]);

  await page.getByRole("button", { name: text["rosters.post"] }).click();
  await page.getByRole("dialog").getByRole("button", { name: text["rosters.post"] }).click();
  await expect(page.getByText(text["rosters.postedHint.old"])).toBeVisible();
  await expect(count(page, "rosters.count.opened")).toContainText("3");
  expect(await violations(page)).toEqual([]);

  // The file is incomplete, with the two terms of the closed year and nothing due for them.
  await page.getByRole("link", { name: text["rosters.openStudents"] }).click();
  await search(page, `${OLD}-001`);
  const name = `آمنة الطيب عثمان ${OLD}`;
  await page.getByRole("link", { name }).click();
  await expect(page.getByRole("heading", { name, level: 1 })).toBeVisible();
  await expect(page.getByText(text["incomplete.notice"])).toBeVisible();
  const enrollment = page.getByRole("region", { name: `${text["enrollment.title"]}: ${PROGRAM}` });
  for (const term of ["الفصل الأول 2025-2026", "الفصل الثاني 2025-2026"]) {
    await expect(enrollment.getByRole("region", { name: term })).toBeVisible();
  }
  await expect(enrollment.getByRole("region", { name: "الفصل الأول 2026-2027" })).toHaveCount(0);
  await expect(enrollment.getByText("رسوم الدراسة")).toHaveCount(0);
  expect(await violations(page)).toEqual([]);

  // Registered later, from the file: the third semester follows the two behind the student,
  // and raises the tuition typed for the list.
  await enrollment.getByRole("link", { name: text["enrollment.register"] }).click();
  await page
    .getByLabel(text["register.term"], { exact: true })
    .selectOption({ label: "الفصل الأول 2026-2027" });
  await expect(page.getByLabel(text["register.semester"], { exact: true })).toHaveValue("3");
  await page.getByRole("button", { name: text["register.submit"] }).click();
  await expect(page.getByText(text["register.done"])).toBeVisible();
  const term = enrollment.getByRole("region", { name: "الفصل الأول 2026-2027" });
  await expect(term.getByRole("listitem").filter({ hasText: "رسوم الدراسة" })).toContainText(
    "250,000 ج.س",
  );
});
