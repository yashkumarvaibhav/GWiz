import type { Page, TestInfo } from "@playwright/test";

import { USER_STATE, expect, test } from "./fixtures";

async function screenshot(page: Page, info: TestInfo, name: string): Promise<void> {
  await page.screenshot({
    path: info.outputPath(`route-auth-${info.project.name}-${name}.png`),
    fullPage: true,
    animations: "disabled",
  });
}

test.use({ reducedMotion: "reduce" });

test.describe("OAuth disclosure", () => {
  test.use({ javaScriptEnabled: false });

  test("the privacy policy lists the actual login scopes", async ({ page, request }, info) => {
    const login = await request.get("/auth/google/login", { maxRedirects: 0 });
    const scope = new URL(login.headers()["location"]).searchParams.get("scope");
    expect(scope?.split(" ")).toHaveLength(24);

    await page.goto("/privacy");
    await screenshot(page, info, "privacy");
    await page.getByText("Exact Google OAuth permissions", { exact: true }).click();
    const scopes = page.locator("#google-oauth-scopes code");
    await expect(scopes.first()).toBeVisible();
    expect((await scopes.allTextContents()).sort()).toEqual(scope!.split(" ").sort());
    expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBe(page.viewportSize()?.width);
    await screenshot(page, info, "privacy-permissions");
  });
});

test.describe("a signed-in Workspace user", () => {
  test.use({ storageState: USER_STATE });

  test("submits a NASA-TLX rating through the real authenticated API", async ({ page }, info) => {
    await page.goto("/");
    await page.getByRole("button", { name: "Rate workload" }).click();
    const dialog = page.getByRole("dialog", { name: "NASA-TLX workload rating" });
    await expect(dialog).toBeVisible();
    const notes = `CI-only rating from ${info.project.name}`;
    await dialog.getByRole("textbox", { name: "Notes (optional)" }).fill(notes);
    await screenshot(page, info, "workload-rating");
    const me = await page.request.get("/auth/me");
    const submission = page.waitForResponse((response) =>
      response.url().endsWith("/evaluation/nasa-tlx") && response.request().method() === "POST",
    );
    await dialog.getByRole("button", { name: "Submit rating" }).click();
    const response = await submission;
    expect(response.status()).toBe(200);
    expect(response.request().postDataJSON()).not.toHaveProperty("user_id");
    expect(response.request().postDataJSON()).not.toHaveProperty("session_id");
    expect(await response.json()).toMatchObject({ notes, user_id: (await me.json()).user.id });
    await expect(dialog).toBeHidden();
    expect((await page.request.get("/evaluation/nasa-tlx")).status()).toBe(403);
  });
});

test.describe("older Workspace permissions", () => {
  test.use({ storageState: "e2e/.auth/legacy-scope.json" });

  test("offers a reconnect using only the current scope bundle", async ({ page }, info) => {
    await page.route("https://accounts.google.com/**", (route) =>
      route.fulfill({ status: 200, contentType: "text/plain", body: "Google redirect intercepted" }),
    );
    await page.goto("/");
    const me = await page.request.get("/auth/me");
    const recommended: string[] = (await me.json()).recommended_scopes;
    const reconnect = page.getByRole("button", { name: "Reconnect Google Workspace" });
    await expect(reconnect).toBeVisible();
    await screenshot(page, info, "older-permissions-reconnect");
    const redirectRequest = page.waitForRequest("https://accounts.google.com/**");
    await reconnect.click();
    const google = new URL((await redirectRequest).url());
    expect(google.searchParams.get("scope")?.split(" ").sort()).toEqual([...recommended].sort());
    expect(google.searchParams.get("include_granted_scopes")).toBe("false");
  });
});
