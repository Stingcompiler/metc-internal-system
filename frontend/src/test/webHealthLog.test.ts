import { readFileSync } from "node:fs";
import { resolve } from "node:path";
import process from "node:process";

import { describe, expect, it } from "vitest";

// Tests run from the frontend folder, beside ops/ and compose.yaml.
const caddyfile = readFileSync(resolve(process.cwd(), "../ops/Caddyfile"), "utf8");
const compose = readFileSync(resolve(process.cwd(), "../compose.yaml"), "utf8");

describe("the web container's health check", () => {
  it("asks Caddy's admin address, and Caddy does not log those asks", () => {
    // Every 5 seconds: logged, they were 15,000 lines a day filed as errors on the server.
    expect(compose).toContain('"http://127.0.0.1:2019/config/"');
    const global = caddyfile.slice(caddyfile.indexOf("{\n"), caddyfile.indexOf("\n}\n") + 2);
    expect(global).toMatch(/\tlog default \{\n\t\texclude admin\.api\n\t\}/);
  });
});
