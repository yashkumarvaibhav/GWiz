import type { Page } from "@playwright/test";
import type { ActionItem } from "../src/types";
import { USER_STATE, expect, test } from "./fixtures";

test.use({ storageState: USER_STATE, reducedMotion: "reduce" });

const draft = {
  to: ["priya.raman@example.com"],
  cc: [],
  bcc: ["archive@example.com"],
  subject: "Re: Interview slot for Thursday",
  body: "Hi Priya,\n\n3 pm on Thursday works for me. Thank you for moving it.\n\nBest,\nSam",
  in_reply_to: "<anchor@example.com>",
  references: "<first@example.com> <anchor@example.com>",
};

const reply: ActionItem = {
  id: "detail-fixture",
  source: "gmail",
  source_key: "test-thread",
  thread_id: "test-thread",
  kind: "reply_needed",
  status: "pending",
  title: "Confirm Thursday interview time",
  summary: "Priya asks to move Thursday’s interview from 11 am to 3 pm. Same Meet link, about 45 minutes.",
  context: {
    sender: "Priya Raman",
    snippet: "The panel had a clash on Thursday morning. Could you do 3 pm instead of 11?",
  },
  draft,
  chat: [],
  exec_status: "idle",
  source_last_ts: String(Date.parse("2026-12-10T18:42:00Z")),
  created_at: "2026-12-10T18:42:00Z",
  updated_at: "2026-12-10T18:42:00Z",
};

async function openDetail(page: Page, initial: ActionItem, theme = "dark") {
  let item = { ...initial };
  const scan = { status: "idle", found_count: 1 };
  const writes: Array<[string, unknown]> = [];
  let finishSend!: () => void;
  const pendingSend = new Promise<void>((resolve) => { finishSend = resolve; });

  await page.addInitScript((mode) => localStorage.setItem("gwiz.theme", mode), theme);
  await page.route("**/actions/scan", (route) => route.fulfill({ json: scan }));
  await page.route("**/actions", (route) => route.fulfill({
    json: {
      pending: item.status === "pending" ? [item] : [],
      completed: item.status === "completed" ? [item] : [],
      scan,
    },
  }));
  await page.route("**/actions/detail-fixture", async (route) => {
    const patch = route.request().postDataJSON();
    writes.push([route.request().method(), patch]);
    item = { ...item, ...patch };
    if (patch.status === "pending") item.completion_reason = null;
    await route.fulfill({ json: item });
  });
  await page.route("**/actions/detail-fixture/refine", async (route) => {
    writes.push(["rewrite", route.request().postDataJSON()]);
    item = { ...item, ai_draft: "Thursday at 3 works. Thanks!" };
    await route.fulfill({ json: { item } });
  });
  await page.route("**/actions/detail-fixture/execute", async (route) => {
    writes.push(["execute", route.request().postDataJSON()]);
    await pendingSend;
    item = { ...item, exec_status: "sent", status: "completed", completion_reason: "sent" };
    await route.fulfill({ json: { item, sent_message_id: "fake-sent" } });
  });

  await page.goto("/");
  await expect(page.locator("html")).toHaveAttribute("data-theme", theme);
  await page.getByRole("button", { name: /^Actions(,|$)/ }).click();
  await page.getByRole("button", { name: new RegExp(item.title) }).click();
  const pane = page.getByRole("region", { name: "Action detail" });
  await expect(pane.getByRole("heading", { name: item.title })).toBeVisible();
  return { pane, writes, finishSend };
}

