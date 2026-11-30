import { test, expect } from "@playwright/test";

// A published release is the surface a customer sees, and the one most likely
// to break silently after a deploy. Point PW_SHARE_ID at a published project's
// share id to exercise it; skipped otherwise so the suite never depends on
// tenant data.
test("a published share renders its player", async ({ page }) => {
  test.skip(!process.env.PW_SHARE_ID, "set PW_SHARE_ID to a published share id");
  await page.goto(`/share/${process.env.PW_SHARE_ID}`);
  await expect(page.getByTestId("public-demo-player")).toBeVisible();
  await expect(page.getByTestId("public-demo-title")).toBeVisible();
});

test("an unknown share shows the public error state, not a blank page", async ({ page }) => {
  await page.goto("/share/does-not-exist-000");
  await expect(page.getByTestId("public-demo-error")).toBeVisible();
});
