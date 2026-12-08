import { defineConfig, devices } from "@playwright/test";

import base from "./playwright.config";

/**
 * The review's picture sweep (e2e/review): the regular servers, three sizes, no assertions.
 * It is run by hand over a database the regular suite has been through; see the file itself.
 */
export default defineConfig({
  ...base,
  testDir: "./e2e/review",
  testMatch: "**/*.review.ts",
  // Its own folder: the regular one holds the second-factor steps and keys the suite left,
  // and the database it left expects the next code to follow them (F-072).
  outputDir: "./test-results-review",
  reporter: [["list"]],
  use: { ...base.use, trace: "off" },
  projects: [
    { name: "phone", use: { ...devices["Pixel 7"] } },
    { name: "tablet", use: { ...devices["Desktop Chrome"], viewport: { width: 820, height: 1180 } } },
    { name: "desktop", use: { ...devices["Desktop Chrome"], viewport: { width: 1280, height: 800 } } },
  ],
});
