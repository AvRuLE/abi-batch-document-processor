import { expect, test } from "@playwright/test";

test("the system status page reports API and PostgreSQL health after refresh", async ({ page }) => {
  await test.step("Given the system status page is open", async () => {
    await page.goto("/");
    await page.getByRole("tab", { name: "System status" }).click();
    await expect(page.getByRole("heading", { name: "System status" })).toBeVisible();
    for (const name of ["API", "Database"]) {
      await expect(page.getByRole("article", { name }).getByText("Operational")).toBeVisible();
    }
  });

  const response = await test.step("When the reviewer refreshes the checks", async () => {
    const readiness = page.waitForResponse((response) =>
      new URL(response.url()).pathname === "/api/v1/health/ready",
    );
    await page.getByRole("button", { name: "Refresh checks" }).click();
    return readiness;
  });

  await test.step("Then the readiness check succeeds and refresh is available again", async () => {
    expect(response.status()).toBe(200);
    expect(await response.json()).toEqual({ status: "ok" });
    await expect(page.getByRole("button", { name: "Refresh checks" })).toBeEnabled();
  });
});
