import { expect, test } from "@playwright/test";

test("loads admin portal architecture overview", async ({ page }) => {
  await page.goto("/");
  await expect(page.getByRole("heading", { name: "Platform Architecture Overview" })).toBeVisible();
});
