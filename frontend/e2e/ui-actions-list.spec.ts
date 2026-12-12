import type { Page } from "@playwright/test";
import type { ActionItem, ActionListResponse } from "../src/types";
import { expect, test, USER_STATE } from "./fixtures";

test.use({ storageState: USER_STATE, reducedMotion: "reduce", timezoneId: "Asia/Kolkata" });

// Just after local midnight. The previous day's completion has the same UTC date.
const now = Date.parse("2026-12-12T00:30:00+05:30");
const ago = (minutes: number) => new Date(now - minutes * 60_000).toISOString();
const longTitle = "Review the final accessibility report for " + "Project".repeat(16);
const digestTitle = "3 newsletters, 2 receipts";
const rawScanError = "TimeoutError: mail service timed out on scan";
const rawSendError = "GmailError: internal send diagnostic";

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
      item("digest", digestTitle, 10, {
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
    const clear = list.getByRole("button", { name: "Clear all", exact: true });
    if (info.project.name === "desktop-1280") {
      await expect(clear).toHaveCount(0);
      const first = list.getByRole("button", { name: /Confirm Thursday/ });
      await first.click();
      await expect(first).toHaveAttribute("aria-current", "true");
      await page.mouse.move(0, 0);
    } else {
      await expect(clear).toBeVisible();
      for (const control of [...await list.locator("button:visible, select").all(), refresh]) {
        const box = await control.boundingBox();
        expect(Math.min(box!.width, box!.height)).toBeGreaterThanOrEqual(44);
      }
    }
    await page.evaluate(() => document.fonts.ready);
    await page.screenshot({ path: info.outputPath(`actions-list-${info.project.name}-${theme}.png`) });
    if (info.project.name === "mobile-360") {
      const digest = list.locator(".actions-digest");
      await expect(digest.getByText("Nothing to answer.")).toBeHidden();
      await digest.screenshot({ path: info.outputPath(`actions-digest-${info.project.name}-${theme}.png`) });
    }
  });

  test(`shows a safe scan notice and retries in ${theme}`, async ({ page }, info) => {
    const data = inbox();
    const pending = data.pending;
    data.pending = [];
    data.completed = [];
    let release!: () => void;
    const gate = new Promise<void>((resolve) => { release = resolve; });
    const list = await openList(page, data, theme, gate);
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
    data.scan = { status: "error", found_count: 4, last_error: rawScanError };
    const notice = list.getByRole("alert");
    await expect(notice.getByText("Couldn't check your mail just now.", { exact: true })).toBeVisible();
    await expect(page.locator("body")).not.toContainText(rawScanError);
    await expect(refresh).toBeEnabled();
    await page.mouse.move(0, 0);
    await page.evaluate(() => document.fonts.ready);
    await page.screenshot({ path: info.outputPath(`actions-scan-error-${info.project.name}-${theme}.png`) });

    data.scan = { status: "idle", found_count: 4 };
    const retry = page.waitForRequest("**/actions/scan");
    await notice.getByRole("button", { name: "Try again" }).click();
    expect((await retry).method()).toBe("POST");
    await expect(refresh).toBeEnabled();
    await expect(notice).toHaveCount(0);
  });

  test(`shows a safe send failure notice in ${theme}`, async ({ page }, info) => {
    const data = inbox();
    const reply = data.pending.find((action) => action.id === "interview")!;
    reply.exec_status = "failed";
    reply.exec_error = rawSendError;
    const list = await openList(page, data, theme);
    await list.getByRole("button", { name: /Confirm Thursday/ }).click();
    const notice = page.getByRole("alert").filter({ hasText: "Couldn't send your reply." });
    await expect(notice).toBeInViewport({ ratio: 1 });
    await expect(page.locator("body")).not.toContainText(rawSendError);
    await expect(page.getByRole("button", { name: "Send reply" })).toBeEnabled();
    await expect(notice.getByRole("button", { name: "Try again" })).toBeEnabled();
    await page.mouse.move(0, 0);
    await page.evaluate(() => document.fonts.ready);
    await page.screenshot({ path: info.outputPath(`actions-send-error-${info.project.name}-${theme}.png`) });
  });
}

test("sorts each view independently and opens pending, recent and older actions", async ({ page, isMobile }) => {
  const list = await openList(page, inbox());
  const sort = list.getByRole("combobox", { name: "Sort" });
  const titles = list.locator(".actions-title");
  for (const [value, title] of [
    ["urgency", "Confirm Thursday interview time"], ["newest", digestTitle],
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
    await expect(page.getByRole("heading", { name: title, level: 2, exact: true })).toBeVisible();
    if (isMobile) await page.getByRole("button", { name: "Back to actions" }).click();
  }
  await select(longTitle);
  await list.getByRole("button", { name: "To do 4" }).click();
  await select("Library book due Monday");
  await select(digestTitle);
});

test("clears the phone digest without opening its detail", async ({ page, isMobile }) => {
  test.skip(!isMobile, "The list shortcut is available on phones.");
  const data = inbox();
  const digest = data.pending.find((action) => action.id === "digest")!;
  await page.route("**/actions/digest", async (route) => {
    const completed: ActionItem = { ...digest, status: "completed", completion_reason: "read", completed_at: ago(0) };
    data.pending = data.pending.filter((action) => action.id !== digest.id);
    data.completed.unshift(completed);
    await route.fulfill({ json: completed });
  });
  const list = await openList(page, data);
  const update = page.waitForRequest("**/actions/digest");
  const clear = list.getByRole("button", { name: "Clear all", exact: true });
  await clear.tap();
  const request = await update;
  expect(request.method()).toBe("PATCH");
  expect(request.postDataJSON()).toEqual({ status: "completed", completion_reason: "read" });
  await expect(list.getByRole("button", { name: "To do 3" })).toBeVisible();
  await expect(list.getByRole("button", { name: `${digestTitle} Read` })).toBeVisible();
  await expect(clear).toHaveCount(0);
});
