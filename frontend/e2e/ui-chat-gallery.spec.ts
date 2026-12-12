import type { Locator, Page, TestInfo } from "@playwright/test";

import { USER_STATE, expect, test } from "./fixtures";

type ThemeMode = "dark" | "light";

type ViewportSpec = {
  name: "1440" | "1280" | "390" | "360";
  width: number;
  height: number;
  isPhone: boolean;
  collapseSidebar: boolean;
};

const VIEWPORTS: ViewportSpec[] = [
  { name: "1440", width: 1440, height: 900, isPhone: false, collapseSidebar: false },
  { name: "1280", width: 1280, height: 800, isPhone: false, collapseSidebar: true },
  { name: "390", width: 390, height: 844, isPhone: true, collapseSidebar: false },
  { name: "360", width: 360, height: 780, isPhone: true, collapseSidebar: false },
];

type Deferred = {
  promise: Promise<void>;
  resolve: () => void;
};

function createDeferred(): Deferred {
  let resolve!: () => void;
  const promise = new Promise<void>((res) => {
    resolve = res;
  });
  return { promise, resolve };
}

type ChatGalleryController = {
  actionCount: number;
  omitGmailScope: boolean;
  triggerReconnect409: boolean;
  holdSessionGet: Deferred | null;
  holdMessagePost: Deferred | null;
  failNextMessageBusy: boolean;
};

function buildCalendarEventsRelative(rangeStartIso: string | null) {
  const anchor = rangeStartIso ? new Date(rangeStartIso) : new Date();
  if (Number.isNaN(anchor.getTime())) {
    anchor.setTime(Date.now());
  }
  const isoAt = (dayOffset: number, hour: number, minute: number) => {
    const dt = new Date(anchor);
    dt.setDate(dt.getDate() + dayOffset);
    dt.setHours(hour, minute, 0, 0);
    return dt.toISOString();
  };

  return {
    calendars: [
      {
        id: "primary",
        summary: "Personal",
        primary: true,
        access_role: "owner",
        selected: true,
        background_color: "#ff7438",
      },
      {
        id: "courses",
        summary: "Sem 6 Courses",
        primary: false,
        access_role: "reader",
        selected: true,
        background_color: "#7986cb",
      },
    ],
    events: [
      {
        id: "cal-dsa",
        calendar_id: "courses",
        title: "DSA class",
        description: "Algorithms lecture in LHC 102",
        start: isoAt(3, 10, 0),
        end: isoAt(3, 11, 0),
        is_all_day: false,
        location: "LHC 102",
        hangout_link: null,
        conference_label: null,
        attendee_count: 1,
        status: "confirmed",
        event_type: "default",
        recurrence: [],
        attendees: [],
        organizer: { email: "courses@example.com", name: "CS Department", organizer: true, self: false },
      },
      {
        id: "cal-review",
        calendar_id: "primary",
        title: "Q2 Planning Review",
        description: "Review roadmap milestones with Priya and Alex",
        start: isoAt(4, 14, 0),
        end: isoAt(4, 15, 0),
        is_all_day: false,
        location: "Room 301",
        hangout_link: null,
        conference_label: null,
        attendee_count: 2,
        status: "confirmed",
        event_type: "default",
        recurrence: [],
        attendees: [],
        organizer: { email: "yash@example.com", name: "Yash Vaibhav", organizer: true, self: true },
      },
    ],
  };
}

async function computeWcagRatioInPage(
  locator: Locator,
  mode: "text-over-bg" | "outline-over-adjacent",
): Promise<{ ratio: number; fg: string; bg: string; outlineWidth?: string; outlineOffset?: string }> {
  return locator.evaluate((el, checkMode) => {
    const parseColor = (raw: string): [number, number, number, number] => {
      const match = raw.match(/rgba?\(([^)]+)\)/);
      if (!match) {
        return [0, 0, 0, 1];
      }
      const parts = match[1].split(",").map((part) => Number.parseFloat(part.trim()));
      return [parts[0] ?? 0, parts[1] ?? 0, parts[2] ?? 0, parts[3] ?? 1];
    };

    const blend = (
      top: [number, number, number, number],
      bottom: [number, number, number],
    ): [number, number, number] => {
      const a = top[3];
      return [
        a * top[0] + (1 - a) * bottom[0],
        a * top[1] + (1 - a) * bottom[1],
        a * top[2] + (1 - a) * bottom[2],
      ];
    };

    const getEffectiveBg = (node: Element | null): [number, number, number] => {
      const stack: Array<[number, number, number, number]> = [];
      let cur: Element | null = node;
      while (cur) {
        const bg = parseColor(getComputedStyle(cur).backgroundColor);
        if (bg[3] > 0) {
          stack.unshift(bg);
          if (bg[3] >= 0.999) {
            break;
          }
        }
        cur = cur.parentElement;
      }
      let result: [number, number, number] = [255, 255, 255];
      for (const layer of stack) {
        result = blend(layer, result);
      }
      return result;
    };

    const srgb = (c: number) => {
      const v = c / 255;
      return v <= 0.03928 ? v / 12.92 : Math.pow((v + 0.055) / 1.055, 2.4);
    };
    const luminance = ([r, g, b]: [number, number, number]) =>
      0.2126 * srgb(r) + 0.7152 * srgb(g) + 0.0722 * srgb(b);
    const ratio = (c1: [number, number, number], c2: [number, number, number]) => {
      const l1 = luminance(c1);
      const l2 = luminance(c2);
      const hi = Math.max(l1, l2);
      const lo = Math.min(l1, l2);
      return (hi + 0.05) / (lo + 0.05);
    };

    const style = getComputedStyle(el);
    if (checkMode === "text-over-bg") {
      const fg = parseColor(style.color);
      const bg = getEffectiveBg(el);
      return {
        ratio: ratio([fg[0], fg[1], fg[2]], bg),
        fg: style.color,
        bg: `rgb(${bg.map((n) => Math.round(n)).join(", ")})`,
      };
    }

    const outline = parseColor(style.outlineColor);
    const adjBg = getEffectiveBg(el.parentElement);
    return {
      ratio: ratio([outline[0], outline[1], outline[2]], adjBg),
      fg: style.outlineColor,
      bg: `rgb(${adjBg.map((n) => Math.round(n)).join(", ")})`,
      outlineWidth: style.outlineWidth,
      outlineOffset: style.outlineOffset,
    };
  }, mode);
}

