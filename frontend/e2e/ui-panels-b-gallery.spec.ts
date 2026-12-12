import type { Page } from "@playwright/test";
import { expect, test, USER_STATE } from "./fixtures";
test.use({ storageState: USER_STATE, timezoneId: "UTC", reducedMotion: "reduce" });
const dimensions = [
  [1440, 960],
  [1280, 800],
  [1024, 768],
  [768, 1024],
  [390, 844],
  [360, 780],
];
const now = "2026-12-16T16:45:00Z";
const raw = "Traceback INTERNAL_VENDOR_EXCEPTION_994";
const link = "https://example.test/item";
const session = { id: "panel-b", title: "New conversation", created_at: now, updated_at: now };
const prefs = {
  preferred_meeting_duration_minutes: 30,
  preferred_hour_start: 9,
  preferred_hour_end: 18,
  default_timezone: "Asia/Kolkata",
  response_style: "balanced",
};
const files = {
  docs: [
    "Project report draft",
    "OS assignment 3",
    "Cover letter, Adobe",
    "DSA interview notes",
    "Hostel committee minutes",
    "Reading list, winter",
  ],
  sheets: ["Placement tracker", "Mess expenses, Dec", "Experiment results", "Course credits plan"],
  slides: ["Mid-sem presentation", "Hackathon pitch", "DSA study group", "Club orientation", "Internship summary"],
};
async function fixtures(page: Page, missing = false) {
  await page.clock.setFixedTime(new Date(now));
  const requests: unknown[] = [];
  await page.route("**/auth/me", async (route) => {
    const data = await (await route.fetch()).json();
    const scopes = [
      "gmail.modify",
      "tasks",
      "contacts",
      "chat.spaces.readonly",
      "classroom.courses.readonly",
      ...(missing
        ? []
        : [
            "drive",
            "classroom.coursework.students.readonly",
            "classroom.rosters.readonly",
            "classroom.profile.emails",
            "classroom.profile.photos",
          ]),
    ].map((name) => "https://www.googleapis.com/auth/" + name);
    await route.fulfill({
      json: {
        ...data,
        user: { ...data.user, name: "Yash Vaibhav", email: "yash@example.com" },
        scopes,
        recommended_scopes: scopes,
      },
    });
  });
  await page.route("**/sessions**", (r) =>
    r.fulfill({
      json:
        new URL(r.request().url()).pathname === "/sessions"
          ? [session]
          : { session, messages: [], tool_calls: [], pending_confirmation: null },
    }),
  );
  await page.route("**/preferences", (r) =>
    r.fulfill({ json: r.request().method() === "PUT" ? r.request().postDataJSON() : prefs }),
  );
  await page.route("**/memory", (r) =>
    r.fulfill({
      json: {
        total: 5,
        cap: 50,
        entries: [
          ["Full name", "Yash Kumar Vaibhav"],
          ["Signature", "Best, Yash"],
          ["Project partner", "Ananya Iyer, ananya.iyer@example.com"],
          ["OS course", "Operating Systems, CSE231, Prof. Mehta"],
          ["Hostel", "Block H, room 214"],
        ].map(([key, value], i) => ({ key, value, pinned: i < 2, updated_at: now, source: "user" })),
      },
    }),
  );
  await page.route("https://docs.google.com/**", (r) =>
    r.fulfill({
      contentType: "text/html; charset=utf-8",
      body: r.request().url().includes("/presentation/")
        ? "<style>body{margin:0;padding:6%;font:14px system-ui;color:#f4f4f5;background:radial-gradient(circle at 90% 110%,#503f20 25%,#1d1a17 25%)}b{color:#f5c451}h1{font-size:7vw;line-height:1}</style><b>Mid-semester review</b><h1>Fewer tabs, same work</h1>Yash Vaibhav · CSE, Semester 7"
        : r.request().url().includes("/spreadsheets/")
          ? "<style>body{margin:0;color-scheme:light dark}table{font:13px system-ui;border-collapse:collapse;width:100%;text-align:left}td,th{padding:10px;border-bottom:1px solid #8884}th{background:#8882}</style><table><tr><th>Company<th>Stage<th>Next date<tr><td>Northwind Labs<td>Interview<td>Dec 17<tr><td>Adobe<td>Talk<td>Dec 14<tr><td>Contoso<td>Applied<td>—</table>"
          : "<style>body{font:12px/1.6 system-ui;color:#52525b;margin:18px 22px;background:#f4f4f5}b{font-size:18px;color:#27272a}</style><b>Workspace Chat Companion</b><p>1. Introduction. Knowledge workers switch between email, calendars and documents throughout the day. This project explores a shared workspace for those tasks.</p><p>2. Related work. Prior systems focus on individual tools. We study how people move between them.</p>",
    }),
  );
  const contacts = ["Priya Raman", "Aarav Shah", "Ananya Iyer", "Prof. Mehta", "Rohan Das"].map((name, i) => ({
    id: "p" + i,
    name,
    resource_name: "people/p" + i,
    email: name.toLowerCase().replace(" ", ".") + "@example.com",
    phone: "+91 98xxx xxx12",
    organization: "Northwind Labs",
    job_title: "Talent team",
  }));
  const course = {
    id: "c0",
    name: "Operating Systems",
    owner_name: "Prof. Mehta",
    section: "CSE231",
    alternate_link: link,
    coursework: [
      {
        id: "a",
        title: "Assignment 3: Scheduling",
        description: "Implement round robin and MLFQ, then compare waiting times.",
        due: "2026-12-18T17:00:00Z",
        attachments: [
          { title: "assignment3.pdf", link },
          { title: "starter code", link },
        ],
        alternate_link: link,
      },
      { id: "b", title: "Quiz 2: Memory", submission: { state: "TURNED_IN" } },
      { id: "c", title: "Assignment 2: Threads", max_points: 20, submission: { assigned_grade: 18 } },
      { id: "d", title: "Assignment 1: Processes", due: "2026-11-12T12:00:00Z", submission: { state: "CREATED" } },
    ],
    materials: [{ id: "m", title: "Lecture 14 slides" }],
  };
  const tasks = [
    "Submit OS assignment 3",
    "Register for the Adobe talk",
    "Return the library book",
    "Update the placement tracker",
    "Check schedule",
    "Submit draft",
    "Book tickets",
  ].map((title, i) => ({
    id: "t" + i,
    title,
    status: i < 4 ? "needsAction" : "completed",
    tasklist_id: "main",
    web_view_link: link,
    due: ["2026-12-18", "2026-12-20"][i],
    notes: i === 2 ? "Operating System Concepts" : "",
  }));
  const rows: Record<string, Array<{ id: string; [key: string]: unknown }>> = {
    people: contacts,
    tasks,
    classroom: [
      course,
      ...["Machine Learning", "Computer Networks", "Database Systems"].map((name, i) => ({
        ...course,
        name,
        id: "extra" + i,
        section: "CSE" + (310 + i),
      })),
    ],
    chat: [{ id: "room", display_name: "Project team", space_uri: link, space_type: "SPACE" }],
  };
  for (const [service, titles] of Object.entries(files))
    rows[service] = titles.map((title, i) => ({
      id: "f" + i,
      title,
      owner: ["You", "Ananya Iyer", "You", "Rohan Das"][i % 4],
      modified: "2026-12-" + (16 - i) + "T12:00:00Z",
      web_view_link: link,
      preview_link:
        "https://docs.google.com/" +
        (service === "docs" ? "document" : service === "slides" ? "presentation" : "spreadsheets") +
        "/d/f" +
        i +
        "/preview",
    }));
  await page.route("**/panels/generic/**", (r) => {
    const req = r.request(),
      [, , , service, id] = new URL(req.url()).pathname.split("/");
    if (req.method() === "POST") {
      const body = req.postDataJSON();
      requests.push(body);
      const item = { ...contacts[0], ...body, id: "created" };
      contacts.push(item);
      return r.fulfill({ json: { item } });
    }
    const collections =
      service === "tasks"
        ? [{ id: "main", label: "My tasks" }]
        : service === "people"
          ? [
              { id: "contacts", label: "Contacts" },
              { id: "other", label: "Other contacts" },
              { id: "directory", label: "Directory" },
            ]
          : [];
    return r.fulfill({
      json:
        id === "config"
          ? { service }
          : id === "list"
            ? { service, collections, active_collection_id: collections[0]?.id, rows: rows[service] }
            : { service, item: rows[service].find((row) => row.id === id) },
    });
  });
  await page.route("**/panels/tasks/**", (r) => {
    const data = r.request().postDataJSON();
    requests.push(data);
    if (r.request().url().endsWith("/status")) tasks.at(-1)!.status = data.completed ? "completed" : "needsAction";
    else tasks.push({ ...tasks[0], ...data, id: "new" });
    return r.fulfill({ json: { item: tasks.at(-1) } });
  });
  const messages = [
    "I pushed the scheduler code. Can someone check the plots?",
    "On it after class. Report is in the shared folder.",
    "I’ll write the results section tonight.",
  ].map((text, i) => ({
    id: "msg" + i,
    text,
    is_self: i === 2,
    sender_name: ["Ananya", "Rohan", "Yash"][i],
    create_time: "2026-12-16T16:" + (12 + i * 4) + ":00Z",
    attachment_names: [],
    link_labels: [],
  }));
  await page.route("**/panels/chat/spaces/room/messages", (r) => {
    if (r.request().method() === "POST") {
      const payload = r.request().postDataJSON();
      requests.push(payload);
      return r.fulfill({ json: { ...messages[2], ...payload, id: "sent" } });
    }
    return r.fulfill({ json: { space_id: "room", members: [{}, {}, {}, { is_self: true }], messages } });
  });
  return requests;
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
async function settings(page: Page) {
  await page.getByRole("button", { name: /Account menu|Account and settings/ }).click();
  await page.getByRole("menuitem", { name: "Settings" }).click();
  return page.getByRole("dialog", { name: "Settings" });
}
for (const [width, height] of dimensions)
  for (const theme of ["dark", "light"]) {
    test(`Workspace apps ${width} ${theme}`, async ({ page }, info) => {
      test.skip(width < 768 !== (info.project.name === "mobile-360"));
      test.setTimeout(60000);
      page.setDefaultTimeout(5000);
      const requests = await fixtures(page);
      await page.setViewportSize({ width, height });
      await page.addInitScript((mode) => localStorage.setItem("gwiz.theme", mode), theme);
      await page.goto("/");
      if (width === 1280) await page.getByRole("button", { name: "Collapse sidebar" }).click();
      const panel = page.locator(".panel-b");
      const button = (name: string) => panel.getByRole("button", { name, exact: true });
      const shot = async (name: string) => {
        await page.mouse.move(0, 0);
        await page.evaluate(() => document.fonts.ready);
        expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(width);
        await expect(page.locator("body")).not.toContainText(raw);
        await page.screenshot({
          animations: "disabled",
          path: info.outputPath(`ui-panels-b-${width}-${theme}-${name}.png`),
        });
        if (width < 768) {
          const small = await panel
            .locator("button:visible,a:visible,input:visible,select:visible,textarea:visible")
            .evaluateAll((nodes) =>
              nodes
                .filter((node) => {
                  const b = node.getBoundingClientRect();
                  return b.width < 43.99 || b.height < 43.99;
                })
                .map((n) => n.outerHTML.slice(0, 110)),
            );
          expect.soft(small, name).toEqual([]);
        }
      };
      const dialog = await settings(page);
      await dialog.getByRole("button", { name: "Save", exact: true }).click();
      await expect(dialog.getByRole("status")).toHaveText("Saved");
      await shot("preferences");
      const next = theme === "dark" ? "Light" : "Dark";
      await dialog.getByRole("button", { name: next, exact: true }).click();
      await expect(page.locator("html")).toHaveAttribute("data-theme", next.toLowerCase());
      await dialog.getByRole("button", { name: /^(Match system|System)$/ }).click();
      expect(await page.evaluate(() => localStorage.getItem("gwiz.theme"))).toBe("system");
      await dialog.getByRole("button", { name: theme === "dark" ? "Dark" : "Light", exact: true }).click();
      await dialog.getByRole("tab", { name: "Memory" }).click();
      await expect(dialog.getByText("5 of 50 used")).toBeVisible();
      await shot("memory");
      await dialog.getByRole("tab", { name: "Account" }).click();
      await expect(dialog.getByText(/signed in with Google/)).toBeVisible();
      await shot("account");
      await dialog.getByRole("button", { name: "Close settings" }).click();
      await workspace(page, width);
      await select(page, width, "Docs");
      await expect(panel.getByText(files.docs[0])).toBeVisible();
      await shot("docs-list");
      await panel.getByText(files.docs[0]).click();
      await expect(panel.frameLocator("iframe").getByText("Workspace Chat Companion")).toBeVisible();
      if (width >= 1024) await expect(page.locator(".gw-context-chip")).toContainText(files.docs[0]);
      await shot("docs-preview");
      for (const service of ["Sheets", "Slides"]) {
        await select(page, width, service);
        await expect(panel.locator(".pb-grid .pb-file")).toHaveCount(service === "Sheets" ? 4 : 5);
        await shot(service.toLowerCase() + "-grid");
        await panel.locator(".pb-grid .pb-main").first().click();
        await expect(panel.getByRole("link", { name: "Open in " + service })).toBeVisible();
        await expect(
          panel.frameLocator("iframe").getByText(service === "Slides" ? "Mid-semester review" : "Northwind Labs"),
        ).toBeVisible();
        await expect(panel.frameLocator("iframe").locator("body")).toContainText(
          service === "Slides" ? "Yash Vaibhav · CSE" : "—",
        );
        await shot(service.toLowerCase() + "-preview");
      }
      await select(page, width, "Contacts");
      await expect(panel.getByText("Priya Raman")).toBeVisible();
      await shot("contacts-list");
      await panel.getByText("Priya Raman").click();
      await expect(panel.getByText("Schedule a meeting")).toBeVisible();
      await shot("contact-card");
      await button("Create contact").click();
      const form = panel.getByRole("dialog", { name: "Create contact" });
      await form.getByLabel("Name").fill("Alex Lee");
      await form.getByLabel("Email").fill("alex@example.test");
      await shot("create-contact");
      await form.getByRole("button", { name: "Save" }).click();
      await expect(panel.getByText("Alex Lee")).toBeVisible();
      expect(requests).toContainEqual({
        name: "Alex Lee",
        email: "alex@example.test",
        phone: "",
        organization: "",
      });
      await select(page, width, "Classroom");
      await expect(panel.getByText("Operating Systems")).toBeVisible();
      await shot("classes");
      await panel.getByText("Operating Systems").click();
      await panel.getByRole("tab", { name: "Classwork" }).click();
      await expect(panel.getByText("assignment3.pdf")).toBeVisible();
      await shot("classwork");
      await select(page, width, "Google Chat");
      await panel.getByText("Project team").click();
      await expect(panel.getByText(/scheduler code/)).toBeVisible();
      await shot("space");
      await panel.getByLabel("Message Project team").fill("Ready for review");
      await button("Send message").click();
      await expect(panel.getByText("Ready for review")).toBeVisible();
      expect(requests).toContainEqual({ text: "Ready for review" });
      await select(page, width, "Tasks");
      await expect(button("Completed (3)")).toBeVisible();
      await shot("tasks");
      await button("Add a task").click();
      await panel.getByPlaceholder("Title").fill("Review the report");
      await panel.getByLabel("Due date").fill("2026-12-19");
      await shot("add-task");
      await button("Add").click();
      await expect(panel.getByText("Review the report")).toBeVisible();
      expect(requests).toContainEqual({ title: "Review the report", notes: "", due: "2026-12-19" });
      await button("Mark complete").last().click();
      await expect(button("Completed (4)")).toBeVisible();
      await expect.poll(() => requests).toContainEqual({ completed: true });
    });
  }
test("Permission notices and safe errors across Workspace and Settings", async ({ page }) => {
  await fixtures(page, true);
  await page.route("**/preferences", (r) => r.fulfill({ status: 500, json: { detail: raw } }));
  await page.route("**/panels/generic/*/list**", (r) => r.fulfill({ status: 500, json: { detail: raw } }));
  await page.goto("/");
  const dialog = await settings(page);
  await expect(dialog.getByText("Failed to load preferences.")).toBeVisible();
  await expect(page.locator("body")).not.toContainText(raw);
  await page.route("**/auth/scope_upgrade", (route) => route.fulfill({ status: 500, json: { detail: raw } }));
  await dialog.getByRole("tab", { name: "Account" }).click();
  const upgrade = page.waitForRequest("**/auth/scope_upgrade");
  await dialog.getByRole("button", { name: "Reconnect" }).click();
  expect((await upgrade).postDataJSON().scopes).toContain("https://www.googleapis.com/auth/contacts");
  await expect(dialog.getByRole("alert")).toContainText("Couldn’t reconnect");
  await expect(page.locator("body")).not.toContainText(raw);
  await page.route("**/auth/logout", (route) => route.fulfill({ status: 500, json: { detail: raw } }));
  await dialog.getByRole("button", { name: "Sign out" }).click();
  await expect(dialog.getByText("Couldn’t sign out. Try again.")).toBeVisible();

  await expect(page.locator("body")).not.toContainText(raw);
  await dialog.getByRole("button", { name: "Close settings" }).click();
  const width = page.viewportSize()!.width;
  await workspace(page, width);
  const panel = page.locator(".panel-b");
  for (const name of ["Docs", "Sheets", "Slides", "Contacts", "Classroom", "Google Chat", "Tasks"]) {
    await select(page, width, name);
    if (["Docs", "Sheets", "Slides"].includes(name))
      await expect(panel.getByText("Grant Drive access", { exact: true })).toBeVisible();
    else await expect(panel.getByRole("alert")).toContainText("Unable to load");
    if (name === "Classroom") await expect(panel.getByText("Grant teacher access")).toBeVisible();
    await expect(page.locator("body")).not.toContainText(raw);
  }
});
