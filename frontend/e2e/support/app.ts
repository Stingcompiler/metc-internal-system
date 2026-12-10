import AxeBuilder from "@axe-core/playwright";
import { expect } from "@playwright/test";
import type { Page } from "@playwright/test";

import ar from "../../src/i18n/ar.json" with { type: "json" };
import { nextCode, rememberedKey, seededKey } from "./totp";

export const text = ar;
/** Shared by every synthetic account (backend/apps/access/seed.py). */
export const PASSWORD = "metc-demo-passphrase-1";

export const PEOPLE = {
  admin: { email: "admin@demo.metc", name: "مدير النظام التجريبي", secondFactor: true },
  approver: { email: "approver@demo.metc", name: "معتمِد الأدوار التجريبي", secondFactor: true },
  chief: { email: "chief@demo.metc", name: "كبير المسجلين التجريبي", secondFactor: true },
  finance: { email: "finance@demo.metc", name: "المدير المالي التجريبي", secondFactor: true },
  registrarIt: { email: "registrar.it@demo.metc", name: "مسجل قسم التقانة", secondFactor: false },
  registrarBa: {
    email: "registrar.ba@demo.metc",
    name: "مسجل قسم إدارة الأعمال",
    secondFactor: false,
  },
  // Collects for the business department and keeps the cash box; no privileged role.
  accountant: {
    email: "accountant@demo.metc",
    name: "موظف الحسابات التجريبي",
    secondFactor: false,
  },
  academic: {
    email: "academic@demo.metc",
    name: "موظف الشؤون العلمية التجريبي",
    secondFactor: false,
  },
  dean: { email: "dean@demo.metc", name: "العميد التجريبي", secondFactor: false },
  newcomer: { email: "newcomer@demo.metc", name: "موظف جديد بلا دور", secondFactor: false },
} as const;

type Person = (typeof PEOPLE)[keyof typeof PEOPLE];

export async function fillSignIn(page: Page, email: string, password: string = PASSWORD) {
  await page.goto("/login");
  await page.getByLabel(text["login.email"]).fill(email);
  await page.getByLabel(text["login.password"], { exact: true }).fill(password);
  await page.getByRole("button", { name: text["login.submit"] }).click();
}

/** Sign in as a seeded person, answering the second-factor step when they have one. */
export async function signIn(page: Page, person: Person) {
  await fillSignIn(page, person.email);
  if (person.secondFactor) {
    await page.getByLabel(text["login.otp"]).fill(nextCode(seededKey(person.email)));
    await page.getByRole("button", { name: text["login.submit"] }).click();
  } else {
    // A test may have set a second factor up on this account since the seed (F-072).
    const enrolled = rememberedKey(person.email);
    const code = page.getByLabel(text["login.otp"]);
    const out = page.getByRole("button", { name: text["home.signOut"] });
    if (enrolled !== undefined) {
      await expect(code.or(out)).toBeVisible();
      if (await code.isVisible()) {
        await code.fill(nextCode(enrolled));
        await page.getByRole("button", { name: text["login.submit"] }).click();
      }
    }
  }
  await expect(page.getByRole("button", { name: text["home.signOut"] })).toBeVisible();
}

/**
 * A clock moved past the college's idle minutes leaves the screen locked: it is opened with
 * the password, as the employee would, and the page underneath carries on.
 */
export async function unlockWithPassword(page: Page) {
  const lock = page.getByRole("dialog", { name: text["lock.title"] });
  await expect(lock).toBeVisible();
  await lock.getByLabel(text["lock.password"], { exact: true }).fill(PASSWORD);
  await lock.getByRole("button", { name: text["lock.open"] }).click();
  await expect(lock).toHaveCount(0);
}

export async function signOut(page: Page) {
  await page.getByRole("button", { name: text["home.signOut"] }).click();
  await expect(page.getByRole("heading", { name: text["login.title"] })).toBeVisible();
}

export function nav(page: Page) {
  return page.getByRole("navigation", { name: text["nav.label"] });
}

/** On a phone, the pages that found no place in the bar: opened from its last place. */
export async function openMore(page: Page) {
  await nav(page).getByRole("button", { name: text["nav.more"] }).click();
  return page.getByRole("dialog", { name: text["nav.more"] });
}

/** Opens a page from the navigation: from the bar if it has a place there, else from «more». */
export async function visit(page: Page, key: keyof typeof text) {
  const more = nav(page).getByRole("button", { name: text["nav.more"] });
  const link = nav(page).getByRole("link", { name: text[key] });
  await expect(more.or(link).first()).toBeVisible();
  if (await link.isVisible()) {
    await link.click();
  } else {
    await (await openMore(page)).getByRole("link", { name: text[key] }).click();
  }
}

/**
 * What sticks out of the page sideways, as «horizontal-overflow: …» naming each element that
 * reaches past an edge of the window while its parent does not: an empty list when the page
 * fits. A page wider than a phone scrolls sideways under the employee's thumb, and in RTL its
 * start is cut off. Chromium on a phone then zooms out, and a click aimed at a button lands on
 * the form around it (the CI failures after #268, PR #279).
 */
