import { expect, test } from "@playwright/test";

test("the local stack reports API and PostgreSQL health", async ({ page }) => {
  await page.goto("/");
  await page.getByRole("tab", { name: "System status" }).click();
  await expect(page.getByRole("heading", { name: "System status" })).toBeVisible();
  for (const name of ["API", "Database"]) {
    await expect(page.getByRole("article", { name }).getByText("Operational")).toBeVisible();
  }

  const readiness = page.waitForResponse((response) =>
    new URL(response.url()).pathname === "/api/v1/health/ready",
  );
  await page.getByRole("button", { name: "Refresh checks" }).click();
  const response = await readiness;
  expect(response.status()).toBe(200);
  expect(await response.json()).toEqual({ status: "ok" });
  await expect(page.getByRole("button", { name: "Refresh checks" })).toBeEnabled();
});