async function installChatGalleryFixtures(page: Page, ctrl: ChatGalleryController): Promise<void> {
  const now = Date.now();
  const iso = (offsetMs: number) => new Date(now + offsetMs).toISOString();
  const tsNow = iso(0);

  const sessions = [
    { id: "sess-chat-empty", title: "New conversation", created_at: iso(-5 * 60_000), updated_at: iso(-5 * 60_000) },
    { id: "sess-chat-active", title: "Reply to Priya about Thursday", created_at: iso(-20 * 60_000), updated_at: iso(-10 * 60_000) },
    { id: "sess-chat-email", title: "Email draft for Priya", created_at: iso(-30 * 60_000), updated_at: iso(-25 * 60_000) },
    { id: "sess-chat-calendar", title: "Add design review to calendar", created_at: iso(-50 * 60_000), updated_at: iso(-45 * 60_000) },
    { id: "sess-chat-clarify", title: "Hold a slot for mentor sync", created_at: iso(-70 * 60_000), updated_at: iso(-65 * 60_000) },
    { id: "sess-chat-results", title: "Send weekly update & check status", created_at: iso(-90 * 60_000), updated_at: iso(-80 * 60_000) },
  ];

  const emailPendingConfirmation = {
    id: "conf-gal-email",
    session_id: "sess-chat-email",
    argv: ["gws", "gmail", "send"],
    risk_class: "write",
    status: "pending",
    created_at: tsNow,
    preview: {
      kind: "gmail.send",
      mode: "reply",
      summary: "Send reply to Priya Patel",
      to: ["priya@example.com"],
      subject: "Re: Thursday at 3?",
      body: "Hi Priya,\n\nThursday at 3 pm works great on my end. Looking forward to syncing on the launch checklist.\n\nBest,\nYash",
      thread_id: "thr-priya",
      editable_fields: ["to", "subject", "body"],
    },
  };

  const calendarPendingConfirmation = {
    id: "conf-gal-cal",
    session_id: "sess-chat-calendar",
    argv: ["gws", "calendar", "events", "insert"],
    risk_class: "write",
    status: "pending",
    created_at: tsNow,
    preview: {
      kind: "calendar.event_invite",
      summary: "Add Q2 Design Walkthrough",
      title: "Q2 Design Walkthrough",
      subject: "Q2 Design Walkthrough",
      to: ["priya@example.com", "alex@example.com"],
      start: "2026-04-16T15:00:00Z",
      end: "2026-04-16T16:00:00Z",
      when_label: "Thu, Apr 16 · 3:00 – 4:00 PM",
      location: "Design Studio B",
      calendar_id: "primary",
      availability_checked: true,
      editable_fields: ["to", "subject", "body"],
    },
  };

  await page.route("**/auth/me", async (route) => {
    const response = await route.fetch();
    if (!response.ok()) {
      await route.fulfill({ response });
      return;
    }
    const payload = await response.json();
    const recommended: string[] = payload.recommended_scopes ?? payload.scopes ?? [];
    const scopes = ctrl.omitGmailScope
      ? recommended.filter((scope) => !scope.includes("gmail.modify"))
      : recommended;
    await route.fulfill({
      status: 200,
      contentType: "application/json",
      body: JSON.stringify({
        ...payload,
        user: {
          ...payload.user,
          email: "yash@example.com",
          name: "Yash Vaibhav",
          picture_url: null,
        },
        scopes,
      }),
    });
  });

  await page.route("**/actions", async (route) => {
    if (route.request().method() !== "GET") {
      await route.continue();
      return;
    }
    const pending = Array.from({ length: ctrl.actionCount }, (_, idx) => ({
      id: `gal-act-${idx + 1}`,
      source: "gmail",
      source_key: `thr-${idx + 1}`,
      kind: "reply_needed",
      status: "pending",
      title: `Action ${idx + 1}`,
      summary: "Follow-up from inbox",
      urgency: idx === 0 ? "high" : "normal",
      chat: [],
      exec_status: "idle",
      created_at: tsNow,
      updated_at: tsNow,
    }));
    await route.fulfill({
      json: {
        pending,
        completed: [],
        scan: { status: "idle", found_count: pending.length },
      },
    });
  });

  await page.route("**/panels/gmail/threads**", async (route) => {
    if (ctrl.triggerReconnect409) {
      await route.fulfill({
        status: 409,
        contentType: "application/json",
        body: JSON.stringify({
          code: "workspace_reconnect_required",
          detail: "Google Workspace reconnect required.",
        }),
      });
      return;
    }
    await route.continue();
  });

  await page.route("**/panels/calendar/**", async (route) => {
    const request = route.request();
    const url = new URL(request.url());
    if (request.method() === "GET" && url.pathname === "/panels/calendar/calendars") {
      const { calendars } = buildCalendarEventsRelative(null);
      await route.fulfill({ json: { calendars } });
      return;
    }
    if (request.method() === "GET" && url.pathname === "/panels/calendar/events") {
      const calendarId = url.searchParams.get("calendar_id") ?? "primary";
      const rangeStart = url.searchParams.get("start");
      const { events } = buildCalendarEventsRelative(rangeStart);
      await route.fulfill({
        json: {
          calendar_id: calendarId,
          range_start: rangeStart ?? tsNow,
          range_end: url.searchParams.get("end") ?? tsNow,
          events: events.filter((ev) => ev.calendar_id === calendarId),
          next_page_token: null,
        },
      });
      return;
    }
    const detailMatch = url.pathname.match(/^\/panels\/calendar\/events\/([^/]+)$/);
    if (request.method() === "GET" && detailMatch) {
      const { events } = buildCalendarEventsRelative(null);
      const item = events.find((ev) => ev.id === detailMatch[1]) ?? events[0];
      await route.fulfill({ json: item });
      return;
    }
    await route.continue();
  });

  await page.route("**/evaluation/nasa-tlx", async (route) => {
    if (route.request().method() === "POST") {
      await route.fulfill({ status: 201, json: { ok: true } });
      return;
    }
    await route.continue();
  });

  await page.route("**/confirmations/**", async (route) => {
    await route.fulfill({
      json: {
        session: sessions[1],
        assistant_message: {
          id: "msg-conf-done",
          role: "assistant",
          content: "Sent your message cleanly.",
          ts: tsNow,
        },
        tool_calls: [],
        confirmation: { ...emailPendingConfirmation, status: "approved" },
        pending_confirmation: null,
        additional_messages: [],
      },
    });
  });

  await page.route("**/sessions**", async (route) => {
    const request = route.request();
    const url = new URL(request.url());

    if (request.method() === "GET" && url.pathname === "/sessions") {
      await route.fulfill({ json: sessions });
      return;
    }

    if (request.method() === "GET" && url.pathname === "/sessions/sess-chat-empty") {
      if (ctrl.holdSessionGet) {
        await ctrl.holdSessionGet.promise;
      }
      await route.fulfill({
        json: {
          session: sessions[0],
          messages: [],
          tool_calls: [],
          pending_confirmation: null,
        },
      });
      return;
    }

    if (request.method() === "GET" && url.pathname === "/sessions/sess-chat-active") {
      await route.fulfill({
        json: {
          session: sessions[1],
          messages: [
            {
              id: "act-u-1",
              role: "user",
              content: "Am I free Thursday at 3 pm? If so, tell Priya it works.",
              ts: iso(-12 * 60_000),
            },
            {
              id: "act-a-1",
              role: "assistant",
              content:
                "You are **free Thursday from 2:00 to 4:00 PM**. I checked Priya’s thread and sent the reply confirming 3:00 PM.",
              ts: iso(-11 * 60_000),
            },
            {
              id: "act-a-receipt",
              role: "assistant",
              content:
                "**Sent email:**\n- **To:** priya@example.com\n- **Subject:** Re: Thursday at 3?\n- **Body:**\n  > Thursday at 3 pm works for me.",
              metadata_json: JSON.stringify({
                _action_receipt_for_confirmation: "conf-done-1",
                _action_receipt_decision: "approved",
              }),
              ts: iso(-11 * 60_000),
            },
          ],
          tool_calls: [
            {
              id: "tc-act-1",
              message_id: "act-a-1",
              tool: "gws",
              argv: ["gws", "calendar", "events", "list"],
              exit_code: 0,
              duration_ms: 88,
              ts: tsNow,
            },
            {
              id: "tc-act-2",
              message_id: "act-a-1",
              tool: "gws",
              argv: ["gws", "gmail", "threads", "get"],
              result_json: { subject: "Thursday at 3?" },
              exit_code: 0,
              duration_ms: 74,
              ts: tsNow,
            },
            {
              id: "tc-act-3",
              message_id: "act-a-1",
              tool: "gws",
              argv: ["gws", "gmail", "draft"],
              exit_code: 0,
              duration_ms: 50,
              ts: tsNow,
            },
          ],
          pending_confirmation: null,
        },
      });
      return;
    }

    if (request.method() === "GET" && url.pathname === "/sessions/sess-chat-email") {
      await route.fulfill({
        json: {
          session: sessions[2],
          messages: [
            {
              id: "em-u-1",
              role: "user",
              content: "Draft a warm reply to Priya saying Thursday at 3 works.",
              ts: iso(-26 * 60_000),
            },
            {
              id: "em-a-1",
              role: "assistant",
              content: "I drafted this reply to Priya for your review:",
              ts: iso(-25 * 60_000),
            },
          ],
          tool_calls: [
            {
              id: "tc-em-1",
              message_id: "em-a-1",
              tool: "gws",
              argv: ["gws", "gmail", "threads", "get"],
              result_json: { subject: "Thursday at 3?" },
              exit_code: 0,
              duration_ms: 68,
              ts: tsNow,
            },
          ],
          pending_confirmation: emailPendingConfirmation,
        },
      });
      return;
    }

    if (request.method() === "GET" && url.pathname === "/sessions/sess-chat-calendar") {
      await route.fulfill({
        json: {
          session: sessions[3],
          messages: [
            {
              id: "cal-u-1",
              role: "user",
              content: "Schedule a Q2 Design Walkthrough Thursday 3-4 pm with Priya and Alex.",
              ts: iso(-46 * 60_000),
            },
            {
              id: "cal-a-1",
              role: "assistant",
              content: "Your Thursday 3:00–4:00 PM slot is open. Please confirm the event details:",
              ts: iso(-45 * 60_000),
            },
          ],
          tool_calls: [
            {
              id: "tc-c-1",
              message_id: "cal-a-1",
              tool: "gws",
              argv: ["gws", "calendar", "freebusy", "query"],
              exit_code: 0,
              duration_ms: 91,
              ts: tsNow,
            },
          ],
          pending_confirmation: calendarPendingConfirmation,
        },
      });
      return;
    }

    if (request.method() === "GET" && url.pathname === "/sessions/sess-chat-clarify") {
      await route.fulfill({
        json: {
          session: sessions[4],
          messages: [
            {
              id: "cl-u-1",
              role: "user",
              content: "Move my mentor sync to later this week.",
              ts: iso(-66 * 60_000),
            },
            {
              id: "cl-a-1",
              role: "assistant",
              content: "I found two open slots on your calendar this week:",
              metadata_json: JSON.stringify({
                _planner_clarification: {
                  clarification_id: "clar-gal-1",
                  kind: "single_choice",
                  question: "Which open slot should I propose for the mentor sync?",
                  options: [
                    { id: "opt-1", label: "Thursday · 4:00 – 4:30 PM", description: "Right after Q2 Design Walkthrough" },
                    { id: "opt-2", label: "Friday · 11:00 – 11:30 AM", description: "Morning focus window is free" },
                  ],
                  free_text_allowed: true,
                },
              }),
              ts: iso(-65 * 60_000),
            },
          ],
          tool_calls: [
            {
              id: "tc-cl-1",
              message_id: "cl-a-1",
              tool: "gws",
              argv: ["gws", "calendar", "freebusy", "query"],
              exit_code: 0,
              duration_ms: 82,
              ts: tsNow,
            },
          ],
          pending_confirmation: null,
        },
      });
      return;
    }

    if (request.method() === "GET" && url.pathname === "/sessions/sess-chat-results") {
      await route.fulfill({
        json: {
          session: sessions[5],
          messages: [
            {
              id: "res-u-1",
              role: "user",
              content: "Confirm Thursday with Priya and send the team weekly update.",
              ts: iso(-82 * 60_000),
            },
            {
              id: "res-a-1",
              role: "assistant",
              content: "Reply to Priya was sent cleanly.",
              ts: iso(-81 * 60_000),
            },
            {
              id: "res-a-receipt",
              role: "assistant",
              content: [
                "**Sent email** *(edited from draft)*",
                "",
                "**You sent:**",
                "- **To:** priya@example.com",
                "- **Subject:** Re: Thursday at 3?",
                "- **Body:**\n  > Confirmed for 3:00 PM Thursday.",
                "",
                "**Originally suggested:**",
                "- **To:** priya@example.com",
                "- **Subject:** Re: Thursday sync",
                "- **Body:**\n  > Thursday at 3 pm works.",
              ].join("\n"),
              metadata_json: JSON.stringify({
                _action_receipt_for_confirmation: "conf-done-2",
                _action_receipt_decision: "edited_and_approved",
              }),
              ts: iso(-81 * 60_000),
            },
            {
              id: "res-a-unsure",
              role: "assistant",
              content: "Not sure it was sent. Upstream mail timed out before confirmation.",
              ts: iso(-80 * 60_000),
            },
          ],
          tool_calls: [
            {
              id: "tc-res-unsure",
              message_id: "res-a-unsure",
              tool: "gws",
              argv: ["gws", "gmail", "send"],
              exit_code: 1,
              duration_ms: 10020,
              ts: tsNow,
            },
          ],
          pending_confirmation: null,
        },
      });
      return;
    }

    if (request.method() === "POST" && url.pathname.endsWith("/messages")) {
      const payload = request.postDataJSON() as { text?: string; content?: string };
      const messageText = payload.text ?? payload.content ?? "";
      if (ctrl.holdMessagePost) {
        await ctrl.holdMessagePost.promise;
      }
      if (ctrl.failNextMessageBusy) {
        ctrl.failNextMessageBusy = false;
        try {
          await route.fulfill({
            status: 429,
            contentType: "application/json",
            body: JSON.stringify({
              code: "rate_limited",
              detail: "The model hit its rate limit.",
            }),
          });
        } catch {
          // Request may be aborted cleanly by Stop.
        }
        return;
      }
      try {
        await route.fulfill({
          json: {
            session: sessions[0],
            user_message: { id: `u-${Date.now()}`, role: "user", content: messageText, ts: tsNow },
            assistant_message: {
              id: `a-${Date.now()}`,
              role: "assistant",
              content: "Done — I checked your calendar and prepared a concise summary for your review.",
              ts: tsNow,
            },
            tool_calls: [
              {
                id: `tc-post-${Date.now()}`,
                message_id: `a-${Date.now()}`,
                tool: "gws",
                argv: ["gws", "calendar", "events", "list"],
                exit_code: 0,
                duration_ms: 105,
                ts: tsNow,
              },
            ],
            pending_confirmation: null,
          },
        });
      } catch {
        // Request may be aborted cleanly by Stop.
      }
      return;
    }

    await route.continue();
  });
}

