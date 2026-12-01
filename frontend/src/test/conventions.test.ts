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

  it("keeps Arabic interface text in i18n/ar.json", () => {
    const offenders = files
      .filter(({ text }) => /[\u0600-\u06FF]/.test(text))
      .map(({ path }) => path);
    expect(offenders).toEqual([]);
  });
});
