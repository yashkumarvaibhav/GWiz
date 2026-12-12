import { E2E_USER, REPLY_PREFIX, SIGNOUT_STATE, USER_STATE, expect, test } from "./fixtures";

const composer = (page: import("@playwright/test").Page) =>
  page.getByRole("textbox", { name: "How can I help with your workspace?" });

test.describe("signed in", () => {
  test.use({ storageState: USER_STATE });

  test("opens the workspace for the signed-in user", async ({ page }) => {
    await page.goto("/");
    await expect(composer(page)).toBeVisible();
    await expect(page.getByText("DEMO MODE")).toHaveCount(0);
    await expect(page.getByText("Workspace CLI not detected", { exact: false })).toHaveCount(0);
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

  test("renders sanitized Gmail HTML with inline images", async ({ page }, testInfo) => {
    test.skip(testInfo.project.name === "mobile-360", "The Gmail reading pane is a desktop side panel.");
    const sender = "Workspace Tester <sender@example.test>";
    const thread = {
      id: "inline-image-fixture",
      subject: "Inline image fixture",
      sender,
      snippet: "See the image and link.",
      message_count: 1,
      unread: false,
      starred: false,
      participants: [sender],
    };
    const inlineImage = "data:image/gif;base64,R0lGODlhAQABAIAAAAAAAP///yH5BAEAAAAALAAAAAABAAEAAAIBRAA7";
    const htmlBody = [
      '<p>See the <a href="https://example.test/report">report</a>.</p>',
      `<img src="${inlineImage}" srcset="${inlineImage} 2x" alt="Inline preview">`,
      '<a href="data:text/plain,attachment">Unsafe link</a>',
      '<form><input value="embedded form"></form>',
    ].join("");
    await page.route("**/panels/gmail/threads?**", (route) => route.fulfill({ json: { threads: [thread] } }));
    await page.route(`**/panels/gmail/threads/${thread.id}`, (route) => route.fulfill({
      json: {
        ...thread,
        messages: [{
          id: "inline-image-message",
          sender,
          subject: thread.subject,
          snippet: thread.snippet,
          body: thread.snippet,
          html_body: htmlBody,
          label_ids: [],
        }],
      },
    }));

    await page.goto("/");
    await page.getByRole("button", { name: /Inline image fixture/ }).click();

    const body = page.locator(".reader-message-html");
    await expect(body.getByRole("link", { name: "report" })).toHaveAttribute("href", "https://example.test/report");
    const image = body.getByRole("img", { name: "Inline preview" });
    await expect(image).toHaveAttribute("src", inlineImage);
    await expect(image).not.toHaveAttribute("srcset");
    await expect(body.getByText("Unsafe link")).not.toHaveAttribute("href");
    await expect(body.locator("form, input")).toHaveCount(0);
  });

  test("switches the workspace service panel", async ({ page }, testInfo) => {
    test.skip(testInfo.project.name === "mobile-360", "The service panel is a desktop side panel.");
    await page.goto("/");
    const calendarTab = page.getByRole("tab", { name: "Calendar" });
    await calendarTab.click();
    await expect(calendarTab).toHaveAttribute("aria-selected", "true");
    await expect(page.getByRole("button", { name: "Today" })).toBeVisible();
  });
});

test.describe("sign out", () => {
  test.use({ storageState: SIGNOUT_STATE });

  test("signs out back to the landing page", async ({ page }, testInfo) => {
    test.skip(testInfo.project.name !== "desktop-1280", "One sign-out per run: it destroys the seeded session.");
    await page.goto("/");
    await expect(page.getByText(E2E_USER.email)).toBeVisible();
    await page.getByRole("button", { name: "Account menu" }).click();
    await page.getByRole("menuitem", { name: "Sign out" }).click();
    await expect(page.getByRole("button", { name: "Continue with Google" }).first()).toBeVisible();
  });
});
