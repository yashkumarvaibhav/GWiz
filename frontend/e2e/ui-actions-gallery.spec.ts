import type { Locator, Page, TestInfo } from "@playwright/test";

import type { ActionItem, ActionListResponse } from "../src/types";
import { USER_STATE, expect, test } from "./fixtures";

type ThemeMode = "dark" | "light";

type ViewportSpec = {
  name: "1440" | "1280" | "1024" | "768" | "390" | "360";
  width: number;
  height: number;
  isPhone: boolean;
};

const VIEWPORTS: ViewportSpec[] = [
  { name: "1440", width: 1440, height: 900, isPhone: false },
  { name: "1280", width: 1280, height: 800, isPhone: false },
  { name: "1024", width: 1024, height: 768, isPhone: false },
  { name: "768", width: 768, height: 1024, isPhone: false },
  { name: "390", width: 390, height: 844, isPhone: true },
  { name: "360", width: 360, height: 780, isPhone: true },
];

const now = Date.parse("2026-12-12T18:50:00+05:30");
const ago = (minutes: number) => new Date(now - minutes * 60_000).toISOString();

function item(id: string, title: string, minutes: number, fields: Partial<ActionItem>): ActionItem {
  return {
    id,
    title,
    source: "gmail",
    source_key: `thread-${id}`,
    thread_id: `thread-${id}`,
    kind: "reply_needed",
    status: "pending",
    chat: [],
    exec_status: "idle",
    created_at: ago(minutes),
    updated_at: ago(minutes),
    source_last_ts: String(now - minutes * 60_000),
    ...fields,
  };
}

const interviewDraft = {
  to: ["priya.raman@example.com"],
  cc: [],
  bcc: [],
  subject: "Re: Interview slot for Thursday",
  body: "Hi Priya,\n\n3 pm on Thursday works for me. Thank you for moving it.\n\nBest,\nYash",
  in_reply_to: "<anchor@example.com>",
  references: "<first@example.com> <anchor@example.com>",
};

function buildGalleryData(): ActionListResponse {
  return {
    pending: [
      item("interview", "Confirm Thursday interview time", 120, {
        urgency: "high",
        context: {
          sender: "Priya Raman",
          subject: "Interview slot for Thursday",
          snippet: "The panel had a clash on Thursday morning. Could you do 3 pm instead of 11?",
        },
        summary: "Priya asks to move Thursday’s interview from 11 am to 3 pm. Same Meet link, about 45 minutes. You are free from 2 to 5 pm.",
        draft: interviewDraft,
      }),
      item("adobe", "Register for the Adobe talk", 240, {
        kind: "action_needed",
        urgency: "high",
        context: {
          sender: "Placement Cell",
          subject: "Pre-placement talk: Adobe",
          suggested_steps: "Submit the Google Form before Sunday night.",
        },
        summary: "The form closes on Sunday night.",
      }),
      item("report", "Share the project report draft", 420, {
        urgency: "normal",
        context: {
          sender: "Prof. Mehta",
          subject: "Project report due Friday",
        },
        summary: "Prof. Mehta wants it in the course folder before Friday.",
        draft: {
          to: ["mehta@example.com"],
          cc: [],
          bcc: [],
          subject: "Re: Project report due Friday",
          body: "Hi Prof. Mehta,\n\nSharing the draft in the course folder today.\n\nBest,\nYash",
        },
      }),
      item("digest", "3 newsletters and 2 receipts", 15, {
        kind: "bulk_digest",
        urgency: "low",
        summary: "Nothing to answer. Clear them in one go.",
      }),
    ],
    completed: [
      item("notes", "Thank Aarav for the mock notes", 180, {
        status: "completed",
        completion_reason: "sent",
        exec_status: "sent",
        completed_at: ago(20),
        context: { sender: "Aarav Shah", subject: "Notes from the DSA mock" },
      }),
      item("library", "Library book due Monday", 300, {
        kind: "announcement",
        status: "completed",
        completion_reason: "read",
        completed_at: ago(45),
        context: { sender: "Library" },
      }),
    ],
    scan: { status: "idle", found_count: 4, finished_at: ago(2) },
  };
}

