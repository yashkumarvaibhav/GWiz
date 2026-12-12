import type { Page } from "@playwright/test";
import type { ActionItem, ActionListResponse } from "../src/types";
import { expect, test, USER_STATE } from "./fixtures";

test.use({ storageState: USER_STATE, reducedMotion: "reduce", timezoneId: "Asia/Kolkata" });

// Just after local midnight. The previous day's completion has the same UTC date.
const now = Date.parse("2026-12-12T00:30:00+05:30");
const ago = (minutes: number) => new Date(now - minutes * 60_000).toISOString();
const rawError = "RuntimeError: private provider details";
const longTitle = "Review the final accessibility report for " + "Project".repeat(16);

function item(id: string, title: string, minutes: number, fields: Partial<ActionItem>): ActionItem {
  return {
    id, title, source: "gmail", source_key: id, kind: "reply_needed", status: "pending",
    chat: [], exec_status: "idle", created_at: ago(minutes), updated_at: ago(minutes),
    source_last_ts: String(now - minutes * 60_000), ...fields,
  };
}

function inbox(): ActionListResponse {
  return {
    pending: [
      item("report", "Share the project report draft", 7 * 60, {
        context: { sender: "Course team" }, summary: "Wanted in the course folder before Friday.",
      }),
      item("event", "Register for the design talk", 4 * 60, {
        kind: "action_needed", urgency: "high", context: { sender: "Events desk" },
        summary: "The form closes on Sunday night.",
      }),
      item("interview", "Confirm Thursday interview time", 2 * 60, {
        urgency: "high", context: { sender: '"Hiring team" <team@example.test>' },
        summary: "Can you move it from 11 am to 3 pm?",
      }),
      item("digest", "3 newsletters, 2 receipts", 10, {
        kind: "bulk_digest", urgency: "low", summary: "Nothing to answer.",
      }),
    ],
    completed: [
      item("notes", "Thank the group for the notes", 120, {
        status: "completed", completion_reason: "sent", completed_at: ago(5),
      }),
      item("library", "Library book due Monday", 180, {
        kind: "announcement", status: "completed", completion_reason: "read", completed_at: ago(12),
      }),
      item("earlier", longTitle, 240, {
        status: "completed", completion_reason: "dismissed", completed_at: ago(40), updated_at: ago(1),
      }),
    ],
    scan: { status: "idle", found_count: 4, finished_at: ago(2) },
  };
}

async function openList(page: Page, data: ActionListResponse, theme = "dark", gate?: Promise<void>) {
  await page.clock.setFixedTime(now);
  await page.addInitScript((mode) => localStorage.setItem("gwiz.theme", mode), theme);
  await page.route("**/actions", (route) => route.fulfill({ json: data }));
  await page.route("**/actions/scan", async (route) => {
    await gate;
    await route.fulfill({ json: data.scan });
  });
  await page.route("**/actions/scan/status", (route) => route.fulfill({ json: data.scan }));
  await page.goto("/");
  await page.getByRole("button", { name: /^Actions(,|$)/ }).click();
  const list = page.getByRole("region", { name: "Actions list" });
  await expect(list).toBeVisible();
  await expect(page.locator("html")).toHaveAttribute("data-theme", theme);
  return list;
}

for (const theme of ["dark", "light"]) {
  test(`Actions error notice in ${theme}`, async ({ page }, info) => {
    const data = inbox();
    data.scan = { status: "error", found_count: 4, last_error: rawError };
    const list = await openList(page, data, theme);
    await expect(list.getByRole("alert")).toContainText("Couldn't check your mail just now.");
    await expect(page.locator("body")).not.toContainText(rawError);
    await page.evaluate(() => document.fonts.ready);
    await page.screenshot({ path: info.outputPath(`actions-error-${info.project.name}-${theme}.png`) });
  });

  test(`Actions list in ${theme}`, async ({ page }, info) => {
    const list = await openList(page, inbox(), theme);
    await expect(list.getByRole("button", { name: "To do 4" })).toHaveAttribute("aria-pressed", "true");
    await expect(list.getByText(/Reply · Hiring team · 2 h/)).toBeVisible();
    await expect(list.getByText("Urgent", { exact: true })).toHaveCount(2);
    await expect(list.getByText("Done today")).toBeVisible();
    await expect(list.getByText("Sent")).toBeVisible();
    await expect(list.getByText("Read")).toBeVisible();
    await expect(list.getByText(longTitle)).toHaveCount(0);
    const refresh = page.getByRole("button", { name: "Refresh actions" });
    await expect(refresh).toBeEnabled();
    if (info.project.name === "desktop-1280") {
      const first = list.getByRole("button", { name: /Confirm Thursday/ });
      await first.click();
      await expect(first).toHaveAttribute("aria-current", "true");
      await page.mouse.move(0, 0);
    } else {
      await list.getByRole("combobox", { name: "Sort" }).selectOption("newest");
      await expect(list.getByRole("button", { name: "Clear all" })).toBeInViewport();
      for (const control of [...await list.locator("button:visible, select").all(), refresh]) {
        const box = await control.boundingBox();
        expect(Math.min(box!.width, box!.height)).toBeGreaterThanOrEqual(44);
      }
    }
    await page.evaluate(() => document.fonts.ready);
    await page.screenshot({ path: info.outputPath(`actions-list-${info.project.name}-${theme}.png`) });
  });
}

