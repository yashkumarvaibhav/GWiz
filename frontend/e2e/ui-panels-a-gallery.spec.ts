import type { Page } from "@playwright/test";
import { test, expect, USER_STATE } from "./fixtures";

test.use({ storageState: USER_STATE, timezoneId: "UTC" });
const dimensions = [
  [1440, 900],
  [1280, 800],
  [1024, 768],
  [768, 1024],
  [390, 844],
  [360, 780],
];
const stamp = "2026-12-17T18:50:00Z";
const session = { id: "panels", title: "Plan my Thursday", created_at: stamp, updated_at: stamp };
const draft = {
  id: "prep",
  session_id: session.id,
  argv: [],
  risk_class: "write",
  status: "pending",
  created_at: stamp,
  preview: {
    kind: "calendar.event_invite",
    summary: "Interview prep",
    title: "Interview prep",
    start: "2026-12-17T13:30:00Z",
    end: "2026-12-17T14:30:00Z",
    calendar_id: "primary",
    when_label: "Thursday, Dec 17 · 1:30 – 2:30 pm",
  },
};
const threads = [
  ["Priya Raman", "Interview slot for Thursday", "Could you do 3 pm instead of 11? The panel moved…", "18:42"],
  [
    "Placement Cell",
    "Pre-placement talk: Adobe, Monday 4 pm",
    "Register by Sunday night using the form below…",
    "16:10",
  ],
  ["Prof. Mehta", "Project report due Friday", "Please share the draft in the course folder.", "13:05"],
  ["GitHub", "Run succeeded on master", "All 6 jobs passed.", "11:20"],
  ["Aarav Shah", "Notes from the DSA mock", "Here are the three questions we covered.", "10:20"],
  ["Google Drive", "Ananya shared “OS assignment 3”", "Ananya Iyer has invited you to edit a document.", "09:55"],
  ["Rohan Das", "Placement tracker", "I’ve updated the dates for next week.", "09:12"],
  ["Library", "Reminder to renew your books", "Your loans are due tomorrow.", "08:55"],
  ["Campus newsletter", "This week on campus", "Events, workshops and club meetings.", "08:15"],
].map(([name, subject, snippet, time], index) => ({
  id: "mail" + index,
  sender: name + " <" + name.split(" ")[0].toLowerCase() + "@example.com>",
  subject,
  snippet,
  date: "2026-12-17T" + time + ":00Z",
  participants: [name, "Yash"],
  message_count: index ? 1 : 2,
  unread: index < 3,
  starred: false,
}));
const events = [
  ["DSA class", "17", "10:00", "11:00", "courses"],
  ["OS lab", "14", "14:00", "15:30", "courses"],
  ["Adobe prep", "15", "11:00", "12:00", "study"],
  ["Project sync", "16", "09:30", "10:30", "courses"],
  ["Gym", "16", "16:00", "17:00", "personal"],
  ["Interview with Priya", "17", "15:00", "15:45", "primary"],
  ["Report writing", "18", "10:00", "12:00", "primary"],
].map(([title, day, start, end, calendar_id], index) => ({
  id: "event" + index,
  title,
  calendar_id,
  start: `2026-12-${day}T${start}:00Z`,
  end: `2026-12-${day}T${end}:00Z`,
  attendee_count: 0,
  is_all_day: false,
  location: index ? "" : "LHC 102",
  recurrence: [],
  description: "",
  attendees: [],
}));
const image =
  "data:image/svg+xml," +
  encodeURIComponent(
    '<svg xmlns="http://www.w3.org/2000/svg" width="720" height="960"><rect width="720" height="960" fill="#fafafa"/><rect x="55" y="60" width="72" height="10" fill="#ff7438"/><text x="55" y="145" font-family="sans-serif" font-size="46" font-weight="bold">Project report draft</text><text x="55" y="200" fill="#52525b" font-family="sans-serif" font-size="24">Semester 7 · December 2026</text><path fill="#cfe0ff" d="M55 280H660V550H55z"/><path fill="#416aa4" d="M55 485L280 370L406 460L660 312V550H55Z"/><path stroke="#d4d4d8" stroke-width="14" d="M55 636h600M55 675h550M55 714h582M55 753h410"/></svg>',
  );