async function computeContrast(locator: Locator): Promise<number> {
  return locator.evaluate((el) => {
    const parseColor = (raw: string): [number, number, number, number] => {
      const m = raw.match(/rgba?\(([^)]+)\)/);
      if (!m) return [0, 0, 0, 1];
      const p = m[1].split(",").map((x) => Number.parseFloat(x.trim()));
      return [p[0] ?? 0, p[1] ?? 0, p[2] ?? 0, p[3] ?? 1];
    };
    const blend = (top: [number, number, number, number], bot: [number, number, number]): [number, number, number] => {
      const a = top[3];
      return [a * top[0] + (1 - a) * bot[0], a * top[1] + (1 - a) * bot[1], a * top[2] + (1 - a) * bot[2]];
    };
    const stack: Array<[number, number, number, number]> = [];
    let cur: Element | null = el;
    while (cur) {
      const bg = parseColor(getComputedStyle(cur).backgroundColor);
      if (bg[3] > 0) {
        stack.unshift(bg);
        if (bg[3] >= 0.999) break;
      }
      cur = cur.parentElement;
    }
    let bg: [number, number, number] = [255, 255, 255];
    for (const layer of stack) bg = blend(layer, bg);
    const fg = parseColor(getComputedStyle(el).color);
    const srgb = (c: number) => {
      const v = c / 255;
      return v <= 0.03928 ? v / 12.92 : Math.pow((v + 0.055) / 1.055, 2.4);
    };
    const lum = ([r, g, b]: [number, number, number]) => 0.2126 * srgb(r) + 0.7152 * srgb(g) + 0.0722 * srgb(b);
    const l1 = lum([fg[0], fg[1], fg[2]]);
    const l2 = lum(bg);
    return (Math.max(l1, l2) + 0.05) / (Math.min(l1, l2) + 0.05);
  });
}

async function saveShot(page: Page, info: TestInfo, name: string) {
  await page.evaluate(() => document.fonts.ready);
  await page.mouse.move(0, 0);
  await page.screenshot({
    path: info.outputPath(`ui-actions-${name}.png`),
    fullPage: false,
    animations: "disabled",
  });
}