test("sorts each view independently and opens pending, recent and older actions", async ({ page, isMobile }) => {
  const list = await openList(page, inbox());
  const sort = list.getByRole("combobox", { name: "Sort" });
  const titles = list.locator(".actions-title");
  for (const [value, title] of [
    ["urgency", "Confirm Thursday interview time"], ["newest", "3 newsletters, 2 receipts"],
    ["oldest", "Share the project report draft"], ["kind", "Register for the design talk"],
  ]) {
    await sort.selectOption(value);
    await expect(titles.first()).toHaveText(title);
  }
  const done = list.getByRole("button", { name: "Done 3" });
  await done.click();
  await expect(sort).toHaveValue("newest");
  await sort.selectOption("oldest");
  await expect(list.locator(".actions-completed").first()).toContainText(longTitle);
  await list.getByRole("button", { name: "To do 4" }).click();
  await expect(sort).toHaveValue("kind");
  await done.click();
  await expect(sort).toHaveValue("oldest");
  await expect(list.getByText(longTitle)).toBeVisible();
  expect(await list.locator(".actions-scroll").evaluate((el) => el.scrollWidth <= el.clientWidth)).toBe(true);

  async function select(title: string) {
    await list.getByText(title, { exact: true }).click();
    await expect(page.getByRole("heading", { name: title, level: 3, exact: true })).toBeVisible();
    if (isMobile) await page.getByRole("button", { name: "Back to actions" }).click();
  }
  await select(longTitle);
  await list.getByRole("button", { name: "To do 4" }).click();
  await select("Library book due Monday");
  await select("3 newsletters, 2 receipts");
});

test("loads, refreshes, scans progressively and retries a failed check", async ({ page }) => {
  const data = inbox();
  const pending = data.pending;
  data.pending = [];
  data.completed = [];
  let release!: () => void;
  const gate = new Promise<void>((resolve) => { release = resolve; });
  const list = await openList(page, data, "dark", gate);
  const refresh = page.getByRole("button", { name: "Refresh actions" });
  await expect(list.getByText("Loading actions…")).toBeVisible();
  await expect(refresh).toBeDisabled();
  release();
  await expect(list.getByText("You’re all caught up")).toBeVisible();
  data.pending = pending;
  data.scan = { status: "running", found_count: 4 };
  await refresh.click();
  await expect(list.getByText("Finding things that need you…")).toBeVisible();
  await expect(refresh).toBeDisabled();
  await expect(list.getByText("Share the project report draft")).toBeVisible();
  data.scan = { status: "error", found_count: 4, last_error: rawError };
  await expect(list.getByRole("alert")).toContainText("Couldn't check your mail just now.");
  await expect(page.locator("body")).not.toContainText(rawError);
  data.scan = { status: "idle", found_count: 4 };
  const retry = page.waitForRequest("**/actions/scan");
  await list.getByRole("button", { name: "Try again" }).click();
  expect((await retry).method()).toBe("POST");
  await expect(refresh).toBeEnabled();
  await expect(list.getByRole("alert")).toHaveCount(0);
});

test("failed replies keep exception details out of the pane", async ({ page }) => {
  const data = inbox();
  const reply = data.pending.find((entry) => entry.id === "interview")!;
  reply.exec_status = "failed";
  reply.exec_error = rawError;
  const list = await openList(page, data);
  await list.getByText(reply.title).click();
  await expect(page.getByRole("alert")).toContainText("Couldn't send your reply.");
  await expect(page.locator("body")).not.toContainText(rawError);
});

test("phone Clear all completes the digest without opening it", async ({ page, isMobile }) => {
  test.skip(!isMobile, "Phone shortcut");
  const data = inbox();
  const digest = data.pending.find((entry) => entry.id === "digest")!;
  await page.route("**/actions/digest", async (route) => {
    data.pending = data.pending.filter((entry) => entry.id !== digest.id);
    digest.status = "completed";
    digest.completion_reason = "read";
    digest.completed_at = ago(0);
    data.completed.unshift(digest);
    await route.fulfill({ json: digest });
  });
  const list = await openList(page, data);
  await expect(page.getByRole("button", { name: "Refresh actions" })).toBeEnabled();
  const update = page.waitForRequest("**/actions/digest");
  await list.getByRole("button", { name: "Clear all" }).click();
  const request = await update;
  expect(request.method()).toBe("PATCH");
  expect(request.postDataJSON()).toEqual({ status: "completed", completion_reason: "read" });
  await expect(list.getByRole("button", { name: "To do 3" })).toBeVisible();
  await expect(list.getByRole("button", { name: "Clear all" })).toHaveCount(0);
  await expect(list.locator(".actions-completed").filter({ hasText: digest.title })).toContainText("Read");
});
