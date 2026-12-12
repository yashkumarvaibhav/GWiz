import type { Page, TestInfo } from "@playwright/test";

import { USER_STATE, expect, test } from "./fixtures";

type ThemeMode = "dark" | "light";

const GALLERY_VIEWPORTS = [
  { width: 1440, height: 900 },
  { width: 1280, height: 800 },
  { width: 1024, height: 768 },
  { width: 768, height: 1024 },
  { width: 390, height: 844 },
  { width: 360, height: 780 },
] as const;

async function waitForShellReady(page: Page, expectedTheme: ThemeMode, viewportWidth: number): Promise<void> {
  await expect(page.locator("#root .gw-shell")).toBeVisible();
  await expect(page.locator("html")).toHaveAttribute("data-theme", expectedTheme);
  await expect(page.locator('meta[name="theme-color"]')).toHaveAttribute(
    "content",
    expectedTheme === "light" ? "#f4f4f5" : "#101012",
  );

  await expect(page.getByText("DEMO MODE")).toHaveCount(0);
  await expect(page.getByText("Workspace CLI not detected", { exact: false })).toHaveCount(0);
  await expect(page.getByRole("button", { name: "Rate workload" })).toHaveCount(0);

  const fonts = await page.evaluate(async () => {
    await document.fonts.ready;
    const all = Array.from(document.fonts);
    const clean = (family: string) => family.replace(/^["']|["']$/g, "");
    return {
      declared: Array.from(new Set(all.map((face) => clean(face.family)))),
      loaded: Array.from(new Set(all.filter((face) => face.status === "loaded").map((face) => clean(face.family)))),
    };
  });
  expect(fonts.declared).toContain("Bricolage Grotesque");
  expect(fonts.declared).toContain("DM Sans");
  expect(fonts.declared).not.toContain("Newsreader");
  expect(fonts.loaded).toContain("DM Sans");
  if (viewportWidth >= 768) {
    expect(fonts.loaded).toContain("Bricolage Grotesque");
  }

  const overflow = await page.evaluate(() => document.documentElement.scrollWidth);
  expect(overflow).toBeLessThanOrEqual(viewportWidth);
}

async function saveShot(page: Page, testInfo: TestInfo, name: string): Promise<void> {
  await page.screenshot({
    path: testInfo.outputPath(`ui-shell-${name}.png`),
    fullPage: false,
    animations: "disabled",
  });
}

test.describe("UI shell gallery", () => {
  test.use({ storageState: USER_STATE, reducedMotion: "reduce" });

  test.beforeEach(async ({ page }, testInfo) => {
    test.skip(testInfo.project.name !== "desktop-1280", "Gallery screenshots run across explicit viewports.");
    page.on("request", (request) => {
      const url = request.url();
      expect(url).not.toContain("fonts.googleapis.com");
      expect(url).not.toContain("fonts.gstatic.com");
    });
  });

  for (const theme of ["dark", "light"] as const) {
    for (const { width, height } of GALLERY_VIEWPORTS) {
      test(`renders ${width}x${height} in ${theme} theme`, async ({ page }, testInfo) => {
        await page.addInitScript((mode: ThemeMode) => {
          window.localStorage.setItem("gwiz.theme", mode);
        }, theme);
        await page.setViewportSize({ width, height });
        await page.goto("/");
        await waitForShellReady(page, theme, width);
        await saveShot(page, testInfo, `${width}-${theme}`);
      });
    }
  }

  test("renders shell interaction states cleanly", async ({ page }, testInfo) => {
    await page.addInitScript(() => {
      window.localStorage.setItem("gwiz.theme", "dark");
    });

    // 1. Sidebar collapsed (1440 dark)
    await page.setViewportSize({ width: 1440, height: 900 });
    await page.goto("/");
    await waitForShellReady(page, "dark", 1440);
    await page.getByRole("button", { name: "Collapse sidebar" }).click();
    await expect(page.getByRole("button", { name: "Expand sidebar" })).toBeVisible();
    await saveShot(page, testInfo, "sidebar-collapsed");

    // 2. Panel hidden (1440 dark with expanded sidebar)
    await page.getByRole("button", { name: "Expand sidebar" }).click();
    await page.getByRole("button", { name: "Hide workspace panel" }).click();
    const showWorkspaceBtn = page.getByRole("button", { name: "Workspace" });
    await expect(showWorkspaceBtn).toBeVisible();
    await saveShot(page, testInfo, "panel-hidden");
    await showWorkspaceBtn.click();
    await expect(page.getByRole("button", { name: "Hide workspace panel" })).toBeVisible();

    // 3. Account menu open & theme switch controls
    await page.getByRole("button", { name: "Account menu" }).click();
    const accountMenu = page.getByRole("menu", { name: "Account" });
    await expect(accountMenu).toBeVisible();
    await expect(accountMenu.getByRole("menuitem", { name: "Settings" })).toBeVisible();
    await expect(accountMenu.getByRole("menuitem", { name: "Rate my last task" })).toBeVisible();
    await expect(accountMenu.getByRole("menuitem", { name: "Privacy and terms" })).toHaveAttribute("href", "/privacy");
    await expect(accountMenu.getByRole("menuitem", { name: "Sign out" })).toBeVisible();
    await saveShot(page, testInfo, "account-menu-open");

    await accountMenu.getByRole("menuitem", { name: "Light theme" }).click();
    await expect(page.locator("html")).toHaveAttribute("data-theme", "light");
    expect(await page.evaluate(() => window.localStorage.getItem("gwiz.theme"))).toBe("light");

    await page.getByRole("button", { name: "Account menu" }).click();
    await accountMenu.getByRole("menuitemcheckbox", { name: "Match system" }).click();
    expect(await page.evaluate(() => window.localStorage.getItem("gwiz.theme"))).toBe("system");

    // 4. Tablet Workspace slide-over sheet open (768x1024)
    await page.setViewportSize({ width: 768, height: 1024 });
    await page.goto("/");
    await waitForShellReady(page, "dark", 768);
    await page.getByRole("button", { name: "Workspace" }).click();
    await expect(page.getByRole("button", { name: "Close workspace" })).toBeVisible();
    await saveShot(page, testInfo, "workspace-sheet-open");
    await page.keyboard.press("Escape");
    await expect(page.getByRole("button", { name: "Close workspace" })).toHaveCount(0);

    // 5. Phone chats drawer open & Phone Workspace tab (390x844)
    await page.setViewportSize({ width: 390, height: 844 });
    await page.goto("/");
    await waitForShellReady(page, "dark", 390);
    await page.getByRole("button", { name: "Open chats" }).click();
    await expect(page.getByRole("complementary", { name: "Chats" })).toBeVisible();
    await saveShot(page, testInfo, "chats-drawer-open");
    await page.getByRole("button", { name: "Close chats" }).click();

    await page.getByRole("navigation", { name: "Main" }).getByRole("button", { name: "Workspace" }).click();
    await expect(page.getByRole("navigation", { name: "Apps" })).toBeVisible();
    await saveShot(page, testInfo, "390-workspace-dark");
  });
});
