import { readdirSync, readFileSync, statSync } from "node:fs";
import { join, relative, resolve } from "node:path";
import { describe, expect, it } from "vitest";

/**
 * Guards for the rules in CLAUDE.md: no colour outside the token file and no
 * interface text outside the translation file. A violation would look fine in
 * one theme and break in the other two, or escape translation review.
 */

// Vitest runs from the frontend root.
const SRC = resolve(process.cwd(), "src");

function sourceFiles(dir: string): string[] {
  return readdirSync(dir).flatMap((name) => {
    const path = join(dir, name);
    if (statSync(path).isDirectory()) {
      return sourceFiles(path);
    }
    return /\.(ts|tsx|css)$/.test(name) ? [path] : [];
  });
}

const files = sourceFiles(SRC)
  .map((path) => ({ path: relative(SRC, path), text: readFileSync(path, "utf8") }))
  .filter(({ path }) => !/\.test\.tsx?$/.test(path) && !path.startsWith("test/"))
  // Generated from the API contract, which carries Arabic descriptions.
  .filter(({ path }) => path !== join("api", "schema.d.ts"));

describe("source conventions", () => {
  it("finds source files to check", () => {
    expect(files.length).toBeGreaterThan(5);
  });

  it("writes colours only in design/tokens.css", () => {
    const offenders = files
      .filter(({ path }) => path !== join("design", "tokens.css"))
      .filter(({ text }) => /#[0-9a-f]{3,8}\b|\brgba?\(|\bhsla?\(/i.test(text))
      .map(({ path }) => path);
    expect(offenders).toEqual([]);
  });

  it("names no colour of Tailwind's own palette, and writes none in a newer CSS notation", () => {
    // A palette class or an oklch() escapes the tokens as surely as a hex value does, and
    // breaks the dark and high-contrast modes, which come from the tokens alone.
    const palette =
      /\b(?:bg|text|border|fill|stroke|ring|outline|from|to|via|decoration|accent|caret|divide|placeholder|shadow)-(?:slate|gray|zinc|neutral|stone|red|orange|amber|yellow|lime|green|emerald|teal|cyan|sky|blue|indigo|violet|purple|fuchsia|pink|rose)-\d{2,3}\b|\b(?:bg|text|border|fill|stroke|ring)-(?:white|black)\b|\b(?:oklch|oklab|lab|lch|hwb)\(/;
    const offenders = files
      .filter(({ path }) => path !== join("design", "tokens.css"))
      .filter(({ text }) => palette.test(text))
      .map(({ path }) => path);
    expect(offenders).toEqual([]);
  });

  it("names each text in i18n/ar.json once", () => {
    // JSON.parse keeps the last of two equal keys without a word, so the page that
    // wrote the first one shows the other's text.
    const keys = [...readFileSync(join(SRC, "i18n", "ar.json"), "utf8").matchAll(/^\s*"([^"]+)"\s*:/gm)].map(
      (match) => match[1],
    );
    expect(keys.length).toBeGreaterThan(100);
    expect(keys.filter((key, index) => keys.indexOf(key) !== index)).toEqual([]);
  });

  it("leaves a date or a time out of the left-to-right wrapper", () => {
    // A date is written in Arabic order, with the marks that keep it so and an Arabic
    // morning or evening. Inside <Latin> its parts are laid out left to right and the
    // day lands at the far end of the time.
    const offenders = files
      .filter(({ text }) => /<Latin>\s*\{\s*format(DateTime|Date|Month)\(/.test(text))
      .map(({ path }) => path);
    expect(offenders).toEqual([]);
  });

  it("draws every card with the card utility, not by hand", () => {
    // One look for every card: a box drawn from its own border and background drifts
    // from the rest the next time the card changes.
    const offenders = files
      .filter(({ text }) => /rounded-control border border-line bg-surface/.test(text))
      .map(({ path }) => path);
    expect(offenders).toEqual([]);
  });

  it("draws a link that starts a task with ButtonLink, not by hand", () => {
    // Copied button classes drift: some had no hover, some no focus, and one page's
    // copy lost its frame and read as plain text.
    const offenders = files
      .filter(({ text }) => /inline-flex min-h-11 items-center[^"]*rounded-control/.test(text))
      .map(({ path }) => path);
    expect(offenders).toEqual([]);
  });

  it("keeps Arabic interface text in i18n/ar.json", () => {
    const offenders = files
      .filter(({ text }) => /[\u0600-\u06FF]/.test(text))
      .map(({ path }) => path);
    expect(offenders).toEqual([]);
  });
});