async function openSessionByTitle(page: Page, vp: ViewportSpec, title: string): Promise<void> {
  if (vp.isPhone) {
    await page.getByRole("button", { name: "Open chats" }).click();
    const drawer = page.getByRole("complementary", { name: "Chats" });
    await expect(drawer).toBeVisible();
    await drawer.getByRole("button", { name: title }).first().click();
    return;
  }
  if (vp.collapseSidebar) {
    await page.getByRole("button", { name: "Expand sidebar" }).click();
    await page.getByRole("complementary").getByRole("button", { name: title }).first().click();
    await page.getByRole("button", { name: "Collapse sidebar" }).click();
    return;
  }
  await page.getByRole("complementary").getByRole("button", { name: title }).first().click();
}

async function assertSingleLine(locator: Locator, maxHeight: number): Promise<void> {
  const metrics = await locator.evaluate((el) => {
    const range = document.createRange();
    range.selectNodeContents(el);
    const lineTops = new Set(Array.from(range.getClientRects()).map((rect) => Math.round(rect.top)));
    const style = getComputedStyle(el);
    return {
      lineCount: lineTops.size,
      height: el.getBoundingClientRect().height,
      fontSize: style.fontSize,
      letterSpacing: style.letterSpacing,
    };
  });
  expect(metrics.lineCount).toBe(1);
  expect(metrics.height).toBeLessThanOrEqual(maxHeight);
}

