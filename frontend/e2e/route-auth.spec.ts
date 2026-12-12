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
    if (info.project.name === "mobile-360") {
      await page.getByRole("button", { name: "Open chats" }).click();
    }
    await page.getByRole("button", { name: "Account menu" }).click();
    await page.getByRole("menuitem", { name: "Rate my last task" }).click();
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

  for (const code of ["workspace_reconnect_required", "other_error"]) {
    test(`the Workspace notice handles ${code} by code`, async ({ page }, info) => {
      const detail = "Mail request failed in the test.";
      await page.route("**/panels/gmail/threads?**", (route) =>
        route.fulfill({ status: 409, json: { code, detail } }),
      );
      await page.goto("/");
      const notice = page.getByRole("button", { name: "Reconnect Google Workspace" });
      const generalError = page.getByText("Unable to load Gmail threads.", { exact: true });
      if (code === "workspace_reconnect_required") {
        await expect(notice).toHaveCount(1);
        await expect(generalError).toHaveCount(0);
      } else {
        if (info.project.name === "mobile-360") {
          await page.getByRole("navigation", { name: "Main" }).getByRole("button", { name: "Workspace" }).click();
        }
        await expect(generalError).toBeVisible();
        await expect(notice).toHaveCount(0);
      }
      await expect(page.getByText(detail, { exact: true })).toHaveCount(0);
    });
  }
});

test.describe("older Workspace permissions", () => {
  test.use({ storageState: "e2e/.auth/legacy-scope.json" });

  test("offers a reconnect using only the current scope bundle", async ({ page }, info) => {
    await page.route("https://accounts.google.com/**", (route) =>
      route.fulfill({ status: 200, contentType: "text/plain", body: "Google redirect intercepted" }),
    );
    const mailError = page.waitForResponse((response) =>
      new URL(response.url()).pathname === "/panels/gmail/threads" && response.status() === 409,
    );
    await page.goto("/");
    const { code, detail } = await (await mailError).json();
    expect(code).toBe("workspace_reconnect_required");
    const me = await page.request.get("/auth/me");
    const recommended: string[] = (await me.json()).recommended_scopes;
    const reconnect = page.getByRole("button", { name: "Reconnect Google Workspace" });
    await expect(reconnect).toHaveCount(1);
    await expect(page.getByRole("heading", { name: /No conversations in/, includeHidden: true })).toHaveCount(1);
    await expect(page.getByText(detail, { exact: true })).toHaveCount(0);
    await screenshot(page, info, "older-permissions-reconnect");
    const redirectRequest = page.waitForRequest("https://accounts.google.com/**");
    await reconnect.click();
    const google = new URL((await redirectRequest).url());
    expect(google.searchParams.get("scope")?.split(" ").sort()).toEqual([...recommended].sort());
    expect(google.searchParams.get("include_granted_scopes")).toBe("false");
  });
});

test.describe("stored aliases for current Workspace permissions", () => {
  test.use({ storageState: "e2e/.auth/scope-alias.json" });

  test("opens Gmail without a reconnect or missing-permission notice", async ({ page }, info) => {
    const mailbox = page.waitForResponse((response) =>
      new URL(response.url()).pathname === "/panels/gmail/threads",
    );
    await page.goto("/");
    expect((await mailbox).status()).toBe(200);
    const me = await page.request.get("/auth/me");
    expect(me.status()).toBe(200);
    const { scopes, recommended_scopes } = await me.json();
    expect([...scopes].sort()).toEqual([...recommended_scopes].sort());
    await expect(page.getByRole("button", { name: "Reconnect Google Workspace" })).toHaveCount(0);
    await expect(page.getByText("Google Workspace permissions are incomplete", { exact: true })).toHaveCount(0);
    await expect(page.getByText("Gmail access is missing", { exact: true })).toHaveCount(0);
    await screenshot(page, info, "canonical-permissions");
  });
});