const files = [
  ["Semester 7", "folder"],
  ["Operating Systems", "folder"],
  ["Placements", "folder"],
  ["Project report draft", "document"],
  ["Placement tracker", "spreadsheet"],
  ["Mid-sem presentation", "presentation"],
  ["Offer letter.pdf", "pdf"],
  ["OS assignment 3", "document"],
  ["Reading list", "document"],
].map(([name, type], i) => ({
  id: "file" + i,
  name,
  mime_type: type === "pdf" ? "application/pdf" : "application/vnd.google-apps." + type,
  is_folder: type === "folder",
  modified_time: stamp,
  owner_name: i === 7 ? "Ananya" : "Yash",
  parent_ids: [],
  thumbnail_link: i === 3 ? image : null,
  web_view_link: "https://drive.example.test/" + i,
  export_links: {},
  owners: [],
  description: "Project files",
}));
const raw = "Traceback: INTERNAL_VENDOR_EXCEPTION_991";
async function fixtures(page: Page) {
  await page.clock.setFixedTime(new Date(stamp));
  await page.route("**/auth/me", async (route) => {
    const response = await route.fetch();
    const data = await response.json();
    await route.fulfill({
      json: {
        ...data,
        user: { ...data.user, name: "Yash Vaibhav", email: "yash@example.com" },
        scopes: [
          ...(data.recommended_scopes ?? data.scopes),
          "https://www.googleapis.com/auth/drive",
          "https://www.googleapis.com/auth/calendar.events",
        ],
      },
    });
  });
  await page.route("**/sessions?**", (route) => route.fulfill({ json: [session] }));
  await page.route("**/sessions/panels", (route) => route.fulfill({ json: { session, messages: [], tool_calls: [] } }));
  await page.route("**/actions/gmail-insight/*", (route) =>
    route.fulfill({
      json: {
        summary: "Priya asks to move Thursday’s interview from 11 am to 3 pm.",
        suggestion: "confirm 3 pm and add it to your calendar.",
      },
    }),
  );
  await page.route("**/actions/for-thread/*", (route) => route.fulfill({ json: { items: [] } }));
  await page.route("**/panels/gmail/threads?**", (route) => route.fulfill({ json: { threads } }));
  await page.route("**/panels/gmail/threads/mail0", (route) =>
    route.fulfill({
      json: {
        ...threads[0],
        messages: [
          {
            ...threads[0],
            id: "first",
            sender: "You",
            date: "2026-12-10",
            snippet: "Thanks Priya, Thursday 11 am works. See you then.",
            label_ids: ["SENT"],
          },
          {
            ...threads[0],
            id: "last",
            body: "Hi Yash,\n\nThe panel had a clash on Thursday morning. Could you do 3 pm instead of 11? Same Meet link, about 45 minutes.\n\nSorry for the late change.\nPriya",
            label_ids: [],
          },
        ],
      },
    }),
  );
  const updates: string[][] = [];
  await page.route("**/panels/gmail/threads/*/modify", (route) => {
    updates.push(route.request().postDataJSON().remove_label_ids);
    return route.fulfill({ json: { id: "mail0" } });
  });
  await page.route("**/panels/calendar/calendars", (route) =>
    route.fulfill({
      json: {
        calendars: ["courses", "study", "primary", "personal"].map((id) => ({
          id,
          summary: id,
          access_role: "owner",
          primary: id === "primary",
          selected: true,
        })),
      },
    }),
  );
  await page.route("**/panels/calendar/events?**", (route) => {
    const id = new URL(route.request().url()).searchParams.get("calendar_id");
    return route.fulfill({ json: { events: events.filter((item) => item.calendar_id === id) } });
  });
  await page.route("**/panels/calendar/events/*", (route) =>
    route.fulfill({ json: events.find((item) => route.request().url().includes(item.id)) }),
  );
  await page.route("**/panels/drive/about", (route) =>
    route.fulfill({ json: { storage_used: 5.7 * 1024 ** 3, storage_limit: 15 * 1024 ** 3 } }),
  );
  await page.route("**/panels/drive/files?**", (route) =>
    route.fulfill({
      json: { files: route.request().url().includes("parent_id=file0") ? files.slice(1) : files.slice(0, 1) },
    }),
  );
  await page.route("**/panels/drive/files/*", (route) =>
    route.fulfill({ json: files.find((file) => route.request().url().endsWith(file.id)) }),
  );
  return updates;
}
async function workspace(page: Page, width: number) {
  if (width < 1024) await page.getByRole("button", { name: "Workspace", exact: true }).click();
  await expect(page.locator(".gm-shell")).toBeVisible();
}
async function select(page: Page, width: number, name: string) {
  if (width < 768)
    await page.getByRole("navigation", { name: "Apps" }).getByRole("button", { name, exact: true }).click();
  else if (width < 1280) {
    await page.locator(".gw-ws-menu-trigger").click();
    await page.getByRole("menuitemradio", { name, exact: true }).click();
  } else await page.getByRole("tab", { name, exact: true }).click();
}
for (const [width, height] of dimensions)
  for (const theme of ["dark", "light"]) {
    test(`Workspace ${width} ${theme}`, async ({ page }, info) => {
      test.skip(width < 768 !== (info.project.name === "mobile-360"));
      test.setTimeout(60000);
      page.setDefaultTimeout(5000);
      const updates = await fixtures(page);
      await page.addInitScript((mode) => localStorage.setItem("gwiz.theme", mode), theme);
      await page.setViewportSize({ width, height });
      await page.goto("/");
      if (width === 1280) await page.getByRole("button", { name: "Collapse sidebar" }).click();
      await workspace(page, width);
      const button = (name: string) => page.getByRole("button", { name, exact: true });
      async function shot(name: string) {
        await page.evaluate(() => document.fonts.ready);
        expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(width);
        await expect(page.getByText(raw)).toHaveCount(0);
        await page.screenshot({
          animations: "disabled",
          path: info.outputPath(`ui-panels-a-${width}-${theme}-${name}.png`),
        });
      }
      await expect(page.locator(".gm-row")).toHaveCount(threads.length);
      if (width < 768) {
        const compose = await button("Compose").boundingBox();
        const tabs = await page.locator(".gw-phone-tabbar").boundingBox();
        expect(compose!.y + compose!.height).toBeLessThan(tabs!.y);
      }
      await shot("gmail-list");
      await page.locator(".gm-row-main").first().click();
      await expect(page.locator(".gmail-insight")).toContainText("Suggested:");
      if (width >= 1024) await expect(page.locator(".gw-context-chip")).toContainText(threads[0].subject);
      await shot("gmail-reader");
      await button("Archive conversation").click();
      await expect.poll(() => updates).toContainEqual(["INBOX"]);
      await expect(page.locator(".gm-row")).toHaveCount(threads.length - 1);
      await button("Compose").click();
      const compose = page.getByRole("dialog", { name: "New message" });
      await compose.getByLabel("To recipients").fill("prof@example.test");
      await compose.getByLabel("Subject").fill("Project report draft");
      await compose
        .getByLabel("Message body")
        .fill(
          "Dear Professor Mehta,\n\nThe draft of our project report is in the course folder. We would be grateful for any comments before Friday.\n\nRegards,\nYash",
        );
      await compose
        .locator("input[type=file]")
        .setInputFiles({ name: "report-draft-v3.pdf", mimeType: "application/pdf", buffer: Buffer.alloc(1258291) });
      await shot("gmail-compose");
      await compose.getByLabel("Discard draft").click();
      await select(page, width, "Calendar");
      const cal = page.locator(".cal-shell");
      const view = async (name: string) => cal.getByRole("button", { name, exact: true }).click();
      await view("Week");
      await expect(cal.getByText("DSA class", { exact: true })).toBeVisible();
      await shot("calendar-week");
      await view("Day");
      await expect(cal.getByText("Interview with Priya", { exact: true })).toBeVisible();
      if (width >= 768) {
        await cal.getByText("Interview with Priya", { exact: true }).click();
        const details = cal.getByRole("dialog", { name: "Event details" });
        await expect(details).toContainText("Interview with Priya");
        await details.getByLabel("Close", { exact: true }).click();
        if (width >= 1024) await expect(page.locator(".gw-context-chip")).toContainText("Interview with Priya");
      }
      await shot("calendar-day");
      await view("Month");
      await expect(cal.locator(".cal-month-cell")).toHaveCount(42);
      await shot("calendar-month");
      await view("New event");
      const dialog = page.getByRole("dialog", { name: "Create event" });
      await dialog.getByLabel("Event title").fill("Report review");
      await dialog.getByLabel("Location").fill("LHC 102");
      await shot("calendar-create");
      await dialog.getByLabel("Close", { exact: true }).click();
      await select(page, width, "Drive");
      await button("Semester 7").click();
      await expect(button("Project report draft")).toBeVisible();
      await expect(page.locator(".files-ask")).toBeVisible();
      await page.mouse.move(0, 0);
      await shot("drive-grid");
      if (width === 1440) {
        await page.getByRole("combobox", { name: "Filter by owner" }).selectOption({ label: "Ananya" });
        await expect(page.locator(".files-open")).toHaveCount(1);
        await page.getByRole("combobox", { name: "Filter by owner" }).selectOption("");
      }
      await button("List layout").click();
      await shot("drive-list");
      await button("Project report draft").click();
      const preview = page.getByRole("dialog", { name: "Preview of Project report draft" });
      await expect(preview).toBeVisible();
      await shot("drive-preview");
      if (width === 1440) {
        await preview.getByLabel("Next file").click();
        const next = page.getByRole("dialog", { name: "Preview of Placement tracker" });
        await expect(next).toBeVisible();
        await next.getByLabel("Previous file").click();
        await expect(preview).toBeVisible();
      }
      await preview.getByRole("button", { name: "Share Project report draft with the assistant" }).click();
      await preview.getByLabel("Close preview").click();
      await expect(page.getByRole("checkbox", { name: "Share Project report draft with the assistant" })).toBeChecked();
      if (width >= 1024) await expect(page.locator(".gw-context-chip")).toContainText("Project report draft");
      await page.route("**/sessions/panels", (route) =>
        route.fulfill({
          json: {
            session,
            messages: [
              { id: "ask", role: "user", content: "Block an hour before the interview so I can prepare.", ts: stamp },
              {
                id: "answer",
                role: "assistant",
                content: "You’re free from 1 to 3 pm. I picked 1:30–2:30 so you have a break before the call.",
                ts: stamp,
              },
            ],
            tool_calls: [],
            pending_confirmation: draft,
          },
        }),
      );
      await page.reload();
      await workspace(page, width);
      await select(page, width, "Calendar");
      await view("Week");
      await expect(cal.getByText("Waiting for you")).toHaveCSS("visibility", "visible");
      await expect(cal.locator(".cal-event-block[data-tint=pending]")).toHaveCSS("border-top-style", "dashed");
      const pendingBlock = cal.locator(".cal-event-block[data-tint=pending]");
      await expect(pendingBlock).toBeInViewport();
      expect(await pendingBlock.evaluate((el) => el.scrollHeight <= el.clientHeight + 1)).toBe(true);
      await shot("calendar-pending");
    });
  }
