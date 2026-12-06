import { readFileSync } from "node:fs";

import { expect, test } from "@playwright/test";

import { PEOPLE, signIn, text, violations } from "./support/app";

const tokens = readFileSync(new URL("../src/design/tokens.css", import.meta.url), "utf8");
const hex = (name: string) => new RegExp(`--${name}:\\s*(#[0-9a-f]{6})`, "i").exec(tokens)?.[1] ?? "";
/** A token's #rrggbb as the browser computes it. */
const rgb = (name: string) => {
  const value = hex(name);
  const [r, g, b] = [1, 3, 5].map((at) => parseInt(value.slice(at, at + 2), 16));
  return `rgb(${r}, ${g}, ${b})`;
};

test("the sign-in page is the college's banner: its navy, its shield, its names and its corner", async ({
  page,
}) => {
  await page.goto("/login");

  const banner = page.getByRole("banner");
  expect(await banner.evaluate((node) => getComputedStyle(node).backgroundColor)).toBe(rgb("brand-navy"));
  const shield = banner.locator("[data-shield]");
  await expect(shield).toBeVisible();
  expect((await shield.boundingBox())!.height).toBeGreaterThanOrEqual(120);
  await expect(banner.getByText(text["app.name"], { exact: true })).toBeVisible();
  await expect(banner.getByText(text["app.nameEn"])).toBeVisible();

  // The blue corner sits at the foot of the panel, at its left, as on the banner.
  const box = (await banner.boundingBox())!;
  const corner = (await banner.locator("svg").last().boundingBox())!;
  expect(Math.round(corner.y + corner.height)).toBe(Math.round(box.y + box.height));
  expect(Math.round(corner.x)).toBe(Math.round(box.x));

  expect(await violations(page)).toEqual([]);
});

test("the shell carries the shield on the banner's navy, and the tab shows the shield", async ({ page }) => {
  await signIn(page, PEOPLE.registrarIt);

  const aside = page.locator("aside");
  expect(await aside.evaluate((node) => getComputedStyle(node).backgroundColor)).toBe(rgb("brand-navy"));
  await expect(aside.locator("[data-shield]")).toBeVisible();

  const icon = await page.locator('link[rel="icon"][type="image/svg+xml"]').getAttribute("href");
  const served = await (await page.request.get(icon ?? "")).text();
  expect(served).toContain(hex("brand-red"));
  expect(served).toContain(hex("brand-blue-deep"));
});

test("every tab icon the page names is served, and the ICO sits at the root where browsers look", async ({
  page,
}) => {
  await page.goto("/login");

  const links = await page.locator('link[rel="icon"]').evaluateAll((nodes) =>
    nodes.map((node) => node.getAttribute("href") ?? ""),
  );
  expect(links).toEqual(expect.arrayContaining(["/favicon.ico", "/favicon-32.png", "/icon.svg"]));
  for (const href of links) {
    const served = await page.request.get(href);
    expect(served.ok(), href).toBe(true);
  }

  // An ICO file: a zero, type 1, then how many pictures it holds, small to large.
  const ico = await (await page.request.get("/favicon.ico")).body();
  expect([...ico.subarray(0, 4)]).toEqual([0, 0, 1, 0]);
  expect(ico.readUInt16LE(4)).toBe(3);
});
