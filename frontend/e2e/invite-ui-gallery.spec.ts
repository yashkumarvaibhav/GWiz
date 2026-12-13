import { expect, test, type Page, type TestInfo } from "@playwright/test";

const VIEWPORTS = [
  { name: "1440", width: 1440, height: 900 },
  { name: "1280", width: 1280, height: 800 },
  { name: "1024", width: 1024, height: 768 },
  { name: "768", width: 768, height: 900 },
  { name: "390", width: 390, height: 844 },
  { name: "360", width: 360, height: 780 },
] as const;

const THEMES = ["dark", "light"] as const;

const FULL_SCOPES = [
  "openid",
  "email",
  "profile",
  "https://www.googleapis.com/auth/gmail.modify",
  "https://www.googleapis.com/auth/calendar",
  "https://www.googleapis.com/auth/drive",
];

type MockScenario = {
  authenticated: boolean;
  invited?: boolean;
  connected?: boolean;
  disabled?: boolean;
  hasInviteBanner?: boolean;
  used?: number;
  limit?: number;
  resetNeedsUserId?: boolean;
  signinError?: { triesLeft: number } | { locked: true };
};

async function installGalleryMocks(page: Page, state: { current: MockScenario }): Promise<void> {
  await page.route("**/auth/config", (route) => route.fulfill({ json: { invite_only: true } }));

  await page.route("**/auth/invite", (route) => {
    if (!state.current.hasInviteBanner) {
      return route.fulfill({ status: 404, json: { detail: "No invite" } });
    }
    return route.fulfill({
      json: {
        inviter: "Yash",
        note: "try asking it to clean up your inbox",
        expires_at: 1805600000,
        max_uses: 1,
      },
    });
  });

  await page.route("**/auth/me", (route) => {
    if (state.current.disabled) {
      return route.fulfill({ status: 403, json: { detail: { code: "account_disabled" } } });
    }
    if (!state.current.authenticated) {
      return route.fulfill({ status: 401, json: { detail: "Not signed in" } });
    }
    const invited = state.current.invited;
    const connected = state.current.connected ?? true;
    return route.fulfill({
      json: {
        user: {
          id: invited ? "priya.r" : "u-op",
          email: connected ? (invited ? "p•••@gmail.com" : "yash@example.com") : "",
          name: invited ? "Priya Raman" : "Yash Kumar",
          picture_url: "",
        },
        scopes: connected ? FULL_SCOPES : [],
        recommended_scopes: FULL_SCOPES,
        invite_only: true,
        is_operator: !invited,
      },
    });
  });

  await page.route("**/auth/usage", (route) => {
    const used = state.current.used ?? 12;
    const limit = state.current.limit ?? 30;
    return route.fulfill({
      json: {
        used,
        limit,
        remaining: Math.max(0, limit - used),
        reset_at: "2026-12-12T18:30:00Z",
        user_id: state.current.invited ? "priya.r" : "yash.owner",
        connected: state.current.connected ?? true,
      },
    });
  });

  await page.route("**/auth/availability", (route) => route.fulfill({ json: { available: true } }));

  await page.route("**/auth/signup", (route) => {
    state.current = { authenticated: true, invited: true, connected: false };
    return route.fulfill({ status: 201, json: { user_id: "priya.r", connected: false } });
  });

  await page.route("**/auth/signin", (route) => {
    const err = state.current.signinError;
    if (err && "locked" in err) {
      return route.fulfill({
        status: 429,
        json: { detail: { code: "locked", retry_at: Math.floor(Date.now() / 1000) + 900 } },
      });
    }
    if (err && "triesLeft" in err) {
      return route.fulfill({
        status: 401,
        json: { detail: { code: "invalid_credentials", tries_left: err.triesLeft } },
      });
    }
    return route.fulfill({
      json: { user_id: "yash.owner", connected: true, disabled: Boolean(state.current.disabled) },
    });
  });

  await page.route("**/auth/reset/check", (route) =>
    route.fulfill({ json: { needs_user_id: Boolean(state.current.resetNeedsUserId) } }),
  );

  await page.route("**/auth/logout", (route) => route.fulfill({ json: { ok: true } }));

  await page.route("**/system/health", (route) =>
    route.fulfill({
      json: {
        status: "ok",
        demo_mode: false,
        gws: { available: true, configured_path: "gws" },
      },
    }),
  );

  await page.route("**/sessions**", (route) => {
    const url = new URL(route.request().url());
    const nowIso = "2026-12-12T10:00:00Z";
    const summary = {
      id: "sess-gallery",
      title: "Weekly inbox review",
      created_at: nowIso,
      updated_at: nowIso,
    };
    if (url.pathname === "/sessions") {
      return route.fulfill({ json: { sessions: [summary] } });
    }
    return route.fulfill({
      json: { session: summary, messages: [], tool_calls: [], pending_confirmation: null },
    });
  });

  await page.route("**/actions/scan", (route) => {
    const used = state.current.used ?? 12;
    const limit = state.current.limit ?? 30;
    if (used >= limit) {
      return route.fulfill({
        status: 429,
        json: { detail: { code: "daily_limit_reached", reset_at: "2026-12-12T18:30:00Z" } },
      });
    }
    return route.fulfill({ json: { status: "idle", found_count: 2 } });
  });

  await page.route("**/actions**", (route) =>
    route.fulfill({ json: { pending: [], completed: [], scan: { status: "idle", found_count: 0 } } }),
  );

  await page.route("**/panels/**", (route) =>
    route.fulfill({ json: { threads: [], next_page_token: null, items: [], files: [], calendars: [] } }),
  );

  await page.route("**/operator/stats", (route) =>
    route.fulfill({ json: { google_accounts: 42, ai_today: 318, open_invites: 4 } }),
  );

  await page.route("**/operator/invites", (route) => {
    if (route.request().method() === "POST") {
      return route.fulfill({
        status: 201,
        json: {
          id: "inv-created",
          link: "https://trygwiz.live/invite/sample-created-token",
          email_text:
            "Hi,\n\nHere’s your invite to try GWiz, the Google Workspace assistant I mentioned: https://trygwiz.live/invite/sample-created-token\n\nThe link can be used once and expires on Dec 19.\n\nYash",
          expires_at: 1805600000,
        },
      });
    }
    return route.fulfill({
      json: [
        {
          id: "inv-1",
          inviter: "Yash",
          label: "Priya — Northwind interview",
          note: "Hi Priya, here’s the demo I mentioned.",
          created_at: 1765500000,
          expires_at: 1805600000,
          max_uses: 1,
          revoked: 0,
          uses: 0,
          status: "open",
        },
        {
          id: "inv-2",
          inviter: "Yash",
          label: "Kiran — Product review",
          note: "",
          created_at: 1765400000,
          expires_at: 1805600000,
          max_uses: 5,
          revoked: 0,
          uses: 2,
          status: "open",
        },
        {
          id: "inv-3",
          inviter: "Yash",
          label: "Arjun — Early tester",
          note: "",
          created_at: 1765300000,
          expires_at: 1805600000,
          max_uses: 1,
          revoked: 0,
          uses: 1,
          status: "used",
        },
      ],
    });
  });

  await page.route("**/operator/people", (route) =>
    route.fulfill({
      json: [
        {
          id: "p-1",
          user_id: "arjun.k",
          invite_label: "Arjun — Early tester",
          email: "arjun@gmail.com",
          ai_today: 12,
          status: "active",
        },
        {
          id: "p-2",
          user_id: "meera.s",
          invite_label: "Kiran — Product review",
          email: "meera@gmail.com",
          ai_today: 30,
          status: "limit_reached",
        },
        {
          id: "p-3",
          user_id: null,
          invite_label: "Expired test user",
          email: null,
          ai_today: null,
          status: "deleted_blocked",
          deleted_at: "2026-12-10T10:00:00Z",
        },
      ],
    }),
  );

  await page.route("**/operator/people/*/reset", (route) =>
    route.fulfill({ json: { link: "https://trygwiz.live/#reset=sample-reset-token-123" } }),
  );
}

