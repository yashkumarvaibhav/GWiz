import { expect, test, type Page } from "@playwright/test";

const INVITE_BASE_URL = `http://127.0.0.1:${process.env.E2E_INVITE_PORT ?? 8766}`;
const OWNER_STORAGE_STATE = new URL("./.auth/invite/owner.json", import.meta.url).pathname;

async function installFakeGoogleOAuth(page: Page, fakeCode: string): Promise<void> {
  function callback(authUrl: string): string {
    const url = new URL(authUrl);
    const redirect = new URL(url.searchParams.get("redirect_uri") ?? "");
    expect(redirect.origin).toBe(INVITE_BASE_URL);
    redirect.searchParams.set("state", url.searchParams.get("state") ?? "");
    redirect.searchParams.set("code", fakeCode);
    return redirect.href;
  }

  // Stop the local 302 before Chromium follows it to the provider. The context
  // request shares the browser's cookies, including the backend's OAuth state.
  await page.route("**/auth/google/login", async (route) => {
    if (route.request().method() === "HEAD") return route.continue();
    const response = await route.fetch({ maxRedirects: 0 });
    expect(response.status()).toBe(302);
    await route.fulfill({
      status: 302,
      headers: { location: callback(response.headers().location) },
      body: "",
    });
  });
  await page.route("**/auth/scope_upgrade", async (route) => {
    const response = await route.fetch({ maxRedirects: 0 });
    const payload = await response.json();
    await route.fulfill({ json: { auth_url: callback(payload.auth_url) } });
  });
}

