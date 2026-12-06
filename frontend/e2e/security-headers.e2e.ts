import { expect, test } from "@playwright/test";

import headers from "../../ops/security-headers.json";
import { openMore, PEOPLE, signIn, text } from "./support/app";

declare global {
  interface Window {
    violations: string[];
  }
}

test("the interface works under the headers the server sends, and breaks none of its rules", async ({
  page,
}) => {
  await page.addInitScript(() => {
    window.violations = [];
    document.addEventListener("securitypolicyviolation", (event) => {
      window.violations.push(`${event.violatedDirective} ${event.blockedURI}`);
    });
  });

  const answer = await page.goto("/");
  const sent = answer?.headers() ?? {};
  for (const [name, value] of Object.entries(headers)) {
    expect(sent[name.toLowerCase()], name).toBe(value);
  }

  await signIn(page, PEOPLE.chief);
  // A dialog locks the page's scrolling with a style it adds: the policy lets it.
  const sheet = await openMore(page);
  await sheet.getByRole("link", { name: text["nav.reports"] }).click();
  await expect(page.getByRole("heading", { level: 1, name: text["reports.title"] })).toBeVisible();

  expect(await page.evaluate(() => window.violations)).toEqual([]);
});