async function applyThemeAndViewport(
  page: Page,
  theme: (typeof THEMES)[number],
  vp: (typeof VIEWPORTS)[number],
): Promise<void> {
  await page.addInitScript((selectedTheme) => {
    window.localStorage.setItem("gwiz.theme", selectedTheme);
  }, theme);
  await page.setViewportSize({ width: vp.width, height: vp.height });
}

async function assertCleanFrame(page: Page, info: TestInfo, filename: string, fullPage = true): Promise<void> {
  await page.evaluate(() => document.fonts.ready);
  const noOverflow = await page.evaluate(
    () => document.documentElement.scrollWidth <= window.innerWidth + 1,
  );
  expect(noOverflow, `Horizontal overflow on ${filename}`).toBe(true);
  await page.screenshot({ path: info.outputPath(filename), fullPage, animations: "disabled" });
}

async function checkEntryPanel(page: Page, width: number) {
  const panel = page.locator(".auth-entry aside");
  await expect(panel).toBeVisible({ visible: width > 900 });
  if (width > 900) {
    // The illustration stays dark even when the form uses the light theme.
    await expect(panel.locator("h2")).toHaveCSS("color", "rgb(255, 255, 255)");
  }
}

test.describe("invite-ui-gallery", () => {
  test("entry keyboard controls, validation, theme and responsive boundary", async ({ page }, info) => {
    test.skip(info.project.name !== "desktop-1280", "Checks both sides of the breakpoint");
    await installGalleryMocks(page, { current: { authenticated: false } });
    await page.emulateMedia({ reducedMotion: "reduce" });
    await page.setViewportSize({ width: 901, height: 600 });
    await page.goto("/?signin=1");
    await expect(page.getByText("Awaiting approval")).toBeVisible();
    await expect(page.locator(".auth-entry .draft")).toHaveCSS("animation-name", "none");
    await expect(page.locator("html")).toHaveAttribute("data-theme", "dark");
    await page.getByRole("button", { name: "Switch theme" }).press("Enter");
    await expect(page.locator("html")).toHaveAttribute("data-theme", "light");
    await page.locator("form").getByRole("button", { name: "Sign in" }).press("Enter");
    await expect(page.getByRole("alert")).toContainText("Enter your user ID and password");
    const password = page.getByLabel("Password", { exact: true });
    await password.fill("synthetic");
    await password.press("Tab");
    await expect(page.getByRole("button", { name: "Show password" })).toBeFocused();
    await page.keyboard.press("Space");
    await expect(password).toHaveAttribute("type", "text");
    await page.keyboard.press("Space");
    await expect(password).toHaveAttribute("type", "password");
    await expect(password).toHaveValue("synthetic");
    await page.locator("summary").press("Enter");
    await expect(page.locator("details")).toHaveAttribute("open", "");
    await page.setViewportSize({ width: 900, height: 600 });
    await expect(page.locator(".auth-entry aside")).toBeHidden();
    await page.getByRole("button", { name: "Sign up" }).press("Enter");
    await expect(page.getByLabel("Invite link")).toBeVisible();
    await expect(page.getByRole("link", { name: "Ask for one" })).toHaveAttribute("href", "mailto:support@trygwiz.live");
    await page.getByRole("button", { name: "Sign in" }).press("Enter");
    await expect(page.getByRole("heading", { name: "Welcome back" })).toBeVisible();
    await page.getByRole("button", { name: "Home" }).click();
    await expect(page.locator(".lp-header")).toBeVisible();
  });

  test("auth, landing, states, reset, and connect across viewports and themes", async ({ browser }, info) => {
    test.skip(info.project.name !== "desktop-1280", "Gallery iterates all 6 viewports explicitly");
    test.setTimeout(180_000);

    for (const theme of THEMES) {
      for (const vp of VIEWPORTS) {
        const context = await browser.newContext();
        const pageErrors: string[] = [];
        const page = await context.newPage();
        page.on("pageerror", (e) => pageErrors.push(String(e)));

        const mockState: { current: MockScenario } = {
          current: { authenticated: false, hasInviteBanner: true },
        };
        await installGalleryMocks(page, mockState);
        await applyThemeAndViewport(page, theme, vp);

        try {
          // 1. Landing with invite banner
          await page.goto("/");
          await expect(page.getByRole("region", { name: "Invitation" })).toBeVisible();
          await assertCleanFrame(page, info, `invite-ui-landing-${vp.name}-${theme}.png`, false);

          // 2. Sign up Step 1
          await page.getByRole("button", { name: "Sign up with your invite" }).first().click();
          await expect(page.getByRole("heading", { name: "Create your account" })).toBeVisible();
          await page.getByLabel("User ID", { exact: true }).fill("priya.r");
          await expect(page.getByText("Available")).toBeVisible();
          await page.getByLabel("Password", { exact: true }).fill("Correct-Horse-42!");
          await page.getByLabel("Confirm password", { exact: true }).fill("Correct-Horse-42!");
          await assertCleanFrame(page, info, `invite-ui-signup-step1-${vp.name}-${theme}.png`, true);

          await page.getByRole("checkbox").check();
          await page.getByRole("button", { name: "Continue" }).click();
          await expect(page.getByText("✓ Account priya.r created")).toBeVisible();
          await assertCleanFrame(page, info, `invite-ui-connect-google-${vp.name}-${theme}.png`, true);

          mockState.current = { authenticated: false, hasInviteBanner: true };
          // 3. Sign in with tries left error
          mockState.current.signinError = { triesLeft: 4 };
          await page.goto("/?signin=1");
          await expect(page.getByRole("heading", { name: "Welcome back" })).toBeVisible();
          await checkEntryPanel(page, vp.width);
          await assertCleanFrame(page, info, `invite-ui-signin-${vp.name}-${theme}.png`);
          await page.getByText("Forgot your password?").click();
          await assertCleanFrame(page, info, `invite-ui-signin-expanded-${vp.name}-${theme}.png`);
          await page.getByText("Forgot your password?").click();
          await page.getByLabel("User ID", { exact: true }).fill("priya.r");
          await page.getByLabel("Password", { exact: true }).fill("wrong-pass");
          await page.locator("form").getByRole("button", { name: "Sign in" }).click();
          await expect(page.getByRole("alert")).toContainText("4 tries left before a 15-minute pause.");
          await assertCleanFrame(page, info, `invite-ui-signin-error-${vp.name}-${theme}.png`, true);

          // 4. Too many tries lockout state
          mockState.current.signinError = { locked: true };
          await page.locator("form").getByRole("button", { name: "Sign in" }).click();
          await expect(page.getByRole("heading", { name: "Too many tries" })).toBeVisible();
          await assertCleanFrame(page, info, `invite-ui-state-locked-${vp.name}-${theme}.png`, true);

          // 5. Invite-only gate
          mockState.current.hasInviteBanner = false;
          await page.goto("/?signin=1");
          await page.getByRole("button", { name: "Sign up" }).click();
          await expect(page.getByRole("heading", { name: "Use your invite" })).toBeVisible();
          await checkEntryPanel(page, vp.width);
          const field = page.getByLabel("Invite link");
          const submit = page.getByRole("button", { name: "Continue" });
          await expect(field).toHaveCSS("height", "54px");
          await expect(submit).toHaveCSS("height", "54px");
          expect((await submit.boundingBox())!.width).toBe((await field.boundingBox())!.width);
          await assertCleanFrame(page, info, `invite-ui-gate-${vp.name}-${theme}.png`);
          await field.fill("invalid link");
          await submit.click();
          await expect(page.getByRole("alert")).toContainText("Paste the invite link");
          await assertCleanFrame(page, info, `invite-ui-gate-error-${vp.name}-${theme}.png`);

          // 6. Invite state cards (expired, used, invalid)
          await page.goto("/?invite=expired");
          await expect(page.getByRole("heading", { name: "This invite has expired" })).toBeVisible();
          await assertCleanFrame(page, info, `invite-ui-state-expired-${vp.name}-${theme}.png`, true);

          await page.goto("/?invite=used");
          await expect(page.getByRole("heading", { name: "This invite has already been used" })).toBeVisible();
          await assertCleanFrame(page, info, `invite-ui-state-used-${vp.name}-${theme}.png`, true);

          await page.goto("/?invite=invalid");
          await expect(page.getByRole("heading", { name: "This invite link isn’t valid" })).toBeVisible();
          await assertCleanFrame(page, info, `invite-ui-state-invalid-${vp.name}-${theme}.png`, true);

          // 7. Reset password (#reset) & Owner one-time setup (#reset)
          mockState.current.resetNeedsUserId = false;
          await page.goto("/#reset=gallery-reset-token");
          await expect(page.getByRole("heading", { name: "Set a new password" })).toBeVisible();
          await assertCleanFrame(page, info, `invite-ui-reset-password-${vp.name}-${theme}.png`, true);

          mockState.current.resetNeedsUserId = true;
          await page.goto("/#reset=gallery-setup-token");
          await expect(page.getByRole("heading", { name: "Set up your sign-in" })).toBeVisible();
          await assertCleanFrame(page, info, `invite-ui-setup-owner-${vp.name}-${theme}.png`, true);

          // 8. Access ended & Wrong Google account
          mockState.current = { authenticated: true, disabled: true };
          await page.goto("/");
          await expect(page.getByRole("heading", { name: "Your access has ended" })).toBeVisible();
          await assertCleanFrame(page, info, `invite-ui-state-access-ended-${vp.name}-${theme}.png`, true);

          mockState.current = { authenticated: true, connected: true, disabled: false };
          await page.goto("/?auth_error=wrong_google_account");
          await expect(page.getByRole("heading", { name: "That’s a different Google account" })).toBeVisible();
          await assertCleanFrame(page, info, `invite-ui-state-wrong-google-${vp.name}-${theme}.png`, true);

          // Existing account reconnects without a signup transition.
          mockState.current = { authenticated: true, connected: false, invited: true };
          await page.goto("/");
          await expect(page.getByText("✓ Signed in as priya.r")).toBeVisible();

          expect(pageErrors, `Page errors on ${vp.name}-${theme}`).toEqual([]);
        } finally {
          await context.close();
        }
      }
    }
  });

  test("operator admin, dialogs, limit states, and account meter across viewports and themes", async ({
    browser,
  }, info) => {
    test.skip(info.project.name !== "desktop-1280", "Gallery iterates all 6 viewports explicitly");
    test.setTimeout(180_000);

    for (const theme of THEMES) {
      for (const vp of VIEWPORTS) {
        const isPhone = vp.width < 768;
        const context = await browser.newContext();
        const pageErrors: string[] = [];
        const page = await context.newPage();
        page.on("pageerror", (e) => pageErrors.push(String(e)));

        const mockState: { current: MockScenario } = {
          current: { authenticated: true, connected: true, invited: true, used: 25, limit: 30 },
        };
        await installGalleryMocks(page, mockState);
        await applyThemeAndViewport(page, theme, vp);

        try {
          await page.clock.setFixedTime(new Date(2026, 11, 12, 9));
          // 1. Low-limit chip in chat ("5 AI requests left today")
          await page.goto("/");
          await expect(page.getByRole("heading", { name: "Good morning, Priya" })).toBeVisible();
          await expect(page.getByRole("button", { name: /^Invites/ })).toHaveCount(0);
          await expect(page.getByText("5 AI requests left today")).toBeVisible();
          await assertCleanFrame(page, info, `invite-ui-limit-chip-${vp.name}-${theme}.png`, false);

          // 2. Daily limit reached ("You've used today's 30 AI requests" + paused composer)
          mockState.current.used = 30;
          await page.goto("/");
          await expect(page.getByText("You’ve used today’s 30 AI requests")).toBeVisible();
          await expect(page.getByPlaceholder("Back at midnight")).toBeDisabled();
          if (isPhone) {
            await expect(page.locator(".gw-phone-suggestion-card").first()).toBeDisabled();
            expect(await page.locator(".gw-phone-cards-strip").evaluate(
              (strip) => strip.scrollHeight <= strip.clientHeight + 1,
            )).toBe(true);
          }
          await assertCleanFrame(page, info, `invite-ui-limit-reached-${vp.name}-${theme}.png`, false);

          // 3. Account menu meter
          if (isPhone) {
            await page.getByRole("button", { name: "Account and settings" }).click();
          } else {
            await page.getByRole("button", { name: "Account menu" }).click();
          }
          await expect(page.getByText("Google: p•••@gmail.com")).toBeVisible();
          await expect(page.getByText("Operator", { exact: true })).toHaveCount(0);
          await expect(page.getByText("30 of 30")).toBeVisible();
          await assertCleanFrame(page, info, `invite-ui-limit-menu-${vp.name}-${theme}.png`, false);
          await page.keyboard.press("Escape");

          // 4. Actions limit state + 10 newest emails note
          if (isPhone) {
            await page.getByRole("button", { name: /^Actions/ }).click();
          } else {
            await page.getByRole("button", { name: /^Actions/ }).click();
          }
          await expect(page.getByText("Checks your 10 newest emails per refresh.")).toBeVisible();
          await expect(page.getByText("You’ve used today’s 30 AI requests")).toBeVisible();
          await assertCleanFrame(page, info, `invite-ui-actions-limit-${vp.name}-${theme}.png`, false);

          // 5. Operator Invites page
          mockState.current = { authenticated: true, connected: true, used: 30, limit: 30 };
          await page.goto("/");
          await expect(page.getByRole("heading", { name: /Yash/ })).toBeVisible();
          await expect(page.getByPlaceholder("Back at midnight")).toHaveCount(0);
          if (isPhone) {
            await page.getByRole("button", { name: "Open chats" }).click();
            await page.getByRole("button", { name: /Invites/ }).click();
          } else if (vp.width < 1280) {
            // Laptop / Tablet use sidebar rail icon
            await page.getByRole("button", { name: "Invites" }).click();
          } else {
            await page.getByRole("button", { name: /Invites/ }).click();
          }
          await expect(page.getByRole("heading", { name: "Invites" })).toBeVisible();
          await expect(page.getByText("42")).toBeVisible();
          await assertCleanFrame(page, info, `invite-ui-admin-invites-${vp.name}-${theme}.png`, false);

          // 6. Operator dialogs: New invite -> Invite ready -> Reset link -> Disable confirm
          await page.getByRole("button", { name: "New invite" }).first().click();
          await expect(page.getByRole("heading", { name: "New invite" })).toBeVisible();
          await page.getByLabel("Who is it for?", { exact: true }).fill("Priya — Northwind interview");
          await assertCleanFrame(page, info, `invite-ui-dialog-new-invite-${vp.name}-${theme}.png`, false);

          await page.getByRole("button", { name: "Create invite" }).click();
          await expect(
            page.getByRole("heading", { name: "Invite ready for Priya" }),
          ).toBeVisible();
          await assertCleanFrame(page, info, `invite-ui-dialog-invite-ready-${vp.name}-${theme}.png`, false);
          await page.getByRole("button", { name: "Done" }).click();

          const arjunRow = page.locator(".inv-table-row", { hasText: "arjun.k" });
          await arjunRow.getByRole("button", { name: "Reset password" }).click();
          await expect(page.getByRole("heading", { name: "Reset link for arjun.k" })).toBeVisible();
          await assertCleanFrame(page, info, `invite-ui-dialog-reset-link-${vp.name}-${theme}.png`, false);
          await page.getByRole("button", { name: "Done" }).click();

          await arjunRow.getByRole("button", { name: "Disable" }).click();
          await expect(page.getByRole("heading", { name: "Disable arjun.k?" })).toBeVisible();
          await assertCleanFrame(page, info, `invite-ui-dialog-disable-${vp.name}-${theme}.png`, false);

          expect(pageErrors, `Page errors on ${vp.name}-${theme}`).toEqual([]);
        } finally {
          await context.close();
        }
      }
    }
  });
});