test.describe("invite-only UI and flows", () => {

  test("INVITE_ONLY off preserves original Google sign-in landing flow", async ({ page, request }) => {
    const configRes = await request.get("/auth/config");
    expect(configRes.ok()).toBe(true);
    expect(await configRes.json()).toEqual({ invite_only: false });

    await page.goto("/");
    await expect(page.getByRole("button", { name: /Sign in with Google/i }).first()).toBeVisible();
    await expect(page.getByRole("region", { name: "Invitation" })).toHaveCount(0);
    await expect(page.getByRole("button", { name: "Sign up with your invite" })).toHaveCount(0);
  });

  test("expired, already used, and invalid invite links show state cards", async ({ page }, info) => {
    test.skip(info.project.name !== "desktop-1280", "Invite link state card matrix runs on desktop-1280");

    await page.goto(`${INVITE_BASE_URL}/invite/e2e-expired-invite`);
    await expect(page.getByRole("heading", { name: "This invite has expired" })).toBeVisible();
    await expect(page.getByRole("link", { name: "Email support@trygwiz.live" })).toBeVisible();
    await page.getByRole("button", { name: "Back to home" }).click();
    await expect(page.getByRole("button", { name: "Sign up with your invite" }).first()).toBeVisible();

    await page.goto(`${INVITE_BASE_URL}/invite/e2e-used-invite`);
    await expect(page.getByRole("heading", { name: "This invite has already been used" })).toBeVisible();
    await expect(page.getByRole("button", { name: "Sign in", exact: true }).first()).toBeVisible();

    await page.goto(`${INVITE_BASE_URL}/invite/not-a-real-token`);
    await expect(page.getByRole("heading", { name: "This invite link isn’t valid" })).toBeVisible();
  });

  test("stranger clicking Sign up sees invite-only gate and can paste invite link", async ({ page }, info) => {
    test.skip(info.project.name !== "desktop-1280", "Stranger gate flow runs on desktop-1280");

    await page.goto(INVITE_BASE_URL);
    await expect(page.getByRole("button", { name: /Sign in with Google/i })).toHaveCount(0);
    await page.locator(".lp-header").getByRole("button", { name: "Sign up", exact: true }).click();

    await expect(page.getByRole("heading", { name: "Use your invite" })).toBeVisible();
    await page.getByLabel("Invite link").fill(`https://trygwiz.live/invite/e2e-open-invite`);
    await page.getByRole("button", { name: "Continue" }).click();

    const banner = page.getByRole("region", { name: "Invitation" });
    await expect(banner).toBeVisible();
    await expect(banner).toContainText("Yash invited you to try GWiz.");
    await expect(banner).toContainText("try asking it to clean up your inbox");
  });

  test("invite link -> banner -> sign up -> connect faked Google -> chat limit -> Actions limit state -> wrong Google account", async ({
    page,
  }, info) => {
    test.skip(info.project.name !== "desktop-1280", "Full invite onboarding + limit E2E runs on desktop-1280");
    test.setTimeout(90_000);

    await installFakeGoogleOAuth(page, "sam-google");

    await page.goto(`${INVITE_BASE_URL}/invite/e2e-open-invite`);
    const banner = page.getByRole("region", { name: "Invitation" });
    await expect(banner).toBeVisible();
    await expect(banner).toContainText("Yash invited you to try GWiz.");

    await page.getByRole("button", { name: "Sign up with your invite" }).first().click();
    await expect(page.getByRole("heading", { name: "Create your account" })).toBeVisible();
    await expect(page.getByText("Invite from Yash")).toBeVisible();

    await page.getByLabel("User ID", { exact: true }).fill("sam.e2e");
    await expect(page.getByText("Available")).toBeVisible();
    await page.getByLabel("Password", { exact: true }).fill("Correct-Horse-42!");
    await expect(page.getByText(/Very strong\./)).toBeVisible();
    await page.getByLabel("Confirm password", { exact: true }).fill("Correct-Horse-42!");
    const consent = page.getByRole("checkbox", { name: /I agree to the Terms and Privacy policy/ });
    const next = page.getByRole("button", { name: "Continue" });
    await expect(consent).not.toBeChecked();
    await expect(next).toBeDisabled();
    await consent.check();
    await expect(next).toBeEnabled();
    const signup = page.waitForRequest("**/auth/signup");
    await next.click();
    expect((await signup).postDataJSON()).toMatchObject({ accept_terms: true });

    await expect(page.getByRole("heading", { name: "Connect your Google account" })).toBeVisible();
    await expect(page.getByText("✓ Account sam.e2e created")).toBeVisible();
    await page.getByRole("button", { name: "Connect Google" }).click();

    // Connected to workspace app as non-operator sam.e2e.
    const composer = page.getByRole("textbox", { name: "Message GWiz" });
    await expect(composer).toBeVisible();
    await expect(page.getByRole("button", { name: /^Invites/ })).toHaveCount(0);

    // 1st AI request: budget drops from 6 -> 5 left, showing the low-limit chip.
    await composer.fill("Ping 1");
    await page.getByRole("button", { name: "Send message" }).click();
    await expect(page.getByText("E2E reply: Ping 1")).toBeVisible();
    await expect(page.getByText("5 AI requests left today")).toBeVisible();

    // Spend the remaining 5 AI requests (total 6 = daily limit).
    for (let i = 2; i <= 6; i++) {
      await composer.fill(`Ping ${i}`);
      await page.getByRole("button", { name: "Send message" }).click();
      await expect(page.getByText(`E2E reply: Ping ${i}`)).toBeVisible();
    }

    await expect(page.getByText("You’ve used today’s 6 AI requests")).toBeVisible();
    await expect(page.getByPlaceholder("Back at midnight")).toBeDisabled();

    // Account menu displays full daily usage meter.
    await page.getByRole("button", { name: "Account menu" }).click();
    await expect(page.getByText("AI requests today")).toBeVisible();
    await expect(page.getByText("6 of 6")).toBeVisible();
    await expect(page.getByText("Actions checks your 10 newest emails per refresh.")).toBeVisible();

    // Switching to Actions shows limit state (reading /auth/usage), never generic scan error.
    await page.getByRole("button", { name: "Actions", exact: true }).click();
    await expect(page.getByText("Checks your 10 newest emails per refresh.")).toBeVisible();
    await expect(page.getByText("You’ve used today’s 6 AI requests")).toBeVisible();
    await expect(page.getByText("Couldn't check your mail just now.")).toHaveCount(0);

    // Reconnect with wrong Google account returns wrong_google_account state card.
    await installFakeGoogleOAuth(page, "wrong-sam-google");
    await page.getByRole("button", { name: "Account menu" }).click();
    await page.getByRole("menuitem", { name: "Settings" }).click();
    await page.getByRole("tab", { name: "Account" }).click();
    const profile = page.locator(".pref-profile");
    await expect(profile).toContainText("sam.e2e");
    await expect(profile).toContainText("sam-google@example.com · connected Google account");
    await page.getByRole("button", { name: "Reconnect" }).click();

    await expect(page.getByRole("heading", { name: "That’s a different Google account" })).toBeVisible();
    await expect(page.getByText("This GWiz account is linked to s•••@example.com.")).toBeVisible();
    await expect(page.getByRole("button", { name: "Choose s•••@example.com" })).toBeVisible();
    await expect(page.getByRole("button", { name: "Back to GWiz" })).toBeVisible();
  });

  test("owner one-time setup via #reset fragment and sign-in failure + lockout", async ({ browser, page }, info) => {
    test.skip(info.project.name !== "desktop-1280", "Setup & lockout E2E runs on desktop-1280");

    // 1. One-time owner setup (#reset=<token>, never in query string).
    await page.goto(`${INVITE_BASE_URL}/#reset=e2e-owner-setup-token`);
    expect(new URL(page.url()).search).toBe("");
    await expect(page.getByRole("heading", { name: "Set up your sign-in" })).toBeVisible();

    await page.getByLabel("User ID", { exact: true }).fill("setup.op");
    await page.getByLabel("Password", { exact: true }).fill("Setup-Owner-99!");
    await page.getByLabel("Confirm password", { exact: true }).fill("Setup-Owner-99!");
    await page.getByRole("button", { name: "Save sign-in" }).click();

    await expect(page.getByRole("heading", { name: "Welcome back" })).toBeVisible();
    await page.getByLabel("Password", { exact: true }).fill("Setup-Owner-99!");
    await page.locator("form").getByRole("button", { name: "Sign in" }).click();

    await expect(page.getByRole("textbox", { name: "Message GWiz" })).toBeVisible();
    await expect(page.getByRole("button", { name: "Invites" })).toBeVisible();

    // 2. Sign-in failures with tries left -> 5th attempt triggers lockout state card.
    const lockCtx = await browser.newContext();
    try {
      const lockPage = await lockCtx.newPage();
      await lockPage.goto(`${INVITE_BASE_URL}/?signin=1`);
      await expect(lockPage.getByRole("heading", { name: "Welcome back" })).toBeVisible();

      const uidInput = lockPage.getByLabel("User ID", { exact: true });
      const pwInput = lockPage.getByLabel("Password", { exact: true });
      const signInBtn = lockPage.locator("form").getByRole("button", { name: "Sign in" });

      await uidInput.fill("yash.owner");
      for (const left of [4, 3, 2, 1]) {
        await pwInput.fill(`Wrong-Pass-${left}!`);
        await signInBtn.click();
        await expect(lockPage.getByRole("alert")).toContainText(
          `${left} ${left === 1 ? "try" : "tries"} left`,
        );
      }

      await pwInput.fill("Wrong-Pass-Final!");
      await signInBtn.click();
      await expect(lockPage.getByRole("heading", { name: "Too many tries" })).toBeVisible();
    } finally {
      await lockCtx.close();
    }
  });

  test("operator creates and revokes invites, resets password, disables/enables, and clears tombstone", async ({
    browser,
  }, info) => {
    test.skip(info.project.name !== "desktop-1280", "Operator workflow E2E runs on desktop-1280");
    test.setTimeout(90_000);

    const opCtx = await browser.newContext({ storageState: OWNER_STORAGE_STATE });
    const mayaCtx = await browser.newContext();
    try {
      const opPage = await opCtx.newPage();
      await opPage.goto(INVITE_BASE_URL);
      await opPage.getByRole("button", { name: "Invites" }).click();
      await expect(opPage.getByRole("heading", { name: "Invites" })).toBeVisible();
      await expect(opPage.getByText("Google accounts connected")).toBeVisible();

      // Create & revoke Alex invite.
      await opPage.getByRole("button", { name: "New invite" }).click();
      await opPage.getByLabel("Who is it for?", { exact: true }).fill("Alex — Demo");
      await opPage.getByLabel("Note on their sign-up page", { exact: true }).fill("Try out GWiz");
      await opPage.getByRole("button", { name: "Create invite" }).click();

      await expect(opPage.getByRole("heading", { name: "Invite ready for Alex" })).toBeVisible();
      await opPage.getByRole("button", { name: "Done" }).click();

      await opPage.getByRole("button", { name: "More for Alex — Demo" }).click();
      await opPage.getByRole("menuitem", { name: "Revoke" }).click();
      const alexRow = opPage.locator(".inv-table-row", { hasText: "Alex — Demo" });
      await expect(alexRow).toContainText("Revoked");

      // Create Maya invite & onboard Maya.
      await opPage.getByRole("button", { name: "New invite" }).click();
      await opPage.getByLabel("Who is it for?", { exact: true }).fill("Maya — Invited");
      await opPage.getByRole("button", { name: "Create invite" }).click();
      await expect(opPage.getByRole("heading", { name: "Invite ready for Maya" })).toBeVisible();
      const mayaInviteLink = await opPage.getByRole("textbox", { name: "Invite link", exact: true }).inputValue();
      await opPage.getByRole("button", { name: "Done" }).click();

      const mayaPage = await mayaCtx.newPage();
      await installFakeGoogleOAuth(mayaPage, "maya-google");
      await mayaPage.goto(mayaInviteLink);
      await mayaPage.getByRole("button", { name: "Sign up with your invite" }).first().click();
      await mayaPage.getByLabel("User ID", { exact: true }).fill("maya.u");
      await expect(mayaPage.getByText("Available")).toBeVisible();
      await mayaPage.getByLabel("Password", { exact: true }).fill("Maya-Init-Pass11!");
      await mayaPage.getByLabel("Confirm password", { exact: true }).fill("Maya-Init-Pass11!");
      await mayaPage.getByRole("checkbox", { name: /I agree to the Terms/ }).check();
      await mayaPage.getByRole("button", { name: "Continue" }).click();
      await mayaPage.getByRole("button", { name: "Connect Google" }).click();
      await expect(mayaPage.getByRole("textbox", { name: "Message GWiz" })).toBeVisible();

      // Operator sees Maya, creates password reset link.
      await opPage.reload();
      await opPage.getByRole("button", { name: "Invites" }).click();
      const mayaRow = opPage.locator(".inv-table-row", { hasText: "maya.u" });
      await expect(mayaRow).toBeVisible();
      await mayaRow.getByRole("button", { name: "Reset password" }).click();
      await expect(opPage.getByRole("heading", { name: "Reset link for maya.u" })).toBeVisible();
      const resetLink = await opPage.getByRole("textbox", { name: "Reset link", exact: true }).inputValue();
      expect(resetLink).toContain("#reset=");
      await opPage.getByRole("button", { name: "Done" }).click();

      // Maya follows #reset link -> Set a new password (NO User ID field).
      await mayaPage.goto("about:blank");
      await mayaPage.goto(resetLink);
      await expect(mayaPage.getByRole("heading", { name: "Set a new password" })).toBeVisible();
      await expect(mayaPage.getByLabel("User ID", { exact: true })).toHaveCount(0);
      await mayaPage.getByLabel("Password", { exact: true }).fill("Maya-New-Pass22!");
      await mayaPage.getByLabel("Confirm password", { exact: true }).fill("Maya-New-Pass22!");
      await mayaPage.getByRole("button", { name: "Set new password" }).click();
      await expect(mayaPage.getByRole("heading", { name: "Welcome back" })).toBeVisible();

      // Operator disables Maya; Maya signs in and sees Access ended -> Delete my data.
      await mayaRow.getByRole("button", { name: "Disable" }).click();
      await expect(opPage.getByRole("heading", { name: "Disable maya.u?" })).toBeVisible();
      await opPage
        .getByRole("dialog", { name: "Disable person" })
        .getByRole("button", { name: "Disable", exact: true })
        .click();
      await expect(mayaRow).toContainText("Disabled");

      // Re-enable temporarily -> verify Enable works -> disable again -> delete data -> tombstone cleared.
      await mayaRow.getByRole("button", { name: "Enable" }).click();
      await expect(mayaRow).toContainText("Active");

      await mayaRow.getByRole("button", { name: "Disable" }).click();
      await opPage
        .getByRole("dialog", { name: "Disable person" })
        .getByRole("button", { name: "Disable", exact: true })
        .click();

      await mayaPage.getByLabel("User ID", { exact: true }).fill("maya.u");
      await expect(mayaRow).toContainText("Disabled");
      await mayaPage.getByLabel("Password", { exact: true }).fill("Maya-New-Pass22!");
      await mayaPage.locator("form").getByRole("button", { name: "Sign in" }).click();

      await expect(mayaPage.getByRole("heading", { name: "Your access has ended" })).toBeVisible();
      await mayaPage.getByRole("button", { name: "Delete my data" }).click();
      await expect(mayaPage.getByText("Your GWiz account and data were deleted.")).toBeVisible();

      // Operator sees tombstone ("Sign-up blocked") and clicks "Allow a new account".
      await opPage.reload();
      await opPage.getByRole("button", { name: "Invites" }).click();
      const tombRow = opPage.locator(".inv-table-row", { hasText: "Sign-up blocked" });
      await expect(tombRow).toBeVisible();
      await tombRow.getByRole("button", { name: "Allow a new account" }).click();
      await expect(opPage.locator(".inv-table-row", { hasText: "Sign-up blocked" })).toHaveCount(0);
    } finally {
      await mayaCtx.close();
      await opCtx.close();
    }
  });

  test("mobile 360 renders invite banner and operator Invites view without overflow", async ({
    browser,
    page,
  }, info) => {
    test.skip(info.project.name !== "mobile-360", "Mobile smoke check runs on mobile-360");

    await page.goto(`${INVITE_BASE_URL}/invite/e2e-open-invite`);
    await expect(page.getByRole("region", { name: "Invitation" })).toBeVisible();
    await expect(page.getByRole("button", { name: "Sign up with your invite" }).first()).toBeVisible();
    expect(await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth + 1)).toBe(
      true,
    );

    const opCtx = await browser.newContext({
      storageState: OWNER_STORAGE_STATE,
      viewport: { width: 360, height: 780 },
      isMobile: true,
      hasTouch: true,
    });
    try {
      const opPage = await opCtx.newPage();
      await opPage.goto(INVITE_BASE_URL);
      await opPage.getByRole("button", { name: "Open chats" }).click();
      await opPage.getByRole("button", { name: /Invites/ }).click();
      await expect(opPage.getByRole("heading", { name: "Invites" })).toBeVisible();
      await expect(opPage.getByText("Google accounts connected")).toBeVisible();
      expect(await opPage.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth + 1)).toBe(
        true,
      );
    } finally {
      await opCtx.close();
    }
  });
});
