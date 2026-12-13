import type { Page } from "@playwright/test";
import type { ActionItem, ActionListResponse } from "../src/types";
import { USER_STATE, expect, test } from "./fixtures";

test.use({ storageState: USER_STATE, reducedMotion: "reduce", timezoneId: "Asia/Kolkata" });

const now = Date.parse("2026-12-12T12:30:00+05:30");
const ago = (minutes: number) => new Date(now - minutes * 60_000).toISOString();
const rawScanError = "Traceback (most recent call last): IMAPTimeoutError 504";
const rawDetailSendError = "HttpError 400: internal gmail precondition failed";
const rawBarSendError = "GmailClientException: raw token diagnostic";

function makeAction(id: string, title: string, minutes: number, fields: Partial<ActionItem>): ActionItem {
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

function createFixtures(): {
  pending: ActionItem[];
  completed: ActionItem[];
  scan: ActionListResponse["scan"];
} {
  return {
    pending: [
      // Deliberately give digest high/newest timestamps to verify it never sorts above urgent items.
      makeAction("digest", "3 newsletters, 2 receipts", 5, {
        kind: "bulk_digest",
        urgency: "high",
        summary: "Nothing to answer. Clear them in one go.",
      }),
      makeAction("report", "Share the project report draft", 420, {
        urgency: "normal",
        context: { sender: "Prof. Mehta", subject: "Project report due Friday" },
        summary: "Wanted in the course folder before Friday.",
      }),
      makeAction("interview", "Confirm Thursday interview time", 120, {
        urgency: "high",
        context: {
          sender: "Priya Raman",
          subject: "Interview slot for Thursday",
          snippet: "The panel had a clash on Thursday morning. Could you do 3 pm instead of 11?",
        },
        summary: "Priya asks to move Thursday's interview from 11 am to 3 pm.",
        draft: {
          to: ["priya.raman@example.com"],
          cc: [],
          bcc: [],
          subject: "Re: Interview slot for Thursday",
          body: "Hi Priya,\n\n3 pm on Thursday works for me.",
          in_reply_to: "<msg-1@example.test>",
          references: "<msg-1@example.test>",
        },
      }),
      makeAction("adobe", "Register for the Adobe talk", 240, {
        kind: "action_needed",
        urgency: "high",
        context: {
          sender: "Placement Cell",
          subject: "Pre-placement talk: Adobe",
          suggested_steps: "Open the registration form and confirm before Sunday night.",
        },
        summary: "The form closes on Sunday night.",
      }),
    ],
    completed: [
      makeAction("notes", "Thank Aarav for the mock notes", 60, {
        status: "completed",
        completion_reason: "sent",
        completed_at: ago(15),
      }),
    ],
    scan: { status: "idle", found_count: 4, finished_at: ago(2) },
  };
}

async function installIntegrationRoutes(page: Page, initialEmpty = false) {
  const data = createFixtures();
  const executeCalls: Array<{ id: string; body: unknown }> = [];
  const patchCalls: Array<{ id: string; body: unknown }> = [];
  const sessionCreates: unknown[] = [];
  const chatMessagePosts: Array<{ url: string; body: unknown }> = [];
  let failNextExecute = false;
  let holdExecute: (() => void) | null = null;
  let createdCount = 0;

  const sessions = [
    {
      id: "sess-initial",
      title: "Earlier chat",
      created_at: ago(90),
      updated_at: ago(90),
    },
  ];
  const sessionMessages: Record<string, Array<{ id: string; role: string; content: string; ts: string }>> = {
    "sess-initial": initialEmpty ? [] : [
      { id: "m1", role: "user", content: "Earlier prompt", ts: ago(90) },
      { id: "m2", role: "assistant", content: "Earlier answer", ts: ago(89) },
    ],
  };

  await page.clock.setFixedTime(now);

  await page.route("**/sessions**", async (route) => {
    const req = route.request();
    const url = new URL(req.url());
    if (req.method() === "GET" && url.pathname === "/sessions") {
      await route.fulfill({ json: sessions });
      return;
    }
    if (req.method() === "POST" && url.pathname === "/sessions") {
      createdCount += 1;
      const body = req.postDataJSON();
      sessionCreates.push(body);
      const created = {
        id: `sess-created-${createdCount}`,
        title: "New conversation",
        created_at: ago(0),
        updated_at: ago(0),
      };
      sessions.unshift(created);
      sessionMessages[created.id] = [];
      await route.fulfill({ status: 201, json: created });
      return;
    }
    const msgMatch = url.pathname.match(/^\/sessions\/([^/]+)\/messages$/);
    if (req.method() === "POST" && msgMatch) {
      const payload = req.postDataJSON() as { text: string; view_context?: unknown };
      chatMessagePosts.push({ url: url.pathname, body: payload });
      const sessId = msgMatch[1];
      const session = sessions.find((s) => s.id === sessId) ?? sessions[0];
      const userMsg = {
        id: `u-${chatMessagePosts.length}`,
        role: "user",
        content: payload.text,
        view_context_json: payload.view_context ? JSON.stringify(payload.view_context) : null,
        ts: ago(0),
      };
      const botMsg = {
        id: `a-${chatMessagePosts.length}`,
        role: "assistant",
        content: `Answer with context: ${payload.text}`,
        ts: ago(0),
      };
      sessionMessages[sessId] = [...(sessionMessages[sessId] ?? []), userMsg, botMsg];
      await route.fulfill({
        json: { session, user_message: userMsg, assistant_message: botMsg, tool_calls: [], pending_confirmation: null },
      });
      return;
    }
    const detailMatch = url.pathname.match(/^\/sessions\/([^/]+)$/);
    if (req.method() === "GET" && detailMatch) {
      const sessId = detailMatch[1];
      const session = sessions.find((s) => s.id === sessId) ?? sessions[0];
      await route.fulfill({
        json: { session, messages: sessionMessages[sessId] ?? [], tool_calls: [], pending_confirmation: null },
      });
      return;
    }
    await route.continue();
  });

  await page.route("**/actions**", async (route) => {
    const req = route.request();
    const url = new URL(req.url());
    const path = url.pathname;

    if (path === "/actions" && req.method() === "GET") {
      await route.fulfill({ json: data });
      return;
    }
    if ((path === "/actions/scan" && req.method() === "POST") || (path === "/actions/scan/status" && req.method() === "GET")) {
      await route.fulfill({ json: data.scan });
      return;
    }

    const execMatch = path.match(/^\/actions\/([^/]+)\/execute$/);
    if (execMatch && req.method() === "POST") {
      const id = execMatch[1];
      executeCalls.push({ id, body: req.postDataJSON() });
      if (holdExecute) {
        await new Promise<void>((resolve) => {
          const release = holdExecute;
          holdExecute = null;
          setTimeout(() => {
            release?.();
            resolve();
          }, 50);
        });
      }
      const existing = data.pending.find((item) => item.id === id);
      if (failNextExecute) {
        failNextExecute = false;
        if (existing) {
          existing.exec_status = "failed";
          existing.exec_error = rawDetailSendError;
        }
        await route.fulfill({ status: 400, json: { detail: rawDetailSendError } });
        return;
      }
      if (existing) {
        const sentItem: ActionItem = {
          ...existing,
          exec_status: "sent",
          exec_error: null,
          status: "completed",
          completion_reason: "sent",
          completed_at: ago(0),
        };
        data.pending = data.pending.filter((item) => item.id !== id);
        data.completed = [sentItem, ...data.completed];
        await route.fulfill({ json: { item: sentItem, sent_message_id: "sent-msg-1", already_executed: false } });
        return;
      }
      await route.fulfill({ status: 404, json: { detail: "not found" } });
      return;
    }

    const itemMatch = path.match(/^\/actions\/([^/]+)$/);
    if (itemMatch && req.method() === "PATCH") {
      const id = itemMatch[1];
      const patch = req.postDataJSON() as Partial<ActionItem>;
      patchCalls.push({ id, body: patch });
      const existing = [...data.pending, ...data.completed].find((item) => item.id === id);
      if (!existing) {
        await route.fulfill({ status: 404, json: { detail: "not found" } });
        return;
      }
      const updated: ActionItem = { ...existing, ...patch, updated_at: ago(0) };
      if (patch.status === "completed") {
        updated.completed_at = ago(0);
        data.pending = data.pending.filter((item) => item.id !== id);
        data.completed = [updated, ...data.completed.filter((item) => item.id !== id)];
      } else if (patch.status === "pending") {
        updated.completion_reason = null;
        updated.completed_at = null;
        data.completed = data.completed.filter((item) => item.id !== id);
        data.pending = [updated, ...data.pending.filter((item) => item.id !== id)];
      } else {
        data.pending = data.pending.map((item) => (item.id === id ? updated : item));
      }
      await route.fulfill({ json: updated });
      return;
    }

    await route.fallback();
  });

  return {
    data,
    executeCalls,
    patchCalls,
    sessionCreates,
    chatMessagePosts,
    setFailNextExecute: (value: boolean) => { failNextExecute = value; },
    holdNextExecute: () => {
      let release!: () => void;
      const done = new Promise<void>((resolve) => { release = resolve; });
      holdExecute = release;
      return done;
    },
  };
}

test("integrates select to detail, Mark done, Ask in chat, explicit single Send reply, and private error copy", async ({
  page,
}, info) => {
  test.skip(info.project.name !== "desktop-1280", "Desktop integration covers split pane + Ask in chat.");
  const env = await installIntegrationRoutes(page);

  await page.goto("/");
  await page.getByRole("button", { name: /^Actions(,|$)/ }).click();

  const list = page.getByRole("region", { name: "Actions list" });
  const detail = page.getByRole("region", { name: "Action detail" });
  await expect(list).toBeVisible();

  // Digest never sorts above urgent items even if it is newer and marked high.
  const pendingTitles = await list.locator(".actions-title").allTextContents();
  expect(pendingTitles.indexOf("Confirm Thursday interview time")).toBeLessThan(
    pendingTitles.indexOf("3 newsletters, 2 receipts"),
  );
  expect(pendingTitles.indexOf("Register for the Adobe talk")).toBeLessThan(
    pendingTitles.indexOf("3 newsletters, 2 receipts"),
  );

  // Select -> detail, Mark done without triggering execute.
  await list.getByRole("button", { name: /Register for the Adobe talk/ }).click();
  await expect(detail.getByRole("heading", { name: "Register for the Adobe talk", level: 2 })).toBeVisible();
  expect(env.executeCalls).toHaveLength(0);
  await detail.getByRole("button", { name: "Mark done" }).click();
  await expect(list.getByRole("button", { name: "To do 3" })).toBeVisible();
  expect(env.patchCalls.at(-1)).toEqual({
    id: "adobe",
    body: { status: "completed", completion_reason: "tackled" },
  });
  expect(env.executeCalls).toHaveLength(0);

  // Select reply item -> Ask in chat starts a new session, shows chip, focuses composer, sends nothing.
  await list.getByRole("button", { name: /Confirm Thursday interview time/ }).click();
  await expect(detail.getByRole("heading", { name: "Confirm Thursday interview time", level: 2 })).toBeVisible();
  await detail.getByRole("button", { name: "Ask in chat" }).click();

  await expect.poll(() => env.sessionCreates.length).toBe(1);
  const composer = page.getByRole("textbox", { name: "Message GWiz" });
  await expect(composer).toBeVisible();
  await expect(composer).toBeFocused();
  await expect(page.getByText("Looking at: Interview slot for Thursday")).toBeVisible();
  expect(env.chatMessagePosts).toHaveLength(0);
  expect(env.executeCalls).toHaveLength(0);

  // Sending a user message from that chat carries the action's Gmail thread as view_context.
  await composer.fill("Should I suggest 3:30 pm instead?");
  await page.getByRole("button", { name: "Send message" }).click();
  await expect.poll(() => env.chatMessagePosts.length).toBe(1);
  expect(env.chatMessagePosts[0].body).toMatchObject({
    text: "Should I suggest 3:30 pm instead?",
    view_context: {
      active_service: "gmail",
      selection: [
        {
          kind: "gmail.thread",
          id: "thread-interview",
          subject: "Interview slot for Thursday",
          sender: "Priya Raman",
        },
      ],
    },
  });

  // Return to Actions, fail first send to verify safe copy + retry, then Send reply calls execute once per click.
  await page.getByRole("button", { name: /^Actions(,|$)/ }).click();
  await list.getByRole("button", { name: /Confirm Thursday interview time/ }).click();
  expect(env.executeCalls).toHaveLength(0);

  env.setFailNextExecute(true);
  await detail.getByRole("button", { name: "Send reply" }).click();
  await expect.poll(() => env.executeCalls.length).toBe(1);
  const failedAlert = detail.getByRole("alert");
  await expect(failedAlert).toContainText("Couldn't send your reply.");
  await expect(page.locator("body")).not.toContainText(rawDetailSendError);

  const retryBtn = failedAlert.getByRole("button", { name: "Try again" });
  await retryBtn.click();
  await expect.poll(() => env.executeCalls.length).toBe(2);
  await expect(detail.getByRole("status")).toContainText("Sent to Priya");
  await expect(detail.getByRole("link", { name: "View in Gmail" })).toBeVisible();
  await expect(detail.getByRole("button", { name: "Send reply" })).toHaveCount(0);

  // Scan error never leaks raw backend strings.
  env.data.scan = { status: "error", found_count: 2, last_error: rawScanError };
  await page.getByRole("button", { name: "Refresh actions" }).click();
  const scanAlert = list.getByRole("alert");
  await expect(scanAlert).toContainText("Couldn't check your mail just now.");
  await expect(page.locator("body")).not.toContainText(rawScanError);
});

test("keeps Gmail reader action bar free of raw backend errors", async ({ page }, info) => {
  test.skip(info.project.name !== "desktop-1280", "Gmail thread reader is a desktop side panel.");
  const threadId = "thread-bar-err";
  const thread = {
    id: threadId,
    subject: "Urgent contract review",
    sender: "Legal <legal@example.test>",
    snippet: "Please reply today.",
    message_count: 1,
    unread: true,
    starred: false,
    participants: ["legal@example.test"],
  };
  await page.route("**/panels/gmail/threads?**", (route) => route.fulfill({ json: { threads: [thread] } }));
  await page.route(`**/panels/gmail/threads/${threadId}`, (route) =>
    route.fulfill({
      json: {
        ...thread,
        messages: [
          {
            id: "msg-bar-1",
            sender: thread.sender,
            subject: thread.subject,
            snippet: thread.snippet,
            body: thread.snippet,
            label_ids: [],
          },
        ],
      },
    }),
  );
  await page.route(`**/actions/gmail-insight/${threadId}`, (route) =>
    route.fulfill({ json: { summary: "Legal needs confirmation.", suggestion: "Reply today." } }),
  );
  await page.route(`**/actions/for-thread/${threadId}`, (route) =>
    route.fulfill({
      json: {
        items: [
          makeAction("bar-1", "Confirm contract timeline", 20, {
            thread_id: threadId,
            exec_status: "failed",
            exec_error: rawBarSendError,
            draft: {
              to: ["legal@example.test"],
              cc: [],
              bcc: [],
              subject: "Re: Urgent contract review",
              body: "Confirmed.",
            },
          }),
        ],
      },
    }),
  );

  await page.goto("/");
  await page.getByRole("button", { name: /Urgent contract review/ }).click();
  const bar = page.locator(".gm-action-bar");
  await expect(bar.getByRole("alert")).toContainText("Couldn't send your reply.");
  await expect(bar.getByRole("button", { name: "Try again" })).toBeVisible();
  await expect(page.locator("body")).not.toContainText(rawBarSendError);
});

test("phone Clear all and full-screen detail without tab bar with back navigation", async ({ page }, info) => {
  test.skip(info.project.name !== "mobile-360", "Phone navigation flow.");
  const env = await installIntegrationRoutes(page);

  await page.goto("/");
  await page.getByRole("button", { name: /^Actions(,|$)/ }).click();

  const list = page.getByRole("region", { name: "Actions list" });
  const tabBar = page.getByRole("navigation", { name: "Main" });
  await expect(list).toBeVisible();
  await expect(tabBar).toBeVisible();

  // Clear all completes the digest via the completion PATCH path without opening detail.
  const clearAll = list.getByRole("button", { name: "Clear all", exact: true });
  await clearAll.tap();
  await expect.poll(() => env.patchCalls.length).toBe(1);
  expect(env.patchCalls[0]).toEqual({
    id: "digest",
    body: { status: "completed", completion_reason: "read" },
  });
  expect(env.executeCalls).toHaveLength(0);
  await expect(list.getByRole("button", { name: "To do 3" })).toBeVisible();

  // Opening detail hides the bottom tab bar and keeps sticky Mark done | Send reply + Back button.
  await list.getByRole("button", { name: /Confirm Thursday interview time/ }).click();
  const detail = page.getByRole("region", { name: "Action detail" });
  await expect(detail).toBeVisible();
  await expect(tabBar).toHaveCount(0);
  await expect(detail.getByRole("button", { name: "Mark done" })).toBeVisible();
  await expect(detail.getByRole("button", { name: "Send reply" })).toBeVisible();
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= 360)).toBe(true);

  // Back returns to list and restores the bottom tab bar.
  await detail.getByRole("button", { name: "Back to actions" }).click();
  await expect(list).toBeVisible();
  await expect(tabBar).toBeVisible();
});

