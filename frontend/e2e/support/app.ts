import AxeBuilder from "@axe-core/playwright";
import { expect } from "@playwright/test";
import type { Page } from "@playwright/test";

import ar from "../../src/i18n/ar.json" with { type: "json" };
import { nextCode, seededKey } from "./totp";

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
  }
  await expect(page.getByRole("button", { name: text["home.signOut"] })).toBeVisible();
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

/** What the automated accessibility checks object to on the page as it is now. */
export async function violations(page: Page): Promise<string[]> {
  const results = await new AxeBuilder({ page }).withTags(["wcag2a", "wcag2aa"]).analyze();
  return results.violations.map(
    (violation) => `${violation.id}: ${violation.nodes.map((node) => node.target.join(" ")).join(" | ")}`,
  );
}
