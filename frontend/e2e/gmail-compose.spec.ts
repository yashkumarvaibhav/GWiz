import type { Request } from "@playwright/test";
import { USER_STATE, expect, test } from "./fixtures";

test.use({ storageState: USER_STATE });

const sender = "Professor <prof@example.test>";
const thread = {
  id: "compose-test", subject: "Project report", sender, snippet: "Please review.",
  message_count: 1, unread: false, starred: false, participants: [sender],
};

test.beforeEach(async ({ page }) => {
  await page.route("**/panels/gmail/threads?**", route => route.fulfill({ json: { threads: [thread] } }));
  await page.route(`**/panels/gmail/threads/${thread.id}`, route => route.fulfill({
    json: {
      ...thread,
      messages: [{
        id: "source", sender, subject: thread.subject, body: thread.snippet, snippet: thread.snippet,
        label_ids: [], rfc_message_id: "<source@example.test>",
      }],
    },
  }));
});

for (const theme of ["dark", "light"]) {
  test(`compose in ${theme} with an attachment and explicit Send`, async ({ page }, info) => {
    const mobile = info.project.name === "mobile-360";
    const requests: Request[] = [];
    await page.route("**/panels/gmail/send*", route => {
      requests.push(route.request());
      return route.fulfill({ json: { thread_id: "fake-sent" } });
    });
    await page.addInitScript(mode => localStorage.setItem("gwiz.theme", mode), theme);
    await page.goto("/");
    await expect(page.locator("html")).toHaveAttribute("data-theme", theme);
    if (mobile) await page.locator(".gw-phone-tabbar").getByRole("button", { name: "Workspace" }).click();
    await page.getByTitle("Compose a new email").click();
    const card = page.getByRole("dialog", { name: "New message" });
    const to = card.getByLabel("To recipients");
    await expect(to).toBeFocused();
    await expect(to).toHaveCSS("outline-style", "solid");
    await to.fill("prof@example.test");
    await card.getByLabel("Subject").fill("Project report draft");
    await card.getByLabel("Message body").fill(
      "Dear Professor Mehta,\n\nThe draft of our project report is in the course folder. We would be grateful for any comments before Friday.\n\nRegards,\nYash",
    );
    const files = card.locator('input[type="file"]');
    await files.setInputFiles({ name: "report-draft-v3.pdf", mimeType: "application/pdf", buffer: Buffer.alloc(1258291) });
    await expect(card.getByText("1.2 MB")).toBeVisible();
    await expect(card).toBeInViewport({ ratio: 1 });
    expect(await card.evaluate(el => el.scrollWidth <= el.clientWidth)).toBe(true);
    if (!mobile) {
      await page.evaluate(() => document.fonts.ready);
      const name = `gmail-compose-1280-${theme}.png`;
      const path = info.outputPath(name);
      await page.screenshot({ path, animations: "disabled" });
      await info.attach(name, { path, contentType: "image/png" });
    }
    await card.getByLabel("Minimize compose").click();
    await page.getByLabel("Expand compose").click();
    await expect(to).toHaveValue("prof@example.test");
    await card.getByLabel("Remove report-draft-v3.pdf").click();
    await expect(card.getByText("1.2 MB")).toHaveCount(0);
    await files.setInputFiles({ name: "notes.txt", mimeType: "text/plain", buffer: Buffer.from("Fake notes") });
    for (const label of ["Cc", "Bcc"]) {
      await card.getByRole("button", { name: label, exact: true }).click();
      await card.getByLabel(label + " recipients", { exact: true }).fill(label + "@example.test");
    }
    expect(requests).toHaveLength(0);
    await card.getByRole("button", { name: "Send", exact: true }).click();
    await expect(page.getByText("Message sent", { exact: true })).toBeVisible();
    expect(requests).toHaveLength(1);
    expect(requests[0].method()).toBe("POST");
    expect(requests[0].url()).toMatch(/\/panels\/gmail\/send-with-attachments$/);
    for (const value of ["notes.txt", "Fake notes", "Cc@example.test", "Bcc@example.test"]) {
      expect(requests[0].postDataBuffer()?.toString()).toContain(value);
    }
  });
}

test("forward and reply keep their prefills and thread metadata", async ({ page }, info) => {
  test.skip(info.project.name !== "desktop-1280", "Desktop thread reader");
  const requests: Request[] = [];
  await page.route("**/panels/gmail/send*", route => {
    requests.push(route.request());
    return route.fulfill({ json: { thread_id: thread.id } });
  });
  await page.goto("/");
  await page.getByRole("button", { name: /Project report/ }).first().click();
  await page.locator(".gm-reader-actions").getByText("Forward").click();
  const forward = page.getByRole("dialog", { name: "Forward" });
  await expect(forward.getByLabel("To recipients")).toBeFocused();
  await expect(forward.getByLabel("Subject")).toHaveValue("Fwd: Project report");
  await expect(forward.getByLabel("Message body")).toHaveValue(/Forwarded message/);
  await forward.getByLabel("Discard draft").click();
  await page.locator(".gm-reader-actions").getByText("Reply").click();
  const reply = page.getByRole("dialog", { name: "Reply" });
  await expect(reply.getByLabel("Message body")).toBeFocused();
  await expect(reply.getByLabel("Subject")).toHaveValue("Re: Project report");
  expect(requests).toHaveLength(0);
  await reply.getByRole("button", { name: "Send", exact: true }).click();
  await expect(reply).toHaveCount(0);
  expect(requests).toHaveLength(1);
  expect(requests[0].url()).toMatch(/\/panels\/gmail\/send$/);
  expect(requests[0].postDataJSON()).toMatchObject({
    thread_id: thread.id, to: ["prof@example.test"], in_reply_to: "<source@example.test>",
    references: "<source@example.test>",
  });
});