function trackSessions(page: Page) {
  const requests: string[] = [];
  page.on("request", request => {
    const path = new URL(request.url()).pathname;
    if (path.startsWith("/sessions")) requests.push(`${request.method()} ${path}`);
  });
  return requests;
}

const startup = ["GET /sessions", "GET /sessions/sess-initial"];
const fresh = ["POST /sessions", "GET /sessions/sess-created-1"];

async function checkPhoneStarters(page: Page) {
  const cards = page.locator(".gw-phone-suggestion-card");
  await expect(cards.locator(".gw-phone-suggestion-title")).toHaveText([
    "Catch up on this week’s unread mail",
    "Find a free hour on Thursday",
    "Files I changed recently",
  ]);
  // Bring each horizontal slide into view, then measure every rendered line.
  for (const card of await cards.all()) {
    await card.evaluate(node => {
      const strip = node.parentElement!;
      const stage = strip.closest<HTMLElement>(".gw-empty-stage--phone")!;
      const bounds = strip.getBoundingClientRect();
      stage.scrollTop += Math.max(0, Math.ceil(bounds.bottom - stage.getBoundingClientRect().bottom));
      strip.scrollLeft += node.getBoundingClientRect().left - bounds.left;
    });
    await expect(card).toBeInViewport({ ratio: 1 });
    await expect.poll(() => card.evaluate(node => {
      const bounds = node.getBoundingClientRect();
      const range = document.createRange();
      range.selectNodeContents(node.querySelector(".gw-phone-suggestion-title")!);
      const lines = Array.from(range.getClientRects());
      return lines.length > 0 && lines.every(line =>
        line.height > 0 && line.width > 0 &&
        line.top >= bounds.top && line.bottom <= bounds.bottom &&
        line.left >= bounds.left && line.right <= bounds.right
      );
    })).toBe(true);
  }
  await page.locator(".gw-phone-cards-strip").evaluate(strip => { strip.scrollLeft = 0; });
}

