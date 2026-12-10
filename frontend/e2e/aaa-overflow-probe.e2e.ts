// TEMPORARY: measures sideways overflow on Linux CI. Removed before merge.
import { test } from "@playwright/test";

import { PEOPLE, signIn } from "./support/app";

test("probe: sideways overflow at phone size", async ({ page }) => {
  await signIn(page, PEOPLE.finance);
  await page.goto("/treasury/banks/new");
  await page.waitForLoadState("networkidle");
  const report = await page.evaluate(() => {
    const root = document.documentElement;
    const wide = () => root.scrollWidth > root.clientWidth;
    const lines: string[] = [`start scroll=${root.scrollWidth} client=${root.clientWidth}`];
    const name = (e: Element) =>
      `${e.tagName.toLowerCase()}${e.id ? `#${e.id}` : ""}[type=${e.getAttribute("type")}] .${[...e.classList].join(".")} w=${Math.round(e.getBoundingClientRect().width)}`;
    // Walk down: at each level, the child whose hiding makes the page fit.
    let at: Element | null = document.querySelector("main");
    while (at) {
      let next: Element | null = null;
      for (const child of [...at.children]) {
        const html = child as HTMLElement;
        const was = html.style.display;
        html.style.display = "none";
        const fits = !wide();
        html.style.display = was;
        if (fits) {
          lines.push(`culprit: ${name(child)}`);
          next = child;
          break;
        }
      }
      at = next;
    }
    for (const input of document.querySelectorAll("main input, main select")) {
      const style = getComputedStyle(input);
      lines.push(`${name(input)} font=${style.fontFamily}/${style.fontSize} minw=${style.minWidth}`);
    }
    return lines;
  });
  console.log(`PROBE\n${report.join("\n")}`);
});
