import type { Page } from "@playwright/test";
import { expect, test, USER_STATE } from "./fixtures";

test.use({ storageState: USER_STATE });
test.beforeEach(({}, info) => {
  test.skip(info.project.name !== "desktop-1280", "The Gmail reader is a desktop panel.");
});

async function openThread(page: Page, insight: { summary: string; suggestion?: string } | null) {
  const sender = "Scheduler <scheduler@example.test>";
  const thread = {
    id: "insight-fixture", subject: "Thursday interview", sender, snippet: "Can we move to 3 pm?",
    participants: [sender], message_count: 1, unread: false, starred: false,
  };
  await page.route("**/panels/gmail/threads?**", route => route.fulfill({ json: { threads: [thread] } }));
  await page.route(`**/panels/gmail/threads/${thread.id}`, route => route.fulfill({
    json: {
      ...thread,
      messages: [{ id: "slot", sender, subject: thread.subject, snippet: thread.snippet, body: thread.snippet, label_ids: [] }],
    },
  }));
  await page.route(`**/actions/for-thread/${thread.id}`, route => route.fulfill({ json: { items: [] } }));
  let release!: () => void;
  const pending = new Promise<void>(resolve => { release = resolve; });
  await page.route(`**/actions/gmail-insight/${thread.id}`, async route => {
    await pending;
    await route.fulfill({ contentType: "application/json", body: JSON.stringify(insight) });
  });
  await page.goto("/");
  await page.getByRole("button", { name: /Thursday interview/ }).click();
  const bar = page.locator(".gmail-insight");
  try {
    await expect(bar).toHaveText("Summarizing…");
  } finally {
    release();
  }
  await expect(bar.getByText("Summarizing…")).toHaveCount(0);
  return bar;
}

for (const theme of ["dark", "light"]) {
  test(`Gmail insight in ${theme} mode`, async ({ page }, info) => {
    await page.addInitScript(value => localStorage.setItem("gwiz.theme", value), theme);
    const summary = "The scheduler asks to move Thursday’s interview from 11 am to 3 pm.";
    const suggestion = "confirm 3 pm and add it to your calendar.";
    const bar = await openThread(page, { summary, suggestion });
    await expect(bar.getByText(summary)).toBeVisible();
    const suggested = bar.getByText(`Suggested: ${suggestion}`);
    await expect(suggested).toBeVisible();
    await expect(bar).toHaveCSS("color", theme === "dark" ? "rgb(244, 244, 245)" : "rgb(24, 24, 27)");
    await expect(suggested).toHaveCSS("color", theme === "dark" ? "rgb(180, 180, 188)" : "rgb(82, 82, 91)");
    const name = `gmail-insight-${theme}-1280.png`;
    await bar.screenshot({ path: info.outputPath(name) });
  });
}

test("summary alone leaves no suggestion row", async ({ page }) => {
  const summary = "The time is confirmed.";
  await expect(await openThread(page, { summary })).toHaveText(summary);
});

test("absent insight leaves the message readable", async ({ page }) => {
  await expect(await openThread(page, null)).toHaveCount(0);
  await expect(page.locator(".gm-message-list")).toContainText("Can we move to 3 pm?");
});

test("long unbroken copy wraps in both rows", async ({ page }) => {
  const token = "reference".repeat(40);
  const bar = await openThread(page, { summary: token, suggestion: token });
  await expect(bar).toHaveText(`${token}Suggested: ${token}`);
  expect(await bar.evaluate(el => el.scrollWidth <= el.clientWidth && el.scrollHeight <= el.clientHeight)).toBe(true);
});
