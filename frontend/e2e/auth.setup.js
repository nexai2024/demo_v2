import fs from "node:fs";
import path from "node:path";
import { test as setup, expect } from "@playwright/test";

// Sign in through the form the same way a user does, then hand the session to
// the specs. The account defaults to the one auth_testing.md documents.
const STATE = path.join("e2e", ".auth", "state.json");

setup("sign in with the seeded admin account", async ({ page }) => {
  fs.mkdirSync(path.dirname(STATE), { recursive: true });
  const email = process.env.PW_EMAIL || "admin@appshowcase.app";
  const password = process.env.PW_PASSWORD || "admin123";

  await page.goto("/login");
  await page.getByTestId("auth-email-input").fill(email);
  await page.getByTestId("auth-password-input").fill(password);
  await page.getByTestId("auth-submit-button").click();

  await expect(page).toHaveURL(/\/dashboard/);
  await expect(page.getByTestId("app-nav")).toBeVisible();
  await page.context().storageState({ path: STATE });
});
