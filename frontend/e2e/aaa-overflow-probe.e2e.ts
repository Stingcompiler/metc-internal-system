// TEMPORARY: measures sideways overflow on Linux CI. Removed before merge.
import { test } from "@playwright/test";

import { overflow, PEOPLE, signIn } from "./support/app";

test("probe: sideways overflow at phone size", async ({ page }) => {
  await signIn(page, PEOPLE.finance);
  for (const path of ["/", "/treasury/banks/new", "/treasury", "/permits", "/certificates"]) {
    await page.goto(path);
    await page.waitForLoadState("networkidle");
    const found = await overflow(page);
    const sizes = await page.evaluate(() => ({
      inner: window.innerWidth,
      client: document.documentElement.clientWidth,
      scroll: document.documentElement.scrollWidth,
      vv: window.visualViewport?.width,
      scale: window.visualViewport?.scale,
      fonts: [...document.fonts].filter((f) => f.status === "loaded").map((f) => `${f.family} ${f.weight}`).join(", "),
    }));
    console.log(`PROBE ${path} ${JSON.stringify(sizes)}\n${found.join("\n")}`);
  }
});
