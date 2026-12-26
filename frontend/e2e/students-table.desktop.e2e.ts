import { expect, test } from "@playwright/test";

import { PEOPLE, signIn, text } from "./support/app";
import { admit } from "./support/students";

test("on a wide screen the students are a table, narrowed by what is owed, each name leading to the file", async ({ page }) => {
  await signIn(page, PEOPLE.registrarIt);
  // The end-to-end seed opens no file: one is admitted first.
  await admit(page, {
    nameAr: "نهى الصادق الطيب",
    nameEn: "Noha Alsadig Altayeb",
    idNo: "P0900001",
    certificate: "شهادة سودانية (ج.س)",
  });
  await page.goto("/students");

  const table = page.getByRole("table", { name: text["students.list"] });
  await expect(table).toBeVisible();
  await expect(page.getByRole("list", { name: text["students.list"] })).toHaveCount(0);
  await expect(table.getByRole("columnheader", { name: text["students.col.owed"] })).toBeVisible();
  const row = table.getByRole("row").filter({ hasText: "نهى الصادق الطيب" });
  await expect(row).toContainText("علوم الحاسوب");
  await expect(row).toContainText("2026-2027");
  // A status reads on one line, never broken across two.
  const badges = row.locator("[data-tone]");
  await expect(badges.first()).toBeVisible();
  expect(await badges.evaluateAll((all) => all.every((badge) => getComputedStyle(badge).whiteSpace === "nowrap"))).toBe(true);
  // No sideways scrolling, of the page or of the table in its box: it fits beside the side list.
  const scrolls = await page.evaluate(
    () => document.documentElement.scrollWidth > document.documentElement.clientWidth,
  );
  expect(scrolls).toBe(false);
  const box = page.getByRole("group", { name: text["students.list"] });
  expect(await box.evaluate((el) => el.scrollWidth <= el.clientWidth)).toBe(true);
  // Narrower, beside the same side list, eight columns would not fit: the students are cards.
  await page.setViewportSize({ width: 1279, height: 800 });
  await expect(page.getByRole("list", { name: text["students.list"] })).toBeVisible();
  await expect(table).toHaveCount(0);
  await page.setViewportSize({ width: 1280, height: 800 });
  await expect(table).toBeVisible();

  // Found alone, whatever other files the run left: admitted and never registered, she owes
  // nothing, so the list's sum says so and no one on it owes.
  await page.getByRole("searchbox", { name: text["students.search"] }).fill("نهى الصادق الطيب");
  await page.getByRole("button", { name: text["common.search"] }).click();
  await expect(table.getByRole("rowheader")).toHaveCount(1);
  await expect(page.getByText(text["filters.nothingOwed"])).toBeVisible();
  const filters = page.getByRole("region", { name: text["filters.title"] });
  const owed = filters.getByRole("group", { name: text["filters.owed"] });
  await owed.getByRole("button", { name: text["filters.owes"] }).click();
  await expect(page.getByText(text["students.noMatch"])).toBeVisible();
  await owed.getByRole("button", { name: text["filters.owesNothing"] }).click();
  await expect(row).toBeVisible();
  // Ordered by what is owed, the same student is still there, read where that is known.
  await filters
    .getByRole("group", { name: text["filters.order"] })
    .getByRole("button", { name: text["filters.byOwed"] })
    .click();
  await expect(row).toBeVisible();
  await page.getByRole("button", { name: text["filters.clear"] }).click();
  await expect(owed.getByRole("button", { name: text["filters.all"] })).toHaveAttribute("aria-pressed", "true");

  // Admitted and never registered, she studies in no year and no semester yet.
  const studyYear = filters.getByRole("combobox", { name: text["filters.studyYear"] });
  const semester = filters.getByRole("combobox", { name: text["students.semester"] });
  await studyYear.selectOption({ label: "2026-2027" });
  await expect(page.getByText(text["students.noMatch"])).toBeVisible();
  await studyYear.selectOption({ label: text["filters.allStudyYears"] });
  await expect(row).toBeVisible();
  await semester.selectOption({ label: "1" });
  await expect(page.getByText(text["students.noMatch"])).toBeVisible();
  await semester.selectOption({ label: text["filters.allSemesters"] });
  await expect(row).toBeVisible();
  // Printed as narrowed: the page names the cohort chosen, and holds her row.
  const cohort = filters.getByRole("combobox", { name: text["students.col.year"] });
  await cohort.selectOption({ label: "2026-2027" });
  await page.getByRole("link", { name: text["students.print"] }).click();
  await expect(page.getByLabel(text["reports.filters"])).toContainText("الدفعة: 2026-2027");
  const paper = page.getByRole("table", { name: text["print.studentsTitle"] });
  await expect(paper.getByRole("row").filter({ hasText: "نهى الصادق الطيب" })).toBeVisible();
  await page.getByRole("link", { name: text["print.backToStudents"] }).click();
  // The list opens anew: she is searched for again, whatever other files the run left.
  await page.getByRole("searchbox", { name: text["students.search"] }).fill("نهى الصادق الطيب");
  await page.getByRole("button", { name: text["common.search"] }).click();
  await expect(table.getByRole("rowheader")).toHaveCount(1);

  await row.getByRole("link", { name: "نهى الصادق الطيب" }).click();
  await expect(page.getByRole("heading", { level: 1, name: "نهى الصادق الطيب" })).toBeVisible();
});

// The college's own names: six words to a student, a program named for all it teaches.
const LONG_NAME = "عبد الرحمن عبد اللطيف محمد أحمد الطيب عبد الماجد";
const LONG_PROGRAM = "تقانة المعلومات وهندسة البرمجيات ونظم المعلومات الإدارية";

test("with names as long as the college's, the table keeps its last column on a laptop's screen", async ({
  page,
}) => {
  await signIn(page, PEOPLE.registrarIt);
  // The file the test above admitted, read with the longest names it could carry and its
  // admission documents still missing, so the status column holds two badges.
  await page.route("**/api/v1/students/?*", async (route) => {
    const answer = await route.fetch();
    const body = (await answer.json()) as {
      results: { name_ar: string; enrollments: { program_name: string; docs_status: string }[] }[];
    };
    for (const student of body.results) {
      student.name_ar = LONG_NAME;
      for (const enrollment of student.enrollments) {
        enrollment.program_name = LONG_PROGRAM;
        enrollment.docs_status = "pending";
      }
    }
    await route.fulfill({ response: answer, json: body });
  });

  // A 15.6-inch laptop at its own size, and the same panel scaled up by its system.
  for (const width of [1366, 1280]) {
    await page.setViewportSize({ width, height: 700 });
    await page.goto("/students");
    const table = page.getByRole("table", { name: text["students.list"] });
    await expect(table.getByRole("rowheader", { name: LONG_NAME }).first()).toBeVisible();
    await expect(table.getByRole("cell", { name: LONG_PROGRAM }).first()).toBeVisible();
    const box = page.getByRole("group", { name: text["students.list"] });
    expect(await box.evaluate((el) => el.scrollWidth <= el.clientWidth), `at ${width}`).toBe(true);
    // The last column is inside the card, not past its edge.
    const edges = await box.evaluate((el) => {
      const last = el.querySelector("thead th:last-child");
      const card = el.getBoundingClientRect();
      const cell = last?.getBoundingClientRect();
      return cell ? cell.left >= card.left - 1 && cell.right <= card.right + 1 : false;
    });
    expect(edges, `at ${width}`).toBe(true);
    expect(
      await page.evaluate(
        () => document.documentElement.scrollWidth > document.documentElement.clientWidth,
      ),
    ).toBe(false);
  }
});