async function assertCommonInvariants(page: Page, vp: ViewportSpec, theme: ThemeMode): Promise<void> {
  await expect(page.locator("#root .gw-shell")).toBeVisible();
  await expect(page.locator("html")).toHaveAttribute("data-theme", theme);
  await expect(page.getByText("DEMO MODE")).toHaveCount(0);
  await expect(page.getByText("Workspace CLI not detected", { exact: false })).toHaveCount(0);
  await expect(page.getByRole("button", { name: "Rate workload" })).toHaveCount(0);

  const overflow = await page.evaluate(() => document.documentElement.scrollWidth);
  expect(overflow).toBeLessThanOrEqual(vp.width);

  if (vp.isPhone) {
    const tabCount = await page.getByRole("navigation", { name: "Main" }).getByRole("button").count();
    expect(tabCount).toBe(3);
  }
}

async function saveChatShot(page: Page, testInfo: TestInfo, name: string): Promise<void> {
  await page.screenshot({
    path: testInfo.outputPath(`ui-chat-${name}.png`),
    fullPage: false,
    animations: "disabled",
  });
}

test.describe("UI chat gallery", () => {
  test.use({ storageState: USER_STATE, reducedMotion: "reduce" });

  test.beforeEach(async ({ page }, testInfo) => {
    test.skip(testInfo.project.name !== "desktop-1280", "Gallery screenshots run across explicit viewports.");
    page.on("request", (request) => {
      const url = request.url();
      expect(url).not.toContain("fonts.googleapis.com");
      expect(url).not.toContain("fonts.gstatic.com");
    });
  });

  for (const theme of ["dark", "light"] as const) {
    for (const vp of VIEWPORTS) {
      test(`captures ${vp.name} empty, loading, notices, working, active & workload inline in ${theme}`, async ({
        page,
      }, testInfo) => {
        const ctrl: ChatGalleryController = {
          actionCount: 3,
          omitGmailScope: false,
          triggerReconnect409: false,
          holdSessionGet: createDeferred(),
          holdMessagePost: null,
          failNextMessageBusy: false,
        };
        await installChatGalleryFixtures(page, ctrl);
        await page.addInitScript((mode: ThemeMode) => {
          window.localStorage.setItem("gwiz.theme", mode);
        }, theme);
        await page.setViewportSize({ width: vp.width, height: vp.height });

        // 1. Loading skeleton + Reconnect notice
        ctrl.triggerReconnect409 = true;
        await page.goto("/");
        await expect(page.locator(".gw-chat-skeleton")).toBeVisible();
        await expect(page.getByText("Sign in to Google again")).toBeVisible();
        if (theme === "light") {
          const reconnectTitleContrast = await computeWcagRatioInPage(
            page.locator(".gw-notice-title").first(),
            "text-over-bg",
          );
          expect(reconnectTitleContrast.ratio).toBeGreaterThanOrEqual(4.5);
        }
        await saveChatShot(page, testInfo, `${vp.name}-loading-reconnect-${theme}`);

        // Release initial session load and inspect clean empty home (count = 3)
        ctrl.holdSessionGet?.resolve();
        ctrl.holdSessionGet = null;
        ctrl.triggerReconnect409 = false;
        await page.goto("/");
        if (vp.collapseSidebar) {
          await page.getByRole("button", { name: "Collapse sidebar" }).click();
        }
        await expect(page.getByText(/3 things need you/)).toBeVisible();
        await assertCommonInvariants(page, vp, theme);

        if (vp.isPhone) {
          const metrics = await page.evaluate(() => {
            const ta = document.querySelector("textarea.gw-composer-textarea") as HTMLTextAreaElement;
            const actionsCard = document.querySelector(".gw-phone-actions-card") as HTMLButtonElement;
            const sendBtn = document.querySelector('button[aria-label="Send message"]') as HTMLButtonElement;
            return {
              fontSize: getComputedStyle(ta).fontSize,
              actionsHeight: actionsCard.getBoundingClientRect().height,
              sendHeight: sendBtn.getBoundingClientRect().height,
              sendWidth: sendBtn.getBoundingClientRect().width,
            };
          });
          expect(metrics.fontSize).toBe("16px");
          expect(metrics.actionsHeight).toBeGreaterThanOrEqual(44);
          expect(metrics.sendHeight).toBeGreaterThanOrEqual(44);
          expect(metrics.sendWidth).toBeGreaterThanOrEqual(44);
        }

        if (vp.name === "1440" || vp.name === "1280") {
          const greetingLocator = page.locator(".gw-empty-greeting").first();
          await assertSingleLine(greetingLocator, 64);
          const greetingTypo = await greetingLocator.evaluate((el) => {
            const style = getComputedStyle(el);
            return {
              fontSize: style.fontSize,
              letterSpacing: Number.parseFloat(style.letterSpacing),
            };
          });
          expect(greetingTypo.fontSize).toBe("52px");
          expect(greetingTypo.letterSpacing).toBeCloseTo(52 * -0.045, 1);
        }

        if (theme === "light") {
          const greetingContrast = await computeWcagRatioInPage(
            page.locator(".gw-empty-greeting").first(),
            "text-over-bg",
          );
          expect(greetingContrast.ratio).toBeGreaterThanOrEqual(4.5);
        }

        // Verify keyboard focus outline visibility on interactive suggestion/actions card
        await page.keyboard.press("Tab");
        const firstCard = page.locator(".gw-suggestion-card, .gw-phone-actions-card").first();
        await firstCard.focus();
        const cardFocus = await computeWcagRatioInPage(firstCard, "outline-over-adjacent");
        expect(cardFocus.outlineWidth).toBe("2px");
        expect(cardFocus.ratio).toBeGreaterThanOrEqual(3);

        await saveChatShot(page, testInfo, `${vp.name}-empty-${theme}`);

        // 2. Empty zero state (0 pending actions)
        ctrl.actionCount = 0;
        await page.goto("/");
        if (vp.collapseSidebar) {
          await page.getByRole("button", { name: "Collapse sidebar" }).click();
        }
        await expect(page.getByText("You’re all caught up")).toBeVisible();
        await assertCommonInvariants(page, vp, theme);
        await saveChatShot(page, testInfo, `${vp.name}-empty-zero-${theme}`);

        // 3. Notices: missing permission + AI busy + offline
        ctrl.actionCount = 3;
        ctrl.omitGmailScope = true;
        ctrl.failNextMessageBusy = true;
        await page.goto("/");
        if (vp.collapseSidebar) {
          await page.getByRole("button", { name: "Collapse sidebar" }).click();
        }
        const composer = page.getByRole("textbox", { name: "Message GWiz" });
        await composer.fill("Draft a summary of all unread emails for the team standup");
        await page.getByRole("button", { name: "Send message" }).click();
        await expect(page.getByText("Gmail access is missing")).toBeVisible();
        await expect(page.getByText("AI service is busy right now")).toBeVisible();
        await page.evaluate(() => window.dispatchEvent(new Event("offline")));
        await expect(page.getByText("Offline. Reconnecting…")).toBeVisible();
        await assertCommonInvariants(page, vp, theme);
        await saveChatShot(page, testInfo, `${vp.name}-notices-${theme}`);

        await page.evaluate(() => window.dispatchEvent(new Event("online")));
        await page.getByRole("button", { name: "Dismiss chat error" }).click();
        await page.getByRole("button", { name: /Dismiss .* access notice/ }).click();
        await page.getByRole("button", { name: "Dismiss Google Workspace notice" }).click();

        // 4. Working / Stop state
        ctrl.omitGmailScope = false;
        ctrl.holdMessagePost = createDeferred();
        await composer.fill("Am I free Thursday at 3 pm? Check calendar and reply to Priya.");
        await page.getByRole("button", { name: "Send message" }).click();
        await expect(page.getByRole("button", { name: "Stop" })).toBeVisible();
        await assertCommonInvariants(page, vp, theme);
        await saveChatShot(page, testInfo, `${vp.name}-working-${theme}`);

        // Let the turn finish -> shows inline Rate / Not now workload row
        ctrl.holdMessagePost.resolve();
        ctrl.holdMessagePost = null;
        await expect(page.getByText("How much effort did that take?")).toBeVisible();
        await expect(page.getByRole("button", { name: "Rate", exact: true })).toBeVisible();
        await assertCommonInvariants(page, vp, theme);
        await saveChatShot(page, testInfo, `${vp.name}-workload-inline-${theme}`);

        // 5. Active conversation matching Chat board
        await page.getByRole("button", { name: "Not now" }).click();
        await openSessionByTitle(page, vp, "Reply to Priya about Thursday");
        await expect(page.getByText(/free Thursday from 2:00 to 4:00 PM/)).toBeVisible();
        await expect(page.getByText("Sent to priya@example.com")).toBeVisible();
        if (theme === "light") {
          const proseContrast = await computeWcagRatioInPage(
            page.locator(".gw-assistant-prose p").first(),
            "text-over-bg",
          );
          expect(proseContrast.ratio).toBeGreaterThanOrEqual(4.5);
        }
        await assertCommonInvariants(page, vp, theme);
        await saveChatShot(page, testInfo, `${vp.name}-active-${theme}`);
      });

      test(`captures ${vp.name} email draft, calendar draft, context/results, clarification & TLX modal in ${theme}`, async ({
        page,
      }, testInfo) => {
        const ctrl: ChatGalleryController = {
          actionCount: 3,
          omitGmailScope: false,
          triggerReconnect409: false,
          holdSessionGet: null,
          holdMessagePost: null,
          failNextMessageBusy: false,
        };
        await installChatGalleryFixtures(page, ctrl);
        await page.addInitScript((mode: ThemeMode) => {
          window.localStorage.setItem("gwiz.theme", mode);
        }, theme);
        await page.setViewportSize({ width: vp.width, height: vp.height });
        await page.goto("/");
        if (vp.collapseSidebar) {
          await page.getByRole("button", { name: "Collapse sidebar" }).click();
        }

        // 1. Email approval card (+ Edit mode capture on 1440)
        await openSessionByTitle(page, vp, "Email draft for Priya");
        await expect(page.getByText("Needs your OK")).toBeVisible();
        await expect(page.getByText("Send this reply?")).toBeVisible();
        await expect(page.getByRole("textbox", { name: "Message GWiz" })).toBeDisabled();
        await expect(page.getByRole("button", { name: "Send message" })).toBeDisabled();
        const emailDraftHint = page.getByText("Approve or cancel the draft first");
        await expect(emailDraftHint).toBeVisible();
        await assertSingleLine(emailDraftHint, 24);
        if (theme === "light") {
          const badgeContrast = await computeWcagRatioInPage(
            page.locator(".gw-approval-badge").first(),
            "text-over-bg",
          );
          expect(badgeContrast.ratio).toBeGreaterThanOrEqual(4.5);
        }
        await assertCommonInvariants(page, vp, theme);
        await saveChatShot(page, testInfo, `${vp.name}-email-draft-${theme}`);

        if (vp.name === "1440") {
          await page.getByRole("button", { name: "Edit", exact: true }).click();
          await expect(page.getByLabel("Subject")).toBeVisible();
          await saveChatShot(page, testInfo, `${vp.name}-email-edit-${theme}`);
          await page.getByRole("button", { name: "Preview" }).click();
        }

        // 2. Context/results: Looking at chip + Done chip + Unsure chip
        if (vp.isPhone) {
          await page.getByRole("navigation", { name: "Main" }).getByRole("button", { name: "Workspace" }).click();
          await page.getByRole("navigation", { name: "Apps" }).getByRole("button", { name: "Calendar", exact: true }).click();
        } else {
          await page.getByRole("tab", { name: "Calendar", exact: true }).click();
        }
        if (vp.isPhone) await page.locator(".cal-shell").getByRole("button", { name: "Week", exact: true }).click();
        await page.getByRole("button", { name: /Q2 Planning Review/ }).first().click();
        await expect(page.getByRole("dialog", { name: "Event details" })).toBeVisible();
        await page.locator(".cal-popover-backdrop").click({ position: { x: 10, y: 10 } });
        if (vp.isPhone) {
          await page.getByRole("navigation", { name: "Main" }).getByRole("button", { name: "Chat" }).click();
        }
        await openSessionByTitle(page, vp, "Send weekly update & check status");
        await expect(page.getByText("Sent to priya@example.com")).toBeVisible();
        await expect(page.getByText("Not sure it was sent. Check Sent before retrying.")).toBeVisible();
        await expect(page.getByText("Looking at: Q2 Planning Review")).toBeVisible();
        await page.getByRole("button", { name: "Details" }).click();
        await assertCommonInvariants(page, vp, theme);
        await saveChatShot(page, testInfo, `${vp.name}-context-results-${theme}`);

        // 3. Calendar draft (+ Calendar week panel side-by-side on desktop)
        await openSessionByTitle(page, vp, "Add design review to calendar");
        await expect(page.getByText("Add this event?")).toBeVisible();
        await expect(page.getByText("No clashes")).toBeVisible();
        await expect(page.getByText("Looking at: Q2 Planning Review")).toBeVisible();
        await expect(page.getByRole("textbox", { name: "Message GWiz" })).toBeDisabled();
        await expect(page.getByRole("button", { name: "Send message" })).toBeDisabled();
        const calDraftHint = page.getByText("Approve or cancel the draft first");
        await expect(calDraftHint).toBeVisible();
        await assertSingleLine(calDraftHint, 24);
        await assertCommonInvariants(page, vp, theme);
        await saveChatShot(page, testInfo, `${vp.name}-calendar-draft-${theme}`);

        // 4. Clarification card
        await openSessionByTitle(page, vp, "Hold a slot for mentor sync");
        await expect(page.getByText("Which open slot should I propose for the mentor sync?")).toBeVisible();
        await page.getByText("Thursday · 4:00 – 4:30 PM").click();
        await assertCommonInvariants(page, vp, theme);
        await saveChatShot(page, testInfo, `${vp.name}-clarification-${theme}`);

        // 5. 7-slider NASA-TLX dialog from Account menu
        if (vp.isPhone) {
          await page.getByRole("button", { name: "Open chats" }).click();
          const drawer = page.getByRole("complementary", { name: "Chats" });
          await drawer.getByRole("button", { name: "Account menu" }).click();
        } else {
          await page.getByRole("button", { name: "Account menu" }).click();
        }
        await page.getByRole("menu", { name: "Account" }).getByRole("menuitem", { name: "Rate my last task" }).click();
        const tlxDialog = page.getByRole("dialog", { name: "NASA-TLX workload rating" });
        await expect(tlxDialog).toBeVisible();
        expect(await tlxDialog.locator('input[type="range"]').count()).toBe(7);
        const tlxMetrics = await tlxDialog.evaluate((dialog) => {
          const rows = Array.from(dialog.querySelectorAll(".gw-tlx-row"));
          return rows.map((row) => {
            const labelWrap = row.querySelector(".gw-tlx-label-wrap") as HTMLElement;
            const slider = row.querySelector("input.gw-tlx-slider") as HTMLInputElement;
            const value = row.querySelector(".gw-tlx-value") as HTMLElement;
            const labelWrapBox = labelWrap.getBoundingClientRect();
            const sliderBox = slider.getBoundingClientRect();
            const valueBox = value.getBoundingClientRect();
            const sliderStyle = getComputedStyle(slider);
            const paddingY =
              Number.parseFloat(sliderStyle.paddingTop) + Number.parseFloat(sliderStyle.paddingBottom);
            return {
              labelWrapTop: labelWrapBox.top,
              labelWrapBottom: labelWrapBox.bottom,
              labelWrapRight: labelWrapBox.right,
              valueTop: valueBox.top,
              valueBottom: valueBox.bottom,
              valueLeft: valueBox.left,
              sliderHeight: sliderBox.height,
              sliderBgImage: sliderStyle.backgroundImage,
              sliderBgColor: sliderStyle.backgroundColor,
              paddingY,
              trackContentHeight: sliderBox.height - paddingY,
            };
          });
        });
        expect(tlxMetrics).toHaveLength(7);
        for (const row of tlxMetrics) {
          expect(row.sliderBgImage).toBe("none");
          expect(row.sliderBgColor).toBe("rgba(0, 0, 0, 0)");
          expect(row.trackContentHeight).toBeCloseTo(6, 1);
          expect(row.valueLeft).toBeGreaterThan(row.labelWrapRight);
          expect(row.valueTop).toBeGreaterThanOrEqual(row.labelWrapTop - 4);
          expect(row.valueBottom).toBeLessThanOrEqual(row.labelWrapBottom + 4);
          if (vp.isPhone) {
            expect(row.sliderHeight).toBeGreaterThanOrEqual(44);
            expect(row.paddingY).toBeGreaterThanOrEqual(38);
          }
        }
        await assertCommonInvariants(page, vp, theme);
        await saveChatShot(page, testInfo, `${vp.name}-workload-tlx-${theme}`);
      });
    }
  }
});