async function setupGallery(page: Page, theme: ThemeMode, vp: ViewportSpec) {
  let state = buildGalleryData();
  let holdExecute: (() => void) | null = null;
  let executeOutcome: "sent" | "failed" | "unknown" = "sent";

  await page.clock.setFixedTime(now);
  await page.addInitScript((mode: ThemeMode) => {
    window.localStorage.setItem("gwiz.theme", mode);
  }, theme);
  await page.setViewportSize({ width: vp.width, height: vp.height });

  await page.route("**/auth/me", async (route) => {
    const res = await route.fetch();
    if (!res.ok()) {
      await route.fulfill({ response: res });
      return;
    }
    const payload = await res.json();
    await route.fulfill({
      json: {
        ...payload,
        user: { ...payload.user, email: "yash@example.com", name: "Yash Vaibhav", picture_url: null },
        scopes: payload.recommended_scopes ?? payload.scopes ?? [],
      },
    });
  });

  await page.route("**/actions**", async (route) => {
    const req = route.request();
    const path = new URL(req.url()).pathname;

    if (path === "/actions" && req.method() === "GET") {
      await route.fulfill({ json: state });
      return;
    }
    if ((path === "/actions/scan" && req.method() === "POST") || (path === "/actions/scan/status" && req.method() === "GET")) {
      await route.fulfill({ json: state.scan });
      return;
    }

    const execMatch = path.match(/^\/actions\/([^/]+)\/execute$/);
    if (execMatch && req.method() === "POST") {
      const id = execMatch[1];
      if (holdExecute) {
        await new Promise<void>((resolve) => {
          const check = () => {
            if (!holdExecute) resolve();
            else setTimeout(check, 20);
          };
          check();
        });
      }
      const existing = state.pending.find((entry) => entry.id === id);
      if (!existing) {
        await route.fulfill({ status: 404, json: { detail: "not found" } });
        return;
      }
      if (executeOutcome === "failed") {
        const failed: ActionItem = { ...existing, exec_status: "failed", exec_error: "Raw diagnostic" };
        state.pending = state.pending.map((entry) => (entry.id === id ? failed : entry));
        await route.fulfill({ status: 400, json: { detail: "Raw diagnostic" } });
        return;
      }
      if (executeOutcome === "unknown") {
        const unknown: ActionItem = { ...existing, exec_status: "unknown", exec_error: "Raw 502 diagnostic" };
        state.pending = state.pending.map((entry) => (entry.id === id ? unknown : entry));
        await route.fulfill({ status: 502, json: { detail: "ambiguous" } });
        return;
      }
      const sent: ActionItem = {
        ...existing,
        exec_status: "sent",
        status: "completed",
        completion_reason: "sent",
        completed_at: ago(0),
      };
      state.pending = state.pending.filter((entry) => entry.id !== id);
      state.completed = [sent, ...state.completed];
      await route.fulfill({ json: { item: sent, sent_message_id: "fake-sent", already_executed: false } });
      return;
    }

    const itemMatch = path.match(/^\/actions\/([^/]+)$/);
    if (itemMatch && req.method() === "PATCH") {
      const id = itemMatch[1];
      const patch = req.postDataJSON() as Partial<ActionItem>;
      const existing = [...state.pending, ...state.completed].find((entry) => entry.id === id);
      if (!existing) {
        await route.fulfill({ status: 404, json: { detail: "not found" } });
        return;
      }
      const updated: ActionItem = { ...existing, ...patch };
      state.pending = state.pending.map((entry) => (entry.id === id ? updated : entry));
      await route.fulfill({ json: updated });
      return;
    }

    await route.fallback();
  });

  await page.goto("/");
  await expect(page.locator("html")).toHaveAttribute("data-theme", theme);
  await page.getByRole("button", { name: /^Actions(,|$)/ }).click();
  await expect(page.getByRole("region", { name: "Actions list" })).toBeVisible();

  return {
    getState: () => state,
    setState: (next: ActionListResponse) => { state = next; },
    holdNextExecute: () => { holdExecute = () => {}; },
    releaseExecute: () => { holdExecute = null; },
    setExecuteOutcome: (outcome: "sent" | "failed" | "unknown") => { executeOutcome = outcome; },
  };
}

