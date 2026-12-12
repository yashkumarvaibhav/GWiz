import type { Page, TestInfo } from "@playwright/test";

import { expect, test } from "./fixtures";

const legalPages = [
  { path: "/privacy", title: "Privacy Policy", section: "Retention and deletion", effectiveDate: "2026-12-12" },
  { path: "/terms", title: "Terms of Service", section: "Suspension and termination", effectiveDate: "2026-12-11" },
];

function screenshotPath(testInfo: TestInfo, name: string): string {
  return testInfo.outputPath(`launch-${testInfo.project.name}-${name}.png`);
}

async function screenshot(page: Page, testInfo: TestInfo, name: string): Promise<void> {
  await page.screenshot({ path: screenshotPath(testInfo, name), fullPage: true, animations: "disabled" });
}

test.use({ reducedMotion: "reduce" });

test("the landing footer links to the legal pages and support", async ({ page }, testInfo) => {
  await page.goto("/");
  const footer = page.getByRole("contentinfo");
  await expect(footer.getByRole("link", { name: "Privacy", exact: true })).toHaveAttribute("href", "/privacy");
  await expect(footer.getByRole("link", { name: "Terms", exact: true })).toHaveAttribute("href", "/terms");
  await expect(footer.getByRole("link", { name: "support@trygwiz.live" })).toHaveAttribute(
    "href",
    "mailto:support@trygwiz.live",
  );
  await expect(footer.getByRole("link", { name: "Privacy", exact: true })).toBeVisible();
  await screenshot(page, testInfo, "landing-full-page");
  await footer.screenshot({ path: screenshotPath(testInfo, "landing-footer"), animations: "disabled" });
});

test.describe("public legal pages without JavaScript", () => {
  test.use({ javaScriptEnabled: false });

  for (const { path, title, section, effectiveDate } of legalPages) {
    test(`${title} is readable without JavaScript`, async ({ page }, testInfo) => {
      const response = await page.goto(path);
      expect(response?.status()).toBe(200);
      expect(response?.headers()["content-type"]).toContain("text/html");
      await expect(page.getByRole("heading", { name: title, level: 1 })).toBeVisible();
      await expect(page.getByRole("heading", { name: section })).toBeVisible();
      await expect(page.locator("time")).toHaveText(effectiveDate);
      if (path === "/privacy") {
        await expect(page.getByRole("main")).toContainText(
          "On free tiers, provider terms may allow them to use submitted content and responses to improve their services.",
        );
        await expect(page.getByRole("main")).toContainText(
          "GWiz's use and transfer to any other app of information received from Google APIs will adhere to the Google API Services User Data Policy, including the Limited Use requirements.",
        );
        await expect(page.getByRole("link", { name: "Google API Services User Data Policy" })).toHaveAttribute(
          "href", "https://developers.google.com/terms/api-services-user-data-policy",
        );
      }
      expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBe(page.viewportSize()?.width);
      await screenshot(page, testInfo, path.slice(1));
    });
  }
});

test.describe("delete a disposable account", () => {
  test.use({
    storageState: async ({}, use, testInfo) => {
      await use(`e2e/.auth/delete-${testInfo.project.name}-${testInfo.retry}.json`);
    },
  });

  test("requires typed confirmation and returns to the signed-out landing page", async ({ page }, testInfo) => {
    await page.goto("/");
    const me = await page.request.get("/auth/me");
    expect(me.ok()).toBe(true);
    expect((await me.json()).user.email).toBe(`delete-${testInfo.project.name}-${testInfo.retry}@example.com`);

    await page.getByRole("button", { name: /Account menu|Account and settings/ }).click();
    await page.getByRole("menuitem", { name: "Settings" }).click();
    const settings = page.getByRole("dialog", { name: "Settings" });
    await settings.getByRole("tab", { name: "Account" }).click();
    for (const { title, path } of legalPages) {
      await expect(settings.getByRole("link", { name: title })).toHaveAttribute("href", path);
    }
    await expect(settings.getByRole("link", { name: "Contact" })).toHaveAttribute("href", "mailto:support@trygwiz.live");
    await expect(settings.getByText("This permanently deletes", { exact: false })).toBeVisible();
    await screenshot(page, testInfo, "delete-warning");

    await settings.getByRole("button", { name: "Delete my account and data" }).click();
    const confirmation = settings.getByRole("textbox", { name: "Type DELETE to confirm" });
    const submit = settings.getByRole("button", { name: "Permanently delete account" });
    await expect(submit).toBeDisabled();
    await confirmation.fill("delete");
    await expect(submit).toBeDisabled();
    await settings.getByRole("button", { name: "Cancel" }).click();
    await expect(confirmation).toHaveCount(0);
    await settings.getByRole("button", { name: "Delete my account and data" }).click();
    await expect(confirmation).toBeEmpty();
    await confirmation.fill("DELETE");
    await expect(submit).toBeEnabled();
    await screenshot(page, testInfo, "delete-confirmation");

    const deletion = page.waitForResponse((response) => response.url().endsWith("/auth/account/delete"));
    await submit.click();
    expect((await deletion).status()).toBe(204);
    await expect(page.getByText("Your GWiz account and data were deleted. You are signed out.")).toBeVisible();
    await expect(page.getByRole("button", { name: "Sign in with Google" }).first()).toBeEnabled();
    expect((await page.request.get("/auth/me")).status()).toBe(401);
    expect((await page.context().cookies()).some(({ name }) => name === "workspace_chat_session")).toBe(false);
    await screenshot(page, testInfo, "delete-signed-out");
  });
});
