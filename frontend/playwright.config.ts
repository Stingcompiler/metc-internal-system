import { defineConfig, devices } from "@playwright/test";

const BACKEND_PORT = 8100;
const FRONTEND_PORT = 5174;
const DATABASE_URL = process.env.E2E_DATABASE_URL ?? "postgres:///metc_e2e";

/**
 * End-to-end tests drive the built interface against a real server and a real
 * PostgreSQL database seeded by `make e2e`. Tests share that database, so they
 * run one at a time and each uses its own accounts or its own new data.
 */
export default defineConfig({
  testDir: "./e2e",
  testMatch: "**/*.e2e.ts",
  fullyParallel: false,
  workers: 1,
  retries: 0,
  forbidOnly: Boolean(process.env.CI),
  reporter: process.env.CI ? [["list"], ["html", { open: "never" }]] : [["list"]],
  timeout: 30_000,
  use: {
    baseURL: `http://127.0.0.1:${FRONTEND_PORT}`,
    locale: "ar",
    timezoneId: "Africa/Khartoum",
    trace: "retain-on-failure",
  },
  projects: [
    {
      name: "phone",
      testIgnore: ["**/*.desktop.e2e.ts", "**/*.tablet.e2e.ts"],
      use: { ...devices["Pixel 7"] },
    },
    {
      // Between the phone and the wide screen: an upright tablet.
      name: "tablet",
      testMatch: "**/*.tablet.e2e.ts",
      use: { ...devices["Desktop Chrome"], viewport: { width: 820, height: 1180 } },
    },
    {
      name: "desktop",
      testMatch: "**/*.desktop.e2e.ts",
      use: { ...devices["Desktop Chrome"], viewport: { width: 1280, height: 800 } },
    },
  ],
  webServer: [
    {
      command: `uv run python manage.py runserver 127.0.0.1:${BACKEND_PORT} --noreload`,
      cwd: "../backend",
      url: `http://127.0.0.1:${BACKEND_PORT}/api/v1/health/`,
      reuseExistingServer: false,
      env: {
        DJANGO_DEBUG: "1",
        DATABASE_URL,
        // Every test signs in from the same address.
        DJANGO_LOGIN_RATE: "10000/min",
        // The dean's account is an add-on, off in production until the college contracts it.
        // On here, so its path is tried in the browser; the paper approval stands beside it.
        FEATURE_DEAN_APPROVAL: "1",
      },
    },
    {
      command: `pnpm exec vite preview --port ${FRONTEND_PORT} --strictPort --host 127.0.0.1`,
      url: `http://127.0.0.1:${FRONTEND_PORT}/`,
      reuseExistingServer: false,
      env: { VITE_API_TARGET: `http://127.0.0.1:${BACKEND_PORT}` },
    },
  ],
});