export async function overflow(page: Page): Promise<string[]> {
  return page.evaluate(() => {
    const root = document.documentElement;
    const width = root.clientWidth;
    if (root.scrollWidth <= width && window.innerWidth <= width) {
      return [];
    }
    const outside = (element: Element) => {
      const box = element.getBoundingClientRect();
      return box.width > 0 && (box.left < -0.5 || box.right > width + 0.5);
    };
    // Inside a box that clips or scrolls sideways, an element widens that box, not the page.
    const clipped = (element: Element) => {
      for (let up = element.parentElement; up && up !== root; up = up.parentElement) {
        if (getComputedStyle(up).overflowX !== "visible") {
          return true;
        }
      }
      return false;
    };
    const name = (element: Element) => {
      const id = element.id ? `#${element.id}` : "";
      const classes = [...element.classList].slice(0, 6).join(".");
      const box = element.getBoundingClientRect();
      const words = (element.textContent ?? "").trim().slice(0, 30);
      return `${element.tagName.toLowerCase()}${id}${classes ? `.${classes}` : ""} [${Math.round(box.left)}…${Math.round(box.right)}] «${words}»`;
    };
    const out = [...document.body.querySelectorAll("*")].filter(
      (element) => outside(element) && !clipped(element),
    );
    // The outermost element that sticks out, and the innermost: a grid or a flex row widened by
    // what it holds sticks out with it, and the innermost is then the cause.
    const outermost = out.filter((element) => !out.includes(element.parentElement as Element));
    const innermost = out.filter((element) => !out.some((other) => other.parentElement === element));
    return [
      `horizontal-overflow: the page is ${root.scrollWidth}px wide in a window of ${width}px (inner ${window.innerWidth}px)`,
      ...[...new Set([...outermost.slice(0, 4), ...innermost.slice(0, 6)])].map(
        (element) => `horizontal-overflow: ${name(element)}`,
      ),
    ];
  });
}

/**
 * What the automated accessibility checks object to on the page as it is now, and whether the
 * page reflows into the window without scrolling sideways (WCAG 1.4.10).
 */
export async function violations(page: Page): Promise<string[]> {
  const results = await new AxeBuilder({ page }).withTags(["wcag2a", "wcag2aa"]).analyze();
  return [
    ...results.violations.map(
      (violation) =>
        `${violation.id}: ${violation.nodes.map((node) => node.target.join(" ")).join(" | ")}`,
    ),
    ...(await overflow(page)),
  ];
}

/**
 * Opens the page of the open cash session, for whoever is signed in.
 *
 * One session is open at a time and the files share one database, so a file that needs the
 * box takes the one already open. Where none is open, on a fresh database or after a file
 * closed it, it is opened here with a float in each currency and the reason for it.
 */
export async function daySession(page: Page): Promise<void> {
  await page.goto("/treasury");
  const today = page.getByRole("region", { name: text["cash.box"] });
  const view = today.getByRole("link", { name: text["cash.openSession"] });
  const open = today.getByRole("link", { name: text["cash.openBox"] });
  await expect(view.or(open)).toBeVisible();
  if (await open.isVisible()) {
    await open.click();
    const counted = page.getByRole("textbox", { name: new RegExp(text["cash.counted"]) });
    await expect(counted.first()).toBeVisible();
    // A float in each currency, as a box holds at the start of a day, so that what the file
    // pays out of it is covered. It differs from what was expected, so it carries its reason.
    for (const group of await page.getByRole("group").all()) {
      const counted = group.getByRole("textbox", { name: new RegExp(text["cash.counted"]) });
      if ((await counted.count()) === 0) {
        continue;
      }
      await counted.fill("1000000");
      await group.getByLabel(text["cash.explanation"]).fill("عهدة أول اليوم في ملف يُشغَّل وحده");
    }
    await page.getByRole("button", { name: text["cash.openBox"] }).click();
    await expect(page.getByText(text["cash.openedDone"])).toBeVisible();
    await page.goto("/treasury");
  }
  await view.click();
  await expect(page).toHaveURL(/\/treasury\/sessions\/\d+$/);
}

/**
 * The dollar at 2,500 pounds, as the finance manager approves it. The collection day
 * approves it first; a file run on its own finds no rate and approves it here.
 */
export async function dollarAt2500(page: Page): Promise<void> {
  await page.goto("/treasury/rates");
  const inForce = page.getByText("1 دولار = 2,500 ج.س").first();
  const fresh = page.getByRole("textbox", { name: new RegExp(text["rates.newRateFor"]) });
  await expect(fresh).toBeVisible();
  if (!(await inForce.isVisible())) {
    await fresh.fill("2500");
    await page.getByRole("button", { name: text["rates.set"] }).click();
    const dialog = page.getByRole("dialog");
    await dialog.getByRole("button", { name: text["rates.set"] }).click();
    await expect(dialog).toBeHidden();
  }
  await expect(inForce).toBeVisible();
}