for (const theme of ["dark", "light"] as const)
test(`New chat retains the empty draft, history and Ask in chat email until send (${theme})`, async ({ page }, info) => {
  await page.addInitScript(mode => localStorage.setItem("gwiz.theme", mode), theme);
  const phone = info.project.name === "mobile-360";
  const env = await installIntegrationRoutes(page, true);
  const requests = trackSessions(page);
  const composer = page.getByRole("textbox", { name: "Message GWiz" });
  const openChats = page.getByRole("button", { name: "Open chats" });
  const actions = page.getByRole("button", { name: /^Actions(,|$)/ });
  const rows = page.locator(".gw-session-row");
  const checkHistory = async (titles: string[]) => {
    if (phone) await openChats.click();
    await expect(rows).toHaveText(titles);
    await expect(rows.first()).toHaveClass(/\bactive\b/);
  };
  const newChat = page.locator(".gw-new-chat");
  await page.goto("/");
  await expect(page).toHaveURL(/\/chat\/sess-initial$/);
  await composer.fill("Keep this draft");
  await actions.click();
  await expect(page.getByRole("region", { name: "Actions list" })).toBeVisible();
  if (phone) await openChats.click();
  await newChat.click();
  await expect(composer).toHaveValue("Keep this draft");
  await expect(composer).toBeVisible();
  await expect(page).toHaveURL(/\/chat\/sess-initial$/);
  expect(requests).toEqual(startup);

  // Ask in chat is hidden below 768px. Seed the context at desktop width,
  // then exercise the phone drawer and send at the original viewport.
  const viewport = page.viewportSize()!;
  if (phone) await page.setViewportSize({ width: 1280, height: 800 });
  await actions.click();
  await page.getByRole("region", { name: "Actions list" })
    .getByRole("button", { name: /Confirm Thursday interview time/ }).click();
  await page.getByRole("button", { name: "Ask in chat" }).click();
  await expect(page).toHaveURL(/\/chat\/sess-created-1$/);
  if (phone) await page.setViewportSize(viewport);
  if (phone) await checkPhoneStarters(page);
  const draft = "Can we move Thursday’s interview to 3 pm?";
  await composer.fill(draft);
  const titles = ["New conversation", "Earlier chat"];
  for (let i = 0; i < 2; i++) {
    await checkHistory(titles);
    await newChat.click();
    await expect(composer).toHaveValue(draft);
    await expect(page.getByText("Looking at: Interview slot for Thursday")).toBeVisible();
    await expect(page).toHaveURL(/\/chat\/sess-created-1$/);
    await expect(page.locator(".gw-chat-notices")).toHaveCount(0);
  }
  const shot = (state: string) => page.screenshot({
    path: info.outputPath(`new-chat-${page.viewportSize()?.width}-${state}-${theme}.png`), animations: "disabled",
  });
  const checkDraft = async () => {
    await expect(page.locator("html")).toHaveAttribute("data-theme", theme);
    await expect(page.getByText("Looking at: Interview slot for Thursday")).toBeInViewport({ ratio: 1 });
    await expect(composer).toHaveValue(draft);
    await expect(composer).toBeInViewport({ ratio: 1 });
    await expect.poll(() => composer.evaluate(field =>
      field.scrollTop === 0 && field.scrollHeight <= field.clientHeight
    )).toBe(true);
    if (phone) {
      const tabs = await page.getByRole("navigation", { name: "Main" }).boundingBox();
      const box = await composer.boundingBox();
      expect(box!.y + box!.height).toBeLessThanOrEqual(tabs!.y);
      for (const button of await page.locator(".gw-composer button:visible").all()) {
        const control = await button.boundingBox();
        expect(control!.width).toBeGreaterThanOrEqual(44);
        expect(control!.height).toBeGreaterThanOrEqual(44);
      }
    }
  };
  await checkDraft();
  await shot("draft");
  if (phone) {
    await checkPhoneStarters(page);
    await page.setViewportSize({ width: 390, height: 844 });
    await checkDraft();
    await shot("draft");
    await page.setViewportSize(viewport);
    await checkDraft();
  }
  await checkHistory(titles);
  if (phone) {
    await shot("history");
    await page.getByRole("button", { name: "Close chats" }).click();
  }
  await composer.fill((draft + "\n").repeat(12));
  await expect.poll(() => composer.evaluate(field => {
    field.scrollTop = field.scrollHeight;
    return field.clientHeight === 160 && field.scrollTop > 0 &&
      getComputedStyle(field).overflowY === "auto";
  })).toBe(true);
  if (phone) await checkPhoneStarters(page);
  await composer.fill(draft);
  await checkDraft();
  expect(requests).toEqual([...startup, ...fresh]);
  await page.getByRole("button", { name: "Send message" }).click();
  await expect(page.getByText(`Answer with context: ${draft}`)).toBeVisible();
  expect(env.chatMessagePosts[0]).toMatchObject({
    url: "/sessions/sess-created-1/messages",
    body: { text: draft, view_context: { selection: [{ kind: "gmail.thread", id: "thread-interview" }] } },
  });
  await page.getByRole("button", { name: "New chat", exact: true }).click();
  await expect(page).toHaveURL(/\/chat\/sess-created-2$/);
  await expect(composer).toHaveValue("");
  await checkHistory(["New conversation", ...titles]);
  expect(requests).toEqual([...startup, ...fresh, "POST /sessions/sess-created-1/messages",
    "POST /sessions", "GET /sessions/sess-created-2"]);
});

