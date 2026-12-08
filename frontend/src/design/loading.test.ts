import { readdirSync, readFileSync } from "node:fs";
import { join, resolve } from "node:path";
import { describe, expect, it } from "vitest";

// Vitest runs from the frontend root.
const SRC = resolve(process.cwd(), "src");

function sources(folder: string): string[] {
  return readdirSync(folder, { withFileTypes: true }).flatMap((entry) => {
    const path = join(folder, entry.name);
    if (entry.isDirectory()) {
      return sources(path);
    }
    return /\.tsx$/.test(entry.name) && !/\.test\.tsx$/.test(entry.name) ? [path] : [];
  });
}

describe("a page that is waiting for its answer", () => {
  it("says so as a status, so that a screen reader is told (F-075)", () => {
    const silent: string[] = [];
    let found = 0;
    for (const path of sources(SRC)) {
      const text = readFileSync(path, "utf8");
      // The paragraph that carries the waiting text, on one line or over three.
      for (const match of text.matchAll(/<p\b([^>]*)>\s*\{t\("[a-zA-Z.]*[lL]oading"\)\}\s*<\/p>/g)) {
        found += 1;
        if (!/role="status"/.test(match[1] ?? "")) {
          const line = text.slice(0, match.index).split("\n").length;
          silent.push(`${path.slice(SRC.length + 1)}:${line}`);
        }
      }
    }
    // The reading itself is checked: a pattern that finds nothing would pass anything.
    expect(found).toBeGreaterThan(100);
    expect(silent).toEqual([]);
  });
});
