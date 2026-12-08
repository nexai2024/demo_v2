import { defineConfig, devices } from "@playwright/test";

// Browser smoke suite for the AppShowcase SPA. It drives the real app against a
// running API, so start both before running:
//
//   backend:   cd backend && uvicorn server:app --port 8000
//   frontend:  npm start                (proxies /api to 127.0.0.1:8000)
//   tests:     npm run test:e2e
//
// The setup project signs in through the login form once and saves the session
// to e2e/.auth/state.json; every spec reuses it, so the suite walks the same
// path a person does. Run with local auth (no Clerk keys configured) so the
// email/password form is rendered. Override the target with PW_BASE_URL, and
// the seeded account with PW_EMAIL / PW_PASSWORD.
const baseURL = process.env.PW_BASE_URL || "http://127.0.0.1:3000";

export default defineConfig({
  testDir: "./e2e",
  fullyParallel: false,
  workers: 1,
  forbidOnly: !!process.env.CI,
  retries: process.env.CI ? 2 : 0,
  reporter: process.env.CI ? [["github"], ["html", { open: "never" }]] : [["list"]],
  timeout: 45_000,
  expect: { timeout: 10_000 },
  use: {
    baseURL,
    headless: true,
    trace: "on-first-retry",
    screenshot: "only-on-failure",
  },
  projects: [
    { name: "setup", testMatch: /auth\.setup\.js/ },
    {
      name: "chromium",
      dependencies: ["setup"],
      testIgnore: /auth\.setup\.js/,
      use: { ...devices["Desktop Chrome"], viewport: { width: 1440, height: 900 }, storageState: "e2e/.auth/state.json" },
    },
  ],
});
