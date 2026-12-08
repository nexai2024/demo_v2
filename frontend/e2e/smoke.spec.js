import { test, expect } from "@playwright/test";

// The two states a visitor starts in: no session (redirected) or a session
// (the studio). These are the cheap checks worth running on every change.
test.describe("signed out", () => {
  test.use({ storageState: { cookies: [], origins: [] } });

  test("a protected route redirects to /login", async ({ page }) => {
    await page.goto("/settings");
    await expect(page).toHaveURL(/\/login/);
    await expect(page.getByTestId("auth-form-container")).toBeVisible();
  });

  test("a wrong password reports the API error and stays on /login", async ({ page }) => {
    await page.goto("/login");
    await page.getByTestId("auth-email-input").fill(process.env.PW_EMAIL || "admin@appshowcase.app");
    await page.getByTestId("auth-password-input").fill("not-the-password");
    await page.getByTestId("auth-submit-button").click();
    await expect(page.getByTestId("auth-error")).toBeVisible();
    await expect(page).toHaveURL(/\/login/);
  });
});

test.describe("signed in", () => {
  test("the dashboard opens with the project list", async ({ page }) => {
    await page.goto("/dashboard");
    await expect(page.getByTestId("app-nav")).toBeVisible();
    await expect(page.getByTestId("create-new-demo-button")).toBeVisible();
  });

  test("help renders the knowledge base outside the app shell", async ({ page }) => {
    await page.goto("/help");
    await expect(page.getByTestId("help-article")).toBeVisible();
    await expect(page.getByTestId("help-search")).toBeVisible();
  });
});
