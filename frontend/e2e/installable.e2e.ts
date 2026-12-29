/**
 * Phase 8: the app installs and opens without a connection (plan §11). The service worker
 * holds the built interface alone and no answer of the server. What an account read is
 * kept apart, for that account, and shown while the server is out of reach (developer's
 * decisions of 2026-12-11): a locked screen stays locked until the server answers.
 */
import { execFileSync } from "node:child_process";
import { mkdtempSync, readFileSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { fileURLToPath } from "node:url";

import { expect, test } from "@playwright/test";
import type { Page } from "@playwright/test";

import { nav, PEOPLE, signIn, signOut, text, unlockWithPassword, violations } from "./support/app";
import { admit } from "./support/students";

const tokens = readFileSync(new URL("../src/design/tokens.css", import.meta.url), "utf8");
/** The built service worker, as the preview server reads it from the disk at each request. */
const worker = fileURLToPath(new URL("../dist/sw.js", import.meta.url));
const navy = /--brand-navy:\s*(#[0-9a-f]{6})/i.exec(tokens)?.[1];

/** How much of an account the device holds: the copies of what it read, and the account itself. */
async function keptOnDevice(page: Page) {
  return page.evaluate(
    () =>
      new Promise<{ answers: number; account: number }>((resolve, reject) => {
        const opening = indexedDB.open("metc-kept");
        opening.onerror = () => reject(new Error("the device store did not open"));
        opening.onsuccess = () => {
          const db = opening.result;
          const stores = db.transaction(["answers", "account"]);
          const answers = stores.objectStore("answers").count();
          const account = stores.objectStore("account").count();
          stores.oncomplete = () => {
            db.close();
            resolve({ answers: answers.result, account: account.result });
          };
        };
      }),
  );
}

/** Every copy the device holds, address and answer, as one text to look through. */
async function keptText(page: Page) {
  return page.evaluate(
    () =>
      new Promise<string>((resolve, reject) => {
        const opening = indexedDB.open("metc-kept");
        opening.onerror = () => reject(new Error("the device store did not open"));
        opening.onsuccess = () => {
          const db = opening.result;
          const copies = db.transaction("answers").objectStore("answers").getAll();
          copies.onerror = () => reject(new Error("the copies were not read"));
          copies.onsuccess = () => {
            db.close();
            resolve(JSON.stringify(copies.result));
          };
        };
      }),
  );
}

/** Waits for the service worker to take the page, as it does on the second load. */
async function controlled(page: Page) {
  await page.evaluate(() => navigator.serviceWorker.ready);
  await page.reload();
  await expect.poll(() => page.evaluate(() => Boolean(navigator.serviceWorker.controller))).toBe(true);
}

test("the manifest names the app in Arabic, right to left, with its icons", async ({ page }) => {
  await page.goto("/login");
  const href = await page.locator('link[rel="manifest"]').getAttribute("href");
  expect(href).not.toBeNull();
  const manifest = await (await page.request.get(href ?? "")).json();

  expect(manifest).toMatchObject({
    name: text["app.name"],
    short_name: text["app.shortName"],
    lang: "ar",
    dir: "rtl",
    display: "standalone",
    start_url: "/",
    theme_color: navy,
  });
  const icons = manifest.icons as { src: string; sizes: string; purpose?: string }[];
  expect(icons.map((icon) => icon.sizes)).toEqual(
    expect.arrayContaining(["192x192", "512x512"]),
  );
  expect(icons.some((icon) => icon.purpose === "maskable")).toBe(true);
  for (const icon of icons) {
    const served = await page.request.get(`/${icon.src}`);
    expect(served.ok(), icon.src).toBe(true);
  }
});

test("the interface opens without a connection, on what the device read, and the shared cache keeps no answer", async ({
  page,
  context,
}) => {
  await signIn(page, PEOPLE.registrarBa);
  await controlled(page);
  await page.goto("/students");
  await expect(page.getByRole("heading", { level: 1 })).toBeVisible();

  const kept = await page.evaluate(async () => {
    const urls: string[] = [];
    for (const name of await caches.keys()) {
      const cache = await caches.open(name);
      urls.push(...(await cache.keys()).map((request) => new URL(request.url).pathname));
    }
    return urls;
  });
  expect(kept).toContain("/index.html");
  expect(kept.filter((path) => path.startsWith("/api/"))).toEqual([]);

  // The connection goes: the page says so and since when what it shows was read.
  await context.setOffline(true);
  const notice = page.getByRole("status").filter({ hasText: text["connection.offline"] });
  await expect(notice).toBeVisible();
  await expect(notice).toContainText(`${text["connection.lastSync"]}: `);
  expect(await violations(page)).toEqual([]);

  // Opened again without a connection, the interface comes from the device, and so does
  // the page: the session cannot be renewed, but it was not ended and the screen was not
  // locked, so the account reads on from the copies of what this device read. The notice
  // says they are the device's and how old the oldest is (plan §11, 11.1).
  await page.reload();
  await expect(page.getByRole("heading", { level: 1, name: text["students.title"] })).toBeVisible();
  await expect(notice).toContainText(`${text["connection.fromDevice"]}: `);
  await expect(notice).toContainText(`${text["connection.lastSync"]}: `);
  await expect(notice).not.toContainText(text["connection.never"]);
  await expect(page.getByRole("heading", { name: text["offline.title"] })).toHaveCount(0);
  await expect(page.getByRole("heading", { name: text["login.title"] })).toHaveCount(0);
  await expect(page.getByRole("button", { name: text["home.signOut"] })).toBeVisible();
  expect(await violations(page)).toEqual([]);

  // What the device never read has to wait, and the notice says so.
  await page.getByRole("searchbox", { name: text["students.search"] }).fill("never read here");
  await page.getByRole("button", { name: text["common.search"] }).click();
  await expect(notice).toContainText(text["connection.waiting"]);
  // The shared cache still holds no answer: the copies are the account's own, apart.
  const cached = await page.evaluate(async () => {
    const urls: string[] = [];
    for (const name of await caches.keys()) {
      const cache = await caches.open(name);
      urls.push(...(await cache.keys()).map((request) => new URL(request.url).pathname));
    }
    return urls.filter((path) => path.startsWith("/api/"));
  });
  expect(cached).toEqual([]);

  // Back online, the notice goes, and opening the app renews the session that was never
  // ended: the account is back without signing in, its permissions read again.
  await context.setOffline(false);
  await expect(notice).toHaveCount(0);
  // Without a reload: the app notices the connection and takes the employee back in.
  await expect(page.getByRole("button", { name: text["home.signOut"] })).toBeVisible();
  await page.goto("/students");
  await expect(page.getByRole("button", { name: text["home.signOut"] })).toBeVisible();
  expect(await keptOnDevice(page)).not.toEqual({ answers: 0, account: 0 });

  // Signing out leaves nothing of the account on the device.
  await signOut(page);
  expect(await keptOnDevice(page)).toEqual({ answers: 0, account: 0 });
});

test("what a clerk typed to search is not left on the device, and the list is", async ({
  page,
}) => {
  // Review of 2026-12-29, finding 10: a copy is kept under its address, and the address of
  // a search carries the words typed, an identity number among them.
  await signIn(page, PEOPLE.registrarBa);
  await page.goto("/students");
  await expect(page.getByRole("heading", { level: 1, name: text["students.title"] })).toBeVisible();
  const answered = page.waitForResponse(/\/api\/v1\/students\/\?.*q=P1234567/);
  await page.getByRole("searchbox", { name: text["students.search"] }).fill("P1234567");
  await page.getByRole("button", { name: text["common.search"] }).click();
  expect((await answered).status()).toBe(200);
  // A copy is written a moment after its answer arrives.
  await page.evaluate(() => new Promise((resolve) => setTimeout(resolve, 500)));

  const kept = await keptText(page);
  // The list read without a search is there, so the store was written to.
  expect(kept).toMatch(/"path":"\/students\/\?[^"]*limit=/);
  expect(kept).not.toContain("P1234567");
  await signOut(page);
});

test("a screen locked without a connection stays locked until the server answers", async ({
  page,
  context,
}) => {
  await signIn(page, PEOPLE.registrarBa);
  await page.goto("/students");
  await expect(page.getByRole("heading", { level: 1, name: text["students.title"] })).toBeVisible();
  await context.setOffline(true);

  // Locked now: the server cannot be told, and it alone opens a lock.
  await page.getByRole("button", { name: PEOPLE.registrarBa.name }).click();
  await page.getByRole("button", { name: text["lock.now"] }).click();
  const lock = page.getByRole("dialog", { name: text["lock.title"] });
  await expect(lock).toContainText(text["lock.offline"]);

  // Opening the app again does not get around it: nothing of the account is shown.
  await page.reload();
  await expect(page.getByRole("heading", { name: text["offline.title"] })).toBeVisible();
  await expect(page.getByText(text["offline.locked"])).toBeVisible();
  await expect(page.getByRole("heading", { level: 1, name: text["students.title"] })).toHaveCount(0);

  // The connection returns: the server is given the lock first, so the session comes back
  // locked, and the password opens it.
  await context.setOffline(false);
  await unlockWithPassword(page);
  await expect(page.getByRole("button", { name: text["home.signOut"] })).toBeVisible();
  await signOut(page);
});

test("a registration prepared without a connection waits on the device, and the registrar sends it once the server answers", async ({
  page,
  context,
}) => {
  const who = {
    nameAr: "سلمى الطيب عبد الله",
    nameEn: "Salma Eltayeb Abdalla",
    idNo: "P0100411",
    certificate: "شهادة سودانية (ج.س)",
  } as const;
  const term = () => page.getByLabel(text["register.term"], { exact: true });
  await signIn(page, PEOPLE.registrarIt);
  await controlled(page);
  await admit(page, who);
  const file = page.url();
  await page
    .getByRole("region", { name: `${text["enrollment.title"]}: علوم الحاسوب` })
    .getByRole("link", { name: text["enrollment.register"] })
    .click();
  await expect(term()).toBeVisible();

  // The line goes with the form open: it keeps a draft, and says nothing is registered.
  await context.setOffline(true);
  await expect(page.getByText(text["register.offline"])).toBeVisible();
  await expect(page.getByRole("button", { name: text["register.submit"] })).toHaveCount(0);
  await term().selectOption({ label: "الفصل الأول 2026-2027" });
  await page.getByRole("button", { name: text["register.keepDraft"] }).click();
  await expect(page.getByText(text["register.draftKept"])).toBeVisible();
  expect(await violations(page)).toEqual([]);

  // The app is opened again, still without a connection: the draft is listed with the
  // students, and leads back to its form with the choices it holds.
  await page.reload();
  await nav(page).getByRole("link", { name: text["nav.students"] }).click();
  const drafts = page.getByRole("region", { name: text["drafts.title"] });
  await expect(drafts).toContainText(who.nameAr);
  expect(await violations(page)).toEqual([]);
  await drafts.getByRole("link", { name: text["drafts.open"] }).click();
  await expect(page.getByText(text["register.draftRestored"])).toBeVisible();
  await expect(term()).toHaveValue(/\d+/);

  // The server answers again. Nothing was sent meanwhile, and nothing is sent by itself:
  // the file still has no term, until the registrar presses the button.
  await context.setOffline(false);
  const send = page.getByRole("button", { name: text["register.submit"] });
  await expect(send).toBeVisible({ timeout: 25_000 });
  const register = page.url();
  await page.goto(file);
  await expect(page.getByRole("heading", { level: 1, name: who.nameAr })).toBeVisible();
  await expect(page.getByRole("region", { name: "الفصل الأول 2026-2027" })).toHaveCount(0);
  await page.goto(register);
  await expect(page.getByText(text["register.draftRestored"])).toBeVisible();
  await send.click();

  await expect(page.getByText(text["register.done"])).toBeVisible();
  await expect(page.getByRole("region", { name: "الفصل الأول 2026-2027" })).toBeVisible();
  // Sent, the draft is held no more.
  await nav(page).getByRole("link", { name: text["nav.students"] }).click();
  await expect(page.getByRole("heading", { level: 1, name: text["students.title"] })).toBeVisible();
  await expect(drafts).toHaveCount(0);
  await signOut(page);
});

test("a list of students prepared without a connection waits on the device with its file, and the registrar uploads it once the server answers", async ({
  page,
  context,
}) => {
  // A synthetic list of three students, written by the backend's own command.
  const list = join(mkdtempSync(join(tmpdir(), "metc-offline-")), "offline-list.xlsx");
  execFileSync(
    "uv",
    ["run", "python", "manage.py", "roster_sample", "--out", list, "--prefix", `F${Date.now() % 1_000_000}`],
    { cwd: "../backend", env: { ...process.env, DJANGO_DEBUG: "1" } },
  );
  const label = (key: keyof typeof text) => page.getByLabel(text[key], { exact: true });
  await signIn(page, PEOPLE.registrarIt);
  await controlled(page);
  await page.goto("/rosters");
  await label("enrollment.program").selectOption({ label: "علوم الحاسوب (بكالوريوس)" });
  await label("enrollment.admissionYear").selectOption({ label: "2026-2027" });
  await label("student.certificateType").selectOption({ label: "شهادة سودانية (ج.س)" });
  // The amount comes from the program's tariff once it is read. It is typed over after it
  // shows, as the employee does: typed while it arrives, the two run together.
  await expect(page.getByText(text["rosters.tuitionFromTariff"])).toBeVisible();
  await label("rosters.tuition").fill("500000");

  // The line goes with the form open: the list is kept with its file, and nothing is uploaded.
  await context.setOffline(true);
  await expect(page.getByText(text["rosters.offline"])).toBeVisible();
  await expect(page.getByRole("button", { name: text["rosters.send"] })).toHaveCount(0);
  await label("rosters.file").setInputFiles(list);
  await page.getByRole("button", { name: text["rosters.keepDraft"] }).click();
  await expect(page.getByText(text["rosters.draftKept"])).toBeVisible();
  expect(await violations(page)).toEqual([]);

  // The app is opened again, still without a connection: the draft is back with its file.
  await page.reload();
  await expect(page.getByText(text["rosters.draftRestored"])).toBeVisible();
  await expect(page.getByText(`${text["rosters.draftFile"]}:`)).toContainText("offline-list.xlsx");
  await expect(label("rosters.tuition")).toHaveValue("500000");
  expect(await violations(page)).toEqual([]);

  // The server answers again: nothing is sent until the registrar presses the button, and
  // the server then reads the very file that was kept.
  await context.setOffline(false);
  const send = page.getByRole("button", { name: text["rosters.send"] });
  await expect(send).toBeVisible({ timeout: 25_000 });
  await expect(page.getByRole("link", { name: "offline-list.xlsx" })).toHaveCount(0);
  await send.click();

  await expect(page.getByText(text["rosters.uploadedReady"])).toBeVisible();
  await expect(page.getByRole("heading", { level: 1 })).toContainText("offline-list.xlsx");
  // Uploaded, the draft is held no more.
  await page.goto("/rosters");
  await expect(page.getByRole("link", { name: "offline-list.xlsx" })).toBeVisible();
  await expect(page.getByText(text["rosters.draftRestored"])).toHaveCount(0);
  await signOut(page);
});

test("the admission form opens without a connection on a device that never opened it", async ({
  page,
  context,
}) => {
  const label = (key: keyof typeof text) => page.getByLabel(text[key], { exact: true });
  // Signed in, and nothing more: the lists the forms choose from are read behind the page.
  await signIn(page, PEOPLE.registrarIt);
  await controlled(page);
  await page.waitForLoadState("networkidle");
  await context.setOffline(true);

  await page.goto("/students/new");

  await expect(page.getByRole("status").filter({ hasText: text["connection.offline"] })).toBeVisible();
  await label("enrollment.program").selectOption({ label: "علوم الحاسوب (بكالوريوس)" });
  await label("enrollment.admissionYear").selectOption({ label: "2026-2027" });
  await label("student.certificateType").selectOption({ label: "شهادة سودانية (ج.س)" });
  await label("student.nameAr").fill("هدى صالح الأمين");
  // What is typed is kept as a draft, as it is with a connection, and listed with the students.
  await expect(page.getByText(text["draft.kept"])).toBeVisible();
  expect(await violations(page)).toEqual([]);
  await nav(page).getByRole("link", { name: text["nav.students"] }).click();
  await expect(page.getByRole("region", { name: text["drafts.title"] })).toContainText(
    text["drafts.admission"],
  );

  await context.setOffline(false);
  await expect(page.getByRole("status").filter({ hasText: text["connection.offline"] })).toHaveCount(0, {
    timeout: 25_000,
  });
  // The draft was not sent: signing out says it will be removed, and removes it.
  await page.getByRole("button", { name: text["home.signOut"] }).click();
  await expect(page.getByText(text["draft.signOutWarning"])).toBeVisible();
  await page.getByRole("button", { name: text["draft.signOutAnyway"] }).click();
  await expect(page.getByRole("heading", { name: text["login.title"] })).toBeVisible();
});

test("an answer on its way when the device lost its network does not bring the server back", async ({
  page,
  context,
}) => {
  await signIn(page, PEOPLE.registrarBa);
  await page.goto("/students");
  await expect(page.getByRole("heading", { level: 1, name: text["students.title"] })).toBeVisible();
  // A search is answered by the server, and its answer is held on the way to the page.
  let deliver: () => void = () => undefined;
  const held = new Promise<void>((resolve) => (deliver = resolve));
  let taken: () => void = () => undefined;
  const asked = new Promise<void>((resolve) => (taken = resolve));
  await page.route(
    /\/api\/v1\/students\/\?.*q=/,
    async (route) => {
      const response = await route.fetch();
      taken();
      await held;
      await route.fulfill({ response });
    },
    { times: 1 },
  );
  await page.getByRole("searchbox", { name: text["students.search"] }).fill("answer on its way");
  await page.getByRole("button", { name: text["common.search"] }).click();
  await asked;

  // The line goes, and the answer arrives a moment after: the server is still out of reach.
  await context.setOffline(true);
  const notice = page.getByRole("status").filter({ hasText: text["connection.offline"] });
  await expect(notice).toBeVisible();
  const arrived = page.waitForResponse(/\/api\/v1\/students\/\?.*q=/);
  deliver();
  await arrived;
  await page.evaluate(() => new Promise((resolve) => setTimeout(resolve, 500)));
  await expect(notice).toBeVisible();

  await context.setOffline(false);
  await expect(notice).toHaveCount(0, { timeout: 25_000 });
  await signOut(page);
});

test("a newer version waits for the employee to choose it, then takes the page", async ({
  page,
}) => {
  await signIn(page, PEOPLE.registrarBa);
  await controlled(page);
  const notice = page.getByRole("status").filter({ hasText: text["update.ready"] });
  await expect(notice).toHaveCount(0);
  const waiting = () =>
    page.evaluate(async () => Boolean((await navigator.serviceWorker.getRegistration())?.waiting));

  // A later build is put on the server: the same worker, a line longer.
  const built = readFileSync(worker, "utf8");
  writeFileSync(worker, `${built}\n// a later build\n`);
  try {
    await page.evaluate(async () => (await navigator.serviceWorker.getRegistration())?.update());

    // It is fetched and held back: the page in front of the employee does not change under them.
    await expect(notice).toBeVisible();
    expect(await waiting()).toBe(true);
    expect(await violations(page)).toEqual([]);

    await notice.getByRole("button", { name: text["update.apply"] }).click();
    await expect(notice).toHaveCount(0);
    await expect.poll(waiting).toBe(false);
    await expect(page.getByRole("button", { name: text["home.signOut"] })).toBeVisible();
  } finally {
    writeFileSync(worker, built);
  }
  await signOut(page);
});

test("a draft left on the device is gone once its day is over", async ({ page }) => {
  await page.clock.install();
  await signIn(page, PEOPLE.registrarBa);
  await page.goto("/students/new");
  const name = page.getByLabel(text["student.nameAr"], { exact: true });
  await name.fill("مسودة تنقضي مهلتها");
  await expect(page.getByRole("note", { name: text["draft.kept"] })).toBeVisible();

  // Within the day it comes back, once the screen that locked meanwhile is opened.
  await page.clock.fastForward("23:00:00");
  await page.reload();
  await unlockWithPassword(page);
  await expect(page.getByText(new RegExp(text["draft.restored"]))).toBeVisible();
  await expect(name).toHaveValue("مسودة تنقضي مهلتها");

  // A day and an hour after it was started, the device no longer shows it.
  await page.clock.fastForward("02:00:00");
  await page.reload();
  await unlockWithPassword(page);
  await expect(name).toHaveValue("");
  await expect(page.getByText(new RegExp(text["draft.restored"]))).toHaveCount(0);
  await signOut(page);
});

test("a server out of reach is an outage though the device keeps its network, and the app returns by itself", async ({
  page,
  context,
}) => {
  await signIn(page, PEOPLE.registrarBa);
  await page.goto("/students");
  await expect(page.getByRole("heading", { level: 1 })).toBeVisible();
  const notice = page.getByRole("status").filter({ hasText: text["connection.offline"] });
  await expect(notice).toHaveCount(0);

  // The line to the internet is cut beyond the college's Wi-Fi: the device still says it
  // is online, and only the requests themselves find out.
  await context.route("**/api/v1/**", (route) => route.abort("internetdisconnected"));
  await page.getByRole("searchbox", { name: text["students.search"] }).fill("no answer comes");
  await page.getByRole("button", { name: text["common.search"] }).click();
  await expect(notice).toBeVisible();
  expect(await page.evaluate(() => navigator.onLine)).toBe(true);
  // The read waits for the server: it is not shown as a failure of the page.
  await expect(page.getByText(text["error.network"])).toHaveCount(0);

  // Opened again in that state, the app reads on from what the device read.
  await page.reload();
  await expect(page.getByRole("heading", { level: 1, name: text["students.title"] })).toBeVisible();
  await expect(notice).toContainText(`${text["connection.fromDevice"]}: `);

  // The line is back. No event of the device says so: the app finds out by asking the
  // server, and reads from it again without a reload or a button.
  await context.unroute("**/api/v1/**");
  await expect(notice).toHaveCount(0, { timeout: 25_000 });
  await expect(page.getByRole("button", { name: text["home.signOut"] })).toBeVisible();
  await signOut(page);
});
