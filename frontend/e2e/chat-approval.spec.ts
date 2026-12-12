import { USER_STATE, expect, test } from "./fixtures";

type MutableState = {
  actionCount: number;
  omitGmailScope: boolean;
  triggerReconnect409: boolean;
  confirmationMode: "none" | "email-edit" | "calendar-retry" | "non-editable" | "cancel-test";
  calendarFailOnce: boolean;
  holdMessageMs: number;
  busyFailOnce: boolean;
  clarificationFailOnce: boolean;
  confirmRequests: Array<{ url: string; method: string; body: unknown }>;
  messagePosts: Array<{ content: string; view_context: unknown }>;
  tlxPosts: Array<Record<string, unknown>>;
};

async function installChatBehaviorRoutes(page: import("@playwright/test").Page, state: MutableState) {
  const now = new Date().toISOString();

  const buildSessionSummary = (id: string, title: string) => ({
    id,
    title,
    created_at: now,
    updated_at: now,
  });

  const emailConfirmation = {
    id: "conf-email-1",
    session_id: "sess-behavior",
    argv: ["gws", "gmail", "send"],
    risk_class: "write",
    status: "pending",
    created_at: now,
    preview: {
      kind: "gmail.send",
      mode: "reply",
      summary: "Send email reply",
      to: ["priya@example.com"],
      subject: "Re: Thursday sync",
      body: "Thursday at 3 pm works for me.",
      thread_id: "thr-1",
      editable_fields: ["to", "subject", "body"],
    },
  };

  const calendarConfirmation = {
    id: "conf-cal-1",
    session_id: "sess-behavior",
    argv: ["gws", "calendar", "events", "insert"],
    risk_class: "write",
    status: "pending",
    created_at: now,
    preview: {
      kind: "calendar.event_invite",
      summary: "Add event to Google Calendar",
      title: "Product Sync with Priya",
      subject: "Product Sync with Priya",
      to: ["priya@example.com"],
      start: "2026-04-16T15:00:00Z",
      end: "2026-04-16T16:00:00Z",
      when_label: "Thu, Apr 16 · 3:00 – 4:00 PM",
      calendar_id: "primary",
      availability_checked: true,
      editable_fields: ["to", "subject", "body"],
    },
  };

  const nonEditableConfirmation = {
    id: "conf-archive-1",
    session_id: "sess-behavior",
    argv: ["gws", "gmail", "users", "threads", "modify"],
    risk_class: "write",
    status: "pending",
    created_at: now,
    preview: {
      kind: "gmail.thread_archive",
      summary: "Archive Q4 budget thread",
      subject: "Q4 budget approvals",
      editable_fields: [],
    },
  };

  const cancelConfirmationRecord = {
    id: "conf-cancel-1",
    session_id: "sess-behavior",
    argv: ["gws", "gmail", "send"],
    risk_class: "write",
    status: "pending",
    created_at: now,
    preview: {
      kind: "gmail.send",
      summary: "Send follow-up note",
      to: ["alex@example.com"],
      subject: "Notes from standup",
      body: "Here are the action items.",
      editable_fields: ["to", "subject", "body"],
    },
  };

  const clarificationSessionId = "sess-clarify";

  await page.route("**/auth/me", async (route) => {
    const response = await route.fetch();
    if (!response.ok()) {
      await route.fulfill({ response });
      return;
    }
    const payload = await response.json();
    const recommended: string[] = payload.recommended_scopes ?? payload.scopes ?? [];
    const scopes = state.omitGmailScope
      ? recommended.filter((s) => !s.includes("gmail.modify"))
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
    const pending = Array.from({ length: state.actionCount }, (_, i) => ({
      id: `act-${i + 1}`,
      source: "gmail",
      source_key: `thr-${i + 1}`,
      kind: "reply_needed",
      status: "pending",
      title: `Action item ${i + 1}`,
      summary: "Reply requested",
      urgency: i === 0 ? "high" : "normal",
      chat: [],
      exec_status: "idle",
      created_at: now,
      updated_at: now,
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
    if (state.triggerReconnect409) {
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
    const url = new URL(route.request().url());
    if (url.pathname === "/panels/calendar/calendars") {
      await route.fulfill({
        json: {
          calendars: [
            {
              id: "primary",
              summary: "Personal",
              primary: true,
              access_role: "owner",
              selected: true,
              background_color: "#ff7438",
            },
          ],
        },
      });
      return;
    }
    if (url.pathname === "/panels/calendar/events") {
      const rangeStart = url.searchParams.get("start");
      const anchor = rangeStart ? new Date(rangeStart) : new Date();
      if (Number.isNaN(anchor.getTime())) anchor.setTime(Date.now());
      const startDt = new Date(anchor);
      const end = url.searchParams.get("end");
      if (end && Date.parse(end) - anchor.getTime() > 25 * 3600000) startDt.setDate(startDt.getDate() + 4);
      startDt.setHours(14, 0, 0, 0);
      const endDt = new Date(startDt);
      endDt.setHours(15, 0, 0, 0);
      await route.fulfill({
        json: {
          calendar_id: "primary",
          range_start: rangeStart ?? anchor.toISOString(),
          range_end: url.searchParams.get("end") ?? endDt.toISOString(),
          events: [
            {
              id: "cal-ctx-1",
              calendar_id: "primary",
              title: "Q2 Planning Review",
              start: startDt.toISOString(),
              end: endDt.toISOString(),
              is_all_day: false,
              location: "Room 301",
              attendee_count: 2,
              status: "confirmed",
            },
          ],
          next_page_token: null,
        },
      });
      return;
    }
    if (url.pathname === "/panels/calendar/events/cal-ctx-1") {
      const startDt = new Date();
      startDt.setHours(14, 0, 0, 0);
      const endDt = new Date(startDt);
      endDt.setHours(15, 0, 0, 0);
      await route.fulfill({
        json: {
          id: "cal-ctx-1",
          calendar_id: "primary",
          title: "Q2 Planning Review",
          description: "Quarterly roadmap review",
          start: startDt.toISOString(),
          end: endDt.toISOString(),
          is_all_day: false,
          location: "Room 301",
          attendee_count: 2,
          status: "confirmed",
          recurrence: [],
          attendees: [],
        },
      });
      return;
    }
    await route.continue();
  });

  await page.route("**/evaluation/nasa-tlx", async (route) => {
    if (route.request().method() === "POST") {
      state.tlxPosts.push(route.request().postDataJSON() as Record<string, unknown>);
      await route.fulfill({ status: 201, json: { ok: true } });
      return;
    }
    await route.continue();
  });

  await page.route("**/confirmations/**", async (route) => {
    const request = route.request();
    const url = new URL(request.url());
    const body = request.method() === "POST" ? request.postDataJSON() : null;
    state.confirmRequests.push({
      url: url.pathname,
      method: request.method(),
      body,
    });

    if (url.pathname.endsWith("/cancel")) {
      await route.fulfill({
        json: {
          session: buildSessionSummary("sess-behavior", "Reply to Priya"),
          assistant_message: {
            id: "msg-cancel-res",
            role: "assistant",
            content: "Okay, I cancelled that action. Nothing was sent.",
            ts: now,
          },
          tool_calls: [],
          confirmation: { ...cancelConfirmationRecord, status: "denied" },
          pending_confirmation: null,
          additional_messages: [],
        },
      });
      return;
    }

    if (url.pathname.includes("conf-cal-1") && state.calendarFailOnce) {
      state.calendarFailOnce = false;
      await route.fulfill({
        status: 502,
        contentType: "application/json",
        body: JSON.stringify({ detail: "Temporary calendar gateway error." }),
      });
      return;
    }

    if (url.pathname.includes("conf-cal-1")) {
      const editedSubject = (body as { subject?: string } | null)?.subject ?? "Product Sync with Priya";
      await route.fulfill({
        json: {
          session: buildSessionSummary("sess-behavior", "Reply to Priya"),
          assistant_message: {
            id: "msg-cal-res",
            role: "assistant",
            content: "I added **Product Sync with Priya** to your calendar.",
            ts: now,
          },
          tool_calls: [
            {
              id: "tc-cal-1",
              message_id: "msg-cal-res",
              tool: "gws",
              argv: ["gws", "calendar", "events", "insert"],
              exit_code: 0,
              duration_ms: 140,
              ts: now,
            },
          ],
          confirmation: { ...calendarConfirmation, status: "approved" },
          pending_confirmation: null,
          additional_messages: [
            {
              id: "msg-cal-receipt",
              role: "assistant",
              content: `**Sent calendar invite:**\n- **Title:** ${editedSubject}\n- **When:** Thu, Apr 16 · 3:00 – 4:00 PM`,
              metadata_json: JSON.stringify({
                _action_receipt_for_confirmation: "conf-cal-1",
                _action_receipt_decision: "approved",
              }),
              ts: now,
            },
          ],
        },
      });
      return;
    }

    if (url.pathname.includes("conf-archive-1")) {
      await route.fulfill({
        json: {
          session: buildSessionSummary("sess-behavior", "Reply to Priya"),
          assistant_message: {
            id: "msg-archive-res",
            role: "assistant",
            content: "Archived **Q4 budget approvals**.",
            ts: now,
          },
          tool_calls: [],
          confirmation: { ...nonEditableConfirmation, status: "approved" },
          pending_confirmation: null,
          additional_messages: [
            {
              id: "msg-archive-receipt",
              role: "assistant",
              content: "**Executed action:**\n- Archived thread Q4 budget approvals",
              metadata_json: JSON.stringify({
                _action_receipt_for_confirmation: "conf-archive-1",
                _action_receipt_decision: "approved",
              }),
              ts: now,
            },
          ],
        },
      });
      return;
    }

    const edited = (body ?? {}) as { to?: string[]; subject?: string; body?: string };
    await route.fulfill({
      json: {
        session: buildSessionSummary("sess-behavior", "Reply to Priya"),
        assistant_message: {
          id: "msg-email-res",
          role: "assistant",
          content: "Your reply to Priya has been sent.",
          ts: now,
        },
        tool_calls: [
          {
            id: "tc-email-1",
            message_id: "msg-email-res",
            tool: "gws",
            argv: ["gws", "gmail", "send"],
            exit_code: 0,
            duration_ms: 110,
            ts: now,
          },
        ],
        confirmation: { ...emailConfirmation, status: "approved" },
        pending_confirmation: null,
        additional_messages: [
          {
            id: "msg-email-receipt",
            role: "assistant",
            content: [
              "**Sent email** *(edited from draft)*",
              "",
              "**You sent:**",
              `- **To:** ${(edited.to ?? ["priya@example.com"]).join(", ")}`,
              `- **Subject:** ${edited.subject ?? "Re: Thursday sync"}`,
              `- **Body:**\n  > ${edited.body ?? ""}`,
              "",
              "**Originally suggested:**",
              "- **To:** priya@example.com",
              "- **Subject:** Re: Thursday sync",
              "- **Body:**\n  > Thursday at 3 pm works for me.",
            ].join("\n"),
            metadata_json: JSON.stringify({
              _action_receipt_for_confirmation: "conf-email-1",
              _action_receipt_decision: "edited_and_approved",
            }),
            ts: now,
          },
        ],
      },
    });
  });

  await page.route("**/sessions**", async (route) => {
    const request = route.request();
    const url = new URL(request.url());

    if (request.method() === "GET" && url.pathname === "/sessions") {
      await route.fulfill({
        json: [
          buildSessionSummary("sess-empty", "New conversation"),
          buildSessionSummary("sess-behavior", "Reply to Priya"),
          buildSessionSummary(clarificationSessionId, "Reschedule Friday call"),
        ],
      });
      return;
    }

    if (request.method() === "GET" && url.pathname === "/sessions/sess-empty") {
      await route.fulfill({
        json: {
          session: buildSessionSummary("sess-empty", "New conversation"),
          messages: [],
          tool_calls: [],
          pending_confirmation: null,
        },
      });
      return;
    }

    if (request.method() === "GET" && url.pathname === "/sessions/sess-behavior") {
      const confirmationMap = {
        none: null,
        "email-edit": emailConfirmation,
        "calendar-retry": calendarConfirmation,
        "non-editable": nonEditableConfirmation,
        "cancel-test": cancelConfirmationRecord,
      };
      await route.fulfill({
        json: {
          session: buildSessionSummary("sess-behavior", "Reply to Priya"),
          messages: [
            { id: "m-1", role: "user", content: "Prepare the action for me.", ts: now },
            {
              id: "m-2",
              role: "assistant",
              content: "I checked your workspace and prepared this action for your approval.",
              ts: now,
            },
          ],
          tool_calls: [
            {
              id: "tc-read-1",
              message_id: "m-2",
              tool: "gws",
              argv: ["gws", "gmail", "threads", "get"],
              result_json: { subject: "Thursday sync" },
              exit_code: 0,
              duration_ms: 82,
              ts: now,
            },
          ],
          pending_confirmation: confirmationMap[state.confirmationMode],
        },
      });
      return;
    }

    if (request.method() === "GET" && url.pathname === `/sessions/${clarificationSessionId}`) {
      await route.fulfill({
        json: {
          session: buildSessionSummary(clarificationSessionId, "Reschedule Friday call"),
          messages: [
            { id: "mc-1", role: "user", content: "Move my Friday review call.", ts: now },
            {
              id: "mc-2",
              role: "assistant",
              content: "Which Friday slot works best for the call?",
              metadata_json: JSON.stringify({
                _planner_clarification: {
                  clarification_id: "clar-1",
                  kind: "single_choice",
                  question: "Which time on Friday should I hold?",
                  options: [
                    { id: "slot-10", label: "Friday · 10:00 AM", description: "After standup" },
                    { id: "slot-15", label: "Friday · 3:00 PM", description: "Open 90 min block" },
                  ],
                  free_text_allowed: true,
                },
              }),
              ts: now,
            },
          ],
          tool_calls: [],
          pending_confirmation: null,
        },
      });
      return;
    }

    if (request.method() === "POST" && url.pathname === `/sessions/${clarificationSessionId}/clarifications/clar-1/answer`) {
      if (state.clarificationFailOnce) {
        state.clarificationFailOnce = false;
        await route.fulfill({
          status: 500,
          contentType: "application/json",
          body: JSON.stringify({ detail: "Temporary planner error." }),
        });
        return;
      }
      await route.fulfill({
        json: {
          session: buildSessionSummary(clarificationSessionId, "Reschedule Friday call"),
          user_message: { id: "mc-3", role: "user", content: "Friday · 3:00 PM", ts: now },
          assistant_message: {
            id: "mc-4",
            role: "assistant",
            content: "Held Friday at 3:00 PM as requested.",
            ts: now,
          },
          tool_calls: [],
          pending_confirmation: null,
        },
      });
      return;
    }

    if (request.method() === "POST" && url.pathname.endsWith("/messages")) {
      const payload = request.postDataJSON() as { text?: string; content?: string; view_context?: unknown };
      const messageText = payload.text ?? payload.content ?? "";
      state.messagePosts.push({
        content: messageText,
        view_context: payload.view_context ?? null,
      });

      if (state.holdMessageMs > 0) {
        await new Promise((resolve) => setTimeout(resolve, state.holdMessageMs));
      }

      if (state.busyFailOnce) {
        state.busyFailOnce = false;
        try {
          await route.fulfill({
            status: 429,
            contentType: "application/json",
            body: JSON.stringify({
              code: "rate_limited",
              detail: "Rate limit reached.",
            }),
          });
        } catch {
          // Request may be aborted by Stop button.
        }
        return;
      }

      try {
        await route.fulfill({
          json: {
            session: buildSessionSummary("sess-empty", "New conversation"),
            user_message: { id: `u-${Date.now()}`, role: "user", content: messageText, ts: now },
            assistant_message: {
              id: `a-${Date.now()}`,
              role: "assistant",
              content: `Handled: ${messageText}`,
              ts: now,
            },
            tool_calls: [
              {
                id: `tc-${Date.now()}`,
                message_id: `a-${Date.now()}`,
                tool: "gws",
                argv: ["gws", "gmail", "threads", "list"],
                exit_code: 0,
                duration_ms: 95,
                ts: now,
              },
            ],
            pending_confirmation: null,
          },
        });
      } catch {
        // Request may be aborted by Stop button.
      }
      return;
    }

    await route.continue();
  });
}

test.describe("chat behavior & approval safety", () => {
  test.use({ storageState: USER_STATE });

  test("approval rendering & editing dispatch nothing; click sends exact approval request & handles retry/cancel", async ({
    page,
  }, testInfo) => {
    test.skip(testInfo.project.name !== "desktop-1280", "Desktop behavioral check.");

    const state: MutableState = {
      actionCount: 3,
      omitGmailScope: false,
      triggerReconnect409: false,
      confirmationMode: "email-edit",
      calendarFailOnce: true,
      holdMessageMs: 0,
      busyFailOnce: false,
      clarificationFailOnce: false,
      confirmRequests: [],
      messagePosts: [],
      tlxPosts: [],
    };
    await installChatBehaviorRoutes(page, state);
    await page.setViewportSize({ width: 1280, height: 800 });
    await page.goto("/");

    // Open Calendar context first so the Looking at chip is active while a confirmation is pending.
    await page.getByRole("tab", { name: "Calendar", exact: true }).click();
    await page.getByRole("button", { name: /Q2 Planning Review/ }).first().click();
    await expect(page.getByRole("dialog", { name: "Event details" })).toBeVisible();
    await page.locator(".cal-popover-backdrop").click({ position: { x: 10, y: 10 } });
    await expect(page.getByText("Looking at: Q2 Planning Review")).toBeVisible();

    // Open the email-edit pending confirmation session.
    await page.getByRole("button", { name: "Reply to Priya" }).first().click();
    await expect(page.getByText("Needs your OK")).toBeVisible();
    await expect(page.getByText("Send this reply?")).toBeVisible();
    await page.waitForTimeout(150);
    expect(state.confirmRequests).toHaveLength(0);

    // Composer and Looking at chip remain visible, composer stays gated while draft waits.
    await expect(page.getByText("Looking at: Q2 Planning Review")).toBeVisible();
    const pendingComposer = page.getByRole("textbox", { name: "Message GWiz" });
    await expect(pendingComposer).toBeVisible();
    await expect(pendingComposer).toBeDisabled();
    await expect(page.getByRole("button", { name: "Attach files" })).toBeDisabled();
    await expect(page.getByRole("button", { name: "Send message" })).toBeDisabled();
    await expect(page.getByText("Approve or cancel the draft first")).toBeVisible();
    await page.locator("form.gw-composer").evaluate((form) => {
      (form as HTMLFormElement).requestSubmit();
    });
    expect(state.messagePosts).toHaveLength(0);

    // Edit fields locally without dispatching any confirmation endpoint.
    await page.getByRole("button", { name: "Edit", exact: true }).click();
    await page.getByLabel("Subject").fill("Re: Thursday sync (updated)");
    await page.getByLabel("Body").fill("See you Thursday at 3:30 pm instead.");
    await page.getByRole("button", { name: "Preview" }).click();
    await expect(page.getByText("Re: Thursday sync (updated)")).toBeVisible();
    expect(state.confirmRequests).toHaveLength(0);

    // Explicit click dispatches the exact /confirmations/{id}/edit request.
    await page.getByRole("button", { name: "Send reply" }).click();
    await expect.poll(() => state.confirmRequests.length).toBe(1);
    expect(state.confirmRequests[0]).toEqual({
      url: "/confirmations/conf-email-1/edit",
      method: "POST",
      body: {
        to: ["priya@example.com"],
        subject: "Re: Thursday sync (updated)",
        body: "See you Thursday at 3:30 pm instead.",
      },
    });

    // Receipt Done chip & inline Rate / Not now workload offer appear; composer unlocks.
    await expect(page.getByText("Sent to priya@example.com")).toBeVisible();
    await expect(pendingComposer).toBeEnabled();
    await expect(page.getByText("Approve or cancel the draft first")).toHaveCount(0);
    await page.getByRole("button", { name: "Details" }).click();
    await expect(page.getByText(/edited from draft/)).toBeVisible();
    await expect(page.getByText("How much effort did that take?")).toBeVisible();

    // Verify NASA-TLX modal submission & dismiss of inline offer.
    await page.getByRole("button", { name: "Rate", exact: true }).click();
    const dialog = page.getByRole("dialog", { name: "NASA-TLX workload rating" });
    await expect(dialog).toBeVisible();
    await dialog.getByRole("textbox", { name: "Notes (optional)" }).fill("Smooth approval edit");
    await dialog.getByRole("button", { name: "Submit rating" }).click();
    await expect(dialog).toBeHidden();
    expect(state.tlxPosts).toHaveLength(1);
    expect(state.tlxPosts[0]).toMatchObject({
      task_id: "confirmation:conf-email-1",
      notes: "Smooth approval edit",
    });
    await expect(page.getByText("How much effort did that take?")).toHaveCount(0);

    // Switch to calendar confirmation: 502 error retains card for retry and shows Unsure chip.
    state.confirmationMode = "calendar-retry";
    await page.getByRole("button", { name: "New conversation" }).first().click();
    await page.getByRole("button", { name: "Reply to Priya" }).first().click();
    await expect(page.getByText("Add this event?")).toBeVisible();
    expect(state.confirmRequests).toHaveLength(1);

    await page.getByRole("button", { name: "Add event" }).click();
    await expect.poll(() => state.confirmRequests.length).toBe(2);
    await expect(page.getByText("Not sure it went through. Check before retrying.")).toBeVisible();
    await expect(page.getByRole("button", { name: "Add event" })).toBeVisible();

    // Retry Add event -> succeeds & clears Unsure chip.
    await page.getByRole("button", { name: "Add event" }).click();
    await expect.poll(() => state.confirmRequests.length).toBe(3);
    expect(state.confirmRequests[2].url).toBe("/confirmations/conf-cal-1/edit");
    await expect(page.getByText("Added “Product Sync with Priya”, Thu, Apr 16 · 3:00 – 4:00 PM")).toBeVisible();

    // Non-editable confirmation dispatches /approve only on click.
    state.confirmationMode = "non-editable";
    await page.getByRole("button", { name: "New conversation" }).first().click();
    await page.getByRole("button", { name: "Reply to Priya" }).first().click();
    await expect(page.getByRole("button", { name: "Archive thread", exact: true })).toBeVisible();
    expect(state.confirmRequests).toHaveLength(3);
    await page.getByRole("button", { name: "Archive thread", exact: true }).click();
    await expect.poll(() => state.confirmRequests.length).toBe(4);
    expect(state.confirmRequests[3].url).toBe("/confirmations/conf-archive-1/approve");
    await expect(page.getByRole("button", { name: "Archive thread", exact: true })).toHaveCount(0);

    // Cancel confirmation dispatches /cancel without offering workload rating.
    state.confirmationMode = "cancel-test";
    await page.getByRole("button", { name: "New conversation" }).first().click();
    await page.getByRole("button", { name: "Reply to Priya" }).first().click();
    await page.getByRole("button", { name: "Cancel", exact: true }).click();
    await expect.poll(() => state.confirmRequests.length).toBe(5);
    expect(state.confirmRequests[4].url).toBe("/confirmations/conf-cancel-1/cancel");
    await expect(page.getByText("How much effort did that take?")).toHaveCount(0);
  });

  test("covers working/Stop, Looking at dismiss, clarification retry, notices & phone constraints", async ({
    page,
  }, testInfo) => {
    test.skip(testInfo.project.name !== "desktop-1280", "Managed viewport test.");

    const state: MutableState = {
      actionCount: 3,
      omitGmailScope: true,
      triggerReconnect409: false,
      confirmationMode: "none",
      calendarFailOnce: false,
      holdMessageMs: 0,
      busyFailOnce: true,
      clarificationFailOnce: true,
      confirmRequests: [],
      messagePosts: [],
      tlxPosts: [],
    };
    await installChatBehaviorRoutes(page, state);
    await page.setViewportSize({ width: 1280, height: 800 });
    await page.goto("/");

    // Empty Actions count & missing Gmail permission notice.
    await expect(page.getByRole("button", { name: /3 things need you/ })).toBeVisible();
    await expect(page.getByText("Gmail access is missing")).toBeVisible();
    await expect(page.getByRole("button", { name: "Grant Gmail access" })).toBeVisible();

    // AI busy 429 + Try again retry flow.
    const composer = page.getByRole("textbox", { name: "Message GWiz" });
    await composer.fill("Summarize unread threads");
    await page.getByRole("button", { name: "Send message" }).click();
    await expect(page.getByText("AI service is busy right now")).toBeVisible();
    await expect(
      page.getByText("The model hit its rate limit. Wait a few seconds and try again."),
    ).toBeVisible();

    await page.getByRole("button", { name: "Try again" }).click();
    await expect(page.getByText("Handled: Summarize unread threads")).toBeVisible();
    expect(state.messagePosts).toHaveLength(2);
    expect(state.messagePosts[1].content).toBe("Summarize unread threads");

    // Inline Rate/Not now dismissal.
    await expect(page.getByText("How much effort did that take?")).toBeVisible();
    await page.getByRole("button", { name: "Not now" }).click();
    await expect(page.getByText("How much effort did that take?")).toHaveCount(0);

    // Offline notice & reconnect.
    await page.evaluate(() => window.dispatchEvent(new Event("offline")));
    await expect(page.getByText("Offline. Reconnecting…")).toBeVisible();
    await page.evaluate(() => window.dispatchEvent(new Event("online")));
    await expect(page.getByText("Offline. Reconnecting…")).toHaveCount(0);

    // Working/Stop aborts cleanly & preserves draft without error notice.
    state.holdMessageMs = 5000;
    await composer.fill("Draft a status update");
    await page.getByRole("button", { name: "Send message" }).click();
    await expect(page.getByRole("button", { name: "Stop" })).toBeVisible();
    await page.getByRole("button", { name: "Stop" }).click();
    await expect(composer).toHaveValue("Draft a status update");
    await expect(page.getByText("Unable to send the message.")).toHaveCount(0);
    state.holdMessageMs = 0;

    // Looking at chip & dismiss clears view_context from subsequent sends.
    await page.getByRole("tab", { name: "Calendar", exact: true }).click();
    await page.getByRole("button", { name: /Q2 Planning Review/ }).first().click();
    await expect(page.getByRole("dialog", { name: "Event details" })).toBeVisible();
    await page.locator(".cal-popover-backdrop").click({ position: { x: 10, y: 10 } });
    await expect(page.getByText("Looking at: Q2 Planning Review")).toBeVisible();
    await page.getByRole("button", { name: "Dismiss Calendar context" }).click();
    await expect(page.getByText("Looking at: Q2 Planning Review")).toHaveCount(0);

    await composer.fill("What is next?");
    await page.getByRole("button", { name: "Send message" }).click();
    await expect(page.getByText("Handled: What is next?")).toBeVisible();
    expect(state.messagePosts.at(-1)?.view_context).toBeNull();

    // Clarification failure + retry.
    await page.getByRole("button", { name: "Reschedule Friday call" }).first().click();
    await page.getByText("Friday · 3:00 PM").click();
    await page.getByRole("button", { name: "Submit answer" }).click();
    await expect(page.getByText("Temporary planner error.")).toBeVisible();
    await page.getByRole("button", { name: "Submit answer" }).click();
    await expect(page.getByText("Held Friday at 3:00 PM as requested.")).toBeVisible();

    // Reconnect notice triggered via 409 on Gmail threads.
    state.triggerReconnect409 = true;
    await page.getByRole("tab", { name: "Gmail", exact: true }).click();
    await expect(page.getByText("Sign in to Google again")).toBeVisible();
    await expect(page.getByRole("button", { name: "Reconnect Google Workspace" })).toHaveCount(1);

    // Phone checks: zero Actions state, 16px composer font size, 44px targets, clear tab bar.
    state.actionCount = 0;
    state.triggerReconnect409 = false;
    state.omitGmailScope = false;
    await page.setViewportSize({ width: 390, height: 844 });
    await page.goto("/");
    await expect(page.getByText("You’re all caught up")).toBeVisible();

    const phoneMetrics = await page.evaluate(() => {
      const textarea = document.querySelector("textarea.gw-composer-textarea") as HTMLTextAreaElement;
      const attach = document.querySelector('button[aria-label="Attach files"]') as HTMLButtonElement;
      const send = document.querySelector('button[aria-label="Send message"]') as HTMLButtonElement;
      const actionsCard = document.querySelector(".gw-phone-actions-card") as HTMLButtonElement;
      return {
        fontSize: getComputedStyle(textarea).fontSize,
        attachBox: attach.getBoundingClientRect(),
        sendBox: send.getBoundingClientRect(),
        actionsHeight: actionsCard.getBoundingClientRect().height,
        scrollWidth: document.documentElement.scrollWidth,
        innerWidth: window.innerWidth,
      };
    });
    expect(phoneMetrics.fontSize).toBe("16px");
    expect(phoneMetrics.attachBox.width).toBeGreaterThanOrEqual(44);
    expect(phoneMetrics.attachBox.height).toBeGreaterThanOrEqual(44);
    expect(phoneMetrics.sendBox.width).toBeGreaterThanOrEqual(44);
    expect(phoneMetrics.sendBox.height).toBeGreaterThanOrEqual(44);
    expect(phoneMetrics.actionsHeight).toBeGreaterThanOrEqual(44);
    expect(phoneMetrics.scrollWidth).toBeLessThanOrEqual(phoneMetrics.innerWidth);

    const navButtons = page.getByRole("navigation", { name: "Main" }).getByRole("button");
    expect(await navButtons.count()).toBe(3);

    // Phone pending confirmation keeps disabled composer, one-line hint, and Looking at chip visible.
    const messageCountBefore = state.messagePosts.length;
    state.confirmationMode = "email-edit";
    await page.getByRole("navigation", { name: "Main" }).getByRole("button", { name: "Workspace" }).click();
    await page.getByRole("navigation", { name: "Apps" }).getByRole("button", { name: "Calendar", exact: true }).click();
    await page.getByRole("button", { name: /Q2 Planning Review/ }).first().click();
    await expect(page.getByRole("dialog", { name: "Event details" })).toBeVisible();
    await page.locator(".cal-popover-backdrop").click({ position: { x: 10, y: 10 } });
    await page.getByRole("navigation", { name: "Main" }).getByRole("button", { name: "Chat" }).click();
    await page.getByRole("button", { name: "Open chats" }).click();
    await page.getByRole("complementary", { name: "Chats" }).getByRole("button", { name: "Reply to Priya" }).first().click();
    await expect(page.getByText("Send this reply?")).toBeVisible();
    await expect(page.getByText("Looking at: Q2 Planning Review")).toBeVisible();
    await expect(page.getByRole("textbox", { name: "Message GWiz" })).toBeDisabled();
    await expect(page.getByRole("button", { name: "Send message" })).toBeDisabled();
    await expect(page.getByText("Approve or cancel the draft first")).toBeVisible();
    await page.locator("form.gw-composer").evaluate((form) => {
      (form as HTMLFormElement).requestSubmit();
    });
    expect(state.messagePosts).toHaveLength(messageCountBefore);
    expect(state.confirmRequests).toHaveLength(0);
  });
});
