import { E2E_USER, REPLY_PREFIX, SIGNOUT_STATE, USER_STATE, expect, test } from "./fixtures";

const composer = (page: import("@playwright/test").Page) =>
  page.getByRole("textbox", { name: "How can I help with your workspace?" });

test.describe("signed in", () => {
  test.use({ storageState: USER_STATE });

  test("opens the workspace for the signed-in user", async ({ page }) => {
    await page.goto("/");
    await expect(composer(page)).toBeVisible();
    await expect(page.getByText("DEMO MODE")).toBeVisible();
    const me = await page.request.get("/auth/me");
    expect(me.ok()).toBe(true);
    expect((await me.json()).user).toMatchObject({ email: E2E_USER.email, name: E2E_USER.name });
  });

  test("sends a chat message and shows the assistant's reply", async ({ page }) => {
    const message = `hello from the browser test ${test.info().project.name}`;
    await page.goto("/");
    await composer(page).fill(message);
    await page.getByRole("button", { name: "Send message" }).click();
    await expect(page.getByText(`${REPLY_PREFIX} ${message}`)).toBeVisible({ timeout: 20_000 });
  });

  test("switches the workspace service panel", async ({ page }, testInfo) => {
    test.skip(testInfo.project.name === "mobile-360", "The service panel is a desktop side panel.");
    await page.goto("/");
    await page.getByRole("combobox").filter({ has: page.getByRole("option", { name: "Calendar" }) }).selectOption("Calendar");
    await expect(page.getByRole("heading", { level: 3, name: "Calendar" })).toBeVisible();
  });
});

test.describe("sign out", () => {
  test.use({ storageState: SIGNOUT_STATE });

  test("signs out back to the landing page", async ({ page }, testInfo) => {
    test.skip(testInfo.project.name !== "desktop-1280", "One sign-out per run: it destroys the seeded session.");
    await page.goto("/");
    await expect(page.getByText(E2E_USER.email)).toBeVisible();
    await page.getByRole("button", { name: "Sign out" }).click();
    await expect(page.getByRole("button", { name: "Continue with Google" }).first()).toBeVisible();
  });
});
