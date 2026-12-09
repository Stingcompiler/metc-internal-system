import { readdirSync, readFileSync } from "node:fs";
import { join, resolve } from "node:path";
import { describe, expect, it } from "vitest";

// Vitest runs from the frontend root.
const ROOT = process.cwd();
const styles = readFileSync(resolve(ROOT, "src/styles.css"), "utf8");
const design = readFileSync(resolve(ROOT, "../docs/02-design-system.md"), "utf8");

/** Arabic-Indic digits and the Arabic decimal comma, read as a number. */
function number(text: string): number {
  const latin = text.replace(/[٠-٩]/g, (digit) => String(digit.charCodeAt(0) - 0x0660)).replace("٫", ".");
  return Number(latin);
}

function token(name: string): string | undefined {
  return new RegExp(`--${name}:\\s*([^;]+);`).exec(styles)?.[1]?.trim();
}

/** The type scale of the design system, §2.2: name, size in px, line height. */
function scale(): Array<{ name: string; size: number; line: number }> {
  const rows = [...design.matchAll(/^\| `(text-[a-z0-9]+)` \| ([٠-٩]+)[^|]* \| ([٠-٩٫]+) \|/gm)];
  return rows.map((row) => ({ name: row[1] as string, size: number(row[2] as string), line: number(row[3] as string) }));
}

function sources(folder: string): string[] {
  return readdirSync(folder, { withFileTypes: true }).flatMap((entry) => {
    const path = join(folder, entry.name);
    if (entry.isDirectory()) {
      return sources(path);
    }
    return /\.tsx$/.test(entry.name) && !/\.test\.tsx$/.test(entry.name) ? [path] : [];
  });
}

describe("the type scale", () => {
  it("is read from the design system", () => {
    expect(scale().map((row) => row.name)).toEqual([
      "text-xs",
      "text-sm",
      "text-base",
      "text-field",
      "text-lg",
      "text-xl",
      "text-2xl",
      "text-amount",
    ]);
  });

  it("has the size and the line height the design system gives each step", () => {
    const wrong: string[] = [];
    for (const { name, size, line } of scale()) {
      const step = name.replace("text-", "");
      const sizeToken = token(`text-${step}`) ?? "";
      // A step that grows with the screen starts at the size the table gives first.
      const smallest = Number(/(\d+)px/.exec(sizeToken)?.[1]);
      const height = Number(token(`text-${step}--line-height`));
      if (smallest !== size || height !== line) {
        wrong.push(`${name}: ${sizeToken || "none"} / ${String(height)}, the design system says ${String(size)} / ${String(line)}`);
      }
    }
    expect(wrong).toEqual([]);
  });

  it("gives the main amount its weight, and lets it grow to the largest size the table names", () => {
    expect(token("text-amount--font-weight")).toBe("700");
    expect(token("text-amount")).toMatch(/30px/);
  });
});

describe("the font for Latin text", () => {
  it("is defined, since pages ask for it, and starts with IBM Plex Sans", () => {
    const asking = sources(resolve(ROOT, "src")).filter((path) => readFileSync(path, "utf8").includes("font-latin"));
    expect(asking.length).toBeGreaterThan(0);
    expect(token("font-latin")).toMatch(/^"IBM Plex Sans",/);
  });
});

describe("a page's title", () => {
  it("grows on a wide screen as the design system says, on every page", () => {
    const small: string[] = [];
    for (const path of sources(resolve(ROOT, "src"))) {
      for (const match of readFileSync(path, "utf8").matchAll(/<h1\b[^>]*className="([^"]*)"/g)) {
        if (/\btext-xl\b/.test(match[1] ?? "") && !/\bwide:text-2xl\b/.test(match[1] ?? "")) {
          small.push(path.slice(ROOT.length + 1));
        }
      }
    }
    expect(small).toEqual([]);
  });
});
