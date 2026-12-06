import { readFileSync } from "node:fs";
import { resolve } from "node:path";
import process from "node:process";

import { describe, expect, it } from "vitest";

import headers from "../../../ops/security-headers.json";

// Tests run from the frontend folder, beside ops/.
const caddyfile = readFileSync(resolve(process.cwd(), "../ops/Caddyfile"), "utf8");

describe("the headers the server sends", () => {
  it("are the same in Caddy as in the end-to-end tests", () => {
    for (const [name, value] of Object.entries(headers)) {
      expect(caddyfile).toContain(`\t\t${name} "${value}"\n`);
    }
    const sent = [...caddyfile.matchAll(/^\t\t([A-Z][\w-]+) "/gm)].map((found) => found[1]);
    expect(sent.sort()).toEqual(Object.keys(headers).sort());
  });

  it("let no script run but the interface's own files", () => {
    const policy = headers["Content-Security-Policy"];
    expect(policy).toContain("script-src 'self';");
    expect(policy).not.toMatch(/script-src[^;]*'unsafe-(inline|eval)'/);
    expect(policy).toContain("frame-ancestors 'none'");
    expect(policy).toContain("object-src 'none'");
  });
});
