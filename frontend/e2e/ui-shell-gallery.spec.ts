import type { Locator, Page, TestInfo } from "@playwright/test";

import { USER_STATE, expect, test } from "./fixtures";

type ThemeMode = "dark" | "light";
type FixtureSessionMode = "home" | "chat" | "long-chat";

type GalleryFixtureOptions = {
  sessionMode?: FixtureSessionMode;
  actionCount?: number;
};

const LONG_SESSION_TITLE =
  "Quarterly budget review and vendor approval follow-up for Q4 facilities renewal across regional offices";

function buildFixtureSessions(mode: FixtureSessionMode) {
  const now = Date.now();
  const iso = (offsetMs: number) => new Date(now + offsetMs).toISOString();

  const homeSession = {
    id: "sess-gallery-home",
    title: "New conversation",
    created_at: iso(-10 * 60_000),
    updated_at: iso(-5 * 60_000),
  };
  const chatSession = {
    id: "sess-gallery-chat",
    title: "Reply to Priya about Thursday",
    created_at: iso(-45 * 60_000),
    updated_at: iso(-15 * 60_000),
  };
  const longSession = {
    id: "sess-gallery-long",
    title: LONG_SESSION_TITLE,
    created_at: iso(-2 * 3600_000),
    updated_at: iso(-90 * 60_000),
  };
  const adobeSession = {
    id: "sess-gallery-adobe",
    title: "Add the Adobe talk to my calendar",
    created_at: iso(-3 * 3600_000),
    updated_at: iso(-2 * 3600_000),
  };
  const weekSessions = [
    {
      id: "sess-gallery-week-1",
      title: "Summarise the OS lecture notes",
      created_at: iso(-2 * 86_400_000),
      updated_at: iso(-2 * 86_400_000),
    },
    {
      id: "sess-gallery-week-2",
      title: "Find the internship offer PDF",
      created_at: iso(-4 * 86_400_000),
      updated_at: iso(-4 * 86_400_000),
    },
  ];
  const earlierSessions = [
    {
      id: "sess-gallery-earlier-1",
      title: "Semester course registration checklist",
      created_at: iso(-12 * 86_400_000),
      updated_at: iso(-12 * 86_400_000),
    },
    {
      id: "sess-gallery-earlier-2",
      title: "Travel reimbursement receipts",
      created_at: iso(-20 * 86_400_000),
      updated_at: iso(-20 * 86_400_000),
    },
  ];

  const todayOrder =
    mode === "home"
      ? [homeSession, chatSession, longSession, adobeSession]
      : mode === "long-chat"
        ? [longSession, chatSession, adobeSession]
        : [chatSession, longSession, adobeSession];

  const allSessions = [...todayOrder, ...weekSessions, ...earlierSessions];

  const messagesById: Record<string, Array<{ id: string; role: string; content: string; ts: string }>> = {
    [homeSession.id]: [],
    [chatSession.id]: [
      {
        id: "msg-chat-1",
        role: "user",
        content: "Tell Priya 3 pm Thursday works.",
        ts: iso(-16 * 60_000),
      },
      {
        id: "msg-chat-2",
        role: "assistant",
        content: "You are free at 3 pm on Thursday. I drafted a reply for your review.",
        ts: iso(-15 * 60_000),
      },
    ],
    [longSession.id]: [
      {
        id: "msg-long-1",
        role: "user",
        content: "Check the Q4 facilities renewal thread before our vendor sync.",
        ts: iso(-91 * 60_000),
      },
      {
        id: "msg-long-2",
        role: "assistant",
        content: "I found the latest vendor quote and highlighted two line items that changed since Q3.",
        ts: iso(-90 * 60_000),
      },
    ],
  };

  return { allSessions, messagesById };
}

function buildPendingActions(count: number) {
  const now = new Date().toISOString();
  return Array.from({ length: count }, (_, idx) => ({
    id: `gallery-action-${idx + 1}`,
    source: "gmail",
    source_key: `thread-${idx + 1}`,
    thread_id: `thread-${idx + 1}`,
    kind: "reply",
    status: "pending",
    title: `Action item ${idx + 1}`,
    summary: "Follow-up detected in recent mail.",
    urgency: idx < 2 ? "high" : "normal",
    chat: [],
    exec_status: "idle",
    created_at: now,
    updated_at: now,
  }));
}

