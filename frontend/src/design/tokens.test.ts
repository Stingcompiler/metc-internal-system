import { readFileSync } from "node:fs";
import { resolve } from "node:path";
import { describe, expect, it } from "vitest";

import { contrastRatio } from "./contrast";

// Vitest runs from the frontend root.
const css = readFileSync(resolve(process.cwd(), "src/design/tokens.css"), "utf8");
const THEMES = ["light", "dark", "warm"] as const;

function tokensOf(theme: string): Record<string, string> {
  const block = new RegExp(`\\[data-theme="${theme}"\\]\\s*\\{([^}]*)\\}`).exec(css);
  if (!block?.[1]) {
    throw new Error(`No token block for theme "${theme}"`);
  }
  const tokens: Record<string, string> = {};
  for (const match of block[1].matchAll(/--([a-z-]+):\s*(#[0-9a-f]{6})\s*;/gi)) {
    tokens[match[1] as string] = match[2] as string;
  }
  return tokens;
}

/** [foreground, background, minimum ratio]. 4.5 for text, 3 for borders and focus rings. */
const PAIRS: ReadonlyArray<readonly [string, string, number]> = [
  ["ink", "surface", 4.5],
  ["ink", "canvas", 4.5],
  ["ink", "surface-raised", 4.5],
  ["heading", "surface", 4.5],
  ["heading", "canvas", 4.5],
  ["muted", "surface", 4.5],
  ["muted", "canvas", 4.5],
  ["link", "surface", 4.5],
  ["link", "canvas", 4.5],
  ["on-primary", "primary", 4.5],
  ["on-danger-solid", "danger-solid", 4.5],
  ["sidebar-text", "sidebar", 4.5],
  ["on-sidebar-active", "sidebar-active", 4.5],
  ["on-sidebar-active", "sidebar", 4.5],
  ["success-text", "success-bg", 4.5],
  ["info-text", "info-bg", 4.5],
  ["warning-text", "warning-bg", 4.5],
  ["danger-text", "danger-bg", 4.5],
  ["neutral-text", "neutral-bg", 4.5],
  ["field-border", "surface", 3],
  ["focus", "surface", 3],
  ["focus", "canvas", 3],
  ["primary", "surface", 3],
  ["on-brand", "brand-navy", 4.5],
];

describe("design tokens", () => {
  it("defines the same token names in every theme", () => {
    const [light, dark, warm] = THEMES.map((theme) => Object.keys(tokensOf(theme)).sort());
    expect(light?.length).toBeGreaterThan(20);
    expect(dark).toEqual(light);
    expect(warm).toEqual(light);
  });

  it("uses the light theme as the default before any theme is chosen", () => {
    expect(css).toMatch(/:root,\s*\[data-theme="light"\]\s*\{/);
  });

  describe.each(THEMES)("%s theme contrast", (theme) => {
    const tokens = tokensOf(theme);

    it.each(PAIRS)("%s on %s is at least %s:1", (foreground, background, minimum) => {
      const fg = tokens[foreground];
      const bg = tokens[background];
      expect(fg, `token ${foreground}`).toBeDefined();
      expect(bg, `token ${background}`).toBeDefined();
      expect(contrastRatio(fg as string, bg as string)).toBeGreaterThanOrEqual(minimum);
    });
  });
});

describe("contrastRatio", () => {
  it("matches the reference extremes", () => {
    expect(contrastRatio("#000000", "#ffffff")).toBeCloseTo(21, 5);
    expect(contrastRatio("#ffffff", "#ffffff")).toBe(1);
  });

  it("rejects anything that is not #rrggbb", () => {
    expect(() => contrastRatio("#fff", "#000000")).toThrow();
  });
});

const BRAND = ["brand-navy", "brand-blue", "brand-blue-deep", "brand-red", "brand-grey", "on-brand"];

describe("the college's mark", () => {
  it("keeps the same colours in every theme, as a logo does", () => {
    const light = tokensOf("light");
    for (const theme of THEMES) {
      const tokens = tokensOf(theme);
      for (const name of BRAND) {
        expect(tokens[name], `${theme} ${name}`).toBe(light[name]);
      }
    }
  });

  it("draws the installed app's icon in the shield's colours and no other", () => {
    const icon = readFileSync(resolve(process.cwd(), "public/icon.svg"), "utf8");
    const light = tokensOf("light");
    const used = new Set(icon.match(/#[0-9a-f]{6}/gi)?.map((hex) => hex.toLowerCase()));
    const shield = ["brand-grey", "on-brand", "brand-blue", "brand-blue-deep", "brand-red"];

    expect([...used].sort()).toEqual(shield.map((name) => light[name]).sort());
  });
});

/*
 * The browser draws its own parts of a field (the calendar of a date, the arrows, the bars
 * of a scrolling box) for a light page unless told otherwise: on the dark theme the
 * calendar's icon was dark on dark (review F-069).
 */
describe("the browser's own parts of a field", () => {
  const SCHEMES = { light: "light", dark: "dark", warm: "light" } as const;

  it.each(THEMES)("are drawn for the %s theme's own lightness", (theme) => {
    const block = new RegExp(`\\[data-theme="${theme}"\\]\\s*\\{([^}]*)\\}`).exec(css)?.[1] ?? "";

    expect(/color-scheme:\s*([a-z]+)\s*;/.exec(block)?.[1]).toBe(SCHEMES[theme]);
  });

  it("are drawn light on paper, whatever the screen's theme", () => {
    const print = css.slice(css.indexOf("@media print"));

    expect(/color-scheme:\s*([a-z]+)\s*;/.exec(print)?.[1]).toBe("light");
  });
});
