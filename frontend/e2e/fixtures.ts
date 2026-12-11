import { expect, test as base } from "@playwright/test";

export const USER_STATE = "e2e/.auth/user.json";
export const SIGNOUT_STATE = "e2e/.auth/signout.json";
export const E2E_USER = { name: "E2E Tester", email: "e2e.tester@example.com" };
export const REPLY_PREFIX = "E2E reply:";

// Every test fails on an uncaught exception in the page, and attaches a
// full-page screenshot so UI changes can be reviewed in the CI artifacts.
export const test = base.extend<{ pageErrors: string[] }>({
  pageErrors: [
    async ({ page }, use, testInfo) => {
      const errors: string[] = [];
      page.on("pageerror", (error) => errors.push(error.message));
      await use(errors);
      await testInfo.attach("page", { body: await page.screenshot({ fullPage: true }), contentType: "image/png" });
      expect(errors, "uncaught errors in the page").toEqual([]);
    },
    { auto: true },
  ],
});

export { expect };