function buildCalendarFixtures(rangeStartIso: string | null) {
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

  const calendars = [
    {
      id: "primary",
      summary: "Yash Vaibhav",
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
  ];

  const events = [
    {
      id: "cal-ev-dsa",
      calendar_id: "courses",
      title: "DSA class",
      description: "Algorithms lecture in LHC 102",
      start: isoAt(4, 10, 0),
      end: isoAt(4, 11, 0),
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
      id: "cal-ev-prep",
      calendar_id: "primary",
      title: "Interview prep",
      description: "Review notes and architecture outline",
      start: isoAt(4, 13, 30),
      end: isoAt(4, 14, 30),
      is_all_day: false,
      location: "Study room B",
      hangout_link: null,
      conference_label: null,
      attendee_count: 1,
      status: "confirmed",
      event_type: "default",
      recurrence: [],
      attendees: [],
      organizer: { email: "yash@example.com", name: "Yash Vaibhav", organizer: true, self: true },
    },
    {
      id: "cal-ev-priya",
      calendar_id: "primary",
      title: "Interview with Priya",
      description: "Final panel walkthrough",
      start: isoAt(4, 15, 0),
      end: isoAt(4, 15, 45),
      is_all_day: false,
      location: "Room 204",
      hangout_link: null,
      conference_label: null,
      attendee_count: 2,
      status: "confirmed",
      event_type: "default",
      recurrence: [],
      attendees: [],
      organizer: { email: "yash@example.com", name: "Yash Vaibhav", organizer: true, self: true },
    },
    {
      id: "cal-ev-sync",
      calendar_id: "primary",
      title: "Design review",
      description: "Weekly frontend shell review",
      start: isoAt(2, 11, 0),
      end: isoAt(2, 12, 0),
      is_all_day: false,
      location: "Meet",
      hangout_link: null,
      conference_label: null,
      attendee_count: 3,
      status: "confirmed",
      event_type: "default",
      recurrence: [],
      attendees: [],
      organizer: { email: "yash@example.com", name: "Yash Vaibhav", organizer: true, self: true },
    },
  ];

  return { calendars, events };
}

async function installGalleryFixtures(
  page: Page,
  { sessionMode = "chat", actionCount = 4 }: GalleryFixtureOptions = {},
): Promise<void> {
  const { allSessions, messagesById } = buildFixtureSessions(sessionMode);
  const pending = buildPendingActions(actionCount);

  await page.route("**/auth/me", async (route) => {
    const response = await route.fetch();
    if (!response.ok()) {
      await route.fulfill({ response });
      return;
    }
    const payload = await response.json();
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
        scopes: payload.recommended_scopes ?? payload.scopes ?? [],
      }),
    });
  });

  await page.route("**/sessions**", async (route) => {
    const request = route.request();
    const url = new URL(request.url());
    if (request.method() === "GET" && url.pathname === "/sessions") {
      await route.fulfill({ json: allSessions });
      return;
    }
    if (request.method() === "POST" && url.pathname === "/sessions") {
      const created = {
        id: "sess-gallery-created",
        title: "New conversation",
        created_at: new Date().toISOString(),
        updated_at: new Date().toISOString(),
      };
      await route.fulfill({ status: 201, json: created });
      return;
    }
    const match = url.pathname.match(/^\/sessions\/([^/]+)$/);
    if (request.method() === "GET" && match) {
      const sessionId = match[1];
      const session = allSessions.find((item) => item.id === sessionId) ?? allSessions[0];
      await route.fulfill({
        json: {
          session,
          messages: messagesById[session.id] ?? [],
          tool_calls: [],
          pending_confirmation: null,
        },
      });
      return;
    }
    await route.continue();
  });

  await page.route("**/actions", async (route) => {
    if (route.request().method() === "GET") {
      await route.fulfill({
        json: {
          pending,
          completed: [],
          scan: { status: "idle", found_count: pending.length },
        },
      });
      return;
    }
    await route.continue();
  });

  await page.route("**/panels/calendar/**", async (route) => {
    const request = route.request();
    const url = new URL(request.url());
    if (request.method() === "GET" && url.pathname === "/panels/calendar/calendars") {
      const { calendars } = buildCalendarFixtures(null);
      await route.fulfill({ json: { calendars } });
      return;
    }
    if (request.method() === "GET" && url.pathname === "/panels/calendar/events") {
      const calendarId = url.searchParams.get("calendar_id") ?? "primary";
      const rangeStart = url.searchParams.get("start");
      const rangeEnd = url.searchParams.get("end");
      const query = (url.searchParams.get("query") ?? "").trim().toLowerCase();
      const { events } = buildCalendarFixtures(rangeStart);
      if (rangeStart && rangeEnd && Date.parse(rangeEnd) - Date.parse(rangeStart) <= 25 * 3600000) {
        for (const event of events) {
          event.start = rangeStart.slice(0, 10) + event.start.slice(10);
          event.end = rangeStart.slice(0, 10) + event.end.slice(10);
        }
      }
      const filtered = events.filter(
        (event) =>
          event.calendar_id === calendarId &&
          (!query || event.title.toLowerCase().includes(query)),
      );
      await route.fulfill({
        json: {
          calendar_id: calendarId,
          range_start: rangeStart ?? new Date().toISOString(),
          range_end: rangeEnd ?? new Date().toISOString(),
          events: filtered,
          next_page_token: null,
        },
      });
      return;
    }
    const detailMatch = url.pathname.match(/^\/panels\/calendar\/events\/([^/]+)$/);
    if (request.method() === "GET" && detailMatch) {
      const { events } = buildCalendarFixtures(null);
      const item = events.find((ev) => ev.id === detailMatch[1]) ?? events[0];
      await route.fulfill({ json: item });
      return;
    }
    await route.continue();
  });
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

