/**
 * Phase 9's acceptance in the browser: the college's records come in once, through the
 * template. A file with a problem is refused line by line and corrected; the corrected file
 * is tried without writing, approved by the registry and by finance, and posted; the
 * differences come to nothing; and the same file again posts nothing.
 *
 * The files are synthetic, written by `manage.py import_sample` from the college this
 * database holds, with keys and identity numbers of this run alone.
 */
import { execFileSync } from "node:child_process";
import { mkdtempSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";

import { expect, test } from "@playwright/test";
import type { Page } from "@playwright/test";

import { PEOPLE, signIn, signOut, text, violations, visit } from "./support/app";

test.describe.configure({ mode: "serial", timeout: 120_000 });

const PREFIX = `E2E${Date.now() % 1_000_000}`;
const REFERENCE = `سجلات الكلية ${PREFIX}`;
const folder = mkdtempSync(join(tmpdir(), "metc-import-"));

/** A filled template from the e2e database, written by the backend's own command. */
function sample(name: string, ...flags: string[]): string {
  const out = join(folder, name);
  execFileSync(
    "uv",
    ["run", "python", "manage.py", "import_sample", "--out", out, "--prefix", PREFIX, ...flags],
    {
      cwd: "../backend",
      env: {
        ...process.env,
        DJANGO_DEBUG: "1",
        DATABASE_URL: process.env.E2E_DATABASE_URL ?? "postgres:///metc_e2e",
      },
    },
  );
  return out;
}

/** The batch the corrected file made, by its address. */
let batch = "";

async function upload(page: Page, file: string) {
  await page.getByLabel(text["imports.file"]).setInputFiles(file);
  await page.getByLabel(text["imports.reference"]).fill(REFERENCE);
  await page.getByRole("button", { name: text["imports.send"] }).click();
}

async function confirm(page: Page, label: string) {
  await page.getByRole("button", { name: label }).click();
  await page.getByRole("dialog").getByRole("button", { name: label }).click();
}

/** The differences of the students and the money: each must come to nothing. */
async function expectNoDifference(page: Page) {
  const table = page.getByRole("table", { name: text["imports.differences"] });
  await expect(table).toBeVisible();
  for (const group of ["imports.group.students", "imports.group.money"] as const) {
    const rows = table.getByRole("row").filter({ hasText: `${text[group]} · ` });
    await expect(rows.first()).toBeVisible();
    for (const row of await rows.all()) {
      const gap = row.getByRole("cell").last();
      await expect(gap).toHaveText(/^[0٠](\s|$)/);
      await expect(gap).not.toHaveClass(/text-danger-text/);
    }
  }
}

test("a file with a problem is refused line by line, and the corrected file is taken", async ({
  page,
}) => {
  await signIn(page, PEOPLE.chief);
  await visit(page, "nav.imports");
  await expect(page.getByRole("heading", { name: text["imports.title"] })).toBeVisible();

  await upload(page, sample("broken.xlsx", "--broken"));
  await expect(page.getByText(text["imports.uploadedProblems"])).toBeVisible();
  const flagged = page.getByRole("table", { name: text["imports.flagged"] });
  await expect(flagged.getByRole("row").nth(1)).toContainText(`${PREFIX}-001`);
  await expect(flagged.getByRole("row").nth(1)).toContainText("برنامج غير موجود");
  await expect(page.getByRole("button", { name: text["imports.try"] })).toHaveCount(0);
  expect(await violations(page)).toEqual([]);

  await page.getByRole("link", { name: text["common.back"] }).click();
  await upload(page, sample("clean.xlsx"));
  await expect(page.getByText(text["imports.uploadedReady"])).toBeVisible();
  batch = new URL(page.url()).pathname;
  expect(batch).toMatch(/^\/imports\/\d+$/);
});

test("the trial writes nothing, sets the file beside the system, and the registry approves", async ({
  page,
}) => {
  await signIn(page, PEOPLE.chief);
  await page.goto(batch);
  await confirm(page, text["imports.try"]);
  await expect(page.getByText(text["imports.approveHint"])).toBeVisible({ timeout: 60_000 });
  await expect(page.getByText(text["imports.basisTried"])).toBeVisible();
  await expectNoDifference(page);

  await confirm(page, text["imports.approveRegistry"]);
  await expect(page.getByText(text["imports.registryApproved"])).toBeVisible();
  await expect(page.getByRole("button", { name: text["imports.approveFinance"] })).toHaveCount(0);
  expect(await violations(page)).toEqual([]);
  await signOut(page);
});

test("finance approves the balances", async ({ page }) => {
  await signIn(page, PEOPLE.finance);
  await page.goto(batch);
  await expect(page.getByRole("button", { name: text["imports.approveRegistry"] })).toHaveCount(0);
  await confirm(page, text["imports.approveFinance"]);
  await expect(page.getByText(text["imports.waitingPosting"])).toBeVisible();
  await signOut(page);
});

test("the chief registrar posts, and the files are open with nothing different", async ({
  page,
}) => {
  await signIn(page, PEOPLE.chief);
  await page.goto(batch);
  await confirm(page, text["imports.post"]);
  await expect(page.getByText(text["imports.postedDone"])).toBeVisible({ timeout: 60_000 });
  await expect(page.getByText(text["imports.basisPosted"])).toBeVisible();
  await expectNoDifference(page);
  const posted = page.locator("dt", { hasText: new RegExp(`^${text["imports.posted"]}$`) });
  await expect(posted.locator("xpath=following-sibling::dd[1]")).toHaveText("٣ / ٣");
});

test("the same file again posts nothing and says each key was posted before", async ({
  page,
}) => {
  await signIn(page, PEOPLE.chief);
  await visit(page, "nav.imports");
  await upload(page, join(folder, "clean.xlsx"));
  await expect(page.getByText(text["imports.uploadedReady"])).toBeVisible();
  const flagged = page.getByRole("table", { name: text["imports.flagged"] });
  await expect(flagged.getByRole("row").filter({ hasText: "رُحِّل من قبل" })).toHaveCount(3);
  const again = new URL(page.url()).pathname;

  await confirm(page, text["imports.try"]);
  await confirm(page, text["imports.approveRegistry"]);
  await expect(page.getByText(text["imports.registryApproved"])).toBeVisible();
  await signOut(page);
  await signIn(page, PEOPLE.finance);
  await page.goto(again);
  await confirm(page, text["imports.approveFinance"]);
  await expect(page.getByText(text["imports.waitingPosting"])).toBeVisible();
  await signOut(page);
  await signIn(page, PEOPLE.chief);
  await page.goto(again);
  await confirm(page, text["imports.post"]);
  await expect(page.getByText(text["imports.postedDone"])).toBeVisible({ timeout: 60_000 });
  const skipped = page.locator("dt", { hasText: new RegExp(`^${text["imports.skipped"]}$`) });
  await expect(skipped.locator("xpath=following-sibling::dd[1]")).toHaveText("٣");
  await expect(page.locator("dt", { hasText: new RegExp(`^${text["imports.posted"]}$`) })).toHaveCount(
    0,
  );
});