function gate() {
  let release!: () => void;
  const ready = new Promise<void>(resolve => { release = resolve; });
  return { ready, release };
}

test("New chat ignores startup clicks and serializes retry through delayed creation and activation", async ({ page }, info) => {
  await installIntegrationRoutes(page);
  const requests = trackSessions(page);
  const initial = gate();
  const create = gate();
  const detail = gate();
  let fail = true;
  await page.route("**/sessions**", async route => {
    const request = route.request();
    const path = new URL(request.url()).pathname;
    if (path === "/sessions/sess-initial") await initial.ready;
    if (path === "/sessions" && request.method() === "POST") {
      if (fail) {
        fail = false;
        return route.fulfill({ status: 400, json: { detail: "Creation failed" } });
      }
      await create.ready;
    }
    if (path === "/sessions/sess-created-1") await detail.ready;
    await route.fallback();
  });
  await page.goto("/");
  await expect.poll(() => requests).toEqual(startup);
  if (info.project.name === "mobile-360") await page.getByRole("button", { name: "Open chats" }).click();
  const button = page.getByRole("button", { name: "New chat", exact: true });
  await button.click();
  initial.release();
  await expect(page.getByText("Earlier answer")).toBeVisible();
  expect(requests).toEqual(startup);
  await button.click();
  await expect(page.getByText("Unable to start a new conversation.")).toBeVisible();
  await expect(page).toHaveURL(/\/chat\/sess-initial$/);
  const burst = () => button.evaluate(element => {
    for (let i = 0; i < 4; i++) (element as HTMLButtonElement).click();
  });
  await burst();
  const pending = [...startup, "POST /sessions", "POST /sessions"];
  await expect.poll(() => requests).toEqual(pending);
  await burst();
  create.release();
  await expect.poll(() => requests).toEqual([...pending, fresh[1]]);
  await burst();
  detail.release();
  await expect(page).toHaveURL(/\/chat\/sess-created-1$/);
  await expect(page.getByRole("textbox", { name: "Message GWiz" })).toBeVisible();
  await expect(page.locator(".gw-chat-notices")).toHaveCount(0);
  expect(requests).toEqual([...pending, fresh[1]]);
});