async function waitForShellReady(page: Page, expectedTheme: ThemeMode, viewportWidth: number): Promise<void> {
  await expect(page.locator("#root .gw-shell")).toBeVisible();
  await expect(page.locator("html")).toHaveAttribute("data-theme", expectedTheme);
  await expect(page.locator('meta[name="theme-color"]')).toHaveAttribute(
    "content",
    expectedTheme === "light" ? "#f4f4f5" : "#101012",
  );

  await expect(page.getByText("DEMO MODE")).toHaveCount(0);
  await expect(page.getByText("Workspace CLI not detected", { exact: false })).toHaveCount(0);
  await expect(page.getByRole("button", { name: "Rate workload" })).toHaveCount(0);

  const fonts = await page.evaluate(async () => {
    await document.fonts.ready;
    const all = Array.from(document.fonts);
    const clean = (family: string) => family.replace(/^["']|["']$/g, "");
    return {
      declared: Array.from(new Set(all.map((face) => clean(face.family)))),
      loaded: Array.from(new Set(all.filter((face) => face.status === "loaded").map((face) => clean(face.family)))),
    };
  });
  expect(fonts.declared).toContain("Bricolage Grotesque");
  expect(fonts.declared).toContain("DM Sans");
  expect(fonts.declared).not.toContain("Newsreader");
  expect(fonts.loaded).toContain("DM Sans");
  if (viewportWidth >= 768) {
    expect(fonts.loaded).toContain("Bricolage Grotesque");
  }

  const overflow = await page.evaluate(() => document.documentElement.scrollWidth);
  expect(overflow).toBeLessThanOrEqual(viewportWidth);
}

async function assertSidebarTitleFit(page: Page): Promise<void> {
  const shortSpan = page.locator(".gw-session-open .el", { hasText: "Reply to Priya about Thursday" }).first();
  await expect(shortSpan).toBeVisible();
  const shortBox = await shortSpan.evaluate((el) => ({
    scrollWidth: el.scrollWidth,
    clientWidth: el.clientWidth,
    text: el.textContent,
  }));
  expect(shortBox.text).toBe("Reply to Priya about Thursday");
  expect(shortBox.scrollWidth).toBeLessThanOrEqual(shortBox.clientWidth);

  const longSpan = page.locator(".gw-session-open .el", { hasText: "Quarterly budget review" }).first();
  await expect(longSpan).toBeVisible();
  const longBox = await longSpan.evaluate((el) => ({
    scrollWidth: el.scrollWidth,
    clientWidth: el.clientWidth,
    textOverflow: getComputedStyle(el).textOverflow,
  }));
  expect(longBox.scrollWidth).toBeGreaterThan(longBox.clientWidth);
  expect(longBox.textOverflow).toBe("ellipsis");
}

async function assertWorkspaceTabFocusUnclipped(tab: Locator): Promise<void> {
  await expect(tab).toBeFocused();
  const clearance = await tab.evaluate((el) => {
    const tabs = el.closest(".gw-ws-tabs") as HTMLElement | null;
    const t = el.getBoundingClientRect();
    const c = tabs?.getBoundingClientRect();
    const style = getComputedStyle(el);
    const outlineWidth = Number.parseFloat(style.outlineWidth) || 0;
    const outlineOffset = Number.parseFloat(style.outlineOffset) || 0;
    const needed = outlineWidth + outlineOffset;
    return {
      outlineWidth,
      outlineOffset,
      needed,
      top: t.top - (c?.top ?? 0),
      bottom: (c?.bottom ?? 0) - t.bottom,
      left: t.left - (c?.left ?? 0),
      right: (c?.right ?? 0) - t.right,
    };
  });
  expect(clearance.outlineWidth).toBe(2);
  expect(clearance.outlineOffset).toBe(2);
  expect(clearance.top).toBeGreaterThanOrEqual(clearance.needed);
  expect(clearance.bottom).toBeGreaterThanOrEqual(clearance.needed);
  expect(clearance.left).toBeGreaterThanOrEqual(clearance.needed);
  expect(clearance.right).toBeGreaterThanOrEqual(clearance.needed);
}

async function focusTabWithKeyboard(page: Page, tab: Locator): Promise<void> {
  // Engage keyboard focus-visible modality, then move focus onto the target tab and verify.
  await page.keyboard.press("Tab");
  await tab.focus();
  await expect(tab).toBeFocused();
}

async function saveShot(page: Page, testInfo: TestInfo, name: string): Promise<void> {
  await page.screenshot({
    path: testInfo.outputPath(`ui-shell-${name}.png`),
    fullPage: false,
    animations: "disabled",
  });
}

test.describe("UI shell gallery", () => {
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
    test(`captures desktop 1440 empty Home & panel-hidden in ${theme}`, async ({ page }, testInfo) => {
      await installGalleryFixtures(page, { sessionMode: "home", actionCount: 4 });
      await page.addInitScript((mode: ThemeMode) => {
        window.localStorage.setItem("gwiz.theme", mode);
      }, theme);
      await page.setViewportSize({ width: 1440, height: 900 });
      await page.goto("/");
      await waitForShellReady(page, theme, 1440);

      await expect(page.getByText("Today", { exact: true })).toBeVisible();
      await expect(page.getByText("Previous 7 days", { exact: true })).toBeVisible();
      await expect(page.getByText("Earlier", { exact: true })).toBeVisible();
      await expect(page.getByRole("button", { name: "Actions, 4 to do" })).toBeVisible();
      await assertSidebarTitleFit(page);

      await saveShot(page, testInfo, `1440-${theme}`);

      if (theme === "light") {
        const gmailTabContrast = await computeWcagRatioInPage(
          page.getByRole("tab", { name: "Gmail" }),
          "text-over-bg",
        );
        expect(gmailTabContrast.ratio).toBeGreaterThanOrEqual(4.5);

        const avatarContrast = await computeWcagRatioInPage(
          page.locator(".gw-account-avatar").first(),
          "text-over-bg",
        );
        expect(avatarContrast.ratio).toBeGreaterThanOrEqual(4.5);

        await page.keyboard.press("Tab");
        const focused = page.locator(":focus-visible").first();
        await expect(focused).toBeVisible();
        const focusRing = await computeWcagRatioInPage(focused, "outline-over-adjacent");
        expect(focusRing.outlineWidth).toBe("2px");
        expect(focusRing.outlineOffset).toBe("2px");
        expect(focusRing.ratio).toBeGreaterThanOrEqual(3);

        const accentToken = await page.evaluate(() =>
          getComputedStyle(document.documentElement).getPropertyValue("--accent").trim(),
        );
        expect(accentToken).toBe("#ff7438");
      }

      const gmailTab = page.getByRole("tab", { name: "Gmail", exact: true });
      await focusTabWithKeyboard(page, gmailTab);
      await assertWorkspaceTabFocusUnclipped(gmailTab);
      await saveShot(page, testInfo, `focused-app-${theme}`);

      await page.getByRole("button", { name: "Hide workspace panel" }).click();
      await expect(page.getByRole("button", { name: "Workspace" })).toBeVisible();
      await saveShot(page, testInfo, `panel-hidden-${theme}`);
    });

    test(`captures 1280 long-title chat & collapsed rail in ${theme}`, async ({ page }, testInfo) => {
      await installGalleryFixtures(page, { sessionMode: "long-chat", actionCount: 4 });
      await page.addInitScript((mode: ThemeMode) => {
        window.localStorage.setItem("gwiz.theme", mode);
      }, theme);
      await page.setViewportSize({ width: 1280, height: 800 });
      await page.goto("/");
      await waitForShellReady(page, theme, 1280);
      await expect(page.getByRole("button", { name: "Conversation options" })).toContainText(
        "Quarterly budget review",
      );
      await assertSidebarTitleFit(page);

      await saveShot(page, testInfo, `1280-${theme}`);

      const driveTab = page.getByRole("tab", { name: "Drive", exact: true });
      await focusTabWithKeyboard(page, driveTab);
      await assertWorkspaceTabFocusUnclipped(driveTab);

      await page.getByRole("button", { name: "Collapse sidebar" }).click();
      await expect(page.getByRole("button", { name: "Expand sidebar" })).toBeVisible();
      if (theme === "light") {
        const railAvatarContrast = await computeWcagRatioInPage(
          page.locator(".gw-rail-avatar").first(),
          "text-over-bg",
        );
        expect(railAvatarContrast.ratio).toBeGreaterThanOrEqual(4.5);
      }
      await saveShot(page, testInfo, `1280-collapsed-${theme}`);
    });

    test(`captures tablet 1024 & rail account menu in ${theme}`, async ({ page }, testInfo) => {
      await installGalleryFixtures(page, { sessionMode: "chat", actionCount: 4 });
      await page.addInitScript((mode: ThemeMode) => {
        window.localStorage.setItem("gwiz.theme", mode);
      }, theme);
      await page.setViewportSize({ width: 1024, height: 768 });
      await page.goto("/");
      await waitForShellReady(page, theme, 1024);

      if (theme === "light") {
        const railAvatarContrast = await computeWcagRatioInPage(
          page.locator(".gw-rail-avatar").first(),
          "text-over-bg",
        );
        expect(railAvatarContrast.ratio).toBeGreaterThanOrEqual(4.5);
      }
      await saveShot(page, testInfo, `1024-${theme}`);

      await page.getByRole("button", { name: "Account menu" }).click();
      const accountMenu = page.getByRole("menu", { name: "Account" });
      await expect(accountMenu).toBeVisible();
      await expect(accountMenu.getByRole("menuitem")).toHaveCount(5);
      await expect(accountMenu.getByRole("menuitem", { name: /Theme/ })).toBeVisible();
      await saveShot(page, testInfo, `1024-account-menu-${theme}`);
    });

    test(`captures tablet 768 closed & Calendar sheet open in ${theme}`, async ({ page }, testInfo) => {
      await installGalleryFixtures(page, { sessionMode: "chat", actionCount: 4 });
      await page.addInitScript((mode: ThemeMode) => {
        window.localStorage.setItem("gwiz.theme", mode);
      }, theme);
      await page.setViewportSize({ width: 768, height: 1024 });
      await page.goto("/");
      await waitForShellReady(page, theme, 768);
      await saveShot(page, testInfo, `768-${theme}`);

      await page.getByRole("button", { name: "Workspace" }).click();
      const dialog = page.getByRole("dialog", { name: "Workspace" });
      await expect(dialog).toBeVisible();
      await dialog.getByRole("button", { name: /Gmail/ }).click();
      await dialog.getByRole("menuitemradio", { name: "Calendar" }).click();
      await expect(dialog.getByRole("button", { name: "Today" })).toBeVisible();
      const orangeEvent = dialog.locator(".cal-event-block", { hasText: "Interview with Priya" }).first();
      await expect(orangeEvent).toBeVisible();
      await expect(page.getByText(/\[DEMO\]/i)).toHaveCount(0);
      const eventContrast = await computeWcagRatioInPage(
        orangeEvent.locator(".cal-event-block-title"),
        "text-over-bg",
      );
      expect(eventContrast.ratio).toBeGreaterThanOrEqual(4.5);
      await saveShot(page, testInfo, `768-sheet-${theme}`);
    });

    test(`captures 390 empty Home & Workspace Gmail in ${theme}`, async ({ page }, testInfo) => {
      await installGalleryFixtures(page, { sessionMode: "home", actionCount: 4 });
      await page.addInitScript((mode: ThemeMode) => {
        window.localStorage.setItem("gwiz.theme", mode);
      }, theme);
      await page.setViewportSize({ width: 390, height: 844 });
      await page.goto("/");
      await waitForShellReady(page, theme, 390);

      await expect(page.getByRole("button", { name: "Account and settings" })).toBeVisible();
      const tabBar = page.getByRole("navigation", { name: "Main" });
      await expect(tabBar.getByRole("button", { name: "Actions, 4 to do" })).toBeVisible();
      if (theme === "light") {
        const phoneAvatarContrast = await computeWcagRatioInPage(
          page.locator(".gw-phone-avatar-circle").first(),
          "text-over-bg",
        );
        expect(phoneAvatarContrast.ratio).toBeGreaterThanOrEqual(4.5);
      }
      await saveShot(page, testInfo, `390-${theme}`);

      await tabBar.getByRole("button", { name: "Workspace" }).click();
      const heading = page.locator("h1.gw-phone-heading");
      await expect(heading).toHaveText("Gmail");
      const searchMailBtn = page.getByRole("button", { name: "Search mail" });
      await expect(searchMailBtn).toBeVisible();
      await expect(page.getByRole("button", { name: "Account and settings" })).toHaveCount(0);

      const headingBox = await heading.boundingBox();
      const searchBtnBox = await searchMailBtn.boundingBox();
      expect(headingBox).not.toBeNull();
      expect(searchBtnBox).not.toBeNull();
      expect(headingBox!.x).toBeGreaterThanOrEqual(56);
      expect(headingBox!.x).toBeLessThanOrEqual(70);
      expect(searchBtnBox!.width).toBeGreaterThanOrEqual(44);
      expect(searchBtnBox!.height).toBeGreaterThanOrEqual(44);
      expect(searchBtnBox!.x).toBeGreaterThanOrEqual(330);

      await saveShot(page, testInfo, `390-workspace-${theme}`);
    });

    test(`captures 360 open chat, drawer & Workspace Gmail in ${theme}`, async ({ page }, testInfo) => {
      await installGalleryFixtures(page, { sessionMode: "long-chat", actionCount: 4 });
      await page.addInitScript((mode: ThemeMode) => {
        window.localStorage.setItem("gwiz.theme", mode);
      }, theme);
      await page.setViewportSize({ width: 360, height: 780 });
      await page.goto("/");
      await waitForShellReady(page, theme, 360);

      const headerBox = await page.locator("header.gw-phone-topbar").boundingBox();
      const tabBar = page.getByRole("navigation", { name: "Main" });
      const tabBarBox = await tabBar.boundingBox();
      const composerBox = await page.locator(".composer-form").boundingBox();
      expect(headerBox!.height).toBe(56);
      expect(tabBarBox!.height).toBe(84);
      expect(composerBox!.y + composerBox!.height).toBeLessThanOrEqual(tabBarBox!.y + 2);
      await saveShot(page, testInfo, `360-${theme}`);

      await page.getByRole("button", { name: "Open chats" }).click();
      const drawer = page.getByRole("complementary", { name: "Chats" });
      await expect(drawer).toBeVisible();
      const overflowBtnBox = await drawer.getByRole("button", { name: "Conversation actions" }).first().boundingBox();
      expect(overflowBtnBox!.width).toBeGreaterThanOrEqual(44);
      expect(overflowBtnBox!.height).toBeGreaterThanOrEqual(44);

      await saveShot(page, testInfo, `360-drawer-${theme}`);

      if (theme === "dark") {
        await drawer.getByRole("button", { name: "Account menu" }).click();
        const drawerMenu = page.getByRole("menu", { name: "Account" });
        const menuItems = drawerMenu.getByRole("menuitem");
        for (let i = 0; i < (await menuItems.count()); i++) {
          const itemBox = await menuItems.nth(i).boundingBox();
          expect(itemBox!.height).toBeGreaterThanOrEqual(44);
        }
        await drawerMenu.getByRole("menuitem", { name: /Theme/ }).click();
        const themeChoices = drawerMenu.getByRole("menuitemradio");
        expect(await themeChoices.count()).toBe(3);
        for (let i = 0; i < (await themeChoices.count()); i++) {
          const choiceBox = await themeChoices.nth(i).boundingBox();
          expect(choiceBox!.height).toBeGreaterThanOrEqual(44);
        }
        await page.keyboard.press("Escape");
      }

      await page.getByRole("button", { name: "Close chats" }).click();

      await tabBar.getByRole("button", { name: "Workspace" }).click();
      const chipsNav = page.getByRole("navigation", { name: "Apps" });
      await expect(chipsNav).toBeVisible();

      const chipLinks = chipsNav.locator("button");
      const chipCount = await chipLinks.count();
      expect(chipCount).toBe(10);
      for (let i = 0; i < chipCount; i++) {
        const chipBox = await chipLinks.nth(i).boundingBox();
        if (chipBox) {
          expect(chipBox.height).toBeGreaterThanOrEqual(44);
          expect(chipBox.width).toBeGreaterThanOrEqual(44);
        }
      }
      const metrics = await chipsNav.evaluate((nav) => ({
        chipOverflowX: getComputedStyle(nav).overflowX,
        chipScrollWidth: nav.scrollWidth,
        chipClientWidth: nav.clientWidth,
        pageScrollWidth: document.documentElement.scrollWidth,
      }));
      expect(["auto", "scroll"]).toContain(metrics.chipOverflowX);
      expect(metrics.chipScrollWidth).toBeGreaterThan(metrics.chipClientWidth);
      expect(metrics.pageScrollWidth).toBeLessThanOrEqual(360);

      await saveShot(page, testInfo, `360-workspace-${theme}`);

      await page.getByRole("button", { name: "Search mail" }).click();
      await expect(page.getByRole("textbox", { name: "Search mail" })).toBeFocused();
    });
  }

  test("captures zero Actions badge state cleanly", async ({ page }, testInfo) => {
    await installGalleryFixtures(page, { sessionMode: "home", actionCount: 0 });
    await page.addInitScript(() => {
      window.localStorage.setItem("gwiz.theme", "dark");
    });
    await page.setViewportSize({ width: 1440, height: 900 });
    await page.goto("/");
    await waitForShellReady(page, "dark", 1440);
    await expect(page.getByRole("button", { name: "Actions", exact: true })).toBeVisible();
    await expect(page.locator(".gw-nav-badge")).toHaveCount(0);
    await saveShot(page, testInfo, "zero-badge-dark");
  });

  test("verifies keyboard focus, account menu navigation, 768 sheet modal trap, splitter, and 10 apps", async ({
    page,
  }) => {
    await installGalleryFixtures(page, { sessionMode: "chat", actionCount: 4 });
    await page.addInitScript(() => {
      window.localStorage.setItem("gwiz.theme", "dark");
    });

    // 1. Account menu keyboard entry, arrow navigation, theme selection restore, outside click focus
    await page.setViewportSize({ width: 1440, height: 900 });
    await page.goto("/");
    await waitForShellReady(page, "dark", 1440);

    const accountBtn = page.getByRole("button", { name: "Account menu" });
    await accountBtn.click();
    const accountMenu = page.getByRole("menu", { name: "Account" });
    await expect(accountMenu).toBeVisible();
    await expect(accountMenu.getByRole("menuitem", { name: "Settings" })).toBeFocused();

    await page.keyboard.press("ArrowDown");
    await expect(accountMenu.getByRole("menuitem", { name: "Rate my last task" })).toBeFocused();
    await page.keyboard.press("ArrowDown");
    await expect(accountMenu.getByRole("menuitem", { name: /Theme/ })).toBeFocused();

    await page.keyboard.press("ArrowRight");
    await expect(accountMenu.getByRole("menuitemradio", { name: "Dark" })).toBeFocused();
    await page.keyboard.press("ArrowDown");
    await expect(accountMenu.getByRole("menuitemradio", { name: "Light" })).toBeFocused();

    await page.keyboard.press("Enter");
    await expect(accountMenu).toHaveCount(0);
    await expect(page.locator("html")).toHaveAttribute("data-theme", "light");
    expect(await page.evaluate(() => window.localStorage.getItem("gwiz.theme"))).toBe("light");
    await expect(accountBtn).toBeFocused();

    await accountBtn.click();
    await page.getByRole("menuitem", { name: /Theme/ }).click();
    await page.getByRole("menuitemradio", { name: "Match system" }).click();
    expect(await page.evaluate(() => window.localStorage.getItem("gwiz.theme"))).toBe("system");
    await expect(accountBtn).toBeFocused();

    await accountBtn.click();
    await expect(accountMenu).toBeVisible();
    await page.keyboard.press("Escape");
    await expect(accountMenu).toHaveCount(0);
    await expect(accountBtn).toBeFocused();

    await accountBtn.click();
    const searchChats = page.getByRole("textbox", { name: "Search chats" });
    await searchChats.click();
    await expect(accountMenu).toHaveCount(0);
    await expect(searchChats).toBeFocused();

    // 2. Desktop splitter resize, hide/restore, and selecting all 10 Workspace apps
    const wsPanel = page.locator(".gw-ws-panel");
    const initialWidth = (await wsPanel.boundingBox())!.width;
    expect(initialWidth).toBe(520);
    const splitterBox = (await page.locator(".gw-splitter").boundingBox())!;
    const cx = splitterBox.x + splitterBox.width / 2;
    const cy = splitterBox.y + splitterBox.height / 2;
    await page.mouse.move(cx, cy);
    await page.mouse.down();
    await page.mouse.move(cx - 100, cy, { steps: 5 });
    await page.mouse.up();
    await expect
      .poll(async () => Math.round((await wsPanel.boundingBox())!.width))
      .toBeGreaterThanOrEqual(580);
    const resizedWidth = (await wsPanel.boundingBox())!.width;
    expect(resizedWidth).toBeLessThanOrEqual(720);

    const splitterBox2 = (await page.locator(".gw-splitter").boundingBox())!;
    const cx2 = splitterBox2.x + splitterBox2.width / 2;
    await page.mouse.move(cx2, cy);
    await page.mouse.down();
    await page.mouse.move(cx2 + 180, cy, { steps: 5 });
    await page.mouse.up();
    await expect
      .poll(async () => Math.round((await wsPanel.boundingBox())!.width))
      .toBeLessThan(resizedWidth);
    const shrunkWidth = (await wsPanel.boundingBox())!.width;
    expect(shrunkWidth).toBeGreaterThanOrEqual(400);

    // Narrow panel still lets later and earlier tabs scroll into view with unclipped 4-sided focus clearance.
    const chatTabDesktop = page.getByRole("tab", { name: "Google Chat", exact: true });
    await focusTabWithKeyboard(page, chatTabDesktop);
    await assertWorkspaceTabFocusUnclipped(chatTabDesktop);
    const tasksTab = page.getByRole("tab", { name: "Tasks", exact: true });
    await focusTabWithKeyboard(page, tasksTab);
    await assertWorkspaceTabFocusUnclipped(tasksTab);
    const gmailTabDesktop = page.getByRole("tab", { name: "Gmail", exact: true });
    await focusTabWithKeyboard(page, gmailTabDesktop);
    await assertWorkspaceTabFocusUnclipped(gmailTabDesktop);

    // Sidebar row Rename/Delete menu works via pointer hover/click and keyboard focus.
    const priyaRow = page.locator(".gw-session-row", { hasText: "Reply to Priya about Thursday" }).first();
    await priyaRow.hover();
    const priyaActionsBtn = priyaRow.getByRole("button", { name: "Conversation actions" });
    await priyaActionsBtn.click();
    await expect(priyaRow.getByRole("menuitem", { name: "Rename" })).toBeVisible();
    await expect(priyaRow.getByRole("menuitem", { name: "Delete" })).toBeVisible();
    await page.keyboard.press("Escape");
    await focusTabWithKeyboard(page, priyaActionsBtn);
    await page.keyboard.press("Enter");
    await expect(priyaRow.getByRole("menuitem", { name: "Rename" })).toBeVisible();
    await page.keyboard.press("Escape");

    await page.getByRole("button", { name: "Hide workspace panel" }).click();
    await expect(wsPanel).toBeHidden();
    const restoreBtn = page.getByRole("button", { name: "Workspace" });
    await restoreBtn.click();
    await expect(wsPanel).toBeVisible();

    const appLabels = [
      "Gmail",
      "Calendar",
      "Drive",
      "Docs",
      "Sheets",
      "Slides",
      "Contacts",
      "Classroom",
      "Google Chat",
      "Tasks",
    ];
    for (const label of appLabels) {
      const tab = page.getByRole("tab", { name: label, exact: true });
      await tab.click();
      await expect(tab).toHaveAttribute("aria-selected", "true");
    }

    // 3. Collapsed rail Search chats focuses input (1024x768)
    await page.setViewportSize({ width: 1024, height: 768 });
    await page.goto("/");
    await waitForShellReady(page, "dark", 1024);
    await page.getByRole("button", { name: "Search chats" }).click();
    await expect(page.getByRole("textbox", { name: "Search chats" })).toBeFocused();
    await page.keyboard.press("Escape");

    // 4. Tablet 768 Workspace modal focus transfer, Tab containment, and close restoration
    await page.setViewportSize({ width: 768, height: 1024 });
    await page.goto("/");
    await waitForShellReady(page, "dark", 768);

    const workspaceOpener = page.getByRole("button", { name: "Workspace" });
    await workspaceOpener.click();
    const sheet = page.getByRole("dialog", { name: "Workspace" });
    await expect(sheet).toBeVisible();

    const isFocusInSheet = () =>
      page.evaluate(() => {
        const dialog = document.querySelector('[role="dialog"][aria-label="Workspace"]');
        return Boolean(dialog && document.activeElement && dialog.contains(document.activeElement));
      });
    expect(await isFocusInSheet()).toBe(true);

    for (let i = 0; i < 8; i++) {
      await page.keyboard.press("Tab");
      expect(await isFocusInSheet()).toBe(true);
    }
    for (let i = 0; i < 4; i++) {
      await page.keyboard.press("Shift+Tab");
      expect(await isFocusInSheet()).toBe(true);
    }

    await page.keyboard.press("Escape");
    await expect(sheet).toBeHidden();
    await expect(workspaceOpener).toBeFocused();

    await workspaceOpener.click();
    await expect(sheet).toBeVisible();
    await page.getByRole("button", { name: "Close workspace" }).click();
    await expect(sheet).toBeHidden();
    await expect(workspaceOpener).toBeFocused();

    await workspaceOpener.click();
    await expect(sheet).toBeVisible();
    await page.locator(".gw-scrim").click({ position: { x: 100, y: 120 } });
    await expect(sheet).toBeHidden();
    await expect(workspaceOpener).toBeFocused();
  });
});