test("Workspace failures keep provider details private", async ({ page }, info) => {
  test.skip(info.project.name !== "desktop-1280");
  await fixtures(page);
  await page.route("**/panels/**", (route) => route.fulfill({ status: 500, json: { detail: raw } }));
  await page.goto("/");
  for (const service of ["Gmail", "Calendar", "Drive"]) {
    if (service !== "Gmail") await select(page, 1280, service);
    await expect(page.locator(".panel-a .gw-notice")).toBeVisible();
    await expect(page.locator("body")).not.toContainText(raw);
  }
});

test("approval replaces the local dashed event with the saved Calendar event", async ({ page }, info) => {
  test.skip(info.project.name !== "desktop-1280");
  await fixtures(page);
  let approved = false;
  await page.route("**/sessions/panels", (route) =>
    route.fulfill({
      json: {
        session,
        messages: [{ id: "msg", role: "user", content: "Schedule interview prep", ts: stamp }],
        tool_calls: [],
        pending_confirmation: draft,
      },
    }),
  );
  await page.route("**/panels/calendar/events?**", (route) =>
    route.fulfill({
      json: {
        events:
          approved && route.request().url().includes("calendar_id=primary")
            ? [{ ...events[0], ...draft.preview, id: "saved", status: "confirmed" }]
            : [],
      },
    }),
  );
  await page.route("**/confirmations/prep/approve", (route) => {
    approved = true;
    return route.fulfill({
      json: {
        session,
        assistant_message: { id: "approved", role: "assistant", content: "Added Interview prep.", ts: stamp },
        tool_calls: [],
        confirmation: { ...draft, status: "approved" },
        pending_confirmation: null,
      },
    });
  });
  await page.goto("/");
  await select(page, 1280, "Calendar");
  const block = page.locator(".cal-event-block");
  await expect(block).toContainText("Waiting for you");
  await page.getByRole("button", { name: "Add event", exact: true }).click({ timeout: 5000 });
  await expect(block).toContainText("Interview prep");
  await expect(block).not.toContainText("Waiting for you");
  await expect(block).toHaveCSS("border-top-style", "none");
  expect(approved).toBe(true);
});

test("a failed send preserves the draft and exposes only the safe notice", async ({ page }, info) => {
  test.skip(info.project.name !== "desktop-1280");
  await fixtures(page);
  await page.route("**/panels/gmail/send", (route) => route.fulfill({ status: 500, json: { detail: raw } }));
  await page.goto("/");
  await page.getByTitle("Compose a new email").click();
  const card = page.getByRole("dialog", { name: "New message" });
  await card.getByLabel("To recipients").fill("test@example.test");
  await card.getByLabel("Subject").fill("A subject");
  await card.getByLabel("Message body").fill("Keep this draft");
  await card.getByRole("button", { name: "Send", exact: true }).click();
  await expect(card.getByRole("alert")).toContainText("Unable to send");
  await expect(card.getByLabel("Message body")).toHaveValue("Keep this draft");
  await expect(page.locator("body")).not.toContainText(raw);
});
