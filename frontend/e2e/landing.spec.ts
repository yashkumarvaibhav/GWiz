import { expect, test } from "./fixtures";

test.describe("signed out", () => {
  test("landing page explains the product and offers Google sign-in", async ({ page }) => {
    await page.goto("/");
    await expect(page.getByRole("heading", { level: 1 })).toBeVisible();
    await expect(page.getByRole("button", { name: "Continue with Google" }).first()).toBeVisible();
  });

  test("sign-in starts the Google OAuth flow on the backend", async ({ page }) => {
    // Stop at our own login route; following it would leave for accounts.google.com.
    await page.route("**/auth/google/login*", (route) =>
      route.request().method() === "GET"
        ? route.fulfill({ status: 200, contentType: "text/plain", body: "login intercepted" })
        : route.continue(),
    );
    await page.goto("/");
    const loginRequest = page.waitForRequest((request) =>
      request.method() === "GET" && new URL(request.url()).pathname === "/auth/google/login",
    );
    await page.getByRole("button", { name: "Continue with Google" }).first().click();
    await loginRequest;
  });

  test("login redirects to Google with the configured callback", async ({ request, baseURL }) => {
    const response = await request.get("/auth/google/login", { maxRedirects: 0 });
    expect(response.status()).toBe(302);
    const location = new URL(response.headers()["location"]);
    expect(location.host).toBe("accounts.google.com");
    expect(location.searchParams.get("redirect_uri")).toBe(`${baseURL}/auth/google/callback`);
    expect(location.searchParams.get("state")).toBeTruthy();
  });

  test("backend health endpoint reports ok", async ({ request }) => {
    const response = await request.get("/health");
    expect(response.ok()).toBe(true);
    expect(await response.json()).toEqual({ status: "ok" });
    const head = await request.head("/health");
    expect(head.status()).toBe(200);
    expect(await head.text()).toBe("");
  });
});