test.describe("UI actions gallery", () => {
  test.use({ storageState: USER_STATE, reducedMotion: "reduce", timezoneId: "Asia/Kolkata" });

  test.beforeEach(async ({ page }, info) => {
    test.skip(info.project.name !== "desktop-1280", "Gallery screenshots run across explicit viewports.");
    page.on("request", (request) => {
      expect(request.url()).not.toContain("fonts.googleapis.com");
      expect(request.url()).not.toContain("fonts.gstatic.com");
    });
  });

  for (const theme of ["dark", "light"] as const) {
    for (const vp of VIEWPORTS.filter((v) => !v.isPhone)) {
      test(`captures ${vp.name} Actions states in ${theme}`, async ({ page }, info) => {
        const env = await setupGallery(page, theme, vp);
        const list = page.getByRole("region", { name: "Actions list" });
        const detail = page.getByRole("region", { name: "Action detail" });

        // 1. List + detail
        await list.getByRole("button", { name: /Confirm Thursday interview time/ }).click();
        await expect(detail.getByRole("heading", { name: "Confirm Thursday interview time", level: 2 })).toBeVisible();
        await expect(detail.getByRole("button", { name: "Ask in chat" })).toBeVisible();
        await expect(detail.getByRole("button", { name: "Send reply" })).toBeVisible();
        expect(await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth)).toBe(true);
        if (theme === "light") {
          expect(await computeContrast(list.locator("h1"))).toBeGreaterThanOrEqual(4.5);
          expect(await computeContrast(list.locator('[data-urgency="high"] .actions-priority').first())).toBeGreaterThanOrEqual(4.5);
        }
        await saveShot(page, info, `${vp.name}-list-detail-${theme}`);

        // 2. Sending state
        env.holdNextExecute();
        await detail.getByRole("button", { name: "Send reply" }).click();
        await expect(detail.getByRole("button", { name: "Sending…" })).toBeDisabled();
        await expect(detail.getByText("Sending reply…")).toBeVisible();
        await saveShot(page, info, `${vp.name}-sending-${theme}`);

        // 3. Sent state (with View in Gmail)
        env.releaseExecute();
        await expect(detail.getByText("Sent to Priya")).toBeVisible();
        await expect(detail.getByRole("link", { name: "View in Gmail" })).toBeVisible();
        await saveShot(page, info, `${vp.name}-sent-${theme}`);

        // 4. Send failed state ("Couldn't send your reply." + retry)
        await list.getByRole("button", { name: /Share the project report draft/ }).click();
        env.setExecuteOutcome("failed");
        await detail.getByRole("button", { name: "Send reply" }).click();
        await expect(detail.getByRole("alert")).toContainText("Couldn't send your reply.");
        await expect(detail.getByRole("button", { name: "Try again" })).toBeVisible();
        await saveShot(page, info, `${vp.name}-send-failed-${theme}`);

        // 5. Unsure state ("Not sure it was sent. Check Sent before retrying.")
        env.setExecuteOutcome("unknown");
        await detail.getByRole("button", { name: "Try again" }).click();
        await expect(detail.getByRole("status")).toContainText("Not sure it was sent. Check Sent before retrying.");
        await expect(detail.getByRole("button", { name: "Send reply" })).toBeDisabled();
        await saveShot(page, info, `${vp.name}-unsure-${theme}`);

        // 6. Done tab
        await list.getByRole("button", { name: /^Done / }).click();
        await expect(list.locator(".actions-completed").first()).toBeVisible();
        await list.locator(".actions-completed").first().click();
        await expect(detail.getByRole("button", { name: "Reopen" })).toBeVisible();
        await saveShot(page, info, `${vp.name}-done-${theme}`);

        // 7. Scanning state
        await list.getByRole("button", { name: /^To do / }).click();
        await list.getByRole("button", { name: /Register for the Adobe talk/ }).click();
        env.setState({
          ...env.getState(),
          scan: { status: "running", found_count: 3 },
        });
        await page.getByRole("button", { name: "Refresh actions" }).click();
        await expect(list.getByText("Finding things that need you…")).toBeVisible();
        await saveShot(page, info, `${vp.name}-scanning-${theme}`);

        // 8. Scan error state
        env.setState({
          ...env.getState(),
          scan: { status: "error", found_count: 3, last_error: "Raw timeout" },
        });
        await expect(list.getByRole("alert")).toContainText("Couldn't check your mail just now.");
        await expect(page.locator("body")).not.toContainText("Raw timeout");
        await saveShot(page, info, `${vp.name}-scan-error-${theme}`);

        // 9. Empty state ("You're all caught up")
        env.setState({
          pending: [],
          completed: [],
          scan: { status: "idle", found_count: 0, finished_at: ago(0) },
        });
        await list.getByRole("button", { name: "Try again" }).click();
        await expect(list.getByText("You’re all caught up")).toBeVisible();
        await saveShot(page, info, `${vp.name}-empty-${theme}`);
      });
    }

    for (const vp of VIEWPORTS.filter((v) => v.isPhone)) {
      test(`captures ${vp.name} phone Actions states in ${theme}`, async ({ page }, info) => {
        const env = await setupGallery(page, theme, vp);
        const list = page.getByRole("region", { name: "Actions list" });
        const tabBar = page.getByRole("navigation", { name: "Main" });

        // 1. Phone list (with bottom tab bar + digest card)
        await expect(tabBar).toBeVisible();
        await expect(list.getByRole("button", { name: "Clear all", exact: true })).toBeVisible();
        expect(await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth)).toBe(true);
        await saveShot(page, info, `${vp.name}-phone-list-${theme}`);

        // 2. Phone digest card close-up
        await list.locator(".actions-digest").screenshot({
          path: info.outputPath(`ui-actions-${vp.name}-phone-digest-${theme}.png`),
          animations: "disabled",
        });

        // 3. Phone Done tab
        await list.getByRole("button", { name: /^Done / }).click();
        await expect(list.locator(".actions-completed").first()).toBeVisible();
        await saveShot(page, info, `${vp.name}-phone-done-${theme}`);

        // 4. Phone detail (full screen without tab bar)
        await list.getByRole("button", { name: /^To do / }).click();
        await list.getByRole("button", { name: /Confirm Thursday interview time/ }).click();
        const detail = page.getByRole("region", { name: "Action detail" });
        await expect(detail).toBeVisible();
        await expect(tabBar).toHaveCount(0);
        await expect(detail.getByRole("button", { name: "Mark done" })).toBeVisible();
        await expect(detail.getByRole("button", { name: "Send reply" })).toBeVisible();
        expect(await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth)).toBe(true);
        await saveShot(page, info, `${vp.name}-phone-detail-${theme}`);

        // 5. Phone detail with editor focused (keyboard-up height simulation)
        const replyBody = detail.getByLabel("Reply body");
        await replyBody.focus();
        await expect(replyBody).toBeFocused();
        await page.setViewportSize({ width: vp.width, height: 500 });
        await expect(replyBody).toBeInViewport({ ratio: 0.5 });
        await expect(detail.getByRole("button", { name: "Send reply" })).toBeInViewport({ ratio: 1 });
        await saveShot(page, info, `${vp.name}-phone-detail-editor-${theme}`);
        await page.setViewportSize({ width: vp.width, height: vp.height });

        // 6. Phone sending, sent, failed, unsure
        env.holdNextExecute();
        await detail.getByRole("button", { name: "Send reply" }).click();
        await expect(detail.getByText("Sending reply…")).toBeVisible();
        await saveShot(page, info, `${vp.name}-phone-sending-${theme}`);

        env.releaseExecute();
        await expect(detail.getByText("Sent to Priya")).toBeVisible();
        await expect(detail.getByRole("link", { name: "View in Gmail" })).toBeVisible();
        await saveShot(page, info, `${vp.name}-phone-sent-${theme}`);

        await detail.getByRole("button", { name: "Back to actions" }).click();
        await list.getByRole("button", { name: /Share the project report draft/ }).click();
        env.setExecuteOutcome("failed");
        await detail.getByRole("button", { name: "Send reply" }).click();
        await expect(detail.getByRole("alert")).toContainText("Couldn't send your reply.");
        await saveShot(page, info, `${vp.name}-phone-send-failed-${theme}`);

        env.setExecuteOutcome("unknown");
        await detail.getByRole("button", { name: "Try again" }).click();
        await expect(detail.getByRole("status")).toContainText("Not sure it was sent. Check Sent before retrying.");
        await saveShot(page, info, `${vp.name}-phone-unsure-${theme}`);

        // 7. Phone scanning, scan error, empty
        await detail.getByRole("button", { name: "Back to actions" }).click();
        env.setState({
          ...env.getState(),
          scan: { status: "running", found_count: 3 },
        });
        await page.getByRole("button", { name: "Refresh actions" }).click();
        await expect(list.getByText("Finding things that need you…")).toBeVisible();
        await saveShot(page, info, `${vp.name}-phone-scanning-${theme}`);

        env.setState({
          ...env.getState(),
          scan: { status: "error", found_count: 3, last_error: "Raw timeout" },
        });
        await expect(list.getByRole("alert")).toContainText("Couldn't check your mail just now.");
        await saveShot(page, info, `${vp.name}-phone-scan-error-${theme}`);

        env.setState({
          pending: [],
          completed: [],
          scan: { status: "idle", found_count: 0, finished_at: ago(0) },
        });
        await list.getByRole("button", { name: "Try again" }).click();
        await expect(list.getByText("You’re all caught up")).toBeVisible();
        await saveShot(page, info, `${vp.name}-phone-empty-${theme}`);
      });
    }
  }
});