for (const theme of ["dark", "light"]) {
  test(`reply detail in ${theme} preserves the edited thread through explicit send`, async ({ page }, info) => {
    const { pane, writes, finishSend } = await openDetail(page, reply, theme);
    const send = pane.getByRole("button", { name: "Send reply" });
    const body = pane.getByLabel("Reply body");
    const change = pane.getByLabel("Change the reply");
    await expect(body).toHaveValue(draft.body);
    await expect(pane.getByRole("link", { name: "Open thread in Gmail" })).toHaveAttribute(
      "href", "https://mail.google.com/mail/#all/test-thread",
    );
    await expect(pane.locator("blockquote")).toContainText("The panel had a clash");
    await expect(pane.getByText(/Priya Raman ·/)).toBeVisible();
    await page.evaluate(() => document.fonts.ready.then(() => undefined));
    const width = page.viewportSize()!.width;
    const name = `action-detail-${width}-${theme}`;
    await expect(send).toBeInViewport({ ratio: 1 });
    await page.screenshot({ path: info.outputPath(`${name}.png`) });
    expect(await pane.evaluate((el) => el.scrollWidth <= el.clientWidth)).toBe(true);
    if (width === 360) {
      const before = await send.boundingBox();
      for (const target of await pane.locator("button:visible, a, input, textarea").all()) {
        expect((await target.boundingBox())!.height).toBeGreaterThanOrEqual(44);
      }
      for (const input of await pane.locator("input, textarea").all()) {
        await expect(input).toHaveCSS("font-size", "16px");
      }
      await change.scrollIntoViewIfNeeded();
      await expect(change).toBeInViewport({ ratio: 1 });
      expect(await send.boundingBox()).toEqual(before);
      await page.screenshot({ path: info.outputPath(`${name}-editor.png`) });
    }

    await pane.getByLabel("To", { exact: true }).fill("new@example.com, second@example.com");
    await pane.getByLabel("Cc", { exact: true }).fill("team@example.com");
    await change.fill("Shorter");
    await pane.getByRole("button", { name: "Rewrite" }).click();
    await expect(body).toHaveValue("Thursday at 3 works. Thanks!");
    await body.fill("Thursday at 3 works for me.");
    expect(writes).toEqual([["rewrite", { instruction: "Shorter" }]]);
    await send.click();
    try {
      await expect(pane.getByRole("button", { name: "Sending…" })).toBeDisabled();
      await expect.poll(() => writes.length).toBe(3);
      expect(writes.slice(1)).toEqual([
        ["PATCH", { draft: {
          ...draft, to: ["new@example.com", "second@example.com"], cc: ["team@example.com"],
          body: "Thursday at 3 works for me.",
        } }],
        ["execute", { idempotency_key: expect.stringMatching(/^detail-fixture-\d+$/) }],
      ]);
    } finally {
      finishSend();
    }
    const status = pane.getByRole("status");
    await expect(status).toContainText("Sent to Priya");
    await expect(status.getByRole("link", { name: "View in Gmail" })).toHaveAttribute(
      "href", "https://mail.google.com/mail/#all/test-thread",
    );
    await expect(send).toHaveCount(0);
    await expect(pane.getByRole("button", { name: "Reopen" })).toBeEnabled();
  });
}

for (const kind of ["reply_needed", "announcement", "action_needed", "bulk_digest"] as const) {
  test(`${kind} completes and reopens without sending`, async ({ page }) => {
    const { pane, writes } = await openDetail(page, { ...reply, kind, draft: kind === "reply_needed" ? draft : null });
    const done = pane.getByRole("button", { name: kind === "bulk_digest" ? "Clear all" : "Mark done" });
    await done.click();
    await pane.getByRole("button", { name: "Reopen" }).click();
    await expect(done).toBeEnabled();
    expect(writes).toEqual([
      ["PATCH", { status: "completed", completion_reason: ["bulk_digest", "announcement"].includes(kind) ? "read" : "tackled" }],
      ["PATCH", { status: "pending" }],
    ]);
  });
}

test("unconfirmed delivery warns before another send", async ({ page }) => {
  const { pane, writes } = await openDetail(page, { ...reply, exec_status: "unknown" });
  await expect(pane.getByRole("status")).toContainText("Not sure it was sent. Check Sent before retrying.");
  await expect(pane.getByRole("button", { name: "Send reply" })).toBeDisabled();
  expect(writes).toEqual([]);
});
